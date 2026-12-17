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
            self.assertEqual(st["default_gl_mode"], "on")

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
        self.assertIn("usb-tablet,axis-inset=75,bus=usb-bus.0", argv)
        self.assertFalse(any(arg.startswith("usb-kbd") for arg in argv))
        self.assertIn("virtio-9p-pci,bus=pcix1,addr=0x2", joined)
        # Missing Radeon 9800 ROM falls back gracefully to Standard VGA (-g)
        self.assertNotIn("ati-radeon9800", joined)
        self.assertIn("-g", argv)

    def test_tiger_vga_fallback_follows_main_display_and_explicit_size(self):
        from retroboot import schema
        g5.prepare(self.machine)
        for value, expected in (("auto", "1920x1080x32"), ("800x600", "800x600x32")):
            settings = {**schema.defaults(), "display.guest_size": value}
            argv = machines.build_argv(self.machine, settings, self.paths, {"mode": [1920, 1080, 60]})
            self.assertEqual(argv[argv.index("-g") + 1], expected)
            if value == "auto":
                self.assertIn("VGA.xres=1920", argv)
                self.assertIn("VGA.yres=1080", argv)
                self.assertIn("VGA.refresh_rate=60000", argv)
            else:
                self.assertFalse(any(arg.startswith("VGA.xres") for arg in argv))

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
        rv100 = next(a for a in argv_7000 if a.startswith("ati-vga,model=rv100,"))
        self.assertIn("xres=1280,yres=1024", rv100)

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

    async def test_g5_tiger_8i128_clean_shutdown_polls_slow_confirmation_modal_without_ctrl_f2(self):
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
            meta={"os_version": "10.4.6", "os_build": "8I128"},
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
            (w, h, modal),
        ])

        with mock.patch("retroboot.supervisor.asyncio.sleep", new=mock.AsyncMock()), \
                mock.patch("retroboot.power_osx.menu_labels_match", side_effect=lambda *a, highlighted:
                           a[-1] == (menu_sel if highlighted else menu_open)), \
                mock.patch("retroboot.power_osx.state", side_effect=lambda *a, **kw:
                           "shutdown-confirmation" if a[4] == modal else None):
            ok = await Supervisor._osx_shutdown_ui(sup, "restart", restart_by_shutdown=True)

        self.assertTrue(ok)
        self.assertIsNone(sup.power_failure)
        self.assertEqual(sup.restart_by_shutdown["session"], "g5-s1")
        self.assertEqual(sup.dump_frame.await_count, 6)
        # Direct USB tablet Apple-menu click avoids injecting Ctrl+F2 into active xterm.
        self.assertEqual(sup.qmp.key_event.await_count, 0)
        self.assertEqual(
            [c.args for c in sup.qmp.send_key.await_args_list],
            [("s",), ("h",), ("u",), ("ret",), ("ret",)],
        )

    async def test_g5_tiger_8i128_rejects_unrecognized_alert_after_tablet_navigation(self):
        from types import SimpleNamespace
        from retroboot.supervisor import Supervisor

        w, h = 640, 480
        base = bytes([210]) * (w * h * 3)
        # A dialog-sized change that would pass the legacy appearance heuristic.
        unknown = bytearray(base)
        for y in range(150, 290):
            start = (y * w + 150) * 3
            unknown[start:start + 340 * 3] = bytes([240]) * (340 * 3)
        unknown = bytes(unknown)
        self.assertTrue(power_osx.detect_confirmation_dialog(w, h, base, unknown))
        sup = Supervisor.__new__(Supervisor)
        sup.session = "g5"
        sup.machine = SimpleNamespace(g5=True, guest_os="macosx-10.4",
                                      meta={"os_version": "10.4.6", "os_build": "8I128"})
        sup.qmp = SimpleNamespace(send_key=mock.AsyncMock(), key_event=mock.AsyncMock(),
                                  execute=mock.AsyncMock(return_value=[{"current": True, "absolute": True}]))
        sup.log = SimpleNamespace(event=mock.Mock())
        sup.restart_by_shutdown = None
        sup._session_alive = mock.Mock(return_value=True)
        sup.dump_frame = mock.AsyncMock(side_effect=[(w, h, base)] * 3 + [(w, h, unknown)] * 2)
        clock = iter([0.0, 0.5, 1.0, 2.0, 3.0, 14.0])
        with mock.patch("retroboot.supervisor.asyncio.sleep", new=mock.AsyncMock()), \
                mock.patch("retroboot.supervisor.mono", side_effect=lambda: next(clock)), \
                mock.patch("retroboot.power_osx.menu_labels_match", return_value=True):
            ok = await sup._osx_shutdown_ui("restart", restart_by_shutdown=True)
        self.assertFalse(ok)
        self.assertIsNone(sup.restart_by_shutdown)
        self.assertEqual([c.args for c in sup.qmp.send_key.await_args_list],
                         [("s",), ("h",), ("u",), ("ret",)])

    async def test_g5_tiger_8s165_power_waits_for_two_consecutive_shut_down_frames(self):
        from types import SimpleNamespace
        from retroboot.supervisor import Supervisor

        sup = Supervisor.__new__(Supervisor)
        sup.session = "g5-power"
        sup.machine = SimpleNamespace(g5=True, guest_os="macosx-10.4",
                                      meta={"os_version": "10.4.11", "os_build": "8S165"})
        sup.qmp = SimpleNamespace(send_key=mock.AsyncMock(), key_event=mock.AsyncMock(),
                                  execute=mock.AsyncMock())
        sup.log = SimpleNamespace(event=mock.Mock())
        sup.restart_by_shutdown = None
        sup._session_alive = mock.Mock(return_value=True)
        alert = "shutdown-confirmation"
        sup._osx_power_state = mock.AsyncMock(side_effect=[None, None, alert, None, alert, alert])
        with mock.patch("retroboot.supervisor.asyncio.sleep", new=mock.AsyncMock()):
            ok = await sup._osx_shutdown_ui("restart", restart_by_shutdown=True)

        self.assertTrue(ok)
        self.assertEqual(sup.restart_by_shutdown["session"], "g5-power")
        self.assertEqual(sup._osx_power_state.await_count, 6)
        self.assertEqual([c.args for c in sup.qmp.send_key.await_args_list], [("power",), ("ret",)])
        sup.qmp.key_event.assert_not_awaited()


class G5ProbeRaceAndNoticeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        helpers.make_package(self.root)
        _make_g5_package(self.root)
        self.paths = Paths(self.root)
        self.paths.ensure()
        self.dri = self.root / "dri"
        self.dri.mkdir()
        self.cfg = helpers.make_config(self.root)
        self.cfg.graphics_dri_dir = str(self.dri)
        g5_graphics.set_host_gl(None)

    def tearDown(self) -> None:
        g5_graphics.set_host_gl(None)
        from retroboot import graphics, osx_graphics
        graphics.set_host_gl(None)
        osx_graphics.set_host_gl(None)
        self._tmp.cleanup()

    def test_probe_script_prefers_libopengl0_with_libgl1_fallback(self):
        self.assertIn('"libOpenGL.so.0"', g5_graphics.PROBE)
        self.assertIn('"libGL.so.1"', g5_graphics.PROBE)
        self.assertLess(g5_graphics.PROBE.index('"libOpenGL.so.0"'), g5_graphics.PROBE.index('"libGL.so.1"'))

    async def test_graphics_start_waits_for_render_node_and_reprobes_for_g5(self):
        import asyncio
        from types import SimpleNamespace
        from retroboot import graphics

        calls = []

        def fake_classic(run_as, allow_software, dev):
            nodes = graphics.render_nodes(dev)
            if not nodes:
                return {"ok": False, "reason": "no-render-node", "render_nodes": [], "renderer": "llvmpipe"}
            return {"ok": True, "renderer": "AMD Radeon 890M", "render_nodes": nodes, "software": False}

        def fake_g5(run_as=None, dev="/dev/dri"):
            nodes = graphics.render_nodes(dev)
            calls.append(list(nodes))
            if not nodes:
                res = {"ok": False, "reason": "no-render-node", "render_nodes": [], "attempts": []}
            else:
                res = {
                    "ok": True,
                    "render_node": "/dev/dri/renderD128",
                    "render_nodes": nodes,
                    "renderer": "AMD Radeon 890M (radeonsi, gfx1150)",
                    "version": "3.3 (Core Profile) Mesa 25.0.7",
                    "software": False,
                    "reason": None,
                }
            g5_graphics.set_host_gl(res)
            return res

        events = []
        app = SimpleNamespace(
            paths=self.paths,
            cfg=self.cfg,
            lifecycle=SimpleNamespace(event=lambda kind, **f: events.append((kind, f))),
        )
        g = graphics.Graphics(app)

        async def late_driver():
            await asyncio.sleep(0.25)
            (self.dri / "renderD128").touch()

        with mock.patch("retroboot.graphics.probe_host_gl", side_effect=fake_classic):
            with mock.patch("retroboot.g5_graphics.probe_host_gl", side_effect=fake_g5):
                t = asyncio.get_running_loop().create_task(late_driver())
                await g.start()
                await t

        # G5 probe ran AFTER the RENDER_NODE_WAIT_S wait saw renderD128.
        self.assertEqual(calls, [[str(self.dri / "renderD128")]])
        self.assertTrue(g5_graphics.hardware_ready())
        g5_ev = [f for k, f in events if k == "g5_graphics_host_gl"]
        self.assertEqual(len(g5_ev), 1)
        self.assertTrue(g5_ev[0]["ok"])
        self.assertEqual(g5_ev[0]["render_node"], "/dev/dri/renderD128")

        # Hot-plug / late render node scenario via reprobe_if_changed()
        (self.dri / "renderD128").unlink()
        g5_graphics.set_host_gl({"ok": False, "reason": "no-render-node", "render_nodes": []})
        graphics.set_host_gl({"ok": True, "render_nodes": [str(self.dri / "renderD128")]})
        (self.dri / "renderD128").touch()
        with mock.patch("retroboot.g5_graphics.probe_host_gl", side_effect=fake_g5):
            await g.reprobe_if_changed()
        self.assertTrue(g5_graphics.hardware_ready())
        self.assertEqual(len([k for k, _ in events if k == "g5_graphics_host_gl"]), 2)

    async def test_begin_runs_when_only_g5_package_is_capable(self):
        import shutil
        from types import SimpleNamespace
        from retroboot import graphics

        shutil.rmtree(self.paths.qemu_package, ignore_errors=True)
        events = []
        app = SimpleNamespace(
            paths=self.paths,
            cfg=self.cfg,
            lifecycle=SimpleNamespace(event=lambda kind, **f: events.append((kind, f))),
        )
        g = graphics.Graphics(app)
        with mock.patch("retroboot.graphics.probe_host_gl", return_value={"ok": False, "reason": "no-render-node", "render_nodes": ["x"]}):
            with mock.patch("retroboot.g5_graphics.probe_host_gl", return_value={"ok": False, "reason": "no-render-node", "render_nodes": []}):
                g.begin()
                self.assertIsNotNone(g._probe_task)
                await g.wait_probe(timeout=5.0)
        self.assertIn("g5_graphics_host_gl", [k for k, _ in events])

    async def test_prepare_launch_and_supervisor_prepare_disk_wait_for_g5_probe(self):
        import asyncio
        from types import SimpleNamespace
        from retroboot import graphics, schema
        from retroboot.supervisor import Supervisor

        m = _make_g5_machine(self.paths, mid="g5-wait")
        g5.prepare(m)
        roms.RomManager(self.paths.roms_dir).add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)
        events = []
        applied = {**schema.defaults(), "machine.active": "g5-wait", "display.g5_graphics": "ati-radeon9800", "display.g5_gl_mode": "fast"}
        app = SimpleNamespace(
            paths=self.paths,
            cfg=self.cfg,
            roms=roms.RomManager(self.paths.roms_dir),
            settings=SimpleNamespace(applied=applied, desired=applied),
            lifecycle=SimpleNamespace(event=lambda kind, **f: events.append((kind, f))),
            supervisor=SimpleNamespace(active_machine=lambda: m, active=False, manual_resize_notice=None),
            apply_engine=SimpleNamespace(update_boot_display=mock.AsyncMock(), push_display=mock.AsyncMock()),
            presenter=SimpleNamespace(display={"mode": [1920, 1080, 60]}),
            startup=SimpleNamespace(push_config=mock.AsyncMock()),
            ensure_guest_isolation=mock.AsyncMock(),
        )
        g = graphics.Graphics(app)
        app.graphics = g

        async def slow_probe():
            await asyncio.sleep(0.1)
            g5_graphics.set_host_gl({
                "ok": True,
                "software": False,
                "renderer": "AMD Radeon 890M",
                "version": "3.3 Core",
                "render_node": "/dev/dri/renderD128",
                "render_nodes": ["/dev/dri/renderD128"],
            })

        g._probe_task = asyncio.get_running_loop().create_task(slow_probe())
        # Supervisor.prepare_disk must call prepare_launch even for G5!
        sup = Supervisor.__new__(Supervisor)
        sup.app = app
        await Supervisor.prepare_disk(sup, m)
        self.assertTrue(g5_graphics.hardware_ready())
        argv = g5.build_argv(m, applied, self.paths, {"mode": [1920, 1080]}, LaunchOptions())
        dev_str = next(a for a in argv if a.startswith("ati-radeon9800"))
        self.assertIn("gl=fast", dev_str)

    def test_g5_notices_and_status_diagnostics_report_gl_fallback_and_active_renderer(self):
        from types import SimpleNamespace
        from retroboot import graphics, schema

        m = _make_g5_machine(self.paths, mid="g5-diag")
        rm = roms.RomManager(self.paths.roms_dir)
        applied = {**schema.defaults(), "machine.active": "g5-diag", "display.g5_graphics": "ati-radeon9800", "display.g5_gl_mode": "fast"}
        app = SimpleNamespace(
            paths=self.paths,
            cfg=self.cfg,
            roms=rm,
            settings=SimpleNamespace(applied=applied, desired=applied),
            lifecycle=SimpleNamespace(event=mock.Mock()),
            supervisor=SimpleNamespace(active_machine=lambda: m, active=False, manual_resize_notice=None),
            presenter=SimpleNamespace(display={"mode": [1920, 1080, 60]}),
        )
        g = graphics.Graphics(app)

        # 1. Still checking (host_gl is None): no warning notice yet.
        g5_graphics.set_host_gl(None)
        rm.add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)
        self.assertEqual(g.notices(), [])

        # 2. Host GL probe failed (no-libgl) with gl=fast requested -> warning notice + accurate status.
        g5_graphics.set_host_gl({"ok": False, "reason": "no-libgl", "render_nodes": []})
        notices = g.notices()
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["level"], "warning")
        self.assertIn("without 3D acceleration", notices[0]["message"])
        self.assertNotIn("gl=off", notices[0]["message"])
        self.assertIn("libOpenGL.so.0", notices[0]["message"])
        pub = g.public()
        self.assertEqual(pub["g5"]["requested_card"], "ati-radeon9800")
        self.assertEqual(pub["g5"]["requested_gl_mode"], "fast")
        self.assertEqual(pub["g5"]["effective_card"], "ati-radeon9800")
        self.assertEqual(pub["g5"]["effective_gl_mode"], "off")
        self.assertEqual(pub["g5"]["gl_fallback"], "host-gl")

        # 3. User explicitly sets g5_gl_mode=off -> no warning notice.
        applied["display.g5_gl_mode"] = "off"
        self.assertEqual(g.notices(), [])

        # 4. Host GL ready & running session tracked -> clean active diagnostics & zero fallback notices.
        applied["display.g5_gl_mode"] = "fast"
        g5_graphics.set_host_gl({
            "ok": True,
            "software": False,
            "renderer": "AMD Radeon 890M",
            "version": "3.3 Core",
            "render_node": "/dev/dri/renderD128",
            "render_nodes": ["/dev/dri/renderD128"],
        })
        app.supervisor.active = True
        g.launched("ati-radeon", g5_state={
            "requested": "ati-radeon9800",
            "requested_gl_mode": "fast",
            "card": "ati-radeon9800",
            "gl_mode": "fast",
            "fallback": None,
            "gl_fallback": None,
        })
        self.assertEqual(g.notices(), [])
        pub2 = g.public()
        self.assertEqual(pub2["g5"]["running_card"], "ati-radeon9800")
        self.assertEqual(pub2["g5"]["running_gl_mode"], "fast")
        self.assertEqual(pub2["g5"]["renderer"], "AMD Radeon 890M")
        self.assertEqual(pub2["g5"]["version"], "3.3 Core")

        # 5. Missing ROM when stopped -> Standard VGA fallback warning notice.
        app.supervisor.active = False
        rm.remove_kind(roms.RADEON_9800_KIND)
        notices_rom = g.notices()
        self.assertEqual(len(notices_rom), 1)
        self.assertIn("ROM is missing", notices_rom[0]["message"])
        self.assertEqual(g.public()["g5"]["fallback"], "missing-rom")

    def test_radeon7000_gl_contract_and_launcher_egl_validation(self):
        from retroboot import launcher, schema

        m = _make_g5_machine(self.paths, mid="g5-r7000")
        g5.prepare(m)
        roms.RomManager(self.paths.roms_dir).add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)
        roms.RomManager(self.paths.roms_dir).add_bytes(b"\x55\xAA" + b"\x01" * 131_070, kind=roms.RADEON_7000_KIND)
        settings = {
            **schema.defaults(),
            "display.g5_graphics": "ati-radeon7000",
            "display.g5_gl_mode": "fast",
            "system.timezone": "UTC",
        }
        g5_graphics.set_host_gl({
            "ok": True,
            "software": False,
            "renderer": "AMD Radeon 890M",
            "render_node": "/dev/dri/renderD128",
            "gles_ok": True,
        })

        # Without g5-ati-rv100-egl-1 feature -> legacy ati-vga without gl= or EGL selection
        self.assertFalse(g5.rv100_gl_capable(self.paths.qemu_g5_package))
        argv_legacy = machines.build_argv(m, settings, self.paths, {"mode": [1280, 1024]}, LaunchOptions())
        dev_legacy = next(a for a in argv_legacy if a.startswith("ati-vga,model=rv100,"))
        self.assertNotIn("gl=", dev_legacy)
        spec_legacy = machines.launch_spec(m, argv_legacy, self.paths, "s-r7k-legacy", settings, None, "retroboot")
        self.assertNotIn("egl_render_node", spec_legacy)

        # With g5-ati-rv100-egl-1 feature -> gl=on + EGL render node + shader cache + valid_g5_egl_selection
        _make_g5_package(
            self.root,
            features=(g5.FEATURE, g5.QEMU_FEATURE, g5.FIRMWARE_FEATURE, "display-retroboot", g5_graphics.FEATURE, g5.RV100_GL_FEATURE),
        )
        self.assertTrue(g5.rv100_gl_capable(self.paths.qemu_g5_package))
        argv_gl = machines.build_argv(m, settings, self.paths, {"mode": [1280, 1024]}, LaunchOptions())
        dev_gl = next(a for a in argv_gl if a.startswith("ati-vga,model=rv100,"))
        self.assertIn("gl=on", dev_gl)
        spec_gl = machines.launch_spec(m, argv_gl, self.paths, "s-r7k-gl", settings, None, "retroboot")
        self.assertEqual(spec_gl["egl_render_node"], "/dev/dri/renderD128")
        self.assertTrue(spec_gl["shader_cache"].endswith("mesa-g5"))
        self.assertTrue(launcher.valid_g5_egl_selection(spec_gl))

        # Reject invalid launcher boundary specs for Radeon 7000 & 9800
        self.assertFalse(launcher.valid_g5_egl_selection({**spec_gl, "egl_render_node": "/dev/dri/card0"}))
        boot_cd_argv = [*argv_gl]
        boot_cd_argv[boot_cd_argv.index("-boot") + 1] = "d"
        self.assertFalse(launcher.valid_g5_egl_selection({**spec_gl, "argv": boot_cd_argv}))

        # If gles_ok is False -> Radeon 7000 falls back to gl=off without egl_render_node
        g5_graphics.set_host_gl({
            "ok": True,
            "software": False,
            "renderer": "AMD Radeon 890M",
            "render_node": "/dev/dri/renderD128",
            "gles_ok": False,
        })
        argv_nogles = machines.build_argv(m, settings, self.paths, {"mode": [1280, 1024]}, LaunchOptions())
        dev_nogles = next(a for a in argv_nogles if a.startswith("ati-vga,model=rv100,"))
        self.assertIn("gl=off", dev_nogles)
        spec_nogles = machines.launch_spec(m, argv_nogles, self.paths, "s-r7k-nogles", settings, None, "retroboot")
        self.assertNotIn("egl_render_node", spec_nogles)
        self.assertFalse(launcher.valid_g5_egl_selection({**spec_nogles, "egl_render_node": "/dev/dri/renderD128"}))

        # Radeon 9800 valid_g5_egl_selection accepts gl=fast/on and rejects gl=off
        settings["display.g5_graphics"] = "ati-radeon9800"
        argv_9800 = machines.build_argv(m, settings, self.paths, {"mode": [1920, 1080]}, LaunchOptions())
        spec_9800 = machines.launch_spec(m, argv_9800, self.paths, "s-r98-gl", settings, None, "retroboot")
        self.assertTrue(launcher.valid_g5_egl_selection(spec_9800))
        settings["display.g5_gl_mode"] = "off"
        argv_9800_off = machines.build_argv(m, settings, self.paths, {"mode": [1920, 1080]}, LaunchOptions())
        self.assertFalse(launcher.valid_g5_egl_selection({**spec_9800, "argv": argv_9800_off}))

    def test_g5_import_and_oobe_omit_gl_mode_when_host_gl_unavailable(self):
        from types import SimpleNamespace
        from retroboot import schema
        from retroboot.panel.g5_oobe import G5HardwareGraphicsScreen

        m = _make_g5_machine(self.paths, mid="g5-oobe-gl")
        g5.prepare(m)
        roms.RomManager(self.paths.roms_dir).add_bytes(b"\x55\xAA" + b"\x00" * 131_070, kind=roms.RADEON_9800_KIND)

        # 1. default_machine_settings(g5_gl_available=False) omits g5_gl_mode instead of freezing "off"
        seeded_nogl = machines.default_machine_settings(m, host_ram_mb=8192, g5_gl_available=False)
        self.assertNotIn("g5_gl_mode", seeded_nogl)
        self.assertEqual(seeded_nogl["g5_graphics"], "ati-radeon9800")

        # Explicit recommended_settings={"g5_gl_mode": "off"} is still preserved
        seeded_rec_off = machines.default_machine_settings(
            m, recommended_settings={"g5_gl_mode": "off"}, host_ram_mb=8192, g5_gl_available=False,
        )
        self.assertEqual(seeded_rec_off.get("g5_gl_mode"), "off")

        # When GL is ready, default_machine_settings sets "on"
        seeded_gl = machines.default_machine_settings(m, host_ram_mb=8192, g5_gl_available=True)
        self.assertEqual(seeded_gl.get("g5_gl_mode"), "on")

        # 2. G5HardwareGraphicsScreen._build_settings omits g5_gl_mode when hardware_ready is False
        app_nogl = SimpleNamespace(g5_graphics=SimpleNamespace(hardware_ready=lambda: False, status=lambda: {"hardware_ready": False, "reason": "no-libgl"}))
        panel_nogl = SimpleNamespace(app=app_nogl)
        wiz_nogl = G5HardwareGraphicsScreen(panel_nogl, "Tiger", back=lambda: None, on_selected=lambda *a: None)
        built_nogl = wiz_nogl._build_settings()
        self.assertNotIn("g5_gl_mode", built_nogl)

        app_gl = SimpleNamespace(g5_graphics=SimpleNamespace(hardware_ready=lambda: True, status=lambda: {"hardware_ready": True, "renderer": "AMD Radeon"}))
        panel_gl = SimpleNamespace(app=app_gl)
        wiz_gl = G5HardwareGraphicsScreen(panel_gl, "Tiger", back=lambda: None, on_selected=lambda *a: None)
        built_gl = wiz_gl._build_settings()
        self.assertEqual(built_gl.get("g5_gl_mode"), "on")

        # 3. Updating machine.json with built_nogl allows automatic GL activation once hardware_ready() becomes True
        updated = machines.validate_machine_settings(m, built_nogl, host_ram_mb=8192, g5_gl_available=False)
        m.update_meta(settings=updated)
        self.assertNotIn("g5_gl_mode", m.settings())

        settings = {**schema.defaults(), "display.g5_graphics": "ati-radeon9800"}
        self.assertEqual(settings["display.g5_gl_mode"], "on")
        g5_graphics.set_host_gl({"ok": False, "reason": "no-libgl", "render_nodes": []})
        res_before = g5.resolve_graphics(m, settings, self.paths)
        self.assertEqual(res_before["gl_mode"], "off")
        self.assertEqual(res_before["gl_fallback"], "host-gl")

        g5_graphics.set_host_gl({"ok": True, "software": False, "renderer": "AMD Radeon", "render_node": "/dev/dri/renderD128"})
        res_after = g5.resolve_graphics(m, settings, self.paths)
        self.assertEqual(res_after["gl_mode"], "on")
        self.assertIsNone(res_after["gl_fallback"])

        # 4. Explicit user "off" when GL is ready persists and stays "off"
        explicit_off = machines.validate_machine_settings(m, {"g5_gl_mode": "off"}, host_ram_mb=8192, g5_gl_available=True)
        m.update_meta(settings=explicit_off)
        res_explicit_off = g5.resolve_graphics(m, settings, self.paths)
        self.assertEqual(res_explicit_off["gl_mode"], "off")
        self.assertIsNone(res_explicit_off["gl_fallback"])


if __name__ == "__main__":
    unittest.main()
