"""Per-PC Windows graphics and processor settings are shared by both UIs."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock

import helpers
from retroboot import machines, schema
from retroboot.config import Config
from retroboot.hostd import Hostd
from retroboot.panel.controller import DisplaySound, MacOptions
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

    @staticmethod
    def graphics(options):
        return next((item for item in options.doc()["items"] if item.get("id") == "winpc_3d"), None)

    async def test_graphics_choices_follow_the_disk(self):
        self.assertIsNone(self.graphics(self.options("win311")))
        await self.options("win311").action("save", {"winpc_3d": "ati"})
        self.assertEqual(self.app.machine_settings("win311")["winpc_3d"], "auto")
        for mid in ("win95", "win98"):
            with self.subTest(mid=mid):
                plain = self.graphics(self.options(mid))
                self.assertEqual([o["id"] for o in plain["options"]], ["auto", "voodoo", "none"])
                machine = self.app.machines.get(mid)
                machine.update_meta(template=dict(machine.meta["template"], win9xDisplay="radeon7000"))
                cards = self.graphics(self.options(mid))
                self.assertEqual([(o["id"], o["label"]) for o in cards["options"]], [
                    ("auto", "Automatic"), ("ati", "ATI Radeon 7000"),
                    ("voodoo", "3dfx Voodoo2"), ("none", "None (2D only)")])
                for card in ("ati", "voodoo", "none", "auto"):
                    options = self.options(mid)
                    await options.change("winpc_3d", card)
                    await options.action("save", {})
                    self.assertIsNone(options.error)
                    self.assertEqual(self.app.machine_settings(mid)["winpc_3d"], card)
                    self.assertEqual(self.graphics(self.options(mid))["value"], card)
                await self.options(mid).action("cancel", {"winpc_3d": "none"})
                self.assertEqual(self.graphics(self.options(mid))["value"], "auto")

    async def test_other_changes_preserve_legacy_voodoo_setting(self):
        for value in ("on", "off"):
            await self.app.update_machine_settings("win98", {"winpc_3d": value})
            options = self.options()
            cards = self.graphics(options)
            self.assertEqual(cards["value"], value)
            self.assertEqual([o["id"] for o in cards["options"]], ["auto", "voodoo", "none", value])
            await options.action("save", {"winpc_ram_mb": "256", "winpc_accel": "tcg"})
            settings = self.app.machine_settings("win98")
            self.assertEqual(settings["winpc_3d"], value)
            self.assertEqual(settings["winpc_ram_mb"], 256)
            self.assertEqual(settings["winpc_accel"], "tcg")
            self.assertEqual(self.app.machine_settings("win95")["winpc_3d"], "auto")

    def test_display_scales_follow_running_adapter_until_restart(self):
        from retroboot import radeon_install
        from test_310_panel import _find_id

        pc = self.app.machines.get("win98")
        pc.update_meta(template=dict(pc.meta["template"], win9xDisplay="radeon7000"),
                       source={"type": "catalog", "archive_sha256": radeon_install.ARCHIVES["win-98-base-v5"]},
                       radeon_panel_modes=[[3840, 2160]])
        self.app.presenter.display = {"mode": [3840, 2160, 60]}
        self.app.settings.set_desired_and_applied({"machine.active": pc.id}, self.app.validation_context())
        self.app.supervisor.machine = pc
        self.app.supervisor.state = "running"
        for running, saved in ((False, "ati"), (True, "none")):
            pc.update_meta(settings={"winpc_3d": saved})
            self.app.graphics.running_winpc_radeon = running
            doc = DisplaySound(self.app.panel).doc()
            sizes = _find_id(doc, "display.pixel_scale")["items"]
            one = next(row for row in sizes if row["id"] == "1")
            self.assertEqual(bool(one.get("disabled")), not running)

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
        info = await reply.json()
        self.assertEqual(info["settings"]["winpc_accel"], "tcg")
        self.assertFalse(info["winpc_radeon"])
        reject = await client.patch(path, headers=headers, json={"winpc_3d": "ati"})
        self.assertEqual(reject.status, 422)
        pc = self.app.machines.get("win98")
        pc.update_meta(template=dict(pc.meta["template"], win9xDisplay="radeon7000"))
        reply = await client.get(path, headers=headers)
        self.assertTrue((await reply.json())["winpc_radeon"])
        reply = await client.patch(path, headers=headers, json={"winpc_3d": "ati"})
        self.assertEqual(reply.status, 200)
        self.assertEqual(self.graphics(self.options())["value"], "ati")
        await self.options().action("save", {"winpc_3d": "auto"})
        reply = await client.get(path, headers=headers)
        self.assertEqual((await reply.json())["settings"]["winpc_3d"], "auto")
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
