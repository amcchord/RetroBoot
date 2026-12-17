"""The Windows 98 processor mode belongs to one PC and is shared by both UIs."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock

import helpers
from retroboot import machines, schema
from retroboot.config import Config
from retroboot.hostd import Hostd
from retroboot.panel.controller import MacOptions
from test_winpc import _make_win_machine, _make_x86_pkg


class ProcessorModeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp, self.root = helpers.scratch()
        self.addCleanup(tmp.cleanup)
        _make_x86_pkg(self.root)
        self.app = Hostd(Config(root=str(self.root), dev=True, allow_network_tools=False,
                                guest_isolation=False))
        self.app.paths.ensure()
        self.app.store.load()
        self.app.loop = asyncio.get_running_loop()
        for profile in ("win311", "win95", "win98"):
            _make_win_machine(self.root, profile, profile, size_mb=4)
        self.disk = AsyncMock()

    def options(self, mid="win98"):
        return MacOptions(self.app.panel, mid, self.disk)

    def test_default_and_invalid_values(self):
        pc = self.app.machines.get("win98")
        self.assertNotIn("winpc_accel", schema.BY_KEY)
        self.assertEqual(self.app.machine_settings(pc.id)["winpc_accel"], "auto")
        # A catalog recommendation must not force processor execution policy.
        defaults = machines.default_machine_settings(pc, recommended_settings={"winpc_accel": "kvm"})
        self.assertEqual(defaults["winpc_accel"], "auto")
        for value in (None, 1, True, [], {}, "KVM", "off", "kvm,tcg"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                machines.validate_machine_settings(pc, {"winpc_accel": value})
        self.assertNotIn("winpc_accel", pc.settings())

    async def test_earlier_profiles_omit_and_reject_mode(self):
        for mid in ("win311", "win95"):
            options = self.options(mid)
            self.assertNotIn("winpc_accel", self.app.machine_settings(mid))
            self.assertNotIn("winpc_accel", json.dumps(options.doc()))
            await options.action("save", {"winpc_accel": "kvm"})
            self.assertNotIn("winpc_accel", self.app.machines.get(mid).settings())
            for value in ("auto", "tcg", "kvm"):
                with self.subTest(mid=mid, value=value), self.assertRaises(ValueError):
                    await self.app.update_machine_settings(mid, {"winpc_accel": value})

    async def test_panel_and_web_share_saved_mode(self):
        from aiohttp.test_utils import TestClient, TestServer
        self.app.web.tls()
        client = TestClient(TestServer(self.app.web.web_app, host="127.0.0.1"))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        code, _ = self.app.pairing.current_code()
        paired = await client.post("/api/v1/pair", json={"code": code, "device_name": "Settings test"})
        self.assertEqual(paired.status, 200)
        headers = {"Cookie": "rb_session=" + paired.cookies["rb_session"].value,
                   "X-RetroBoot-CSRF": (await paired.json())["csrf"]}
        path = "/api/v1/machines/win98/settings"
        options = self.options()
        popup = next(i for i in options.doc()["items"] if i.get("id") == "winpc_accel")
        self.assertEqual(popup["value"], "auto")
        self.assertEqual([(o["id"], o["label"]) for o in popup["options"]], [
            ("auto", "Automatic"), ("tcg", "Compatibility"), ("kvm", "Prefer hardware virtualization")])
        await options.change("winpc_accel", "tcg")
        await options.action("save", {})
        reply = await client.get(path, headers=headers)
        self.assertEqual((await reply.json())["settings"]["winpc_accel"], "tcg")
        reply = await client.patch(path, headers=headers, json={"winpc_accel": "kvm"})
        self.assertEqual(reply.status, 200)
        self.assertEqual(self.options().winpc_accel, "kvm")
        for mid, mode in (("win311", "tcg"), ("win95", "kvm"), ("win98", "unsafe")):
            reply = await client.patch(f"/api/v1/machines/{mid}/settings", headers=headers,
                                       json={"winpc_accel": mode})
            self.assertEqual(reply.status, 422)
        await self.options().action("cancel", {"winpc_accel": "auto"})
        self.assertEqual(self.options().winpc_accel, "kvm")
        await self.options().action("save", {"winpc_accel": "auto"})
        saved = json.loads((self.app.machines.get("win98").dir / "machine.json").read_text())
        self.assertEqual(saved["settings"]["winpc_accel"], "auto")
        self.assertEqual(saved["settings"]["winpc_3d"], "auto")
