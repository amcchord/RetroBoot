"""Tests for Apple / Bandai Pippin backend (pippin.py, machines.py, schema.py, apply.py)."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from retroboot import apply, machines, pippin, roms, schema
from retroboot.config import Paths
from retroboot.machines import LaunchOptions, MachineRegistry, MachineUnavailable


def _make_pippin_package(root: Path, capable: bool = True) -> Path:
    pkg = root / "usr/lib/retroboot/qemu"
    (pkg / "bin").mkdir(parents=True, exist_ok=True)
    (pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
    (pkg / "bin/qemu-system-ppc").write_text("#!/bin/sh\nexit 0\n")
    (pkg / "bin/qemu-system-ppc").chmod(0o755)
    for rel in ("share/qemu/openbios-ppc", "share/qemu/qemu_vga.ndrv", "share/qemu/ndrvloader"):
        (pkg / rel).write_bytes(b"fixture")
    files = {
        rel: {"sha256": hashlib.sha256((pkg / rel).read_bytes()).hexdigest()}
        for rel in ("bin/qemu-system-ppc", "share/qemu/openbios-ppc", "share/qemu/qemu_vga.ndrv", "share/qemu/ndrvloader")
    }
    features = [pippin.FEATURE, "display-retroboot"] if capable else ["display-retroboot"]
    (pkg / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "qemu": "11.0.2-pippin",
        "features": features,
        "files": files,
    }))
    return pkg


class PippinBackendTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.paths = Paths(self.root)
        self.paths.ensure()
        _make_pippin_package(self.root, capable=True)
        self.reg = MachineRegistry(self.paths)
        self.machine = self.reg.create_pippin(
            name="Pippin Atmark", settings={"ram_mb": 13, "video_out": "ntsc"}
        )
        self.rom_bytes = b"\x00" * roms.PIPPIN_ROM_BYTES
        roms.RomManager(self.paths.roms_dir).add_bytes(self.rom_bytes, kind=roms.PIPPIN_KIND)

    def test_create_pippin_diskless_and_persistence_files(self):
        self.assertTrue(self.machine.pippin)
        self.assertEqual(self.machine.family, machines.PIPPIN)
        self.assertFalse(self.machine.disk.exists())
        self.assertFalse(self.machine.needs_cd())
        self.assertEqual(self.reg.validate(self.machine), [])

        self.assertEqual((self.machine.dir / "flash.img").read_bytes(), b"\xff" * pippin.FLASH_BYTES)
        self.assertEqual((self.machine.dir / "nvram.img").read_bytes(), b"\x00" * pippin.NVRAM_BYTES)
        self.assertEqual((self.machine.dir / "pram.img").read_bytes(), b"\x00" * pippin.PRAM_BYTES)
        self.assertEqual(pippin.prepare(self.machine), {"flash.img": False, "nvram.img": False, "pram.img": False})
        (self.machine.dir / "flash.img").unlink()
        self.assertEqual(pippin.prepare(self.machine), {"flash.img": True, "nvram.img": False, "pram.img": False})
        self.assertEqual((self.machine.dir / "flash.img").read_bytes(), b"\xff" * pippin.FLASH_BYTES)

    def test_build_argv_with_disc_and_all_sony_quirks(self):
        iso = self.paths.pippin_games_dir / "Marathon (Pippin).iso"
        iso.parent.mkdir(parents=True, exist_ok=True)
        iso.write_bytes(b"\x00" * 2048 * 4)
        pippin.prepare(self.machine)
        settings = {
            **schema.defaults(),
            "pippin.video_out": "vga",
            "pippin.ram_mb": 16,
            "pippin.active_disc": iso.name,
            "system.timezone": "UTC",
        }
        argv = machines.build_argv(self.machine, settings, self.paths, {"mode": [1280, 720]}, LaunchOptions())
        joined = " ".join(argv)
        self.assertIn("-accel tcg,tb-size=512", joined)
        self.assertIn("pippin,video-out=ntsc,audiodev=snd0", joined)
        self.assertIn("-m 13", joined)
        # Global settings apply when machine has no per-machine override
        m_vga = self.reg.create_pippin(name="Pippin VGA", settings={})
        pippin.prepare(m_vga)
        argv_vga = machines.build_argv(m_vga, settings, self.paths, {"mode": [1280, 720]}, LaunchOptions())
        self.assertIn("pippin,video-out=vga,audiodev=snd0", " ".join(argv_vga))
        self.assertIn("-m 16", " ".join(argv_vga))
        self.assertIn("pippin.rom", joined)
        staged_rom = self.machine.dir / "pippin.rom"
        self.assertIn(str(staged_rom), argv)
        self.assertEqual(stat.S_IMODE(staged_rom.stat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(self.paths.roms_dir.stat().st_mode), 0o700)
        self.assertIn("scsi-cd,bus=mesh-scsi.0,scsi-id=3,drive=cd0", joined)
        self.assertIn(pippin.SCSI_CD_DEVICE, joined)
        self.assertIn("retroboot,socket=", joined)
        spec = machines.launch_spec(self.machine, argv, self.paths, "p1", settings, None, "retroboot")
        self.assertEqual(spec["family"], machines.PIPPIN)
        self.assertIn(str(self.machine.dir / "flash.img"), spec["writable"])

    def test_pippin_localtime_rtc_empty_cd0_and_cdda_cue(self):
        iso = self.paths.pippin_games_dir / "Marathon (Pippin).iso"
        iso.parent.mkdir(parents=True, exist_ok=True)
        iso.write_bytes(b"\x00" * 2048 * 4)
        pippin.prepare(self.machine)
        settings = {
            **schema.defaults(),
            "pippin.active_disc": iso.name,
            "system.timezone": "UTC",
        }

        # Empty cd0 attached when active_disc is none (live CD hot-swap ready)
        argv_empty = machines.build_argv(
            self.machine, {**settings, "pippin.active_disc": "none"}, self.paths, {"mode": [1280, 720]}, LaunchOptions()
        )
        self.assertIn("-rtc", argv_empty)
        self.assertEqual(argv_empty[argv_empty.index("-rtc") + 1], "base=localtime")
        self.assertIn("if=none,id=cd0,media=cdrom,readonly=on", argv_empty)

        # Red Book CD-DA: cue= passed on scsi-cd when sidecar exists and pippin-cdda-1 feature is declared
        cue_sidecar = Path(str(iso) + ".cue")
        cue_sidecar.write_text('FILE "Marathon (Pippin).iso" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        argv_no_feat = machines.build_argv(self.machine, settings, self.paths, {"mode": [1280, 720]}, LaunchOptions())
        self.assertNotIn("cue=", " ".join(argv_no_feat))

        pkg = self.paths.qemu_package
        manifest = json.loads((pkg / "manifest.json").read_text())
        manifest["features"].append(pippin.CDDA_FEATURE)
        (pkg / "manifest.json").write_text(json.dumps(manifest))
        argv_cdda = machines.build_argv(self.machine, settings, self.paths, {"mode": [1280, 720]}, LaunchOptions())
        scsi_dev = next(a for a in argv_cdda if "scsi-cd" in a)
        self.assertIn(f",cue={cue_sidecar.resolve()}", scsi_dev)

    def test_missing_rom_or_uncapable_package_refused(self):
        roms.RomManager(self.paths.roms_dir).remove_kind(roms.PIPPIN_KIND)
        with self.assertRaises(MachineUnavailable):
            machines.build_argv(self.machine, {**schema.defaults(), "pippin.video_out": "ntsc", "pippin.ram_mb": 13},
                                self.paths, None, LaunchOptions())

        _make_pippin_package(self.root, capable=False)
        roms.RomManager(self.paths.roms_dir).add_bytes(self.rom_bytes, kind=roms.PIPPIN_KIND)
        with self.assertRaises(MachineUnavailable):
            machines.build_argv(self.machine, {**schema.defaults(), "pippin.video_out": "ntsc", "pippin.ram_mb": 13},
                                self.paths, None, LaunchOptions())

    def test_schema_and_apply_set_config_payload_for_pippin(self):
        defaults = schema.defaults()
        defaults["machine.active"] = self.machine.id
        defaults["input.gamepad_mode"] = "arrows"
        defaults["input.pippin_stick_mode"] = "bothTrackball"
        defaults["input.pippin_keyboard_mode"] = False
        defaults["input.pippin_gamepad_map"] = {"btn_a": "button1"}

        class FakeApp:
            pass

        app = FakeApp()
        app.cfg = type("C", (), {})()
        app.machines = self.reg
        app.settings = type("St", (), {"applied": defaults, "desired": defaults})()
        engine = apply.ApplyEngine(app)
        payload = engine.set_config_payload()
        self.assertEqual(payload["gamepad_mode"], "pippin")
        self.assertEqual(payload["pippin_stick_mode"], "bothTrackball")
        self.assertEqual(payload["pippin_keyboard_mode"], False)
        self.assertEqual(payload["pippin_gamepad_map"], {"btn_a": "button1"})
        self.assertEqual(payload["guest_family"], machines.PIPPIN)

        # Explicitly off stays off even on Pippin
        defaults["input.gamepad_mode"] = "off"
        self.assertEqual(engine.set_config_payload()["gamepad_mode"], "off")

    def test_staged_rom_and_extracted_iso_readable_under_restrictive_umask(self):
        from retroboot.pippin_catalog import convert_raw_bin_to_iso

        pippin.prepare(self.machine, paths=self.paths)
        staged = self.machine.dir / "pippin.rom"
        self.assertTrue(staged.is_file())
        self.assertEqual(stat.S_IMODE(staged.stat().st_mode), 0o644)
        stored = roms.RomManager(self.paths.roms_dir).find(roms.PIPPIN_KIND)
        self.assertIsNotNone(stored)
        self.assertEqual(stat.S_IMODE(stored.stat().st_mode), 0o600)

        raw = Path(self.root) / "src.iso"
        raw.write_bytes(b"\x00" * 2048 * 2)
        dest = self.paths.pippin_games_dir / "PermTest (Pippin).iso"
        old_umask = os.umask(0o077)
        try:
            convert_raw_bin_to_iso(raw, dest)
        finally:
            os.umask(old_umask)
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o644)

    def test_active_disc_schema_and_machine_settings_accept_at_and_brackets(self):
        valid = [
            "none",
            "@World Basics (USA) (Pippin).iso",
            "@Mark (Japan) (Pippin).iso",
            "Super Game [Rev 1] & Friends (Pippin).iso",
        ]
        setting = schema.BY_KEY["pippin.active_disc"]
        for disc in valid:
            self.assertEqual(setting.validate(disc), disc)
            self.assertEqual(schema.validate_changes(schema.defaults(), {"pippin.active_disc": disc}, None)["pippin.active_disc"], disc)
            merged = machines.validate_machine_settings(self.machine, {"active_disc": disc})
            self.assertEqual(merged["active_disc"], disc)

        invalid = ["", ".hidden.iso", "../escape.iso", "dir/disc.iso", "dir\\disc.iso", "bad\ndisc.iso"]
        for bad in invalid:
            with self.assertRaises(ValueError, msg=bad):
                setting.validate(bad)
            with self.assertRaises(ValueError, msg=bad):
                machines.validate_machine_settings(self.machine, {"active_disc": bad})

    def test_wait_ready_short_circuits_for_pippin(self):
        import asyncio
        from types import SimpleNamespace
        from retroboot.supervisor import RUNNING, STOPPED, Supervisor

        async def _run():
            sup = Supervisor.__new__(Supervisor)
            sup.machine = SimpleNamespace(pippin=True, osx=False)
            sup.paused = False
            sup.state = RUNNING
            sup.qmp = object()
            sup.content_seen = False
            sup.content_event = asyncio.Event()
            self.assertTrue(await Supervisor.wait_ready(sup, None))
            sup.state = STOPPED
            self.assertFalse(await Supervisor.wait_ready(sup, None))

        asyncio.run(_run())


class WebApiG5PippinRomTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import asyncio
        import helpers
        from aiohttp.test_utils import TestClient, TestServer
        from retroboot import g5
        from retroboot.hostd import Hostd

        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        _make_pippin_package(self.root, capable=True)
        # Also create G5 package so family switch & capabilities are enabled
        g5_pkg = self.root / "usr/lib/retroboot/qemu-g5"
        (g5_pkg / "bin").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
        (g5_pkg / "bin/qemu-system-ppc64").write_text("#!/bin/sh\nexit 0\n")
        (g5_pkg / "bin/qemu-system-ppc64").chmod(0o755)
        for rel in g5.PACKAGE_FILES[1:]:
            (g5_pkg / rel).write_bytes(b"fixture-" + rel.encode())
        (g5_pkg / "manifest.json").write_text(json.dumps({
            "schema_version": 1,
            "qemu": "11.0.2-g5",
            "features": [g5.FEATURE, g5.QEMU_FEATURE, g5.FIRMWARE_FEATURE, "display-retroboot"],
            "files": {
                rel: {"sha256": hashlib.sha256((g5_pkg / rel).read_bytes()).hexdigest()}
                for rel in g5.PACKAGE_FILES
            },
        }))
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
        r = await self.client.post("/api/v1/pair", json={"code": code, "device_name": "Test"})
        sc = r.headers.getall("Set-Cookie")[0]
        self.cookie = sc.split("rb_session=", 1)[1].split(";", 1)[0]
        self.csrf = (await r.json())["csrf"]

    def _headers(self, extra=None):
        hd = {"Cookie": f"rb_session={self.cookie}", "X-RetroBoot-CSRF": self.csrf}
        hd.update(extra or {})
        return hd

    async def test_roms_create_pippin_family_switch_and_pippin_api(self):
        import asyncio

        # 1. GET /api/v1/roms keeps present-only roms=[] while exposing full ROM catalog
        r = await self.client.get("/api/v1/roms", headers=self._headers())
        self.assertEqual(r.status, 200)
        body = await r.json()
        self.assertEqual(body["roms"], [])
        self.assertEqual(len(body["kinds"]), len(roms.ROM_SPECS))
        self.assertTrue(body["emulator_g5"])
        self.assertTrue(body["emulator_pippin"])

        # 2. POST /api/v1/roms?kind=pippin
        pippin_rom = b"\x00" * roms.PIPPIN_ROM_BYTES
        r = await self.client.post(
            "/api/v1/roms?kind=pippin",
            data=pippin_rom,
            headers=self._headers({"Content-Type": "application/octet-stream"}),
        )
        self.assertEqual(r.status, 201)
        self.assertEqual((await r.json())["rom"]["kind"], "pippin")

        # 3. POST /api/v1/roms/download validates copyright_accepted
        r = await self.client.post(
            "/api/v1/roms/download",
            json={"kind": "ati-radeon-9800", "copyright_accepted": False},
            headers=self._headers(),
        )
        self.assertEqual(r.status, 422)

        # 4. POST /api/v1/machines/create-pippin
        r = await self.client.post(
            "/api/v1/machines/create-pippin",
            json={"name": "Living Room Pippin", "ram_mb": 16, "video_out": "vga", "boot_mode": "chooser"},
            headers=self._headers(),
        )
        self.assertEqual(r.status, 201, await r.text())
        pm = (await r.json())["machine"]
        self.assertEqual(pm["family"], "pippin")

        # 5. Family switch on an OS X machine (powermac <-> powermac-g5)
        osx_dir = self.app.paths.machines / "tiger-mac"
        osx_dir.mkdir(parents=True, exist_ok=True)
        (osx_dir / "disk.img").write_bytes(b"\x00" * 4096)
        (osx_dir / "machine.json").write_text(json.dumps({
            "schema_version": 3,
            "id": "tiger-mac",
            "name": "Tiger Mac",
            "family": "powermac",
            "guest_os": "macosx-10.4",
            "os_version": "10.4.11",
            "disk": "disk.img",
            "template": {"machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"},
        }))
        r = await self.client.post(
            "/api/v1/machines/tiger-mac/family",
            json={"family": "powermac-g5"},
            headers=self._headers(),
        )
        self.assertEqual(r.status, 200, await r.text())
        fam_body = await r.json()
        self.assertEqual(fam_body["machine"]["family"], "powermac-g5")
        self.assertIn("g5_ram_mb", fam_body["settings"])
        # Round-trip back to Power Mac G4 OS X
        r_back = await self.client.post(
            "/api/v1/machines/tiger-mac/family",
            json={"family": "powermac"},
            headers=self._headers(),
        )
        self.assertEqual(r_back.status, 200, await r_back.text())
        self.assertEqual((await r_back.json())["machine"]["family"], "powermac")

        # 6. Pippin upload + list + delete
        iso_data = b"PIPPIN_TEST_ISO__" + bytes(2048 * 2 - 17)
        r = await self.client.post(
            "/api/v1/pippin/games/upload?filename=SuperDisc.iso",
            data=iso_data,
            headers=self._headers({"Content-Type": "application/octet-stream"}),
        )
        self.assertEqual(r.status, 202, await r.text())
        jid = (await r.json())["job"]["id"]
        for _ in range(50):
            jr = await self.client.get(f"/api/v1/jobs/{jid}", headers=self._headers())
            jbody = await jr.json()
            if jbody["state"] in ("succeeded", "failed"):
                break
            await asyncio.sleep(0.05)
        self.assertEqual(jbody["state"], "succeeded", jbody)
        disc_id = jbody["result"]["id"]

        r = await self.client.get("/api/v1/pippin/games", headers=self._headers())
        self.assertEqual(r.status, 200)
        gbody = await r.json()
        self.assertEqual(len(gbody["installed"]), 1)
        self.assertTrue(gbody["rom"]["present"])

        r = await self.client.delete(f"/api/v1/pippin/games/{disc_id}", headers=self._headers())
        self.assertEqual(r.status, 200)

        # 7. GET /api/v1/status includes graphics.g5 and input.gamepads
        r = await self.client.get("/api/v1/status", headers=self._headers())
        self.assertEqual(r.status, 200)
        st = await r.json()
        self.assertIn("g5", st["graphics"])
        self.assertIn("gamepads", st["input"])
        self.assertIn("gamepads", st["bluetooth"])

        # 8. Pi Zero 2 W reports emulator_pippin=False via platform gate
        with mock.patch.object(type(self.app.platform), "machine_unavailable", return_value="Not on Pi Zero 2 W"):
            r_z = await self.client.get("/api/v1/pippin/games", headers=self._headers())
            self.assertEqual(r_z.status, 200)
            self.assertFalse((await r_z.json())["emulator_pippin"])


if __name__ == "__main__":
    unittest.main()
