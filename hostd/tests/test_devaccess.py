"""Tests for hidden Developer Tools / Linux access (Issue #22)."""
from __future__ import annotations

import asyncio
import base64
import configparser
import importlib.util
import json
import os
import re
import stat
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import helpers
from retroboot import devaccess, schema
from retroboot.apply import ApplyEngine
from retroboot.config import Config
from retroboot.launcher import Launcher, main as launcher_main
from retroboot.lifecycle import LifecycleLog
from retroboot.panel.controller import (
    DisplaySound,
    MacOptions,
    Panel,
    RetroBootWindow,
    SetupWelcome,
    StartupDisk,
    TimeZone,
)
from retroboot.panel.g5_oobe import G5HardwareGraphicsScreen, RomDownloadScreen
from retroboot.panel.oobe import ChooseSystemScreen, OobeWelcome
from retroboot.panel.pippin_oobe import PippinWelcomeScreen
from retroboot.settings import SettingsService, SettingsStore

REPO = Path(__file__).resolve().parents[2]
HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None

SAMPLE_ED25519 = (
    "ssh-ed25519 "
    "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl "
    "dev@retroboot.local"
)
SAMPLE_RSA = "ssh-rsa " + base64.b64encode(b"\x00\x00\x00\x07ssh-rsa" + b"R" * 48).decode() + " rsa@test"
SAMPLE_ECDSA = (
    "ecdsa-sha2-nistp256 "
    + base64.b64encode(b"\x00\x00\x00\x13ecdsa-sha2-nistp256" + b"E" * 32).decode()
    + " ecdsa@test"
)
SAMPLE_SK = (
    "sk-ssh-ed25519@openssh.com "
    + base64.b64encode(b"\x00\x00\x00\x1ask-ssh-ed25519@openssh.com" + b"K" * 32).decode()
    + " sk@test"
)


def _walk_texts(node):
    if isinstance(node, dict):
        for k in ("title", "text", "label", "message", "detail", "subtitle", "placeholder"):
            v = node.get(k)
            if isinstance(v, str):
                yield v
        for v in node.values():
            yield from _walk_texts(v)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_texts(item)


class SchemaAndValidationTests(unittest.TestCase):
    def test_developer_settings_contract_and_hidden_from_describe(self):
        defaults = schema.defaults()
        self.assertIs(defaults["developer.enabled"], False)
        self.assertIs(defaults["developer.ssh_enabled"], False)
        self.assertEqual(defaults["developer.ssh_authorized_keys"], "")
        self.assertEqual(defaults["developer.qemu_extra_args"], "")

        for key in devaccess.DEV_KEYS:
            s = schema.BY_KEY[key]
            self.assertTrue(s.hidden, f"{key} must be marked hidden")

        described_keys = {d["key"] for d in schema.describe(None)}
        for key in devaccess.DEV_KEYS:
            self.assertNotIn(key, described_keys)

        ctx = schema.ValidationContext(machines={"mac9"}, values=dict(defaults))
        self.assertEqual(described_keys & set(devaccess.DEV_KEYS), set())
        self.assertFalse(any(d["key"].startswith("developer.") for d in schema.describe(ctx)))

    def test_ssh_public_key_validation_accepts_supported_types(self):
        for key in (SAMPLE_ED25519, SAMPLE_RSA, SAMPLE_ECDSA, SAMPLE_SK):
            with self.subTest(key_type=key.split()[0]):
                norm = devaccess.validate_ssh_authorized_keys(key)
                self.assertEqual(norm, key)
                self.assertEqual(devaccess.parse_ssh_authorized_keys(key), [key])

        multi = f"\n  {SAMPLE_ED25519}  \r\n\n{SAMPLE_SK}\n"
        self.assertEqual(
            devaccess.parse_ssh_authorized_keys(multi),
            [SAMPLE_ED25519, SAMPLE_SK],
        )

    def test_ssh_public_key_validation_rejects_invalid_inputs(self):
        bad_inputs = [
            123,
            "ssh-dss AAAAB3NzaC1kc3MAAACBAInvalidLegacyKeyData1234567890",
            "ssh-ed25519 not-valid-base64!",
            "ssh-ed25519 AAAA",
            "ssh-ed25519",
            'command="/bin/sh" ' + SAMPLE_ED25519,
            SAMPLE_ED25519 + "\x00",
            SAMPLE_ED25519 + "\x1b",
            SAMPLE_ED25519 + "\rinline",
        ]
        for bad in bad_inputs:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    devaccess.validate_ssh_authorized_keys(bad)

    def test_enabling_ssh_requires_valid_public_key(self):
        cur = schema.defaults()
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"developer.enabled": True, "developer.ssh_enabled": True}, None)
        self.assertIn("developer.ssh_enabled", cm.exception.fields)

        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(
                cur,
                {"developer.ssh_enabled": True, "developer.ssh_authorized_keys": "   \n  "},
                None,
            )

        ok = schema.validate_changes(
            cur,
            {
                "developer.enabled": True,
                "developer.ssh_enabled": True,
                "developer.ssh_authorized_keys": SAMPLE_ED25519,
            },
            None,
        )
        self.assertTrue(ok["developer.ssh_enabled"])
        self.assertEqual(ok["developer.ssh_authorized_keys"], SAMPLE_ED25519)

        # Clearing keys while SSH remains enabled must also fail.
        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(ok, {"developer.ssh_authorized_keys": ""}, None)

    def test_qemu_extra_args_shlex_validation(self):
        self.assertEqual(devaccess.parse_qemu_extra_args(""), [])
        self.assertEqual(devaccess.parse_qemu_extra_args("   "), [])
        self.assertEqual(
            devaccess.parse_qemu_extra_args('-d guest_errors -D "/tmp/qemu log.txt"'),
            ["-d", "guest_errors", "-D", "/tmp/qemu log.txt"],
        )
        for bad in (
            123,
            '-d "unterminated',
            "-name 'missing",
            "trailing\\",
            "-d guest\x00",
            "-d guest\n-S",
            "-d guest\t-S",
            "-d guest\x1b[31m",
            "-d guest\x7f",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises((ValueError, schema.ValidationError)):
                    schema.validate_changes(schema.defaults(), {"developer.qemu_extra_args": bad}, None)


class ImageSshConfigInvariantsTests(unittest.TestCase):
    def test_sshd_dev_config_invariants(self):
        cfg_path = REPO / "image/rootfs/etc/retroboot/sshd_dev_config"
        self.assertTrue(cfg_path.is_file())
        lines = [
            ln.strip()
            for ln in cfg_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        directives = {}
        for ln in lines:
            k, v = ln.split(None, 1)
            directives[k] = v
        self.assertEqual(directives.get("PasswordAuthentication"), "no")
        self.assertEqual(directives.get("KbdInteractiveAuthentication"), "no")
        self.assertEqual(directives.get("PermitRootLogin"), "prohibit-password")
        self.assertEqual(directives.get("PermitEmptyPasswords"), "no")
        self.assertEqual(directives.get("PubkeyAuthentication"), "yes")
        self.assertEqual(directives.get("AuthenticationMethods"), "publickey")
        self.assertEqual(directives.get("AuthorizedKeysFile"), "/var/lib/retroboot/ssh/authorized_keys")
        self.assertTrue(directives.get("HostKey", "").startswith("/var/lib/retroboot/ssh/"))

    def test_dedicated_unit_and_product_default_disabled(self):
        unit_path = REPO / "image/rootfs/etc/systemd/system/retroboot-dev-ssh.service"
        self.assertTrue(unit_path.is_file())
        cp = configparser.RawConfigParser(strict=False)
        cp.optionxform = str
        cp.read(unit_path)
        self.assertEqual(cp.get("Unit", "ConditionPathExists"), "/etc/retroboot/sshd_dev_config")
        self.assertEqual(cp.get("Unit", "ConditionFileNotEmpty"), "/var/lib/retroboot/ssh/authorized_keys")
        exec_start = cp.get("Service", "ExecStart")
        self.assertIn("/usr/sbin/sshd", exec_start)
        self.assertIn("/etc/retroboot/sshd_dev_config", exec_start)
        pre_lines = unit_path.read_text(encoding="utf-8")
        self.assertIn("/var/lib/retroboot/ssh/ssh_host_ed25519_key", pre_lines)

        preset = (REPO / "image/rootfs/usr/lib/systemd/system-preset/40-retroboot.preset").read_text(encoding="utf-8")
        self.assertNotIn("retroboot-dev-ssh.service", preset)
        customize = (REPO / "image/scripts/customize-rootfs.sh").read_text(encoding="utf-8")
        self.assertNotIn("retroboot-dev-ssh.service", customize)
        self.assertIn("ssh.service", customize)

        pkgs = [
            ln.strip()
            for ln in (REPO / "image/config/packages.common").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        self.assertIn("openssh-server", pkgs)


class SshSyncAndApplyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.cfg = helpers.make_config(self.root)
        self.lifecycle = LifecycleLog(self.cfg.paths.lifecycle_log)

    async def test_sync_ssh_writes_keys_and_manages_unit(self):
        cmds = []

        async def fake_run(argv, timeout=15):
            cmds.append(argv)
            return 0, "", ""

        applied = schema.defaults({
            "developer.enabled": True,
            "developer.ssh_enabled": True,
            "developer.ssh_authorized_keys": SAMPLE_ED25519,
        })
        res = await devaccess.sync_ssh(
            self.cfg.paths, applied, self.cfg, lifecycle=self.lifecycle, run_cmd=fake_run
        )
        self.assertTrue(res["active"])
        self.assertEqual(res["key_count"], 1)
        ak = devaccess.authorized_keys_path(self.cfg.paths)
        self.assertTrue(ak.is_file())
        self.assertEqual(ak.read_text(encoding="utf-8"), SAMPLE_ED25519 + "\n")
        self.assertEqual(stat.S_IMODE(ak.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(ak.parent.stat().st_mode), 0o700)
        self.assertEqual(
            cmds,
            [
                ["systemctl", "enable", devaccess.UNIT_NAME],
                ["systemctl", "restart", devaccess.UNIT_NAME],
            ],
        )

        # Disabling removes authorized_keys and disables/stops unit.
        cmds.clear()
        off = schema.defaults({
            "developer.enabled": False,
            "developer.ssh_enabled": True,
            "developer.ssh_authorized_keys": SAMPLE_ED25519,
        })
        res_off = await devaccess.sync_ssh(
            self.cfg.paths, off, self.cfg, lifecycle=self.lifecycle, run_cmd=fake_run
        )
        self.assertFalse(res_off["active"])
        self.assertFalse(ak.exists())
        self.assertEqual(cmds, [["systemctl", "disable", "--now", devaccess.UNIT_NAME]])

    async def test_apply_engine_wires_devaccess_sync(self):
        store = SettingsStore(self.cfg.paths.settings, self.cfg.paths.state / "known-good.json")
        store.load()
        svc = SettingsService(store)
        fake_app = SimpleNamespace(
            cfg=self.cfg,
            paths=self.cfg.paths,
            settings=svc,
            lifecycle=self.lifecycle,
            supervisor=SimpleNamespace(active=False),
        )
        engine = ApplyEngine(fake_app)
        await engine.startup()
        self.assertFalse(devaccess.authorized_keys_path(self.cfg.paths).exists())

        rev = svc.patch(
            svc.revision,
            {
                "developer.enabled": True,
                "developer.ssh_enabled": True,
                "developer.ssh_authorized_keys": SAMPLE_ED25519,
            },
            None,
        )
        res = await engine.apply(rev, False, None, origin="test")
        self.assertIn("developer_ssh", res["adapters"])
        self.assertTrue(devaccess.authorized_keys_path(self.cfg.paths).is_file())


class LauncherDeveloperArgsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.pkg = self.root / "pkg"
        self.pkg.mkdir()
        (self.pkg / "manifest.json").write_text(json.dumps({"files": {}, "features": []}))
        self.base_spec = {
            "schema": 1,
            "session": "dev-test",
            "status": str(self.root / "status.json"),
            "serial_log": str(self.root / "serial.log"),
            "stderr_log": str(self.root / "stderr.log"),
            "lifecycle_log": str(self.root / "lifecycle.jsonl"),
            "qmp_events": str(self.root / "qmp-events.sock"),
            "package": {"root": str(self.pkg), "verify": []},
            "run_as": None,
            "argv": ["/usr/bin/qemu-system-ppc", "-M", "mac99", "-boot", "c"],
        }

    async def test_normal_launch_unchanged_when_disabled_or_empty(self):
        store = SettingsStore(
            self.root / "var/lib/retroboot/config/settings.json",
            self.root / "var/lib/retroboot/state/known-good.json",
        )
        store.load()
        svc = SettingsService(store)

        # Case 1: developer.enabled=False even if extra args somehow present
        svc.set_desired_and_applied({"developer.enabled": False, "developer.qemu_extra_args": "-S -s"})
        lc = LifecycleLog(self.root / "lifecycle.jsonl")
        launcher = Launcher(self.base_spec, lc, verify=False, settings_path=store.path)
        with mock.patch(
            "retroboot.launcher.asyncio.create_subprocess_exec",
            new=mock.AsyncMock(side_effect=OSError("stop at spawn")),
        ) as spawn:
            self.assertEqual(await launcher.run(), 1)
        self.assertEqual(list(spawn.call_args.args), self.base_spec["argv"])
        self.assertFalse(any(e["event"] == "developer_qemu_args" for e in lc.recent))

        # Case 2: developer.enabled=True, empty args
        svc.set_desired_and_applied({"developer.enabled": True, "developer.qemu_extra_args": ""})
        lc2 = LifecycleLog(self.root / "lifecycle2.jsonl")
        launcher2 = Launcher(self.base_spec, lc2, verify=False, settings_path=store.path)
        with mock.patch(
            "retroboot.launcher.asyncio.create_subprocess_exec",
            new=mock.AsyncMock(side_effect=OSError("stop at spawn")),
        ) as spawn2:
            self.assertEqual(await launcher2.run(), 1)
        self.assertEqual(list(spawn2.call_args.args), self.base_spec["argv"])
        self.assertFalse(any(e["event"] == "developer_qemu_args" for e in lc2.recent))

    async def test_enabled_developer_qemu_args_appended_and_logged(self):
        store = SettingsStore(
            self.root / "var/lib/retroboot/config/settings.json",
            self.root / "var/lib/retroboot/state/known-good.json",
        )
        store.load()
        SettingsService(store).set_desired_and_applied({
            "developer.enabled": True,
            "developer.qemu_extra_args": '-d guest_errors -D "/tmp/q log.txt"',
        })
        spec_path = self.root / "argv.json"
        spec_path.write_text(json.dumps(self.base_spec))
        with mock.patch(
            "retroboot.launcher.asyncio.create_subprocess_exec",
            new=mock.AsyncMock(side_effect=OSError("stop at spawn")),
        ) as spawn:
            rc = await asyncio.to_thread(
                launcher_main, ["--root", str(self.root), "--spec", str(spec_path), "--no-verify"]
            )
            self.assertEqual(rc, 1)
        self.assertEqual(
            list(spawn.call_args.args),
            [*self.base_spec["argv"], "-d", "guest_errors", "-D", "/tmp/q log.txt"],
        )
        events = [
            json.loads(ln)
            for ln in Path(self.base_spec["lifecycle_log"]).read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        dev_ev = [e for e in events if e["event"] == "developer_qemu_args"]
        self.assertEqual(len(dev_ev), 1)
        self.assertEqual(dev_ev[0]["args"], ["-d", "guest_errors", "-D", "/tmp/q log.txt"])


class DeveloperResetCoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_reset_developer_clears_all_state_and_keys(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        cfg = helpers.make_config(root)
        store = SettingsStore(cfg.paths.settings, cfg.paths.state / "known-good.json")
        store.load()
        svc = SettingsService(store)
        svc.set_desired_and_applied({
            "developer.enabled": True,
            "developer.ssh_enabled": True,
            "developer.ssh_authorized_keys": SAMPLE_ED25519,
            "developer.qemu_extra_args": "-d guest_errors",
        })
        lc = LifecycleLog(cfg.paths.lifecycle_log)
        fake_app = SimpleNamespace(
            cfg=cfg,
            paths=cfg.paths,
            settings=svc,
            lifecycle=lc,
            validation_context=lambda: None,
        )
        cmds = []

        async def fake_run(argv, timeout=15):
            cmds.append(argv)
            return (1 if argv[:2] == ["systemctl", "is-active"] else 0), "", ""

        devaccess.write_authorized_keys(cfg.paths, [SAMPLE_ED25519])
        self.assertTrue(devaccess.authorized_keys_path(cfg.paths).is_file())

        payload = await devaccess.reset_developer(fake_app, origin="test", run_cmd=fake_run)
        self.assertFalse(payload["enabled"])
        self.assertFalse(payload["ssh_enabled"])
        self.assertFalse(payload["ssh"]["active"])
        self.assertEqual(payload["ssh_authorized_keys"], "")
        self.assertEqual(payload["qemu_extra_args"], "")
        self.assertFalse(devaccess.authorized_keys_path(cfg.paths).exists())
        self.assertEqual(
            cmds,
            [
                ["systemctl", "disable", "--now", devaccess.UNIT_NAME],
                ["systemctl", "is-active", devaccess.UNIT_NAME],
            ],
        )
        self.assertTrue(any(e["event"] == "developer_access_reset" for e in lc.recent))


@unittest.skipUnless(HAS_AIOHTTP, "requires aiohttp")
class DeveloperWebApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aiohttp.test_utils import TestClient, TestServer
        from retroboot.hostd import Hostd

        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        self.cfg = helpers.make_config(self.root)
        self.app = Hostd(self.cfg)
        self.app.loop = asyncio.get_running_loop()
        self.app.settings.store.load()
        helpers.install_fake_prep(self.app)
        self.app.web.tls()
        self.client = TestClient(TestServer(self.app.web.web_app, host="127.0.0.1"))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        code, _ = self.app.pairing.current_code()
        r = await self.client.post("/api/v1/pair", json={"code": code, "device_name": "Dev Test"})
        self.assertEqual(r.status, 200)
        sc = r.headers.getall("Set-Cookie")[0]
        self.cookie = sc.split("rb_session=", 1)[1].split(";", 1)[0]
        self.csrf = (await r.json())["csrf"]

    def h(self):
        return {"Cookie": f"rb_session={self.cookie}", "X-RetroBoot-CSRF": self.csrf}

    async def test_developer_endpoints_and_reset(self):
        # Unpaired access refused
        unauth = await self.client.get("/api/v1/developer")
        self.assertEqual(unauth.status, 401)
        unauth_reset = await self.client.post("/api/v1/developer/reset", json={})
        self.assertEqual(unauth_reset.status, 401)

        # Initial state is off/empty, and /api/v1/settings schema hides developer.*
        r = await self.client.get("/api/v1/developer", headers=self.h())
        self.assertEqual(r.status, 200)
        body = await r.json()
        self.assertFalse(body["enabled"])
        self.assertFalse(body["ssh_enabled"])
        self.assertFalse(body["ssh"]["active"])
        settings_resp = await (await self.client.get("/api/v1/settings", headers=self.h())).json()
        self.assertFalse(any(d["key"].startswith("developer.") for d in settings_resp["schema"]))

        # Enabling SSH without a key fails 422
        bad = await self.client.post(
            "/api/v1/developer",
            json={"enabled": True, "ssh_enabled": True, "ssh_authorized_keys": ""},
            headers=self.h(),
        )
        self.assertEqual(bad.status, 422)

        # Enabling SSH with a valid key + QEMU args succeeds
        ok = await self.client.post(
            "/api/v1/developer",
            json={
                "enabled": True,
                "ssh_enabled": True,
                "ssh_authorized_keys": SAMPLE_ED25519,
                "qemu_extra_args": "-d guest_errors",
            },
            headers=self.h(),
        )
        self.assertEqual(ok.status, 200)
        ok_body = await ok.json()
        self.assertTrue(ok_body["enabled"])
        self.assertTrue(ok_body["ssh"]["active"])
        self.assertTrue(devaccess.authorized_keys_path(self.cfg.paths).is_file())
        self.assertEqual(ok_body["qemu"]["parsed_args"], ["-d", "guest_errors"])

        # Reset turns everything off and deletes authorized_keys
        rst = await self.client.post("/api/v1/developer/reset", json={}, headers=self.h())
        self.assertEqual(rst.status, 200)
        rst_body = await rst.json()
        self.assertFalse(rst_body["enabled"])
        self.assertFalse(rst_body["ssh_enabled"])
        self.assertEqual(rst_body["ssh_authorized_keys"], "")
        self.assertEqual(rst_body["qemu_extra_args"], "")
        self.assertFalse(devaccess.authorized_keys_path(self.cfg.paths).exists())


class ZeroLeakIsolationTests(unittest.IsolatedAsyncioTestCase):
    FORBIDDEN = re.compile(r"\b(linux|ssh|sshd|openssh|qemu|developer)\b", re.IGNORECASE)

    def _assert_clean_doc(self, label: str, doc: dict):
        texts = "\n".join(_walk_texts(doc))
        m = self.FORBIDDEN.search(texts)
        if m is not None:
            self.fail(f"{label} leaked forbidden term {m.group(0)!r} in:\n{texts}")

    async def test_oobe_and_local_platinum_panel_have_zero_leaks(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        cfg = helpers.make_config(root)
        store = SettingsStore(cfg.paths.settings, cfg.paths.state / "known-good.json")
        store.load()
        svc = SettingsService(store)
        app = SimpleNamespace(
            cfg=cfg,
            paths=cfg.paths,
            loop=asyncio.get_running_loop(),
            settings=svc,
            machines=SimpleNamespace(list=lambda: [], get=lambda _id: None),
            platform=SimpleNamespace(
                model="Test Computer",
                ram_mb=4096,
                small_memory=False,
                is_zero2w=False,
                is_raspberry_pi=False,
                is_gemini=False,
                display_presets=(),
                machine_unavailable=lambda _fam: None,
            ),
            hardware={"form_factor": "desktop"},
            package=SimpleNamespace(summary=lambda: {"present": True, "qemu": "11.0.2"}),
            package_m68k=SimpleNamespace(summary=lambda: {"present": False}),
            package_g5=SimpleNamespace(summary=lambda: {"present": False}),
            presenter=SimpleNamespace(display={"mode": [1280, 800]}),
            roms=SimpleNamespace(
                list=lambda: [],
                catalog_status=lambda: {},
                available=lambda _k: False,
                find=lambda _k: None,
            ),
            media=SimpleNamespace(cd_choices=lambda: {}, list=lambda: []),
            catalogs=SimpleNamespace(snapshot=lambda: ([], {}), listing=lambda _r: [], clients=lambda: []),
            network=SimpleNamespace(
                interfaces=mock.AsyncMock(return_value=[]),
                wifi_state=mock.AsyncMock(return_value={"available": False, "profiles": []}),
            ),
            pairing=SimpleNamespace(current_code=lambda: ("123456", 300)),
            supervisor=SimpleNamespace(
                active=False, active_machine=lambda: None, machine=None, state="stopped",
                paused=False, failure=None, responsive=True, cd_session=None,
                timeline=lambda: [],
            ),
            graphics=SimpleNamespace(capable=lambda: False, ui_context=lambda: {"available": False}),
            cpulimit=SimpleNamespace(available=lambda: True, public=lambda: {"available": True}),
            updates=SimpleNamespace(
                current={"label": "6.0.1"},
                previous=None,
                public=lambda: {"current": {"label": "6.0.1"}, "available": None},
            ),
            lab_auth=None,
            capabilities=lambda: {"audio": True, "cpu_limit": True, "bluetooth": False, "wifi": False},
            validation_context=lambda: schema.ValidationContext(
                capabilities={"audio": True, "cpu_limit": True},
                display_mode=(1280, 800),
                values=dict(svc.desired),
            ),
            lifecycle=LifecycleLog(cfg.paths.lifecycle_log),
        )
        panel = Panel(app)

        async def noop(*_a, **_kw):
            return None

        machine = SimpleNamespace(
            id="mac9", name="Mac OS 9.2", family="powermac", guest_os="classic",
            osx=False, g5=False, quadra=False, compact68k=False, oldworld=False, pippin=False,
            needs_cd=lambda: False, state=lambda: {"clean": True}, settings=lambda: {}, meta={},
        )
        app.machines = SimpleNamespace(list=lambda: [machine], get=lambda _id: machine)
        app.list_audio_outputs = lambda: []
        app.audio = SimpleNamespace(list_outputs=lambda **_kw: [])
        app.webproxy = SimpleNamespace(available=lambda: True, public=lambda: {"enabled": True})
        app.airport = SimpleNamespace(capable=lambda: False)
        app.battery = SimpleNamespace(capable=lambda: False)
        app.bluetooth = SimpleNamespace(capable=lambda: False)
        app.keys = SimpleNamespace(capable=lambda: False)
        app.rotation = SimpleNamespace(capable=False)
        app.speakers = SimpleNamespace(enabled=False)
        app.rpi_display = SimpleNamespace(enabled=False, public=lambda: {"supported": False, "active": "auto"})
        app.display_mode = lambda: (1280, 800)
        app.apply_engine = SimpleNamespace(display_family=lambda: "powermac")
        app.checkpoints = SimpleNamespace(list=lambda _mid: [])
        app.remove_blocked = lambda _m: None
        app.host_modes = lambda: []
        app.pippin_catalog = SimpleNamespace(installed=lambda: [], list=lambda: [])
        app.cups = SimpleNamespace(available=lambda: False)
        app.printer = SimpleNamespace(recent=lambda: [])
        startup_disk = StartupDisk(panel, noop)
        screens = [
            ("SetupWelcome", SetupWelcome(panel)),
            ("OobeWelcome", OobeWelcome(panel)),
            ("ChooseSystemScreen", ChooseSystemScreen(panel)),
            ("RetroBootWindow", RetroBootWindow(panel)),
            ("MacOptions", MacOptions(panel, "mac9", startup_disk)),
            ("DisplaySound", DisplaySound(panel)),
            ("StartupDisk", startup_disk),
            ("TimeZone", TimeZone(panel, noop)),
            ("G5HardwareGraphicsScreen", G5HardwareGraphicsScreen(panel, "Tiger", noop, noop)),
            ("RomDownloadScreen", RomDownloadScreen(panel, "quadra-800")),
            ("PippinWelcomeScreen", PippinWelcomeScreen(panel)),
        ]
        for name, scr in screens:
            with self.subTest(screen=name):
                doc = scr.doc()
                self._assert_clean_doc(name, doc)

    def test_schema_describe_and_default_web_shell_have_zero_leaks(self):
        described = schema.describe(schema.ValidationContext(values=schema.defaults()))
        text = json.dumps(described)
        self.assertNotIn("developer.", text)
        self.assertIsNone(re.search(r"\b(ssh|sshd|openssh|qemu)\b", text, re.IGNORECASE))

        # recovery.js visible page strings (excluding import & post-5-tap modal inside onVersionBadgeClick)
        rec = (REPO / "web/js/pages/recovery.js").read_text(encoding="utf-8")
        visible_src = "\n".join(
            ln for ln in rec.split("async function onVersionBadgeClick()", 1)[0].splitlines()
            if not ln.startswith("import ")
        )
        self.assertIsNone(self.FORBIDDEN.search(visible_src))


if __name__ == "__main__":
    unittest.main()
