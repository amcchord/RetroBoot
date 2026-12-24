"""Tests for Classic Windows PC support (winpc, power_winpc, win_share, win_oobe, theme, BIOS, API)."""
import asyncio
import hashlib
import importlib.util
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import helpers  # noqa: F401
from retroboot import catalogs, guestnet, guestprep, machines, platform, pointer, power_winpc, schema, startup, winpc
from retroboot.config import Config, Paths
from retroboot.hostd import Hostd
from retroboot.jobs import JobFailed
from retroboot.machines import WINPC, WIN_SCHEMA, LaunchOptions, Machine, MachineError, MachineRegistry, build_argv, launch_spec
from retroboot.panel.controller import MacOptions, NewBlankDisk, Panel, RetroBootWindow, StartupDisk
from retroboot.panel.oobe import ChooseSystemScreen
from retroboot.panel.win_oobe import WinEditionPickerScreen, WinInstallProgressScreen, WinWelcomeScreen, WinWizardState
from retroboot.qmp import QMPError
from retroboot.supervisor import Supervisor
from retroboot.win_share import (
    CMD_CHECK_DIRECTORY,
    CMD_CLOSE,
    CMD_CREATE_DIRECTORY,
    CMD_DELETE,
    CMD_DELETE_DIRECTORY,
    CMD_NEGOTIATE,
    CMD_NT_CREATE_ANDX,
    CMD_OPEN_ANDX,
    CMD_READ_ANDX,
    CMD_RENAME,
    CMD_SEARCH,
    CMD_SESSION_SETUP_ANDX,
    CMD_TRANSACTION,
    CMD_TRANSACTION2,
    CMD_TREE_CONNECT_ANDX,
    CMD_WRITE_ANDX,
    DOS_ERR_NO_FILES,
    SMB_MAGIC,
    STATUS_ACCESS_DENIED,
    STATUS_BAD_NETWORK_NAME,
    STATUS_NO_MORE_FILES,
    STATUS_OBJECT_NAME_INVALID,
    STATUS_OBJECT_NAME_NOT_FOUND,
    STATUS_SUCCESS,
    WinShareServer,
)


def _make_x86_pkg(root: Path, *, features: list[str] | None = None) -> Path:
    pkg = root / "usr/lib/retroboot/qemu-x86"
    (pkg / "bin").mkdir(parents=True, exist_ok=True)
    (pkg / "share/qemu").mkdir(parents=True, exist_ok=True)
    files = {}
    for rel, data in (
        (winpc.PACKAGE_BIN, b"fake-qemu-i386"),
        (winpc.BIOS_FILE, b"seabios-256k"),
        (winpc.VGABIOS_STD, b"vgabios-std"),
        (winpc.VGABIOS_CIRRUS, b"vgabios-cirrus"),
        (winpc.ACPI_BATTERY_AML, b"acpi-battery-aml"),
    ):
        p = pkg / rel
        p.write_bytes(data)
        files[rel] = {"sha256": hashlib.sha256(data).hexdigest()}
    manifest = {"qemu": "9.2.0", "features": list(features if features is not None else ["voodoo2", "tcg-tb-evict"]),
                "files": files}
    (pkg / "manifest.json").write_text(json.dumps(manifest))
    return pkg


def _make_win_machine(root: Path, mid: str = "win98se", profile: str = "win98", *,
                      bootable: bool = True, size_mb: int = 512, settings: dict | None = None) -> Machine:
    d = root / "var/lib/retroboot/machines" / mid
    d.mkdir(parents=True, exist_ok=True)
    disk = d / "disk.img"
    with open(disk, "wb") as f:
        f.truncate(size_mb * 1024 * 1024)
        if bootable:
            mbr = bytearray(512)
            # Active FAT32 LBA partition at sector 63
            mbr[446] = 0x80
            mbr[446 + 4] = 0x0C
            struct.pack_into("<II", mbr, 446 + 8, 63, 204800)
            mbr[510:512] = b"\x55\xaa"
            f.seek(0)
            f.write(mbr)
    meta = {
        "schema_version": WIN_SCHEMA,
        "id": mid,
        "name": f"Test {profile}",
        "os_version": machines.WIN_OS_CHOICES[profile],
        "disk": "disk.img",
        "created": "2026-12-11T00:00:00Z",
        "source": {"type": "catalog", "template_id": f"{profile}-v1"},
        "family": WINPC,
        "guest_os": profile,
        "template": {"machineFamily": "windowsPC", "guestOS": profile},
        "settings": settings or {"winpc_ram_mb": "auto", "winpc_3d": "auto"},
    }
    (d / "machine.json").write_text(json.dumps(meta))
    (d / "state.json").write_text(json.dumps({"clean": True, "last_exit": None}))
    return Machine(mid, d, meta)


def _flatten(doc: dict) -> list[dict]:
    out = []

    def walk(nodes):
        for n in nodes or []:
            if isinstance(n, dict):
                out.append(n)
                for k in ("items", "options", "children", "columns"):
                    if isinstance(n.get(k), list):
                        walk(n[k])

    walk(doc.get("items"))
    return out


def _buttons(doc: dict) -> list[dict]:
    out = []
    for n in _flatten(doc):
        if n.get("type") == "buttons":
            out.extend(b for b in (n.get("items") or []) if isinstance(b, dict))
    return out


class FakeQmp:
    def __init__(self):
        self.connected = True
        self.calls: list[tuple] = []

    async def execute(self, cmd: str, args=None, timeout=15.0):
        self.calls.append(("execute", cmd, args))
        return {}

    async def send_key(self, *qcodes: str, hold_ms: int = 100):
        self.calls.append(("send_key", tuple(qcodes)))

    async def tap_key(self, qcode: str, hold_s: float = 0.1):
        self.calls.append(("tap_key", qcode))


class SetupStartTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the real import, settings and lifecycle jobs up to the emulator boundary."""

    async def asyncSetUp(self):
        td, self.root = helpers.scratch()
        self.addCleanup(td.cleanup)
        helpers.make_package(self.root)
        _make_x86_pkg(self.root)
        self.app = app = Hostd(helpers.make_config(self.root))
        app.paths.ensure()
        app.store.load()
        app.loop = asyncio.get_running_loop()
        app.presenter.try_request = mock.AsyncMock(return_value={})
        self.panel = app.panel
        self.addCleanup(self.panel.forget)
        self.started = []

        async def start(job):
            self.started.append(app.supervisor.active_machine().id)
            raise JobFailed("Test startup failure.")

        app.supervisor.job_start = start

    def assert_start(self, label, theme):
        doc = self.panel.last_doc
        self.assertEqual(doc["theme"], theme)
        self.assertEqual([b for b in _buttons(doc) if b.get("default")],
                         [{"id": "start", "label": label, "default": True}])

    async def activate(self, expected_id, noun, **values):
        await self.panel.on_event({"event": "ui_action", "doc": self.panel.last_doc["id"],
                                   "id": "start", "values": values})
        await helpers.wait_for(lambda: self.panel.last_doc["id"] == "message", what="launch result")
        self.assertEqual(self.started, [expected_id])
        self.assertIn(f"{noun} could not start.", json.dumps(self.panel.last_doc))
        progress = [c.kwargs["doc"] for c in self.app.presenter.try_request.await_args_list
                    if c.args[0] == "ui_show" and c.kwargs["doc"]["id"] == "job-progress"]
        self.assertIn(f"Starting {noun}", json.dumps(progress[-1]))

    def windows_archive(self):
        from test_units import make_archive
        archives = self.app.paths.installer_dir / "embedded"
        archives.mkdir(parents=True)
        config = json.dumps({"machineFamily": "windowsPC", "guestOS": "win98", "name": "Office"}).encode()
        make_archive(archives / "Office.tar.gz", [("config.json", config, "file"), ("disk.img", 1024**2, "file")])

    async def test_catalog_pc_bios_requires_notice_and_official_radeon_edition(self):
        from retroboot import roms
        store = self.app.roms
        url = "https://mcchord.net/retroboot-downloads/catalog-7.7.json"
        entry = {"id": "win-98-deluxe-v10"}
        with self.assertRaises(roms.RomError):
            await winpc.install_pc_bios(store, entry, url, accepted=False)
        with mock.patch.object(store, "download", new_callable=mock.AsyncMock) as get:
            await winpc.install_pc_bios(store, entry, "https://example.org/catalog.json", accepted=True)
            await winpc.install_pc_bios(store, {"id": "win-98-deluxe-v9"}, url, accepted=True)
            get.assert_not_called()
            await winpc.install_pc_bios(store, entry, url, accepted=True)
            get.assert_awaited_once_with(roms.RADEON_PC_KIND, copyright_accepted=True)
            store.add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
            await winpc.install_pc_bios(store, entry, url, accepted=True)
            self.assertEqual(get.await_count, 1)

    async def test_windows_display_archive_to_launcher(self):
        from retroboot import catalog, roms, winpc_gpu
        from test_units import make_archive

        paths = self.app.paths
        _make_x86_pkg(self.root, features=["voodoo2", winpc.RB_DISPLAY_FEATURE, winpc.RADEON_FEATURE])
        roms.RomManager(paths.roms_dir).add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
        for profile in ("win95", "win98"):
            for prepared in (True, False):
                with self.subTest(profile=profile, prepared=prepared):
                    cfg = {"machineFamily": "windowsPC", "guestOS": profile}
                    if prepared:
                        cfg["win9xDisplay"] = "radeon7000"
                    archive = self.root / f"{profile}-{prepared}.tar.gz"
                    make_archive(archive, [("config.json", json.dumps(cfg).encode(), "file"),
                                           ("disk.img", 1024**2, "file")])
                    mid = await catalog.install_machine(
                        archive, self.app.machines, archive.stem, None, {"type": "archive"},
                        catalog.ExtractLimits(), lambda *_: None)
                    pc = self.app.machines.get(mid)
                    args = build_argv(pc, {}, paths, None, LaunchOptions())
                    self.assertEqual(winpc_gpu.radeon(args), prepared)
                    self.assertEqual(args[args.index("-vga") + 1], "none,retrace=precise" if prepared else "std")
                    self.assertTrue(any(arg.startswith("voodoo2,") for arg in args))

    async def test_radeon_panel_registration_and_selection(self):
        from retroboot import catalog, radeon_install, roms
        from retroboot.apply import ApplyEngine
        from test_units import make_archive

        paths = self.app.paths
        _make_x86_pkg(self.root, features=["voodoo2", winpc.RB_DISPLAY_FEATURE, winpc.RADEON_FEATURE])
        roms.RomManager(paths.roms_dir).add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
        mode = {"mode": [3840, 2160]}
        values = schema.defaults({"display.pixel_scale": "1", "display.guest_size": "auto"})
        for win in ("95", "98"):
            cfg = {"machineFamily": "windowsPC", "guestOS": "win" + win, "win9xDisplay": "radeon7000"}
            archive = self.root / f"panel-{win}.tar.gz"
            make_archive(archive, [("config.json", json.dumps(cfg).encode(), "file"),
                                   ("disk.img", 1024**2, "file")])
            template = f"win-{win}-base-v5"
            digest = radeon_install.ARCHIVES[template]
            source = (dict(type="usb", archive_sha256=digest) if win == "95" else
                      dict(type="catalog", template_id=template, archive_sha256=digest))
            app = SimpleNamespace(settings=SimpleNamespace(applied=values), presenter=SimpleNamespace(display=mode))
            with mock.patch.object(radeon_install.platform, "machine", return_value="x86_64"), \
                    mock.patch.object(radeon_install, "_install") as installer:
                mid = await catalog.install_machine(
                    archive, self.app.machines, archive.stem, None, source, catalog.ExtractLimits(),
                    lambda *_: None, prepare_disk=guestprep.catalog_disk_defaults(app, source))
                installer.assert_called_once()
            pc = self.app.machines.get(mid)
            app.supervisor = SimpleNamespace(active_machine=lambda: pc)
            modes = winpc.panel_modes(pc)
            self.assertEqual(modes, ((3840, 2160), (2160, 3840)))
            ctx = schema.ValidationContext(display_mode=(3840, 2160), display_family="winpc",
                                           radeon_panel_modes=modes, values=values)
            self.assertFalse(schema.pixel_scale_choices(ctx)[1].get("disabled"))
            self.assertEqual(schema.BY_KEY["display.pixel_scale"].validate("1", ctx), "1")
            self.assertEqual(ApplyEngine(app).display_config()["radeon_panel_modes"], [list(m) for m in modes])
            for w, h in modes:
                argv = build_argv(pc, values, paths, {"mode": [w, h]}, LaunchOptions())
                self.assertIn(f"rb-display,id=rbdisp,width={w},height={h}", argv)
            self.assertIs(pc.meta.get("radeon_large_gl"), True)

            def vram():
                argv = build_argv(pc, values, paths, mode, LaunchOptions())
                return next(a for a in argv if a.startswith("ati-vga,"))

            self.assertIn("vgamem_mb=128,", vram())
            self.assertEqual("x-linear-aper-size=268435456," in vram(), win == "95")
            with mock.patch.dict(pc.meta["source"], archive_sha256=radeon_install.ARCHIVES[
                    "win-98-base-v5" if win == "95" else "win-95-base-v5"]):
                self.assertIn("vgamem_mb=64,", vram())
                self.assertNotIn("x-linear-aper-size=", vram())
            del pc.meta["radeon_large_gl"]
            self.assertIn("vgamem_mb=64,", vram())
            self.assertNotIn("x-linear-aper-size=", vram())
            for flag in (None, "true", 1):
                pc.meta["radeon_large_gl"] = flag
                self.assertIn("vgamem_mb=64,", vram())
            pc.meta["radeon_large_gl"] = True
            pc.meta["radeon_panel_modes"] = [[1472, 928]]
            self.assertIn("vgamem_mb=64,", vram())
            seven = radeon_install.panel_timings(3024, 1964)
            pc.meta["radeon_panel_modes"] = [list(m) for m in seven]
            self.assertEqual(winpc.panel_modes(pc), seven)
            self.assertEqual(ApplyEngine(app).display_config()["radeon_panel_modes"][-1], [982, 1512])
            self.assertIn("rb-display,id=rbdisp,width=1964,height=3024",
                          build_argv(pc, values, paths, {"mode": [1964, 3024]}, LaunchOptions()))
            eight = radeon_install.panel_timings(6016, 3384)
            pc.meta["radeon_panel_modes"] = [list(m) for m in eight]
            self.assertEqual(winpc.panel_modes(pc), eight)
            self.assertEqual(ApplyEngine(app).display_config()["radeon_panel_modes"][-1], [846, 1504])
            self.assertIn("rb-display,id=rbdisp,width=846,height=1504",
                          build_argv(pc, {**values, "display.pixel_scale": "4"}, paths,
                                     {"mode": [3384, 6016]}, LaunchOptions()))
            for bad in (None, [], [[3840, 2161]], [[3840, "2160"]], [[3840, 2160]] * 6,
                        [list(m) for m in (*eight, (1448, 1000))]):
                pc.meta["radeon_panel_modes"] = bad
                self.assertEqual(winpc.panel_modes(pc), ())
            self.assertNotIn("radeon_panel_modes", ApplyEngine(app).display_config())
            self.assertIn("rb-display,id=rbdisp,width=1920,height=1080",
                          build_argv(pc, values, paths, mode, LaunchOptions()))
            pc.meta["radeon_panel_modes"] = [list(m) for m in modes]
            pc.meta["source"] = {"type": "archive"}
            self.assertEqual(winpc.panel_modes(pc), ())
            self.assertIn("vgamem_mb=64,", vram())

    async def test_windows_wizard_still_starts_edition_directly(self):
        self.windows_archive()
        self.app.catalogs.fetch_all = mock.AsyncMock(return_value=([], {}))
        await self.panel.show(ChooseSystemScreen(self.panel))
        await self.panel.screen.action("continue", {"system": "winpc"})
        await self.panel.screen.action("continue", {"copyright_accepted": True})
        picker = self.panel.screen
        await helpers.wait_for(lambda: not picker.loading)
        await picker.action("install", {"edition": picker.selected})
        self.assertIsInstance(self.panel.screen, WinInstallProgressScreen)
        await helpers.wait_for(lambda: self.panel.last_doc["id"] == "message", what="direct launch")
        pc = self.app.machines.list()[0]
        self.assertTrue(pc.winpc)
        self.assertEqual(self.started, [pc.id])
        self.assertIn("Windows could not start.", json.dumps(self.panel.last_doc))

    async def test_windows_archive_starts_imported_copy_over_prior_mac(self):
        helpers.make_machine(self.root)
        self.app.settings.set_desired_and_applied({"machine.active": "mac-os-9"})
        self.windows_archive()
        await self.panel.show(ChooseSystemScreen(self.panel))
        await self.panel.screen.action("usb", {})
        await helpers.wait_for(lambda: self.panel.screen.selected, what="archive list")
        await self.panel.screen.action("install", {})
        await helpers.wait_for(lambda: self.panel.last_doc["id"] == "setup-done", 10, what="installed")
        pc = next(m for m in self.app.machines.list() if m.winpc)
        self.assertEqual(self.app.supervisor.active_machine().id, "mac-os-9")
        self.assert_start("Start Windows", "win98")
        self.assertNotIn("Mac OS", json.dumps(self.panel.last_doc))
        await self.activate(pc.id, "Windows")

    async def test_changed_startup_row_overrides_download_and_theme(self):
        from retroboot.panel.controller import RpiOobeStartupMac
        helpers.make_machine(self.root, "mac", "Windows tools")
        pc = _make_win_machine(self.root)
        self.app.settings.set_desired_and_applied({"machine.active": pc.id})
        picker = RpiOobeStartupMac(self.panel, back=None)
        await self.panel.show(picker)
        self.assert_start("Start Windows", "win98")
        await picker.change("machine", "mac")
        self.assert_start("Start Mac OS", "platinum")
        self.assertNotIn("reset", self.panel.last_doc)
        await self.activate("mac", "Mac OS", machine="mac")

    async def test_new_download_then_change_to_a_different_pc(self):
        from retroboot.jobs import SUCCEEDED
        from retroboot.panel.controller import RpiOobeStartupMac
        helpers.make_machine(self.root)
        first = _make_win_machine(self.root, "first", "win311")
        second = _make_win_machine(self.root, "second", "win95")
        self.app.settings.set_desired_and_applied({"machine.active": "mac-os-9"})
        picker = RpiOobeStartupMac(self.panel, back=None)
        await picker._after_download(self.panel, SimpleNamespace(
            state=SUCCEEDED, result={"machine": first.id}, error=None), None)
        self.assert_start("Start Windows", "win98")
        self.assertEqual(self.panel.screen.selected, first.id)
        await self.activate(second.id, "Windows", machine=second.id)

    async def test_selection_failure_keeps_previous_machine_stopped(self):
        from retroboot.panel.controller import Installed
        helpers.make_machine(self.root)
        pc = _make_win_machine(self.root)
        self.app.settings.set_desired_and_applied({"machine.active": "mac-os-9"})
        await self.panel.show(Installed(self.panel, pc.id))
        with mock.patch.object(self.app.settings, "patch", side_effect=JobFailed("Disk unavailable.")):
            await self.panel.screen.action("start", {})
            await helpers.wait_for(lambda: self.panel.last_doc["id"] == "message")
        self.assertIn("Disk unavailable.", json.dumps(self.panel.last_doc))
        self.assertEqual(self.app.supervisor.active_machine().id, "mac-os-9")
        self.assertFalse(self.started)

    async def test_empty_or_removed_selection_cannot_launch_another_disk(self):
        from retroboot.panel.controller import Installed, RpiOobeStartupMac
        picker = RpiOobeStartupMac(self.panel, back=None)
        await self.panel.show(picker)
        self.assertTrue(next(b for b in _buttons(self.panel.last_doc) if b["id"] == "start")["disabled"])
        await picker.action("start", {})
        helpers.make_machine(self.root)
        self.app.settings.set_desired_and_applied({"machine.active": "mac-os-9"})
        await self.panel.show(Installed(self.panel, "gone"))
        await self.panel.screen.action("start", {})
        self.assertEqual([b["id"] for b in _buttons(self.panel.last_doc)], ["setup"])
        self.assertFalse(self.started)


class WindowsLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app = SimpleNamespace(
            cfg=SimpleNamespace(guest_content_timeout=1, clean_stop_timeout=1), paths=None,
            lifecycle=mock.Mock(), stopping=False, cpuplace=mock.Mock(),
            panel=mock.AsyncMock(), show_scene=mock.AsyncMock(), keys=mock.AsyncMock(),
        )
        sup = self.sup = Supervisor(app)
        sup.state, sup.session, sup.family = "running", "pc1", WINPC
        sup.machine = SimpleNamespace(osx=False, winpc=True, guest_os="win98", set_state=mock.Mock())
        sup.content_seen = True
        sup.qmp = mock.AsyncMock(connected=True)
        sup._sync_cpu_limit = mock.AsyncMock()
        sup._release_cd_drives = mock.AsyncMock()
        sup.start_guest = mock.AsyncMock()
        sup.wait_started = mock.AsyncMock(return_value={"session": "pc2"})
        sup.poweroff = mock.AsyncMock()
        self.job = mock.Mock(id="request")

    async def finish_shutdown(self, *args):
        self.sup._on_qmp_event("pc1", {"event": "SHUTDOWN", "data": {"reason": "guest-shutdown"}})
        await self.sup._on_exit({"reason": "guest-shutdown", "code": 0})

    async def test_win311_bios_timeout_does_not_consume_vga_recovery(self):
        from retroboot.supervisor import disk_stamp
        td, root = helpers.scratch()
        with td:
            sup = self.sup
            m = sup.machine = _make_win_machine(root, "vbe", "win311", size_mb=16)
            m.meta["template"]["win311Display"] = "rb-vbe-1"
            mode = {"mode": [5120, 2160]}
            for seen, surface, written, expected in (
                (False, [720, 400], False, (1280, 540)),
                (True, [720, 400], False, (640, 480)),
                (False, [640, 480], False, (640, 480)),
                (False, [720, 400], True, (640, 480)),
            ):
                with self.subTest(seen=seen, surface=surface, written=written):
                    sup.intent, sup.content_seen, sup.guest_surface = "retry", seen, surface
                    m.set_state(win311_pending=[1280, 540])
                    sup.launch_disk = disk_stamp(m.disk)
                    if written:
                        with m.disk.open("ab") as f:
                            f.write(b"x")
                    await sup._on_exit({"reason": "host-signal", "code": 20})
                    self.assertEqual(winpc.boot_311(m, mode, schema.defaults()), expected)

    async def test_content_arriving_during_timeout_evidence_keeps_session(self):
        sup = self.sup
        sup.state, sup.content_seen = "starting", False
        sup.handle = mock.AsyncMock()
        sup.app.startup = mock.Mock()

        async def delayed_evidence(*args):
            sup.content_seen = True
            return "test"

        sup.app.diagnostics = SimpleNamespace(capture_evidence=delayed_evidence)
        await sup._content_timeout("pc1")
        self.assertTrue(sup.content_seen)
        sup.handle.stop.assert_not_awaited()
        self.assertIsNone(sup.intent)

    async def test_start_outcome_uses_launched_machine(self):
        from retroboot.jobs import JobManager
        self.sup.active_machine = mock.Mock(return_value=self.sup.machine)
        job = JobManager().start("guest.start", self.sup.job_start)
        await job.done.wait()
        self.assertEqual(job.message, "Windows is running.")

    async def test_restart_routes_shutdown_event_and_exit_to_one_new_session(self):
        sup = self.sup
        # The shutdown event can arrive while the power request is in flight.
        sup.qmp.execute.side_effect = self.finish_shutdown
        result = await sup.job_clean(self.job, "restart", False)
        self.assertEqual(result["session"], "pc2")
        self.assertTrue(result["exit"]["restart_by_shutdown"])
        sup.start_guest.assert_awaited_once_with("guest-reset")
        sup.app.show_scene.assert_awaited_once_with("guest", reveal="now")
        sup.poweroff.assert_not_awaited()
        self.assertIsNone(sup.restart_by_shutdown)

    async def test_restart_send_failure_clears_intent(self):
        sup = self.sup
        sup.qmp.execute.side_effect = QMPError("disconnected")
        with self.assertRaises(JobFailed) as error:
            await sup.job_clean(self.job, "restart", False)
        self.assertEqual(error.exception.code, "guest_unresponsive")
        self.assertIsNone(sup.restart_by_shutdown)
        self.assertIsNone(sup.intent)
        self.assertEqual(sup.state, "running")

    async def test_late_restart_is_session_bound_and_replaced_by_shutdown(self):
        sup = self.sup
        sup.cfg.clean_stop_timeout = .01
        with self.assertRaises(JobFailed):
            await sup.job_clean(self.job, "restart", False)
        self.assertTrue(sup._restart_by_shutdown("pc1"))
        self.assertFalse(sup._restart_by_shutdown("pc2"))
        sup.qmp.execute.side_effect = self.finish_shutdown
        await sup.job_clean(self.job, "shutdown", False)
        sup.app.panel.show_stopped.assert_awaited_once_with("Windows is shut down.")
        sup.start_guest.assert_not_awaited()
        sup.poweroff.assert_not_awaited()

    async def test_disconnected_control_does_not_leave_windows_stopping(self):
        sup = self.sup
        sup.qmp.connected = False
        with self.assertRaises(JobFailed):
            await sup.job_clean(self.job, "restart", False)
        self.assertEqual(sup.state, "running")
        self.assertIsNone(sup.restart_by_shutdown)
        sup.qmp.execute.assert_not_awaited()

    async def test_cancelled_restart_during_send_forgets_pending_restart(self):
        sup = self.sup
        sup.qmp.execute.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await sup.job_clean(self.job, "restart", False)
        self.assertEqual(sup.state, "running")
        self.assertIsNone(sup.intent)
        self.assertIsNone(sup.restart_by_shutdown)

    async def test_late_shutdown_holds_at_the_windows_panel(self):
        sup = self.sup
        sup.cfg.clean_stop_timeout = .01
        with self.assertRaises(JobFailed):
            await sup.job_clean(self.job, "shutdown", False)
        await self.finish_shutdown()
        sup.app.panel.show_stopped.assert_awaited_once_with("Windows is shut down.")
        sup.start_guest.assert_not_awaited()
        sup.poweroff.assert_not_awaited()


class WinpcBackendTests(unittest.TestCase):
    def test_invalid_windows_display_profiles(self):
        from retroboot import catalog

        pc = {"machineFamily": "windowsPC", "guestOS": "win98", "win9xDisplay": "radeon7000"}
        for cfg in (dict(pc, guestOS="win311"), dict(pc, win9xDisplay=True),
                    dict(pc, win9xDisplay="other"), dict(pc, win9xDisplay=None),
                    {"machineFamily": "powerMacG4", "win9xDisplay": "radeon7000"}):
            with self.subTest(cfg=cfg), self.assertRaises(catalog.ImportError_):
                catalog.sanitize_template_config(json.dumps(cfg).encode())

    def test_radeon_requires_prepared_pc_package_and_bios(self):
        from retroboot import roms, winpc_gpu
        td, root = helpers.scratch()
        with td:
            paths = Paths(root)
            paths.ensure()
            paths.serial_log.parent.mkdir(parents=True, exist_ok=True)
            paths.serial_log.touch()
            machine = _make_win_machine(root)
            machine.meta["template"]["win9xDisplay"] = "radeon7000"
            _make_x86_pkg(root)
            with self.assertRaisesRegex(machines.MachineUnavailable, "package"):
                build_argv(machine, {}, paths, None, LaunchOptions())
            _make_x86_pkg(root, features=["voodoo2", winpc.RB_DISPLAY_FEATURE, winpc.RADEON_FEATURE])
            with self.assertRaisesRegex(machines.MachineUnavailable, "video BIOS"):
                build_argv(machine, {}, paths, None, LaunchOptions())
            store = roms.RomManager(paths.roms_dir)
            store.add_bytes(helpers.pc_radeon_rom(), roms.RADEON_PC_KIND)
            for profile in ("win95", "win98"):
                pc = _make_win_machine(root, "pc-" + profile, profile)
                argv = build_argv(pc, {}, paths, None, LaunchOptions())
                self.assertEqual(argv[argv.index("-vga") + 1], "std")
                self.assertFalse(winpc_gpu.radeon(argv))
                pc.meta["template"]["win9xDisplay"] = "radeon7000"
                argv = build_argv(pc, {}, paths, None, LaunchOptions())
                self.assertEqual(argv[argv.index("-vga") + 1], "none,retrace=precise")
                self.assertTrue(winpc_gpu.radeon(argv))
                self.assertNotIn("VGA.vgamem_mb=32", argv)
                dest = pc.dir / "ati-radeon-7000-pc.rom"
                self.assertIn(f"ati-vga,id=rv,model=rv100,vgamem_mb=64,xres=2560,yres=1600,xmax=2560,ymax=2560,addr=0x2,romfile={dest.resolve()}", argv)
                self.assertEqual(dest.read_bytes(), helpers.pc_radeon_rom())
                self.assertEqual(dest.stat().st_mode & 0o777, 0o644)
                self.assertEqual(store.find(roms.RADEON_PC_KIND).stat().st_mode & 0o777, 0o600)
                self.assertTrue(any(a.startswith("rb-display,") for a in argv))
                self.assertTrue(any(a.startswith("voodoo2,") for a in argv))
                pc.meta["settings"]["winpc_3d"] = "off"
                argv = build_argv(pc, {}, paths, None, LaunchOptions())
                self.assertFalse(any(a.startswith("voodoo2,") for a in argv))
                self.assertTrue(any(a.startswith("ati-vga,") for a in argv))
            legacy = _make_win_machine(root, "legacy", "win311")
            legacy.meta["template"]["win9xDisplay"] = "radeon7000"
            argv = build_argv(legacy, {}, paths, None, LaunchOptions())
            self.assertIn("cirrus", argv)

    def test_winpc_profiles_ram_3d_bios_and_qemu_argv(self):
        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root)
            paths = Paths(root)
            paths.ensure()
            paths.serial_log.parent.mkdir(parents=True, exist_ok=True)
            paths.serial_log.touch()

            for prof, exp_ram, exp_cpu, exp_vga, exp_3d, exp_nic_addr in (
                ("win311", "16", "486", "cirrus", False, "0x3"),
                ("win95", "64", "pentium", "std", True, "0x4"),
                ("win98", "128", "pentium2", "std", True, "0x5"),
            ):
                m = _make_win_machine(root, f"m-{prof}", prof, size_mb=256)
                opts = LaunchOptions(
                    display_backend="retroboot",
                    win_share_port=44455,
                    winpc_gl=(prof == "win98"),
                    airport_socket=paths.run / "airport.sock",
                    power_socket=paths.run / "power.sock",
                )
                settings = schema.defaults({"network.guest": "nat", "network.guest_adapter": "airport"})
                offline = build_argv(m, settings, paths, None, LaunchOptions())
                self.assertEqual("rb-battery,chardev=apm0" in offline, prof != "win98")
                self.assertEqual("null,id=apm0" in offline, prof != "win98")
                argv = build_argv(m, settings, paths, None, opts)
                self.assertFalse(any("direct-usb" in a or "usb-host" in a for a in argv))
                if prof == "win95":
                    m.meta.setdefault("settings", {})["usb_controller"] = True
                    enhanced = build_argv(m, settings, paths, None, opts)
                    self.assertIn("piix3-usb-uhci,id=direct-usb", enhanced)
                    self.assertNotIn("usb-tablet", enhanced)
                    del m.meta["settings"]["usb_controller"]
                self.assertEqual(Path(argv[0]).name, "qemu-system-i386")
                self.assertEqual(argv[argv.index("-m") + 1], exp_ram)
                self.assertEqual(argv[argv.index("-cpu") + 1], exp_cpu)
                self.assertEqual(argv[argv.index("-vga") + 1], exp_vga)
                if exp_3d:
                    want_gl = "on" if prof == "win98" else "off"
                    self.assertIn(f"voodoo2,gl={want_gl},addr=0x3", argv)
                else:
                    self.assertFalse(any("voodoo2" in a for a in argv))
                s3 = [arg for option, arg in zip(argv, argv[1:])
                      if option == "-global" and arg.startswith("PIIX4_PM.disable_s3=")]
                self.assertEqual(s3, ["PIIX4_PM.disable_s3=1"] if prof == "win98" else [])
                if prof == "win98":
                    self.assertIn("pc,acpi=on,vmport=off", argv)
                    self.assertIn("usb-tablet", argv)
                    self.assertIn("ES1370,audiodev=snd0,addr=0x4", argv)
                    self.assertIn("rb-battery,chardev=power0", argv)
                    self.assertTrue(any("acpi-rb-battery.aml" in a for a in argv))
                else:
                    self.assertIn("pc,acpi=off", argv)
                    self.assertNotIn("vmmouse", argv)
                    self.assertIn("sb16,audiodev=snd0", argv)
                    self.assertIn("rb-battery,chardev=power0", argv)
                    self.assertFalse(any("acpi-rb-battery.aml" in a for a in argv))
                self.assertIn(f"rb-wifi-pci,netdev=wifi0,chardev=airport0,addr={exp_nic_addr}", argv)
                self.assertTrue(any("guestfwd=tcp:10.0.2.4:445-tcp:127.0.0.1:44455" in a for a in argv))
                spec = launch_spec(m, argv, paths, "sess-1", settings, "rbguest", "retroboot")
                self.assertEqual(spec["family"], WINPC)
                self.assertEqual(spec["guest_os"], prof)
                self.assertEqual(Path(spec["package"]["root"]), paths.qemu_x86_package)

                bios = winpc.bios_info(m, settings, paths, gl_available=True)
                self.assertEqual(bios["ram_kb"], int(exp_ram) * 1024)
                self.assertEqual(bios["disk_mb"], 256)
                self.assertEqual(bios["has_3d"], exp_3d)
                self.assertIn("Windows", bios["os_label"])

    def test_win95_factory_pci_slots_match_preinstalled_drivers(self):
        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root)
            paths = Paths(root)
            paths.ensure()
            m = _make_win_machine(root, "windows95", "win95", size_mb=16)
            opts = LaunchOptions(display_backend="retroboot", winpc_gl=False, airport_socket=paths.run / "airport.sock")
            for fn in ("d1.img", "d2.img"):
                (m.dir / fn).write_bytes(bytes(512))
            m.update_meta(extra_disks=["d1.img", "d2.img"])
            for source, factory in (
                ({"type": "catalog", "catalog": "internet", "template_id": "win-95-base-v1"}, True),
                ({"type": "catalog", "catalog": "lab", "template_id": "win-95-deluxe-v1"}, True),
                ({"type": "catalog", "template_id": "win-95-base-v2"}, True),
                ({"type": "catalog", "template_id": "win-95-base-v3"}, True),
                ({"type": "catalog", "template_id": "win-95-base-v4"}, True),
                ({"type": "catalog", "template_id": "win-95-base-v5"}, True),
                ({"type": "catalog", "template_id": "win-95-deluxe-v6"}, False),
                ({"type": "catalog", "template_id": "win-95-deluxe-v2"}, True),
                ({"type": "catalog", "template_id": "win-95-deluxe-v5"}, False),
                ({"type": "catalog", "catalog": "custom", "template_id": "win-95-base-v1"}, False),
                ({"type": "blank"}, False),
            ):
                nic, v2 = ("0x3", "0x4") if factory else ("0x4", "0x3")
                for mode, adapter in (("auto", "ethernet"), ("off", "airport")):
                    with self.subTest(source=source, mode=mode):
                        m.update_meta(source=source, settings={"winpc_3d": mode, "guest_adapter": adapter})
                        argv = build_argv(m, schema.defaults(), paths, None, opts)
                        self.assertIn("ich9-ahci,id=ahci0,addr=0x5", argv)
                        if mode == "off":
                            self.assertFalse(any(a.startswith("voodoo2,") for a in argv))
                            self.assertIn(f"rb-wifi-pci,netdev=wifi0,chardev=airport0,addr={nic}", argv)
                        else:
                            self.assertIn(f"pcnet,netdev=net0,addr={nic}", argv)
                            self.assertIn(f"voodoo2,gl=off,addr={v2}", argv)

    def test_win98_pci_slots_pinned_across_audio_3d_and_extra_disks(self):
        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root)
            paths = Paths(root)
            paths.ensure()
            paths.serial_log.parent.mkdir(parents=True, exist_ok=True)
            paths.serial_log.touch()
            for idx, extra in enumerate(([], ["d1.img"], ["d1.img", "d2.img"])):
                m = _make_win_machine(
                    root,
                    f"w98-slot-{idx}",
                    "win98",
                    size_mb=256,
                    settings={"winpc_3d": "off"} if idx == 0 else None,
                )
                for fn in extra:
                    (m.dir / fn).write_bytes(b"\x00" * (1024 * 1024))
                if extra:
                    m.update_meta(extra_disks=extra)
                    m = Machine(m.id, m.dir, {**m.meta, "extra_disks": extra})
                opts = LaunchOptions(
                    display_backend="retroboot",
                    win_share_port=44455,
                    winpc_gl=False,
                    audio_capable=(idx != 0),
                    power_socket=paths.run / "power.sock",
                )
                settings = schema.defaults({
                    "network.guest": "nat",
                    "display.winpc_3d": "off" if idx == 0 else "auto",
                })
                argv = build_argv(m, settings, paths, None, opts)
                self.assertIn("pcnet,netdev=net0,addr=0x5", argv)
                self.assertIn("ES1370,audiodev=snd0,addr=0x4", argv)
                if idx != 0:
                    self.assertIn("voodoo2,gl=off,addr=0x3", argv)
                else:
                    self.assertFalse(any("voodoo2" in a for a in argv))
                    self.assertIn("none,id=snd0", argv)
                if len(extra) > 1:
                    self.assertIn("ich9-ahci,id=ahci0,addr=0x6", argv)

    def test_audio_output_never_changes_guest_hardware(self):
        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root)
            paths = Paths(root)
            paths.ensure()
            for profile, card in (("win311", "sb16,audiodev=snd0"),
                                  ("win95", "sb16,audiodev=snd0"),
                                  ("win98", "ES1370,audiodev=snd0,addr=0x4")):
                machine = _make_win_machine(root, profile, profile, size_mb=16)
                baseline = None
                for enabled, capable in ((True, True), (True, False), (False, True), (False, False)):
                    with self.subTest(profile=profile, enabled=enabled, capable=capable):
                        opts = LaunchOptions(audio_capable=capable, audio_device="plughw:1,0")
                        settings = {**schema.defaults(), "audio.enabled": enabled}
                        argv = build_argv(machine, settings, paths, None, opts)
                        self.assertEqual(argv.count(card), 1)
                        self.assertEqual(argv.count("adlib,audiodev=snd0"),
                                         1 if profile in ("win311", "win95") else 0)
                        self.assertEqual(argv.count("-audiodev"), 1)
                        output = argv.pop(argv.index("-audiodev") + 1)
                        self.assertEqual(output, "alsa,id=snd0,out.dev=plughw:1,,0"
                                         if enabled and capable else "none,id=snd0")
                        if baseline is None:
                            baseline = argv
                        self.assertEqual(argv, baseline)

    def test_pointer_flags_and_usb_overdrive_disabled(self):
        td, root = helpers.scratch()
        with td:
            m98 = _make_win_machine(root, "w98", "win98")
            m311 = _make_win_machine(root, "w311", "win311")
            self.assertFalse(pointer.supports_usb_overdrive(m98))
            self.assertEqual(pointer.scene_input_flags(m98),
                             {"absolute_pointer": True, "scroll_supported": True, "ctrl_right_click": False})
            self.assertEqual(pointer.scene_input_flags(m311),
                             {"absolute_pointer": False, "scroll_supported": True, "ctrl_right_click": False})
            m95 = _make_win_machine(root, "w95", "win95")
            self.assertEqual(pointer.scene_input_flags(m95),
                             {"absolute_pointer": False, "scroll_supported": True, "ctrl_right_click": False})

    def test_presenter_gets_windows_family_and_profile_pointer_policy(self):
        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root)
                app = Hostd(Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False))
                app.paths.ensure()
                app.store.load()
                app.presenter.try_request = mock.AsyncMock(return_value={})
                for profile in ("win311", "win95", "win98"):
                    machine = _make_win_machine(root, profile, profile, size_mb=16)
                    app.settings.set_desired_and_applied({"machine.active": machine.id}, app.validation_context())
                    app.supervisor.machine = machine
                    await app.apply_engine.push_set_config()
                    self.assertEqual(app.presenter.try_request.await_args.kwargs["guest_family"], "winpc")
                    await app.show_scene("guest")
                    scene = app.presenter.try_request.await_args.kwargs
                    self.assertFalse(scene["classic_guest"])
                    self.assertEqual(scene.get("absolute_pointer", True), profile == "win98")
                    self.assertTrue(scene.get("scroll_supported", True))
        asyncio.run(run())

    def test_schema_and_zero2w_filtering_and_ram_cap(self):
        self.assertIn(WIN_SCHEMA, machines.SCHEMA_VERSIONS)
        ctx = schema.ValidationContext(
            machines={"w98", "mac1"},
            machine_families={"w98": WINPC, "mac1": "powermac"},
            machine_guest_os={"w98": "win98", "mac1": "classic"},
            winpc_ram_max_mb=128,
        )
        ram_field = schema.BY_KEY["machine.winpc_ram_mb"].describe(ctx)
        self.assertEqual([c["value"] for c in ram_field["choices"]], ["auto", 16, 32, 64, 128])
        with self.assertRaises(schema.ValidationError):
            schema.validate_changes(schema.defaults(), {"machine.winpc_ram_mb": 256}, ctx)
        ok = schema.validate_changes(schema.defaults(), {"machine.winpc_ram_mb": 128, "display.winpc_3d": "off"}, ctx)
        self.assertEqual(ok["machine.winpc_ram_mb"], 128)
        self.assertEqual(ok["display.winpc_3d"], "off")

        zero = platform.Platform(family="raspberrypi", board="zero2w", machine="aarch64", ram_mb=512)
        self.assertEqual(zero.winpc_profiles, ("win311", "win95"))
        self.assertEqual(zero.winpc_ram_max_mb, 128)
        self.assertIsNotNone(zero.winpc_profile_unavailable("win98"))
        self.assertIsNone(zero.winpc_profile_unavailable("win95"))

        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root)
            paths = Paths(root)
            fams = catalogs.runnable_families(paths, zero)
            self.assertIn(WINPC, fams)
            entries = [
                {"id": "win98-v1", "name": "Windows 98 SE", "machineFamily": "windowsPC", "guestOS": "win98"},
                {"id": "win95-v1", "name": "Windows 95", "machineFamily": "windowsPC", "guestOS": "win95"},
                {"id": "win311-v1", "name": "Windows 3.11", "machineFamily": "windowsPC", "guestOS": "win311"},
            ]
            kept = catalogs.runnable([("internet", entries)], fams, zero)[0][1]
            self.assertEqual([e["id"] for e in kept], ["win95-v1", "win311-v1"])

    def test_power_winpc_profiles_and_send_cad(self):
        async def run():
            qmp = FakeQmp()
            async def request(profile, states, alive=lambda: True):
                qmp.calls.clear()
                with mock.patch.object(power_winpc, "state", side_effect=states), \
                     mock.patch.object(power_winpc.asyncio, "sleep", mock.AsyncMock()):
                    return await power_winpc.request_shutdown(
                        qmp, profile, capture=mock.AsyncMock(), alive=alive, report=lambda ui: None)

            self.assertTrue(await request("win98", []))
            self.assertEqual(qmp.calls, [("execute", "system_powerdown", None)])
            self.assertTrue(await request("win95", ["desktop"]*2 + ["start-menu"]*2 + ["exit"]*2))
            self.assertEqual(qmp.calls, [("send_key", ("ctrl", "esc")), ("tap_key", "u"), ("tap_key", "ret")])
            self.assertTrue(await request("win311", ["tasks"]*2 + ["selected"]*2 + ["progman"]*2 + ["exit"]*2))
            self.assertEqual(qmp.calls, [("tap_key", "p"), ("send_key", ("alt", "s")),
                                         ("send_key", ("alt", "f4")), ("tap_key", "ret")])
            self.assertTrue(await request("win311", ["exit"]*2))
            self.assertEqual(qmp.calls, [("tap_key", "ret")])
            live = mock.Mock(side_effect=[True]*6 + [False]*5)
            self.assertFalse(await request("win311", ["progman"]*2 + ["exit", None], live))
            self.assertEqual(qmp.calls, [("send_key", ("alt", "f4"))])
            for profile in ("win311", "win95"):
                self.assertIsNone(power_winpc.state(profile, (640, 480, bytes(640*480*3))))
            qmp.calls.clear()
            cad = await power_winpc.send_ctrl_alt_del(qmp)
            self.assertTrue(cad["ok"])
            self.assertEqual(qmp.calls, [("send_key", ("ctrl", "alt", "delete"))])

        asyncio.run(run())

    def test_guestprep_fat_only_for_winpc_and_guestnet_smb_rule(self):
        td, root = helpers.scratch()
        with td:
            m98 = _make_win_machine(root, "w98fat", "win98", bootable=True, size_mb=16)
            gp = guestprep.GuestPrep(root / "usr/lib/retroboot/guestprep")
            calls = gp.for_family(WINPC)
            res_apply = asyncio.run(calls["apply"](m98.disk))
            self.assertEqual(res_apply["result"], guestprep.UNAVAILABLE)
            self.assertIn("Windows PC", res_apply["reason"])

            with mock.patch("retroboot.guestprep.shutil.which", side_effect=lambda b: f"/sbin/{b}"), \
                 mock.patch("retroboot.guestprep.run_cmd", new=mock.AsyncMock(side_effect=[(0, "/dev/loop7\n", ""), (0, "clean", ""), (0, "", "")])) as run_mock:
                res_repair = asyncio.run(calls["repair"](m98.disk))
            self.assertEqual(res_repair["result"], "ok")
            cmds = [c.args[0] for c in run_mock.call_args_list]
            self.assertTrue(any("fsck.fat" in c[0] and "-a" in c for c in cmds))
            self.assertFalse(any("hfsplus" in " ".join(c) for c in cmds))

        rules = guestnet.ruleset(1000, smb_ports=(44123,))
        self.assertIn("ip daddr 127.0.0.1 tcp dport { 44123 } accept", rules)
        self.assertIn("reject with tcp reset", rules)

    def test_win_share_loopback_smb1_and_isolation(self):
        with self.assertRaises(ValueError):
            WinShareServer("/tmp", bind_host="0.0.0.0")
        with self.assertRaises(ValueError):
            WinShareServer("/tmp", bind_host="192.168.1.50")

        async def run():
            td, root = helpers.scratch()
            with td:
                share_dir = root / "share"
                share_dir.mkdir(parents=True)
                outside = root / "secret.txt"
                outside.write_text("TOP_SECRET")
                (share_dir / "escape").symlink_to(outside)

                srv = WinShareServer(share_dir, share_name="RETROBOOT", bind_host="127.0.0.1", port=0)
                port = await srv.start()
                self.assertEqual(srv.bind_host, "127.0.0.1")
                try:
                    reader, writer = await asyncio.open_connection("127.0.0.1", port)

                    async def rpc(cmd: int, words: bytes = b"", data: bytes = b"", *,
                                  tid: int = 0, uid: int = 0, flags2: int = 0x4001):
                        hdr = struct.pack("<4sBIBHH8sHHHHH", SMB_MAGIC, cmd, 0, 0x08, flags2,
                                          0, b"\x00" * 8, 0, tid, 1234, uid, 1)
                        pkt = hdr + struct.pack("<B", len(words) // 2) + words + struct.pack("<H", len(data)) + data
                        writer.write(struct.pack(">I", len(pkt)) + pkt)
                        await writer.drain()
                        rhdr = await asyncio.wait_for(reader.readexactly(4), timeout=5.0)
                        rlen = (rhdr[1] << 16) | (rhdr[2] << 8) | rhdr[3]
                        resp = await asyncio.wait_for(reader.readexactly(rlen), timeout=5.0)
                        _, _, status, _, _, _, _, _, rtid, _, ruid, _ = struct.unpack("<4sBIBHH8sHHHHH", resp[:32])
                        rwc = resp[32]
                        rwords = resp[33:33 + rwc * 2]
                        rbc = struct.unpack_from("<H", resp, 33 + rwc * 2)[0]
                        rdata = resp[35 + rwc * 2:35 + rwc * 2 + rbc]
                        return status, rtid, ruid, rwords, rdata

                    # NetBIOS Session Request (0x81) -> Positive Session Response (0x82)
                    writer.write(b"\x81\x00\x00\x04TEST")
                    await writer.drain()
                    self.assertEqual(await reader.readexactly(4), b"\x82\x00\x00\x00")

                    # Negotiate NT LM 0.12 (MaxRawSize=0 and CAP_RAW_MODE=0 so Win95 never sends READ_RAW)
                    st, _, _, rw, _ = await rpc(CMD_NEGOTIATE, data=b"\x02PC NETWORK PROGRAM 1.0\x00\x02NT LM 0.12\x00")
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertEqual(struct.unpack_from("<H", rw, 0)[0], 1)
                    self.assertEqual(struct.unpack_from("<I", rw, 11)[0], 0)
                    self.assertEqual(struct.unpack_from("<I", rw, 19)[0] & 0x00000001, 0)

                    # Session setup
                    st, _, uid, _, _ = await rpc(CMD_SESSION_SETUP_ANDX, struct.pack("<BBHH", 0xFF, 0, 0, 0) + b"\x00" * 18)
                    self.assertEqual(st, STATUS_SUCCESS)

                    # Tree connect IPC$ and check NetShareEnum
                    st, ipc_tid, _, _, _ = await rpc(CMD_TREE_CONNECT_ANDX, struct.pack("<BBHHH", 0xFF, 0, 0, 0, 1),
                                                     b"\x00\\\\10.0.2.4\\IPC$\x00IPC\x00", uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    # Transaction request: WordCount=15 (30 bytes), body_start=65, \\PIPE\\LANMAN\x00 is 13 bytes -> poff=78
                    tparams = struct.pack("<HHHHHHHHHHHHHHBB", 2, 0, 8, 1024, 0, 0, 0, 0, 0, 0, 78, 0, 80, 0, 0, 0)
                    st, _, _, _, rdata = await rpc(CMD_TRANSACTION, tparams, b"\\PIPE\\LANMAN\x00\x00\x00",
                                                   tid=ipc_tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertIn(b"RETROBOOT", rdata)

                    # Bad share rejected
                    st, _, _, _, _ = await rpc(CMD_TREE_CONNECT_ANDX, struct.pack("<BBHHH", 0xFF, 0, 0, 0, 1),
                                               b"\x00\\\\10.0.2.4\\OTHER\x00?????\x00", uid=uid)
                    self.assertEqual(st, STATUS_BAD_NETWORK_NAME)

                    # Tree connect RETROBOOT
                    st, tid, _, _, _ = await rpc(CMD_TREE_CONNECT_ANDX, struct.pack("<BBHHH", 0xFF, 0, 0, 0, 1),
                                                 b"\x00\\\\10.0.2.4\\RETROBOOT\x00?????\x00", uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)

                    # Mkdir, Create file, Write, Read, Search, Rename, Delete, Traversal/Symlink reject
                    st, _, _, _, _ = await rpc(CMD_CREATE_DIRECTORY, b"", b"\x04\\SUBDIR\x00", tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)

                    fname = b"\\SUBDIR\\HELLO.TXT\x00"
                    ntw = bytearray(48)
                    struct.pack_into("<BBHH", ntw, 0, 0xFF, 0, 0, 0)
                    struct.pack_into("<H", ntw, 5, len(fname) - 1)
                    struct.pack_into("<I", ntw, 36, 3)  # FILE_OPEN_IF
                    st, _, _, rw, _ = await rpc(CMD_NT_CREATE_ANDX, bytes(ntw), fname, tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    fid = struct.unpack_from("<H", rw, 5)[0]

                    payload = b"Hello Windows 98!"
                    ww = struct.pack("<BBHIHHHHHHHHI", 0xFF, 0, 0, fid, 0, 0, 0, 0, 0, 0, len(payload), 63, 0)
                    st, _, _, rw, _ = await rpc(CMD_WRITE_ANDX, ww, payload, tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertEqual((share_dir / "SUBDIR/HELLO.TXT").read_bytes(), payload)

                    rdw = struct.pack("<BBHIHHHHHI", 0xFF, 0, 0, fid, 0, 64, 64, 0, 0, 0)
                    st, _, _, _, rdata = await rpc(CMD_READ_ANDX, rdw, tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertIn(payload, rdata)

                    st, _, _, _, _ = await rpc(CMD_CLOSE, struct.pack("<HI", fid, 0), tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)

                    # CMD_OPEN_ANDX with Unicode (odd WordCount=15 + 0x00 pad byte) opens exact file, no mojibake
                    oaw = bytearray(30)
                    struct.pack_into("<BBH", oaw, 0, 0xFF, 0, 0)
                    struct.pack_into("<H", oaw, 8, 0x0016)  # Win98 search attributes
                    struct.pack_into("<H", oaw, 16, 1)  # Open existing, fail if absent
                    st, _, _, oarw, _ = await rpc(
                        CMD_OPEN_ANDX, bytes(oaw),
                        b"\x00" + "\\subdir\\hello.txt\x00".encode("utf-16-le"),
                        tid=tid, uid=uid, flags2=0xC001,
                    )
                    self.assertEqual(st, STATUS_SUCCESS)
                    oa_fid = struct.unpack_from("<H", oarw, 4)[0]
                    rd_oa = struct.pack("<BBHIHHHHHI", 0xFF, 0, 0, oa_fid, 0, 64, 64, 0, 0, 0)
                    st, _, _, _, rdata_oa = await rpc(CMD_READ_ANDX, rd_oa, tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertIn(payload, rdata_oa)
                    await rpc(CMD_CLOSE, struct.pack("<HI", oa_fid, 0), tid=tid, uid=uid)
                    self.assertEqual([p.name for p in (share_dir / "SUBDIR").iterdir()], ["HELLO.TXT"])

                    # CMD_OPEN_ANDX with ASCII (no leading pad byte)
                    st, _, _, oarw_a, _ = await rpc(
                        CMD_OPEN_ANDX, bytes(oaw), b"\\SUBDIR\\HELLO.TXT\x00",
                        tid=tid, uid=uid, flags2=0x4001,
                    )
                    self.assertEqual(st, STATUS_SUCCESS)
                    oa_fid_a = struct.unpack_from("<H", oarw_a, 4)[0]
                    await rpc(CMD_CLOSE, struct.pack("<HI", oa_fid_a, 0), tid=tid, uid=uid)

                    # Search attributes cannot request creation.
                    st, _, _, _, _ = await rpc(
                        CMD_OPEN_ANDX, bytes(oaw), b"\\SUBDIR\\absent.exe\x00",
                        tid=tid, uid=uid, flags2=0x4001,
                    )
                    self.assertEqual(st, STATUS_OBJECT_NAME_NOT_FOUND)
                    self.assertFalse((share_dir / "SUBDIR/absent.exe").exists())

                    # Explorer reads the long filename at byte 94 of BOTH_DIRECTORY_INFO.
                    find = struct.pack("<HHHHI", 0x16, 10, 0, 0x104, 0)
                    find += "\\subdir\\hello.txt\x00".encode("utf-16-le")
                    trans = bytearray(30)
                    struct.pack_into("<H", trans, 0, len(find))
                    struct.pack_into("<HH", trans, 18, len(find), 66)
                    struct.pack_into("<HH", trans, 26, 1, 1)
                    st, _, _, info, listing = await rpc(
                        CMD_TRANSACTION2, bytes(trans), b"\x00" + find,
                        tid=tid, uid=uid, flags2=0xC001,
                    )
                    self.assertEqual(st, STATUS_SUCCESS)
                    data_offset = struct.unpack_from("<H", info, 14)[0] - 55
                    record = listing[data_offset:]
                    name_len = struct.unpack_from("<I", record, 60)[0]
                    self.assertEqual(record[94:94 + name_len].decode("utf-16-le"), "HELLO.TXT")

                    # Security: block traversal & symlink escape
                    st, _, _, _, _ = await rpc(CMD_CHECK_DIRECTORY, b"", b"\x04\\..\x00", tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_OBJECT_NAME_INVALID)
                    ntw2 = bytearray(48)
                    struct.pack_into("<H", ntw2, 5, 7)
                    struct.pack_into("<I", ntw2, 36, 1)
                    st, _, _, _, _ = await rpc(CMD_NT_CREATE_ANDX, bytes(ntw2), b"\\escape\x00", tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_ACCESS_DENIED)

                    # Search (ASCII Win3.11 + UTF-16LE Win98, ResumeKey pagination, EOF, vol-label, MS-CIFS wildcards)
                    (share_dir / "SUBDIR/README_Z.TXT").write_bytes(b"Z")
                    (share_dir / "SUBDIR/A1.TXT").write_bytes(b"A")

                    # ASCII Win3.11 CMD_SEARCH (!(flags2 & 0x8000))
                    st, _, _, rw, rdata = await rpc(
                        CMD_SEARCH, struct.pack("<HH", 16, 0x16),
                        b"\x04\\SUBDIR\\*.*\x00\x05\x00\x00",
                        tid=tid, uid=uid, flags2=0x0001,
                    )
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertIn(b"HELLO.TXT", rdata)
                    self.assertEqual(struct.unpack_from("<H", rw, 0)[0], 3)

                    # UTF-16LE Win98 CMD_SEARCH pagination (flags2=0x8001, max_cnt=2 across 3 files -> ResumeKey -> ERRDOS/ERRnofiles)
                    st, _, _, rw1, rd1 = await rpc(
                        CMD_SEARCH, struct.pack("<HH", 2, 0x16),
                        b"\x04" + "\\SUBDIR\\????????.???\x00".encode("utf-16-le") + b"\x05\x00\x00",
                        tid=tid, uid=uid, flags2=0x8001,
                    )
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertEqual(struct.unpack_from("<H", rw1, 0)[0], 2)
                    rk1 = rd1[3 + 43:3 + 43 + 21]  # second entry's 21-byte ResumeKey

                    st, _, _, rw2, rd2 = await rpc(
                        CMD_SEARCH, struct.pack("<HH", 2, 0x16),
                        b"\x04" + "\\SUBDIR\\????????.???\x00".encode("utf-16-le") + struct.pack("<BH", 0x05, 21) + rk1,
                        tid=tid, uid=uid, flags2=0x8001,
                    )
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertEqual(struct.unpack_from("<H", rw2, 0)[0], 1)
                    rk2 = rd2[3:3 + 21]

                    # Exhausted search returns ERRDOS/ERRnofiles (0x00120001) when !(flags2 & 0x4000) and STATUS_NO_MORE_FILES with 0x4000
                    st, _, _, _, _ = await rpc(
                        CMD_SEARCH, struct.pack("<HH", 2, 0x16),
                        b"\x04" + "\\SUBDIR\\????????.???\x00".encode("utf-16-le") + struct.pack("<BH", 0x05, 21) + rk2,
                        tid=tid, uid=uid, flags2=0x8001,
                    )
                    self.assertEqual(st, DOS_ERR_NO_FILES)
                    st, _, _, _, _ = await rpc(
                        CMD_SEARCH, struct.pack("<HH", 2, 0x16),
                        b"\x04" + "\\SUBDIR\\????????.???\x00".encode("utf-16-le") + struct.pack("<BH", 0x05, 21) + rk2,
                        tid=tid, uid=uid, flags2=0xC001,
                    )
                    self.assertEqual(st, STATUS_NO_MORE_FILES)

                    # Volume-label search (sattr == 0x0008) -> EOF
                    st, _, _, _, _ = await rpc(
                        CMD_SEARCH, struct.pack("<HH", 1, 0x0008),
                        b"\x04" + "\\*\x00".encode("utf-16-le") + b"\x05\x00\x00",
                        tid=tid, uid=uid, flags2=0x8001,
                    )
                    self.assertEqual(st, DOS_ERR_NO_FILES)

                    # MS-CIFS wildcards ('>' -> '?', '<' -> '*', '"' -> '.')
                    for pat, exp in (("\\SUBDIR\\README_Z\"TXT", b"README_Z.TXT"), ("\\SUBDIR\\A>\"TXT", b"A1.TXT"), ("\\SUBDIR\\READ<", b"README_Z.TXT")):
                        st, _, _, rww, rdw = await rpc(
                            CMD_SEARCH, struct.pack("<HH", 8, 0x16),
                            b"\x04" + (pat + "\x00").encode("utf-16-le") + b"\x05\x00\x00",
                            tid=tid, uid=uid, flags2=0x8001,
                        )
                        self.assertEqual(st, STATUS_SUCCESS, pat)
                        self.assertIn(exp, rdw, pat)

                    (share_dir / "SUBDIR/README_Z.TXT").unlink()
                    (share_dir / "SUBDIR/A1.TXT").unlink()
                    st, _, _, _, _ = await rpc(CMD_RENAME, struct.pack("<H", 0), b"\x04\\SUBDIR\\HELLO.TXT\x00\x04\\SUBDIR\\HI.TXT\x00", tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    self.assertTrue((share_dir / "SUBDIR/HI.TXT").is_file())
                    st, _, _, _, _ = await rpc(CMD_DELETE, struct.pack("<H", 0), b"\x04\\SUBDIR\\HI.TXT\x00", tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)
                    st, _, _, _, _ = await rpc(CMD_DELETE_DIRECTORY, b"", b"\x04\\SUBDIR\x00", tid=tid, uid=uid)
                    self.assertEqual(st, STATUS_SUCCESS)

                    writer.close()
                    await writer.wait_closed()
                finally:
                    await srv.stop()

        asyncio.run(run())

    def test_dynamic_theme_oobe_bios_and_copyright_gating(self):
        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root)
                paths = Paths(root)
                paths.ensure()
                cfg = Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False)
                app = Hostd(cfg)
                app.store.load()
                app.presenter.connected.set()
                app.presenter.try_request = mock.AsyncMock(return_value={})
                app.archives.list = mock.AsyncMock(return_value=[])
                app.network.primary_address = mock.AsyncMock(return_value=None)
                app.cups.list_printers = mock.AsyncMock(return_value=[])
                catalog_entries = [
                    {"id": "win98-deluxe-v1", "name": "Windows 98 SE Deluxe", "summary": "98",
                     "osVersion": "98 SE", "archiveURL": "https://example.invalid/w98.tar.gz",
                     "archiveBytes": 1000, "installedBytes": 1000, "sha256": "a" * 64,
                     "machineFamily": "windowsPC", "guestOS": "win98"},
                    {"id": "win95-base-v1", "name": "Windows 95 Base", "summary": "95",
                     "osVersion": "95", "archiveURL": "https://example.invalid/w95.tar.gz",
                     "archiveBytes": 1000, "installedBytes": 1000, "sha256": "b" * 64,
                     "machineFamily": "windowsPC", "guestOS": "win95"},
                    {"id": "win311-base-v1", "name": "Windows 3.11", "summary": "3.11",
                     "osVersion": "3.11", "archiveURL": "https://example.invalid/w311.tar.gz",
                     "archiveBytes": 1000, "installedBytes": 1000, "sha256": "c" * 64,
                     "machineFamily": "windowsPC", "guestOS": "win311"},
                ]
                app.catalogs.fetch_all = mock.AsyncMock(return_value=([("internet", catalog_entries)], {}))
                app.loop = asyncio.get_running_loop()

                # Fresh OOBE: ChooseSystemScreen has 3 choices and starts in platinum theme
                self.assertEqual(app.active_ui_theme(), "platinum")
                choose = ChooseSystemScreen(app.panel)
                await app.panel.show(choose)
                self.assertEqual(app.panel.last_doc["theme"], "platinum")
                lst = next(n for n in _flatten(app.panel.last_doc) if n.get("id") == "system")
                self.assertEqual([i["id"] for i in lst["items"]], ["mac", "winpc", "pippin"])

                # Picking Classic Windows PC switches dynamically to win98 theme
                await choose.action("continue", {"system": "winpc"})
                self.assertIsInstance(app.panel.screen, WinWelcomeScreen)
                self.assertEqual(app.active_ui_theme(), "win98")
                self.assertEqual(app.panel.last_doc["theme"], "win98")

                # Copyright gating blocks Continue until checkbox checked
                cont_btn = next(b for b in _buttons(app.panel.last_doc) if b["id"] == "continue")
                self.assertTrue(cont_btn["disabled"])
                await app.panel.screen.action("continue", {})
                self.assertIsInstance(app.panel.screen, WinWelcomeScreen)

                # Back reverts cleanly to platinum
                await app.panel.screen.action("cancel", {})
                self.assertIsInstance(app.panel.screen, ChooseSystemScreen)
                self.assertEqual(app.active_ui_theme(), "platinum")
                self.assertEqual(app.panel.last_doc["theme"], "platinum")

                # Accept copyright -> Edition Picker with Base/Deluxe 98/95/3.11 + USB + Blank PC Disk
                await choose.action("continue", {"system": "winpc"})
                await app.panel.screen.change("copyright_accepted", True)
                self.assertFalse(next(b for b in _buttons(app.panel.last_doc) if b["id"] == "continue").get("disabled"))
                await app.panel.screen.action("continue", {"copyright_accepted": True})
                self.assertIsInstance(app.panel.screen, WinEditionPickerScreen)
                self.assertEqual(app.panel.last_doc["theme"], "win98")

                # Also verify Zero 2 W filters win98 out of Edition Picker cleanly
                orig_plat = app.platform
                app.platform = platform.Platform(family="raspberrypi", board="zero2w", machine="aarch64", ram_mb=512)
                await app.panel.screen._load()
                ed_list = next(n for n in _flatten(app.panel.last_doc) if n.get("id") == "edition")
                ed_ids = [r["id"] for r in ed_list["items"]]
                self.assertFalse(any("win98" in k for k in ed_ids))
                self.assertTrue(any("win95" in k for k in ed_ids))
                self.assertTrue(any("win311" in k for k in ed_ids))
                self.assertIn(WinEditionPickerScreen.BLANK_KEY, ed_ids)
                self.assertIn("win95", ed_list["value"])
                self.assertNotIn("deluxe", ed_list["value"])

                # Create Blank PC Disk in Windows OOBE
                app.platform = orig_plat
                with mock.patch("retroboot.hostd.shutil.disk_usage", return_value=SimpleNamespace(free=100 * 1024 ** 3)):
                    await app.panel.screen.change("edition", WinEditionPickerScreen.BLANK_KEY)
                    await app.panel.screen.action("install", {"edition": WinEditionPickerScreen.BLANK_KEY,
                                                              "blank_name": "My Win98 PC",
                                                              "blank_profile": "win98",
                                                              "blank_size_gb": "4"})
                created = app.machines.list()[0]
                self.assertEqual(created.family, WINPC)
                self.assertEqual(created.guest_os, "win98")
                self.assertEqual(app.active_ui_theme(), "win98")

                # Startup BIOS config & Hostd status / Web endpoints
                sc = app.startup.config()
                self.assertEqual(sc["style"], "winpc")
                self.assertEqual(sc["theme"], "win98")
                self.assertEqual(sc["bios"]["ram_kb"], 128 * 1024)
                self.assertEqual(sc["bios"]["disk_mb"], 4096)
                self.assertEqual(sc["bios"]["os_label"], "Windows 98 SE")
                self.assertIn("has_3d", sc["bios"])

                st = await app.status()
                self.assertEqual(st["ui_theme"], "win98")
                self.assertEqual(st["startup_style"], "winpc")
                self.assertEqual(st["guest"]["family"], WINPC)
                self.assertEqual(st["graphics"]["family"], WINPC)
                self.assertIn("renderer", st["graphics"])

                # Per-machine settings update via MacOptions (Windows PC Options)
                sd = StartupDisk(app.panel, back=app.panel.show_recovery, selected=created.id)
                opts_scr = MacOptions(app.panel, created.id, sd)
                await app.panel.show(opts_scr)
                self.assertEqual(app.panel.last_doc["title"], "Windows PC Options")
                await opts_scr.action("save", {"winpc_ram_mb": "256", "winpc_3d": "on"})
                self.assertEqual(app.machine_settings(created.id)["winpc_ram_mb"], 256)
                self.assertEqual(app.machine_settings(created.id)["winpc_3d"], "on")
                self.assertEqual(app.startup.config()["bios"]["ram_kb"], 256 * 1024)

                # RetroBootWindow uses Windows labels when winpc is active
                win_scr = RetroBootWindow(app.panel)
                await app.panel.show(win_scr)
                await asyncio.sleep(0)
                self.assertIn("Start Windows", json.dumps(app.panel.last_doc))
                self.assertIn("Install Windows", json.dumps(app.panel.last_doc))
                app.panel.forget()
                await asyncio.sleep(0)

        asyncio.run(run())

    def test_web_api_send_cad_win98_assets_and_copyright(self):
        from aiohttp.test_utils import TestClient, TestServer
        from retroboot.web.server import WebServer

        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root)
                w98_theme = root / "usr/lib/retroboot/win98-theme"
                (w98_theme / "icons").mkdir(parents=True)
                (w98_theme / "manifest.json").write_text('{"build":"7.0.0"}')
                (w98_theme / "icons/win98_start-16.png").write_bytes(b"\x89PNG\r\n\x1a\n")

                cfg = Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False)
                app = Hostd(cfg)
                app.paths.ensure()
                app.store.load()
                m = _make_win_machine(root, "pc98", "win98")
                app.loop = asyncio.get_running_loop()
                app.settings.set_desired_and_applied({"machine.active": m.id}, app.validation_context())

                ws = app.web
                ws.tls()
                client = TestClient(TestServer(ws.web_app, host="127.0.0.1"))
                await client.start_server()
                try:
                    # Pair a test device
                    code, _ = app.pairing.current_code()
                    res = await client.post("/api/v1/pair", json={"code": code, "device_name": "TestBrowser"})
                    self.assertEqual(res.status, 200)
                    sc = res.headers.getall("Set-Cookie")[0]
                    cookie = sc.split("rb_session=", 1)[1].split(";", 1)[0]
                    csrf = (await res.json())["csrf"]
                    hdrs = {"Cookie": f"rb_session={cookie}", "X-RetroBoot-CSRF": csrf}

                    # /api/v1/session carries ui_theme
                    sres = await client.get("/api/v1/session")
                    sdata = await sres.json()
                    self.assertEqual(sdata["ui_theme"], "win98")

                    # /assets/win98/* served & path traversal blocked
                    mres = await client.get("/assets/win98/manifest.json")
                    self.assertEqual(mres.status, 200)
                    self.assertEqual((await mres.json())["build"], "7.0.0")
                    bad = await client.get("/assets/win98/../../etc/passwd")
                    self.assertEqual(bad.status, 404)

                    # send-cad returns 409 when guest not running, 200 {"ok": true} when running winpc
                    cad_off = await client.post("/api/v1/guest/send-cad", headers=hdrs, json={})
                    self.assertEqual(cad_off.status, 409)

                    app.supervisor.state = "running"
                    app.supervisor.machine = m
                    app.supervisor.qmp = FakeQmp()
                    app.supervisor.qmp_ok = True
                    cad_on = await client.post("/api/v1/guest/send-cad", headers=hdrs, json={})
                    self.assertEqual(cad_on.status, 200)
                    self.assertEqual(await cad_on.json(), {"ok": True, "action": "send-cad"})
                    self.assertEqual(app.supervisor.qmp.calls, [("send_key", ("ctrl", "alt", "delete"))])

                    # copyright_accepted validation on /api/v1/machines/import
                    bad_imp = await client.post("/api/v1/machines/import", headers=hdrs,
                                                json={"source": "catalog", "id": "w98", "copyright_accepted": "yes"})
                    self.assertEqual(bad_imp.status, 422)

                    # ram_mb alias works on PATCH /api/v1/machines/{id}/settings
                    pres = await client.patch(f"/api/v1/machines/{m.id}/settings", headers=hdrs, json={"ram_mb": 256})
                    self.assertEqual(pres.status, 200)
                    self.assertEqual((await pres.json())["settings"]["winpc_ram_mb"], 256)

                    # blank_kinds includes winpc
                    mres = await client.get("/api/v1/machines", headers=hdrs)
                    kinds = {k["family"]: k for k in (await mres.json())["blank_kinds"]}
                    self.assertIn(WINPC, kinds)
                    self.assertEqual({c["value"] for c in kinds[WINPC]["guest_os_choices"]},
                                     {"win98", "win95", "win311"})
                finally:
                    await client.close()

        asyncio.run(run())

    def test_catalog_archive_supports_windowspc(self):
        ca_path = Path(__file__).resolve().parents[2] / "guest/build/catalog_archive.py"
        spec = importlib.util.spec_from_file_location("catalog_archive", ca_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        td, root = helpers.scratch()
        with td:
            mdir = root / "win98-src"
            mdir.mkdir()
            (mdir / "config.json").write_text(json.dumps({
                "name": "Windows 98 SE",
                "machineFamily": "windowsPC",
                "guestOS": "win98",
                "ramMB": 128,
            }))
            (mdir / "disk.img").write_bytes(b"\xeb\x3c\x90" + b"\x00" * 1021)
            out_tar = root / "win98-test.tar.gz"
            with mock.patch.object(sys, "argv", ["catalog_archive.py", str(mdir), str(out_tar)]):
                rc = mod.main()
            self.assertEqual(rc, 0)
            self.assertTrue(out_tar.is_file())
            self.assertTrue(out_tar.with_name(out_tar.name + ".sha256").is_file())

    def test_winpc_ui_and_supervisor_labels_no_mac_leaks(self):
        from retroboot.panel.controller import (
            ConfirmForce, ConfirmRestore, ForceRebootAlert, JobScreen, NeedsCD,
            StartFromCD, StartInstaller, StartupDisk, Unresponsive,
        )
        from retroboot.supervisor import needs_cd_parts, needs_cd_text

        lead, detail = needs_cd_parts("Blank PC", blank=True, winpc=True)
        self.assertIn("Windows", lead)
        self.assertIn("Windows", detail)
        self.assertNotIn("Mac OS", lead + detail)
        self.assertNotIn("Mac OS", needs_cd_text("Blank PC", blank=False, winpc=True))

        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root)
                paths = Paths(root)
                paths.ensure()
                m = _make_win_machine(root, "w98", "win98", bootable=False, size_mb=16)
                _make_win_machine(root, "w95", "win95", bootable=True, size_mb=16)
                cfg = Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False)
                app = Hostd(cfg)
                app.store.load()
                app.presenter.connected.set()
                app.presenter.try_request = mock.AsyncMock(return_value={})
                app.archives.list = mock.AsyncMock(return_value=[])
                app.network.primary_address = mock.AsyncMock(return_value=None)
                app.cups.list_printers = mock.AsyncMock(return_value=[])
                app.catalogs.fetch_all = mock.AsyncMock(return_value=([], {}))
                app.loop = asyncio.get_running_loop()
                app.settings.set_desired_and_applied({"machine.active": "w98"}, app.validation_context())

                app.supervisor.machine = m
                app.supervisor.state = "running"

                disk_scr = StartupDisk(app.panel, back=app.panel.show_recovery)
                disk_scr.selected = "w98"
                disk_txt = json.dumps(disk_scr.doc())
                self.assertIn("Use This PC", disk_txt)
                self.assertNotIn("Use This Mac", disk_txt)

                cd_scr = StartFromCD(app.panel, "w98", disk_scr)
                cd_scr.drives = [{"device": "/dev/sr0"}]
                cd_txt = json.dumps(cd_scr.doc())
                self.assertIn("Windows", cd_txt)
                self.assertNotIn("Mac OS", cd_txt)

                for scr in (
                    ForceRebootAlert(app.panel),
                    Unresponsive(app.panel, "Guest stopped answering."),
                    ConfirmForce(app.panel, "restart", back=None),
                    NeedsCD(app.panel, "Blank PC", blank=True),
                    ConfirmRestore(app.panel, "w98", "cp1", back=None),
                    StartInstaller(app.panel),
                    JobScreen(app.panel, mock.MagicMock(progress=0.5, message="Working", cancellable=False,
                                                      done=asyncio.Event()), "Starting Windows", None, True),
                ):
                    doc_txt = json.dumps(scr.doc())
                    self.assertNotIn("Mac OS", doc_txt, type(scr).__name__)

                fail = app.supervisor._clean_failure("host-poweroff", "not-ready")
                self.assertIn("Windows", fail.message)
                self.assertNotIn("Mac OS", fail.message)

                # Phase 1B: show_scene sets classic_guest=False for winpc and True for classic Mac
                from retroboot.panel.controller import DisplaySound, PowerAlert, Printers, RetroBootWindow
                await app.show_scene("guest")
                self.assertFalse(app.scene["classic_guest"])
                self.assertNotIn("absolute_pointer", app.scene)  # default True

                helpers.make_machine(root, "classic-mac")
                mac_classic = app.machines.get("classic-mac")
                app.supervisor.machine = mac_classic
                await app.show_scene("guest")
                self.assertTrue(app.scene["classic_guest"])
                app.supervisor.machine = m

                # Phase 1B: RetroBootWindow, PowerAlert, Printers, DisplaySound Win98 UI polish
                app.supervisor.timeline = lambda: [{"event": "finder_detected", "t": 4.0}]
                win_scr = RetroBootWindow(app.panel)
                win_doc = json.dumps(win_scr.doc())
                self.assertNotIn("Windows started", win_doc)
                self.assertNotIn("Finder", win_doc)
                self.assertIn('"winpc"', win_doc)

                pa_doc = json.dumps(PowerAlert(app.panel).doc())
                self.assertIn("Windows shuts down cleanly first.", pa_doc)
                self.assertNotIn("Mac OS", pa_doc)

                pr_doc = json.dumps(Printers(app.panel).doc())
                self.assertIn("RetroBoot Print to PDF", pr_doc)
                self.assertIn("Enable printing", pr_doc)
                self.assertIn("Use Printer", pr_doc)
                self.assertIn("10.0.2.2:9100", pr_doc)
                self.assertNotIn("Color LaserWriter", pr_doc)
                self.assertNotIn("Enable Mac printing", pr_doc)

                ds_doc = json.dumps(DisplaySound(app.panel).doc())
                self.assertNotIn("ATI Radeon", ds_doc)

        asyncio.run(run())

    def test_adopt_running_pc_preserves_video_battery_and_resize_protocol(self):
        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root, features=["rb-display-1"])
                app = Hostd(Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False))
                app.paths.ensure()
                app.store.load()
                sup = app.supervisor
                for profile, mode, gl, card in (("win311", "auto", True, "cirrus"),
                                                ("win95", "off", False, "std"),
                                                ("win98", "auto", False, "voodoo2"),
                                                ("win98", "on", True, "voodoo2")):
                    with self.subTest(profile=profile, mode=mode):
                        m = _make_win_machine(root, profile, profile, size_mb=16, settings={"winpc_3d": mode})
                        app.settings.set_desired_and_applied({"machine.active": m.id}, app.validation_context())
                        opts = LaunchOptions(display_backend="retroboot", power_socket=app.paths.run / "power.sock",
                                             winpc_gl=gl)
                        argv = build_argv(m, schema.defaults(), app.paths, None, opts)
                        app.paths.argv_json.write_text(json.dumps({"session": "s1", "argv": argv}))
                        sup.machine = m
                        sup.state = "running"
                        sup._adopt_hardware("s1")
                        self.assertEqual(sup.family, WINPC)
                        self.assertEqual(sup.boot_speed, "realtime")
                        self.assertEqual(app.battery.session_pmu, "s1")
                        # Editing 3D after startup must not relabel the running card.
                        m.update_meta(settings={"winpc_3d": "off" if card == "voodoo2" else "on"})
                        status = app.graphics.public()
                        self.assertEqual(status["running"], card)
                        self.assertEqual(status["card"], card)
                        self.assertEqual(status["voodoo2_enabled"], card == "voodoo2")
                        self.assertEqual(status["voodoo2_gl"], gl and card == "voodoo2")
                        sup.qmp = mock.AsyncMock()
                        if profile == "win95":
                            m.update_meta(source={"type": "catalog", "template_id": "win-95-base-v1"})
                        self.assertEqual(await sup._nudge_host_resize(1024, 768), profile == "win98")
                        if profile == "win98":
                            sup.qmp.execute.assert_awaited_once_with("qom-set", {
                                "path": "/machine/peripheral/rbdisp", "property": "host-resize-request",
                                "value": "1024x768"})
                        else:
                            sup.qmp.execute.assert_not_awaited()

        asyncio.run(run())

    def test_windows_display_controls_and_observed_game_resolution(self):
        from retroboot.panel.controller import DisplaySound

        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root, features=["rb-display-1"])
                app = Hostd(Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False))
                app.paths.ensure()
                app.store.load()
                app.loop = asyncio.get_running_loop()
                app.presenter.display = {"mode": [1920, 1080, 60]}
                for profile, template, catalog, can_request in (
                    ("win311", "win-311-deluxe-v1", "internet", False),
                    ("win95", "win-95-base-v1", "lab", False),
                    ("win95", "win-95-deluxe-v1", "internet", False),
                    ("win98", "win-98-deluxe-v2", "internet", False),
                    ("win98", "win-98-base-v2", "internet", True),
                    ("win98", "win-98-deluxe-v3", "lab", True),
                    ("win95", "win-95-base-v1", "custom-test", True),
                ):
                    with self.subTest(template=template, catalog=catalog):
                        m = _make_win_machine(root, template, profile, size_mb=16)
                        m.update_meta(source={"type": "catalog", "catalog": catalog, "template_id": template})
                        app.settings.set_desired_and_applied(
                            {"machine.active": m.id, "display.guest_size": "1024x768"}, app.validation_context())
                        app.supervisor.machine = m
                        app.supervisor.state = "running"
                        await app.supervisor.on_presenter_event({"event": "guest_surface", "size": [640, 480]})
                        display = (await app.status())["display"]
                        self.assertEqual(display["guest_size"], [640, 480])
                        self.assertEqual(display["target_size"], [1024, 768] if can_request else None)
                        ctx = app.validation_context()
                        defs = {d["key"]: d for d in schema.describe(ctx)}
                        self.assertEqual(defs["display.guest_size"]["available"], can_request)
                        self.assertEqual(defs["display.winpc_3d"]["available"], profile != "win311")
                        self.assertNotIn("audio.startup_chime", defs)
                        doc = json.dumps(DisplaySound(app.panel).doc(), ensure_ascii=False)
                        self.assertEqual("display.guest_size" in doc, can_request)
                        self.assertIn("640 × 480", doc)
                        self.assertIn("display.scaling", doc)
                        self.assertIn("display.pixel_scale", doc)
                        if not can_request:
                            self.assertIn(defs["display.guest_size"]["unavailable_reason"], doc)
                        sound = json.dumps(DisplaySound(app.panel, page="sound").doc())
                        self.assertNotIn("audio.startup_chime", sound)
                        self.assertIn("audio.output", sound)
                        self.assertEqual(app.settings.applied["display.guest_size"], "1024x768")
                        app.supervisor.state = "stopped"
                        self.assertIsNone((await app.status())["display"]["guest_size"])

        asyncio.run(run())

    def test_winpc_guest_sizes_follow_desktop_driver_limits(self):
        from retroboot import display

        for mode, scale, size, target in (
                ((3840, 2160), "1", "auto", (1920, 1080)),
                ((3840, 2160), "1", "3840x2160", (1920, 1080)),
                ((3840, 2160), "auto", "auto", (960, 540)),
                ((2160, 3840), "1", "auto", (1080, 1920)),
                ((1080, 1920), "auto", "auto", (1080, 1920)),
                ((768, 1024), "1", "800x600", (800, 600)),
                ((768, 1024), "1", "1024x768", (768, 1024)),
                ((480, 800), "1", "auto", (640, 800)),
                ((2560, 1600), "1", "auto", (2560, 1600)),
                ((3200, 1800), "1", "auto", (1600, 900))):
            with self.subTest(mode=mode, scale=scale, size=size):
                self.assertEqual(display.guest_geometry({"mode": mode}, size, scale, WINPC), target)
        self.assertIn("Windows", display.unavailable_reason(3840, 2160, 1, WINPC))
        self.assertEqual(display.guest_geometry({"mode": [3840, 2160]}, "auto", "1"), (3840, 2160))

    def test_irq_poll_requires_win98_and_package_support(self):
        td, root = helpers.scratch()
        with td:
            paths = Paths(root)
            paths.ensure()
            for profile in ("win311", "win95", "win98"):
                machine = _make_win_machine(root, profile, profile, size_mb=16)
                for enabled in (False, True):
                    _make_x86_pkg(root, features=["x86-irq-poll-1"] if enabled else [])
                    argv = build_argv(machine, schema.defaults(), paths, {"mode": [800, 600]}, LaunchOptions())
                    cpu = argv[argv.index("-cpu") + 1]
                    model, _ = winpc.resolve_cpu(machine)
                    extra = ",x-rb-irq-poll=on" if enabled and profile == "win98" else ""
                    self.assertEqual(cpu, model + extra)

    def test_wheel_requires_package_support_and_keeps_native_mouse(self):
        td, root = helpers.scratch()
        with td:
            paths = Paths(root)
            paths.ensure()
            for profile in ("win311", "win95", "win98"):
                machine = _make_win_machine(root, profile, profile, size_mb=16)
                for enabled in (False, True):
                    _make_x86_pkg(root, features=["rb-wheel-1"] if enabled else [])
                    argv = build_argv(machine, schema.defaults(), paths, {"mode": [800, 600]}, LaunchOptions())
                    self.assertEqual(argv.count("rb-wheel"), int(enabled))
                    self.assertEqual("usb-tablet" in argv, profile == "win98")
                    self.assertNotIn("vmmouse", argv)

    def test_win311_pending_restart_and_legacy_disk(self):
        from retroboot.settings import SettingsService, SettingsStore
        td, root = helpers.scratch()
        key = "display.win311_size"
        with td:
            def reload_settings():
                store = SettingsStore(root / "settings.json", root / "known-good.json")
                store.load()
                return SettingsService(store)

            service = reload_settings()
            legacy = schema.ValidationContext(display_family="winpc", check_capabilities=True)
            self.assertNotIn(key, [d["key"] for d in schema.describe(legacy)])
            with self.assertRaises(schema.ValidationError):
                service.patch(service.revision, {key: "1920x1080"}, legacy)
            ctx = schema.ValidationContext(display_family="winpc", win311_native=True)
            service.patch(service.revision, {key: "1920x1080"}, ctx)
            service = reload_settings()
            self.assertEqual(service.applied[key], "auto")
            self.assertEqual(service.pending_by_policy()[schema.GUEST_RESTART], [key])
            service.mark_applied([key])
            self.assertEqual(reload_settings().applied[key], "1920x1080")

    def test_win311_pixel_size_restart_policy(self):
        from retroboot.settings import SettingsService, SettingsStore
        td, root = helpers.scratch()
        key = "display.pixel_scale"
        with td:
            store = SettingsStore(root / "settings.json", root / "known-good.json")
            store.load()
            service = SettingsService(store)
            ctx = schema.ValidationContext(display_family="winpc", display_mode=(3840, 2160),
                                           win311_native=True, values=service.desired)
            service.patch(service.revision, {key: "1"}, ctx)
            defs = {d["key"]: d for d in schema.describe(ctx)}
            self.assertEqual(defs[key]["apply"], schema.GUEST_RESTART)
            self.assertEqual(service.snapshot(ctx)["pending_by_policy"][schema.GUEST_RESTART], [key])
            self.assertEqual(service.pending_by_policy()[schema.LIVE], [key])  # Win9x or legacy Win16
            choices = {c["value"]: c for c in schema.pixel_scale_choices(ctx)}
            self.assertIn("960 × 540", choices["auto"]["label"])
            self.assertFalse(choices["1"].get("disabled"))
            service.patch(service.revision, {"display.win311_size": "800x600"}, ctx)
            self.assertEqual(service.pending_by_policy(win311_native=True)[schema.LIVE], [key])

    def test_win311_panel_and_web_restart_match_display(self):
        from retroboot.panel.controller import DisplaySound

        async def run():
            td, root = helpers.scratch()
            with td:
                _make_x86_pkg(root, features=["rb-display-1"])
                app = Hostd(Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False))
                app.paths.ensure()
                app.store.load()
                app.loop = asyncio.get_running_loop()
                app.presenter.display = {"mode": [3840, 2160, 60]}
                m = _make_win_machine(root, "vbe", "win311", size_mb=16)
                m.update_meta(template=dict(m.meta["template"], win311Display="rb-vbe-1"))
                app.settings.set_desired_and_applied({"machine.active": m.id}, app.validation_context())
                app.supervisor.machine = m
                app.supervisor.state = "running"
                await app.supervisor.on_presenter_event({"event": "guest_surface", "size": [960, 540]})
                key = "display.pixel_scale"
                panel = DisplaySound(app.panel)
                panel.values[key] = "2"
                doc = panel.doc()
                self.assertIn("Next start 1920 × 1080", json.dumps(doc, ensure_ascii=False))
                self.assertFalse(next(b for b in _buttons(doc) if b.get("id") == "restart").get("disabled"))
                ctx = app.validation_context()
                self.assertTrue(ctx.win311_native)
                app.settings.patch(app.settings.revision, {key: "2"}, ctx)
                result = await app.apply_engine.apply(app.settings.revision, restart=False, job=None)
                self.assertEqual(result["pending_restart"], [key])
                self.assertEqual(app.apply_engine.display_config()["guest_size"], [960, 540])
                display = (await app.status())["display"]
                self.assertEqual(display["guest_size"], [960, 540])
                self.assertEqual(display["target_size"], [1920, 1080])
                app.supervisor.state = "stopped"
                self.assertEqual(await app.apply_engine.apply_pending_restart("test"), [key])
                self.assertEqual(app.apply_engine.pushed_display["pixel_scale"], 2)
                self.assertEqual(app.apply_engine.pushed_display["guest_size"], [1920, 1080])
                self.assertEqual(winpc.boot_311(m, app.presenter.display, app.settings.applied), (1920, 1080))
                app.settings.set_desired_and_applied({"display.win311_size": "800x600"}, app.validation_context())
                app.supervisor.state = "running"
                app.settings.patch(app.settings.revision, {key: "3"}, app.validation_context())
                result = await app.apply_engine.apply(app.settings.revision, restart=False, job=None)
                self.assertEqual(result["pending_restart"], [])
                self.assertEqual(app.apply_engine.pushed_display["pixel_scale"], 3)
                self.assertEqual(app.apply_engine.pushed_display["guest_size"], [800, 600])

        asyncio.run(run())

    def test_win311_boot_only_driver(self):
        from retroboot import catalog, display
        from retroboot.apply import ApplyEngine
        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root, features=["rb-display-1"])
            paths = Paths(root)
            paths.ensure()
            m = _make_win_machine(root, "vbe", "win311", size_mb=256)
            config = dict(m.meta["template"], win311Display="rb-vbe-1")
            for bad in (dict(config, guestOS="win95"), dict(config, win311Display=True)):
                with self.assertRaises(catalog.ImportError_):
                    catalog.sanitize_template_config(json.dumps(bad).encode())
            self.assertFalse(winpc.native_311(m))
            m.meta["template"] = catalog.sanitize_template_config(json.dumps(config).encode())
            self.assertTrue(winpc.native_311(m))
            self.assertEqual(winpc.resolve_3d(m)["card"], "std")
            settings = schema.defaults()
            mode = {"mode": [3840, 2160]}
            app = SimpleNamespace(settings=SimpleNamespace(applied=settings),
                                  supervisor=SimpleNamespace(active_machine=lambda: m),
                                  presenter=SimpleNamespace(display=mode))
            ctx = schema.ValidationContext(display_family="winpc", win311_native=True, values=settings)
            defs = {d["key"]: d for d in schema.describe(ctx)}
            key = "display.win311_size"
            self.assertNotIn("display.guest_size", defs)
            self.assertEqual(defs[key]["apply"], schema.GUEST_RESTART)
            for choice in display.WIN311_SIZES:
                settings.update(schema.validate_changes(settings, {key: choice}, ctx))
                w, h = (960, 540) if choice == "auto" else schema.parse_size(choice)
                argv = build_argv(m, settings, paths, mode, LaunchOptions())
                self.assertIn("VGA.vgamem_mb=32", argv)
                self.assertIn(f"rb-display,id=rbdisp,width={w},height={h}", argv)
                cfg = ApplyEngine(app).display_config()
                self.assertTrue(cfg["win311_boot"])
                self.assertEqual(cfg["guest_size"], [w, h])
            with self.assertRaises(schema.ValidationError):
                schema.validate_changes(settings, {key: "1921x1080"}, ctx)
            settings[key] = "auto"
            m.set_state(win311_pending=[960, 540])
            self.assertIn("rb-display,id=rbdisp,width=640,height=480",
                          build_argv(m, settings, paths, mode, LaunchOptions()))
            self.assertEqual(winpc.boot_311(m, {"mode": [1366, 768]}, settings), (1360, 768))
            self.assertEqual(winpc.boot_311(m, {"mode": [1000, 731]}, settings), (1000, 731))
            m.set_state(win311_pending=None)
            self.assertEqual(winpc.boot_311(m, {"mode": [7680, 4320]}, settings), (960, 540))
            for scale, size in (("1", (3840, 2160)), ("2", (1920, 1080)), ("3", (1280, 720)), ("4", (960, 540))):
                settings["display.pixel_scale"] = scale
                self.assertEqual(winpc.boot_311(m, mode, settings), size)
                self.assertEqual(ApplyEngine(app).display_config()["guest_size"], list(size))
            settings["display.pixel_scale"] = "2"
            self.assertEqual(winpc.boot_311(m, {"mode": [1080, 1920]}, settings), (1080, 1920))
            self.assertEqual(winpc.boot_311(m, {"mode": [1920, 1080]}, settings), (960, 540))
            settings[key] = "800x600"
            self.assertEqual(winpc.boot_311(m, mode, settings), (800, 600))

    def test_winpc_vgamem_and_rb_display_device(self):
        td, root = helpers.scratch()
        with td:
            _make_x86_pkg(root, features=["rb-display-1"])
            paths = Paths(root)
            paths.ensure()
            m98 = _make_win_machine(root, "w98d", "win98", size_mb=256)
            m311 = _make_win_machine(root, "w311d", "win311", size_mb=256)
            settings = {**schema.defaults(), "display.guest_size": "1280x720"}

            argv98 = build_argv(m98, settings, paths, {"mode": [1920, 1080]}, LaunchOptions())
            self.assertIn("VGA.vgamem_mb=32", argv98)
            self.assertIn("rb-display,id=rbdisp,width=1280,height=720", argv98)

            # Auto geometry uses presenter display mode
            argv_auto = build_argv(m98, schema.defaults(), paths, {"mode": [1920, 1080]}, LaunchOptions())
            self.assertIn("rb-display,id=rbdisp,width=960,height=540", argv_auto)

            # Saved 1x from a smaller monitor must also be safe on cold boot.
            saved = {**schema.defaults(), "display.pixel_scale": "1"}
            argv_4k = build_argv(m98, saved, paths, {"mode": [3840, 2160]}, LaunchOptions())
            self.assertIn("rb-display,id=rbdisp,width=1920,height=1080", argv_4k)

            # win311 does not attach rb-display
            argv311 = build_argv(m311, settings, paths, {"mode": [1920, 1080]}, LaunchOptions())
            self.assertFalse(any("rb-display" in a for a in argv311))

            # Absent rb-display-1 feature omits -device rb-display
            _make_x86_pkg(root, features=[])
            argv_nofeat = build_argv(m98, settings, paths, {"mode": [1920, 1080]}, LaunchOptions())
            self.assertFalse(any("rb-display" in a for a in argv_nofeat))


if __name__ == "__main__":
    unittest.main()
