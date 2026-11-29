"""Tests for Power Mac G5 backend (g5.py, g5_graphics.py, power_osx.py, G4 fixes)."""
from __future__ import annotations

import hashlib
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers
from retroboot import g5, g5_graphics, machines, power_osx, roms
from retroboot.config import Paths
from retroboot.machines import LaunchOptions, Machine, MachineRegistry, MachineUnavailable


def _make_g5_package(
    root: Path,
    features: tuple[str, ...] = (g5.FEATURE, g5.QEMU_FEATURE, g5.FIRMWARE_FEATURE, "display-retroboot"),
) -> Path:
    pkg = root / "usr/lib/retroboot/qemu-g5"
    (pkg / "bin").mkdir(parents=True, exist_ok=True)
    (pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
    (pkg / "bin/qemu-system-ppc64").write_text("#!/bin/sh\nexit 0\n")
    (pkg / "bin/qemu-system-ppc64").chmod(0o755)
    for rel in g5.PACKAGE_FILES[1:]:
        (pkg / rel).write_bytes(b"fixture-" + rel.encode())
    files = {rel: {"sha256": hashlib.sha256((pkg / rel).read_bytes()).hexdigest()} for rel in g5.PACKAGE_FILES}
    (pkg / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "qemu": "11.0.2-g5",
        "features": list(features),
        "files": files,
    }))
    return pkg


def _make_g5_machine(paths: Paths, mid: str = "tiger-g5", guest_os: str = "macosx-10.4") -> Machine:
    mdir = paths.machines / mid
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / "disk.img").write_bytes(b"\x00" * 4096)
    meta = {
        "schema_version": 4,
        "id": mid,
        "name": "Power Mac G5 Tiger",
        "family": "powermac-g5",
        "guest_os": guest_os,
        "os_version": "10.4.11" if guest_os == "macosx-10.4" else "10.5.8",
        "disk": "disk.img",
        "nvram": "nvram.img",
        "template": {"machineFamily": "powerMacG5", "guestOS": guest_os},
    }
    (mdir / "machine.json").write_text(json.dumps(meta))
    return MachineRegistry(paths).get(mid)


class G5GraphicsTests(unittest.TestCase):
    def setUp(self):
        g5_graphics.set_host_gl(None)

    def test_probe_rejects_software_renderer_and_accepts_hardware(self):
        sw_proc = mock.MagicMock(
            returncode=0,
            stdout=json.dumps({"ok": False, "software": True, "renderer": "llvmpipe", "reason": "software-only"}),
        )
        with mock.patch("retroboot.g5_graphics.subprocess.run", return_value=sw_proc):
            with mock.patch("retroboot.graphics.render_nodes", return_value=["/dev/dri/renderD128"]):
                res = g5_graphics.probe_host_gl()
                self.assertFalse(res["ok"])
                self.assertEqual(res["reason"], "software-only")
                self.assertFalse(g5_graphics.hardware_ready())

        hw_proc = mock.MagicMock(
            returncode=0,
            stdout=json.dumps({"ok": True, "render_node": "/dev/dri/renderD128", "software": False, "renderer": "Mesa Intel UHD", "version": "3.3 Core"}),
        )
        with mock.patch("retroboot.g5_graphics.subprocess.run", return_value=hw_proc):
            with mock.patch("retroboot.graphics.render_nodes", return_value=["/dev/dri/renderD128"]):
                res = g5_graphics.probe_host_gl()
                self.assertTrue(res["ok"])
                self.assertEqual(res["render_node"], "/dev/dri/renderD128")
                self.assertTrue(g5_graphics.hardware_ready())

    def test_ui_status_reports_roms_and_default_gl_mode(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = Paths(root)
            paths.ensure()
            _make_g5_package(root)
            rm = roms.RomManager(paths.roms_dir)
            g5_graphics.set_host_gl({"ok": True, "software": False, "renderer": "AMD Radeon", "render_node": "/dev/dri/renderD128"})
            st = g5_graphics.ui_status(paths, rm)
            self.assertTrue(st["emulator_present"])
            self.assertTrue(st["hardware_ready"])
            self.assertFalse(st["radeon9800_rom"])
            self.assertEqual(st["default_gl_mode"], "fast")

            rm.add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)
            st2 = g5_graphics.ui_status(paths, rm)
            self.assertTrue(st2["radeon9800_rom"])


class G5BackendTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.paths = Paths(self.root)
        self.paths.ensure()
        _make_g5_package(self.root)
        self.machine = _make_g5_machine(self.paths)
        g5_graphics.set_host_gl({"ok": True, "software": False, "renderer": "AMD Radeon", "render_node": "/dev/dri/renderD128"})

    def test_prepare_creates_16k_ff_nvram(self):
        created = g5.prepare(self.machine)
        self.assertTrue(created)
        data = self.machine.nvram.read_bytes()
        self.assertEqual(len(data), g5.NVRAM_BYTES)
        self.assertEqual(data, b"\xff" * g5.NVRAM_BYTES)
        self.assertFalse(g5.prepare(self.machine))

    def test_argv_defaults_and_graceful_vga_fallback_without_rom(self):
        from retroboot import schema
        settings = {
            **schema.defaults(),
            "display.g5_graphics": "ati-radeon9800",
            "display.g5_gl_mode": "fast",
            "machine.g5_cpus": 2,
            "machine.g5_ram_mb": 2048,
            "system.timezone": "UTC",
            "share.enabled": True,
        }
        g5.prepare(self.machine)
        argv = machines.build_argv(self.machine, settings, self.paths, {"mode": [1280, 1024]}, LaunchOptions())
        self.assertIn("qemu-system-ppc64", argv[0])
        joined = " ".join(argv)
        self.assertIn("mac99,via=pmu", joined)
        self.assertIn("-cpu 970fx", joined)
        self.assertIn("-smp 2", joined)
        self.assertIn("-m 2048", joined)
        self.assertIn("ide-hd,bus=sata.0,drive=sata0", joined)
        self.assertIn("nvram.img", joined)
        self.assertIn("sungem", joined)
        self.assertIn("usb-tablet,axis-inset=75", joined)
        self.assertIn("virtio-9p-pci,bus=pcix1,addr=0x2", joined)
        # Missing Radeon 9800 ROM falls back gracefully to Standard VGA (-g)
        self.assertNotIn("ati-radeon9800", joined)
        self.assertIn("-g", argv)

    def test_argv_with_radeon9800_gl_fast_and_off_and_radeon7000(self):
        from retroboot import schema
        rom9800_bytes = b"\x55\xAA" + b"\x00" * 131_070
        roms.RomManager(self.paths.roms_dir).add_bytes(rom9800_bytes, kind=roms.RADEON_9800_KIND)
        g5.prepare(self.machine)
        settings = {
            **schema.defaults(),
            "display.g5_graphics": "ati-radeon9800",
            "display.g5_gl_mode": "fast",
            "machine.g5_cpus": 4,
            "machine.g5_ram_mb": 4096,
            "system.timezone": "UTC",
            "share.enabled": False,
        }
        argv = machines.build_argv(self.machine, settings, self.paths, {"mode": [1920, 1080]}, LaunchOptions())
        dev_str = next(a for a in argv if a.startswith("ati-radeon9800"))
        self.assertIn("gl=fast", dev_str)
        self.assertIn("romfile=", dev_str)
        spec = machines.launch_spec(self.machine, argv, self.paths, "s1", settings, None, "retroboot")
        self.assertEqual(spec["egl_render_node"], "/dev/dri/renderD128")
        self.assertTrue(spec["shader_cache"].endswith("mesa-g5"))

        # When hardware GL is unavailable, Radeon 9800 keeps card with gl=off
        g5_graphics.set_host_gl({"ok": False, "software": True, "reason": "software-renderer"})
        argv_sw = machines.build_argv(self.machine, settings, self.paths, {"mode": [1920, 1080]}, LaunchOptions())
        dev_sw = next(a for a in argv_sw if a.startswith("ati-radeon9800"))
        self.assertIn("gl=off", dev_sw)
        spec_sw = machines.launch_spec(self.machine, argv_sw, self.paths, "s2", settings, None, "retroboot")
        self.assertNotIn("egl_render_node", spec_sw)

        # Radeon 7000
        roms.RomManager(self.paths.roms_dir).add_bytes(b"\x55\xAA" + b"\x01" * 131_070, kind=roms.RADEON_7000_KIND)
        settings["display.g5_graphics"] = "ati-radeon7000"
        argv_7000 = machines.build_argv(self.machine, settings, self.paths, {"mode": [1280, 1024]}, LaunchOptions())
        self.assertTrue(any(a.startswith("ati-vga,model=rv100,") for a in argv_7000))

    def test_g4_idle_irq_and_virtio_slot_fixes(self):
        from retroboot import schema
        helpers.make_package(self.root)
        mdir = self.paths.machines / "os9"
        mdir.mkdir(parents=True, exist_ok=True)
        (mdir / "disk.img").write_bytes(b"\x00" * 4096)
        (mdir / "machine.json").write_text(json.dumps({
            "schema_version": 1, "id": "os9", "name": "OS 9", "disk": "disk.img",
        }))
        m = MachineRegistry(self.paths).get("os9")
        settings = {
            **schema.defaults(),
            "machine.cpu": "7400", "machine.ram_mb": 512, "machine.boot_speed": "auto",
            "display.graphics": "standard", "display.guest_size": "auto", "display.pixel_scale": "auto",
            "network.guest_adapter": "ethernet", "share.enabled": True, "system.timezone": "UTC",
        }
        argv = machines.build_argv(m, settings, self.paths, {"mode": [1024, 768]}, LaunchOptions())
        self.assertIn("cuda.idle-irq-ms=50", argv)
        self.assertTrue(any("virtio-9p-pci,addr=0x14," in a for a in argv))

    def test_power_osx_leopard_and_type_ahead(self):
        self.assertIn("macosx-10.5", power_osx.FALLBACK_PROFILES)
        self.assertTrue(power_osx.fallback_supported("macosx-10.5", "10.5.8", "9L31a"))
        self.assertEqual(power_osx.APPLE_MENU_CLICK, (22, 10))
        self.assertEqual(power_osx.type_ahead_keys("shutdown"), ("s", "h", "u"))
        self.assertEqual(power_osx.type_ahead_keys("restart"), ("r", "e", "s"))


class G5CatalogInstallTests(unittest.IsolatedAsyncioTestCase):
    async def test_install_machine_family_override_g5_and_powermac(self):
        import tarfile
        from retroboot.catalog import ExtractLimits, install_machine
        from retroboot.machines import OSX_CATALOG_FAMILY, POWERMAC, POWERMAC_G5

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = Paths(root)
            paths.ensure()
            reg = MachineRegistry(paths)
            arch = root / "tiger.tar.gz"
            cfg_bytes = json.dumps({"name": "Tiger 10.4", "machineFamily": "powerMacOSX", "guestOS": "macosx-10.4"}).encode()
            disk_bytes = b"\x00" * 4096
            with tarfile.open(arch, "w:gz") as tf:
                for name, data in (("config.json", cfg_bytes), ("disk.img", disk_bytes)):
                    ti = tarfile.TarInfo(name)
                    ti.size = len(data)
                    tf.addfile(ti, __import__("io").BytesIO(data))

            mid_g5 = await install_machine(
                arch, reg, "Tiger G5", "10.4.11", {"type": "catalog"}, ExtractLimits(len(cfg_bytes) + len(disk_bytes), None),
                lambda f, m: None,
                allowed_families={POWERMAC, OSX_CATALOG_FAMILY, POWERMAC_G5},
                expected_family=OSX_CATALOG_FAMILY,
                expected_guest_os="macosx-10.4",
                os_build="8S165",
                family_override=POWERMAC_G5,
            )
            m_g5 = reg.get(mid_g5)
            self.assertIsNotNone(m_g5)
            self.assertEqual(m_g5.family, POWERMAC_G5)
            self.assertEqual(m_g5.meta["schema_version"], 4)
            self.assertEqual(m_g5.meta["nvram"], "nvram.img")

            mid_g4 = await install_machine(
                arch, reg, "Tiger G4", "10.4.11", {"type": "catalog"}, ExtractLimits(len(cfg_bytes) + len(disk_bytes), None),
                lambda f, m: None,
                allowed_families={POWERMAC, OSX_CATALOG_FAMILY, POWERMAC_G5},
                expected_family=OSX_CATALOG_FAMILY,
                expected_guest_os="macosx-10.4",
                os_build="8S165",
                family_override=POWERMAC,
            )
            m_g4 = reg.get(mid_g4)
            self.assertIsNotNone(m_g4)
            self.assertEqual(m_g4.family, POWERMAC)
            self.assertEqual(m_g4.meta["schema_version"], 3)


class G5GraphicsStatusAndRomPermissionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        helpers.make_package(self.root)
        _make_g5_package(self.root)
        self.paths = Paths(self.root)
        self.paths.ensure()
        self.cfg = helpers.make_config(self.root)
        g5_graphics.set_host_gl(None)

    def tearDown(self) -> None:
        g5_graphics.set_host_gl(None)
        self._tmp.cleanup()

    def test_staged_ati_roms_are_rbguest_readable_while_roms_dir_stays_private(self):
        from retroboot import schema

        rom9800 = b"\x55\xAA" + b"\x00" * 131_070
        rom7000 = b"\x55\xAA" + b"\x01" * 131_070
        mgr = roms.RomManager(self.paths.roms_dir)
        mgr.add_bytes(rom9800, kind=roms.RADEON_9800_KIND)
        mgr.add_bytes(rom7000, kind=roms.RADEON_7000_KIND)
        stored_9800 = mgr.find(roms.RADEON_9800_KIND)
        stored_7000 = mgr.find(roms.RADEON_7000_KIND)
        self.assertIsNotNone(stored_9800)
        self.assertIsNotNone(stored_7000)
        self.assertEqual(stat.S_IMODE(self.paths.roms_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(stored_9800.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(stored_7000.stat().st_mode), 0o600)

        m = _make_g5_machine(self.paths, mid="g5-perms")
        self.assertIsNotNone(m)

        g5.prepare(m, paths=self.paths)
        settings = {**schema.defaults(), "display.g5_graphics": "ati-radeon9800", "system.timezone": "UTC"}
        argv = machines.build_argv(m, settings, self.paths, {"mode": [1920, 1080]}, LaunchOptions())
        dev_str = next(a for a in argv if a.startswith("ati-radeon9800"))
        staged_9800 = m.dir / "ati-radeon-9800.rom"
        self.assertIn(f"romfile={staged_9800}", dev_str)
        self.assertEqual(stat.S_IMODE(staged_9800.stat().st_mode), 0o644)

        settings["display.g5_graphics"] = "ati-radeon7000"
        argv_7000 = machines.build_argv(m, settings, self.paths, {"mode": [1280, 1024]}, LaunchOptions())
        dev_7000 = next(a for a in argv_7000 if a.startswith("ati-vga,model=rv100,"))
        staged_7000 = m.dir / "ati-radeon-7000.rom"
        self.assertIn(f"romfile={staged_7000}", dev_7000)
        self.assertEqual(stat.S_IMODE(staged_7000.stat().st_mode), 0o644)

        # Master store remains private (required by quadra.RomStore contract).
        self.assertEqual(stat.S_IMODE(self.paths.roms_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(stored_9800.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(stored_7000.stat().st_mode), 0o600)

    async def test_api_status_succeeds_when_active_machine_is_powermac_g5(self):
        import asyncio
        from aiohttp.test_utils import TestClient, TestServer
        from retroboot.hostd import Hostd

        m = _make_g5_machine(self.paths, mid="g5-active")
        self.assertIsNotNone(m)

        app = Hostd(self.cfg)
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.settings.desired["machine.active"] = "g5-active"
        app.settings.desired["display.graphics"] = "ati-radeon"
        app.settings.applied.update(app.settings.desired)
        helpers.install_fake_prep(app)
        app.web.tls()
        client = TestClient(TestServer(app.web.web_app, host="127.0.0.1"))
        await client.start_server()
        self.addAsyncCleanup(client.close)

        code, _ = app.pairing.current_code()
        pr = await client.post("/api/v1/pair", json={"code": code, "device_name": "Test"})
        sc = pr.headers.getall("Set-Cookie")[0]
        cookie = sc.split("rb_session=", 1)[1].split(";", 1)[0]
        csrf = (await pr.json())["csrf"]
        headers = {"Cookie": f"rb_session={cookie}", "X-RetroBoot-CSRF": csrf}

        # 1. Before GL probe / ROM install -> 200 OK with G5 unavailability reason
        r = await client.get("/api/v1/status", headers=headers)
        self.assertEqual(r.status, 200, await r.text())
        body = await r.json()
        self.assertEqual(body["graphics"]["family"], "powermac-g5")
        self.assertFalse(body["graphics"]["available"])
        self.assertEqual(body["graphics"]["unavailable_reason"], "checking")
        self.assertIn("checking", body["graphics"]["unavailable_message"].lower())
        self.assertIsNone(body["graphics"]["reason"])

        # 2. Hardware GL without ROM -> reason "rom"
        g5_graphics.set_host_gl({"ok": True, "software": False, "renderer": "AMD Radeon", "render_node": "/dev/dri/renderD128"})
        r_no_rom = await client.get("/api/v1/status", headers=headers)
        self.assertEqual(r_no_rom.status, 200, await r_no_rom.text())
        b_no_rom = await r_no_rom.json()
        self.assertFalse(b_no_rom["graphics"]["available"])
        self.assertEqual(b_no_rom["graphics"]["unavailable_reason"], "rom")

        # 3. With ROM installed -> available True
        roms.RomManager(self.paths.roms_dir).add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)
        r_ok = await client.get("/api/v1/status", headers=headers)
        self.assertEqual(r_ok.status, 200, await r_ok.text())
        b_ok = await r_ok.json()
        self.assertTrue(b_ok["graphics"]["available"])
        self.assertIsNone(b_ok["graphics"]["unavailable_reason"])
        self.assertTrue(b_ok["graphics"]["g5"]["radeon9800_rom"])

    async def test_g5_tiger_clean_shutdown_polls_slow_confirmation_modal_without_ctrl_f2(self):
        from types import SimpleNamespace
        from retroboot.supervisor import Supervisor

        w, h = 640, 480
        base = bytearray([210] * (w * h * 3))

        def paint(buf, x0, y0, x1, y1, r, g, b):
            out = bytearray(buf)
            for y in range(y0, y1):
                for x in range(x0, x1):
                    off = (y * w + x) * 3
                    out[off:off + 3] = bytes((r, g, b))
            return bytes(out)

        menu_open = paint(base, 12, 22, 160, 290, 245, 245, 245)
        menu_sel = paint(menu_open, 14, 244, 156, 266, 130, 140, 150)
        modal = paint(base, 150, 150, 490, 290, 240, 240, 240)

        sup = Supervisor.__new__(Supervisor)
        sup.session = "g5-s1"
        sup.machine = SimpleNamespace(
            g5=True,
            guest_os="macosx-10.4",
            meta={"os_version": "10.4.11", "os_build": "8S165"},
        )
        sup.qmp = SimpleNamespace(
            send_key=mock.AsyncMock(),
            key_event=mock.AsyncMock(),
            execute=mock.AsyncMock(return_value=[{"current": True, "absolute": True}]),
        )
        sup.log = SimpleNamespace(event=mock.Mock())
        sup.restart_by_shutdown = None
        sup.power_failure = None
        sup._last_osx_frame = None
        sup._session_alive = mock.Mock(return_value=True)
        # First poll after Return still shows desktop (0.35s too early); second poll sees modal.
        sup.dump_frame = mock.AsyncMock(side_effect=[
            (w, h, bytes(base)),
            (w, h, menu_open),
            (w, h, menu_sel),
            (w, h, bytes(base)),
            (w, h, modal),
        ])

        with mock.patch("retroboot.supervisor.asyncio.sleep", new=mock.AsyncMock()):
            ok = await Supervisor._osx_shutdown_ui(sup, "shutdown")

        self.assertTrue(ok)
        self.assertIsNone(sup.power_failure)
        # Direct USB tablet Apple-menu click avoids injecting Ctrl+F2 into active xterm.
        self.assertEqual(sup.qmp.key_event.await_count, 0)
        self.assertEqual(
            [c.args for c in sup.qmp.send_key.await_args_list],
            [("s",), ("h",), ("u",), ("ret",), ("ret",)],
        )


if __name__ == "__main__":
    unittest.main()
