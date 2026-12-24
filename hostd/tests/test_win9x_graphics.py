"""Exercise every card choice through real machine settings and startup arguments."""
import unittest
from unittest.mock import AsyncMock, Mock

import helpers
from test_winpc import _make_win_machine, _make_x86_pkg
from retroboot import catalog, machines, radeon_install, roms, schema, winpc, winpc_gpu
from retroboot.config import Config, Paths
from retroboot.hostd import Hostd


class Win9xGraphicsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td, self.root = helpers.scratch()
        self.addCleanup(td.cleanup)
        self.paths = Paths(self.root)
        self.paths.ensure()
        self.paths.serial_log.parent.mkdir(parents=True, exist_ok=True)
        self.paths.serial_log.touch()
        _make_x86_pkg(self.root, features=["voodoo2", winpc.RB_DISPLAY_FEATURE, winpc.RADEON_FEATURE])

    def pc(self, os):
        m = _make_win_machine(self.root, os, os, size_mb=16)
        m.meta["template"]["win9xDisplay"] = "radeon7000"
        m.meta["source"]["template_id"] = f"win-{os[3:]}-future-v21"
        return m

    def argv(self, pc, mode, size="auto"):
        pc.meta["settings"] = machines.validate_machine_settings(pc, {"winpc_3d": mode})
        return machines.build_argv(pc, {"display.guest_size": size, "display.pixel_scale": 1},
                                   self.paths, {"mode": [1366, 768]}, machines.LaunchOptions())

    def test_both_profiles_and_legacy_settings(self):
        roms.RomManager(self.paths.roms_dir).add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
        for os in ("win95", "win98"):
            m = self.pc(os)
            for mode, ati, voodoo in (("auto", True, True), ("ati", True, False), ("voodoo", False, True),
                                      ("none", False, False), ("on", True, True), ("off", True, False)):
                with self.subTest(os=os, mode=mode):
                    args = self.argv(m, mode)
                    self.assertIs(winpc_gpu.radeon(args), ati)
                    self.assertEqual(args[args.index("-vga")+1], "none,retrace=precise" if ati else "std")
                    self.assertIs(any(a.startswith("voodoo2,") for a in args), voodoo)
                    self.assertIn(mode, schema.WINPC_3D_CHOICES)

    def test_no_ati_bios_required_for_vga_modes_and_no_unsupported_width(self):
        for os in ("win95", "win98"):
            m = self.pc(os)
            m.meta["source"]["archive_sha256"] = radeon_install.ARCHIVES[
                "win-95-base-v5" if os == "win95" else "win-98-base-v5"]
            m.meta["radeon_panel_modes"] = [[1366, 768]]
            self.assertEqual(winpc.panel_modes(m), ((1366, 768),))
            with self.assertRaisesRegex(machines.MachineUnavailable, "BIOS"):
                self.argv(m, "ati")
            for mode in ("voodoo", "none"):
                for size in ("auto", "1366x768"):
                    args = self.argv(m, mode, size)
                    self.assertIn("rb-display,id=rbdisp,width=1360,height=768", args)
                    self.assertEqual(winpc.panel_modes(m), ())
            self.assertFalse((m.dir / "ati-radeon-7000-pc.rom").exists())

    def test_unprepared_and_win311(self):
        for os in ("win311", "win95", "win98"):
            m = _make_win_machine(self.root, os, os, size_mb=16)
            for mode in ("ati", "other", None):
                with self.assertRaises(ValueError):
                    self.argv(m, mode)
            if os == "win311":
                with self.assertRaises(ValueError):
                    self.argv(m, "voodoo")

    async def test_active_card_survives_a_pending_change(self):
        app = Hostd(Config(root=str(self.root), dev=True, allow_network_tools=False, guest_isolation=False))
        app.store.load()
        app.roms.add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
        m = self.pc("win98")
        m.update_meta(template=m.meta["template"])
        app.settings.set_desired_and_applied({"machine.active": m.id}, app.validation_context())
        app.supervisor.machine = m
        app.supervisor.state = "running"
        for mode, primary, voodoo in (("ati", "radeon", False), ("voodoo", "std", True),
                                      ("none", "std", False), ("auto", "radeon", True)):
            app.graphics.launched_winpc(self.argv(m, mode))
            m.update_meta(settings={"winpc_3d": "none" if mode != "none" else "ati"})
            status = app.graphics.public()
            self.assertEqual(status["primary_card"], primary)
            self.assertIs(status["radeon_enabled"], primary == "radeon")
            self.assertIs(status["voodoo2_enabled"], voodoo)

    async def test_future_catalog_driver_capability(self):
        url = "https://mcchord.net/retroboot-downloads/catalog-7.7.json"
        entry = dict(id="win-98-deluxe-v37", name="Test", summary="Test", osVersion="98 SE",
                     machineFamily="windowsPC", guestOS="win98", win9xDisplay="radeon7000",
                     archiveURL="https://example.org/m.tar.gz", archiveBytes=1024, installedBytes=1024,
                     sha256="a"*64)
        store = Mock(find=Mock(return_value=None), download=AsyncMock())
        validated = catalog.validate_entry(entry)
        await winpc.install_pc_bios(store, validated, "https://example.org/catalog.json", accepted=True)
        store.download.assert_not_called()
        await winpc.install_pc_bios(store, validated, url, accepted=True)
        store.download.assert_awaited_once_with(roms.RADEON_PC_KIND, copyright_accepted=True)
        for bad in (dict(guestOS="win311"), dict(win9xDisplay="random")):
            with self.assertRaises(catalog.ImportError_):
                catalog.validate_entry(dict(entry, **bad))
