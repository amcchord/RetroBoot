"""RetroBoot 4.0 unified OOBE, Live Installer hooks, and Power Mac G5 / Radeon ROM wizard tests."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import helpers
from retroboot import catalogs, platform, schema
from retroboot.jobs import JobManager
from retroboot.panel.controller import (
    CatalogList,
    DisplaySound,
    MacOptions,
    NewBlankDisk,
    Panel,
    SetupWelcome,
    StartupDisk,
    TimeZone,
)
from retroboot.panel.g5_oobe import (
    G5HardwareGraphicsScreen,
    RomDownloadScreen,
    UsbRomPickerScreen,
    g5_wizard_eligible,
    is_osx_tiger,
    is_osx_tiger_or_panther,
)
from retroboot.panel.installer import InstallerState, install_job
from retroboot.panel.oobe import ChooseSystemScreen, OobeWelcome, g5_supported, pippin_supported
from retroboot.panel.pippin_oobe import PippinWelcomeScreen
from retroboot.panel.picker import ChooseMacs, Choice, Picker


def _flatten_items(doc: dict) -> list[dict]:
    out: list[dict] = []

    def walk(nodes):
        for n in nodes or []:
            if not isinstance(n, dict):
                continue
            out.append(n)
            for k in ("items", "options", "children", "columns"):
                if isinstance(n.get(k), list):
                    walk(n[k])

    walk(doc.get("items"))
    return out


def _buttons(doc: dict) -> list[dict]:
    out: list[dict] = []
    for node in _flatten_items(doc):
        if node.get("type") == "buttons":
            for b in node.get("items") or []:
                if isinstance(b, dict):
                    out.append(b)
    return out


class FakeSettings:
    def __init__(self, initial=None):
        self.desired = dict(schema.defaults())
        self.desired.update({
            "machine.active": "os921",
            "system.timezone": "America/New_York",
            "display.host_mode": "1280x720@60",
            "display.pixel_scale": "auto",
            "display.guest_size": "auto",
            "display.scaling": "fit",
            "display.graphics": "standard",
            "display.g5_graphics": "ati-radeon9800",
            "display.g5_gl_mode": "fast",
            "management.hostname": "retroboot",
            "audio.volume": 80,
            "input.swap_command_option": False,
            "catalog.urls": [],
            "machine.g5_cpus": 2,
            "machine.g5_ram_mb": 2048,
            "machine.osx_ram_mb": "auto",
            "machine.ram_mb": 512,
            "machine.cpu": "g4",
            "machine.boot_speed": "fast",
            "pippin.ram_mb": 13,
            "pippin.video_out": "ntsc",
            "pippin.boot_mode": "chooser",
            "input.gamepad_mode": "arrows",
            "input.pippin_stick_mode": "bothTrackball",
            "input.pippin_keyboard_mode": True,
        })
        if initial:
            self.desired.update(initial)
        self.applied = dict(self.desired)

    def patch(self, changes: dict, origin: str = "panel") -> dict:
        self.desired.update(changes)
        self.applied.update(changes)
        return {"changed": sorted(changes)}

    def apply(self, origin: str = "panel") -> dict:
        self.applied.update(self.desired)
        return {"applied": True}

    def pending_by_policy(self, *, win311_native=False) -> dict:
        return {schema.LIVE: set(), schema.GUEST_RESTART: set(), schema.HOST_REBOOT: set()}


class FakeRomStore:
    def __init__(self, present=None):
        self.present: dict[str, dict] = dict(present or {})

    def available(self, kind: str) -> bool:
        return kind in self.present

    def find(self, kind: str):
        return self.present.get(kind)

    def import_file(self, path: str, kind: str | None = None):
        k = kind or "ati-radeon-9800"
        info = {"kind": k, "sha256": "a" * 64, "size_bytes": 131072, "path": str(path)}
        self.present[k] = info
        return info


class FakeMachines:
    def __init__(self, items=None):
        self._items = {m.id: m for m in (items or [])}

    def list(self):
        return list(self._items.values())

    def get(self, mid: str):
        return self._items.get(mid)


class FakePresenter:
    def __init__(self):
        self.docs: list[dict] = []
        self.status = {"gamepads": []}
        self.gamepads = []
        self.display = {"mode": [1280, 720, 60]}

    async def try_request(self, method: str, **kwargs):
        if method == "ui_show" and "doc" in kwargs:
            self.docs.append(kwargs["doc"])


def make_fake_app(
    *,
    arch: str = "x86_64",
    board: str = "",
    is_zero2w: bool = False,
    families: set[str] | None = None,
    machines=None,
    roms_present=None,
    mode: str = "normal",
    gl_ok: bool = True,
):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if families is None:
        families = {"quadra800"} if is_zero2w else {"powermac", "powermac-g5", "quadra800", "pippin"}
    plat = platform.Platform(
        family="raspberrypi" if board else "pc",
        board=board,
        machine="aarch64" if board else arch,
        ram_mb=512 if is_zero2w else 8192,
    )
    app = SimpleNamespace()
    app.loop = loop
    app.mode = mode
    app.first_boot = True
    app.platform = plat
    app.jobs = JobManager()
    app.settings = FakeSettings()
    app.machines = FakeMachines(machines)
    app.roms = FakeRomStore(roms_present)
    app.presenter = FakePresenter()
    app.supervisor = SimpleNamespace(
        active=False,
        paused=False,
        content_seen=False,
        state="stopped",
        responsive=True,
        failure=None,
        machine=None,
        timeline=lambda: [],
        active_machine=lambda: app.machines.get(app.settings.applied.get("machine.active")) or next(iter(app.machines.list()), None),
    )
    app.scenes = []

    async def show_scene(scene, **kwargs):
        app.scenes.append((scene, kwargs))

    app.show_scene = show_scene
    app.capabilities = lambda: {
        "wifi": False,
        "bluetooth": True,
        "audio": True,
        "ati_radeon": True,
        "display_modes": True,
        "checkpoints": True,
    }
    app.wifi = SimpleNamespace(capable=lambda: False, status=lambda: {"available": False, "state": "unavailable"})
    app.bluetooth = SimpleNamespace(
        capable=lambda: True,
        enabled=lambda: True,
        offer_enabled=lambda: True,
        listeners=[],
        scan=lambda *a: None,
        stop_scan=lambda *a: None,
        public=lambda *a: {
            "available": True,
            "powered": True,
            "state": "on",
            "scanning": False,
            "devices": [],
            "gamepads": [],
            "pairing": None,
            "assistant": {"active": False},
        },
        status=lambda: {"available": True, "powered": True, "state": "on", "devices": []},
        start_discovery=lambda: None,
        stop_discovery=lambda: None,
    )
    app.network = SimpleNamespace(
        interfaces=lambda: [{"name": "eth0", "ip": "192.168.1.40"}],
        public=lambda: {"online": True, "addresses": [{"ip": "192.168.1.40"}]},
        all_addresses=lambda: asyncio.sleep(0, result=["192.168.1.40"]),
    )
    app.rpi_display = SimpleNamespace(enabled=False, available=False, public=lambda: {"available": False, "profile": "auto"})
    app.remove_blocked = lambda mid: None
    app.display_mode = lambda: (1280, 720)
    app.host_modes = lambda: ["1920x1080@60", "1280x720@60"]
    app.updates = SimpleNamespace(public=lambda: {"available": False, "state": "idle", "current": "6.0.2", "latest": "6.0.2"})
    app.lab_auth = None
    app.catalog = SimpleNamespace(url="")

    async def _empty_archives():
        return []

    app.archives = SimpleNamespace(list=_empty_archives, known={})
    app.display = SimpleNamespace(
        modes=lambda: [[1920, 1080, 60], [1280, 720, 60]],
        host_mode=lambda: (1280, 720, 60),
        ati_screen=lambda *a: [1024, 768],
    )
    app.audio = SimpleNamespace(public=lambda: {"outputs": []})
    app.speakers = None
    app.machine_settings = lambda mid: {}
    app.validation_context = lambda: None
    app.graphics = SimpleNamespace(
        ui_context=lambda: {
            "available": True,
            "capable": True,
            "requested": app.settings.desired.get("display.graphics", "standard"),
            "effective": app.settings.desired.get("display.graphics", "standard"),
            "guest_software": "present",
            "host_gl": {"ok": gl_ok, "checked": True, "renderer": "AMD Radeon 890M"},
            "g5": app.graphics_state()["g5"],
        }
    )

    async def change_and_apply(changes, origin="panel"):
        app.settings.patch(changes, origin=origin)
        return {"applied": True}

    app.apply_engine = SimpleNamespace(change_and_apply=change_and_apply)
    app.usb = SimpleNamespace(mounted=lambda: [], list_drives=lambda: [])
    app.media = SimpleNamespace(list=lambda: [])
    app.graphics_state = lambda: {
        "g5": {
            "emulator_present": "powermac-g5" in families,
            "hardware_ready": gl_ok,
            "renderer": "AMD Radeon 890M (radeonsi)" if gl_ok else "llvmpipe",
            "reason": None if gl_ok else "No hardware OpenGL render node",
        },
        "host_gl": {"ok": gl_ok, "renderer": "AMD Radeon 890M"},
    }
    app.available_families = lambda: set(families)
    async def _fetch_all():
        return ([], {})

    app.catalogs = SimpleNamespace(runnable=lambda: [], catalogs=lambda: [], fetch_all=_fetch_all, listing=lambda r: [], custom_clients=lambda *a: [])
    app.catalog_manager = SimpleNamespace(
        list_sync=lambda: [],
        refresh=lambda: None,
    )
    app.pippin_catalog = SimpleNamespace(
        list_catalog=lambda refresh=False: [],
        list_installed=lambda: [],
        list_usb_discs=lambda: [],
    )
    app.oobe_completed = False
    app.oobe_pending = lambda: app.first_boot

    def complete_oobe():
        app.oobe_completed = True
        app.first_boot = False

    app.complete_oobe = complete_oobe
    app.set_machine_family = lambda mid, fam, origin="panel": SimpleNamespace(id=mid, family=fam)
    app.roms_download_calls = []

    def roms_download_job(kind: str, copyright_accepted: bool = True, origin: str = "panel"):
        if not copyright_accepted:
            raise ValueError("copyright_accepted required")
        app.roms_download_calls.append(kind)

        async def _body(job):
            app.roms.present[kind] = {"kind": kind, "sha256": "b" * 64, "size_bytes": 131072}
            return {"kind": kind}

        return app.jobs.start("roms.download", _body)

    app.roms_download_job = roms_download_job

    def roms_import_file(path: str, kind: str | None = None, origin: str = "panel"):
        return app.roms.import_file(path, kind=kind)

    app.roms_import_file = roms_import_file
    app.import_calls = []

    def import_job(spec: dict, origin: str = "panel"):
        app.import_calls.append(dict(spec))

        async def _body(job):
            return {"machine": spec.get("id", "osx104")}

        return app.jobs.start("machines.import", _body)

    app.import_job = import_job
    app.lifecycle = SimpleNamespace(event=lambda *a, **kw: None)
    td, root = helpers.scratch()
    app._td = td
    app.paths = SimpleNamespace(
        root=root,
        run=root / "run",
        roms=root / "roms",
        logs=root / "logs",
        installer_dir=root / "installer",
        bluetooth_storage=root / "bt",
        qemu_m68k_package=root / "qemu-m68k",
        qemu_osx_package=root / "qemu-osx",
    )
    app.paths.run.mkdir(parents=True, exist_ok=True)
    app.paths.roms.mkdir(parents=True, exist_ok=True)
    app.paths.logs.mkdir(parents=True, exist_ok=True)
    app.network.nm_dir = root / "nm"
    return app


class TestUnifiedOobeFlow(unittest.IsolatedAsyncioTestCase):
    async def test_pc_host_only_oobe_welcome_timezone_choose_system(self):
        app = make_fake_app(arch="x86_64")
        try:
            panel = Panel(app)
            await panel.show_setup()
            self.assertIsInstance(panel.screen, OobeWelcome)
            self.assertEqual(panel.screen.doc()["id"], "oobe-welcome")

            await panel.screen.action("continue", {})
            self.assertIsInstance(panel.screen, TimeZone)

            # Confirm TimeZone finishes into ChooseSystemScreen on PC
            await panel.screen.change("search", "New York")
            await panel.screen.action("set", {"zone": "America/New_York"})
            self.assertIsInstance(panel.screen, ChooseSystemScreen)
            doc = panel.screen.doc()
            self.assertEqual(doc["id"], "oobe-choose-system")
            items = _flatten_items(doc)
            lst = next((x for x in items if x.get("type") == "list" and x.get("id") == "system"), None)
            self.assertIsNotNone(lst)
            vals = [opt["id"] for opt in lst["items"]]
            self.assertEqual(vals, ["mac", "winpc", "pippin"])

            await panel.screen.change("system", "pippin")
            await panel.screen.action("cancel", {})
            self.assertIsInstance(panel.screen, TimeZone)
            self.assertEqual(panel.screen.search, "New York")
            await panel.screen.action("set", {})
            self.assertEqual(panel.screen.selected, "pippin")
            await panel.screen.change("system", "mac")
            await panel.screen.action("usb", {})
            self.assertEqual(panel.screen.doc_id, "setup-usb")
            await panel.screen.action("cancel", {})
            self.assertIsInstance(panel.screen, ChooseSystemScreen)

            # Non-OOBE empty setup still opens SetupWelcome directly (preserves FirstTimeSetup/bluetooth/wifi tests)
            app.first_boot = False
            await panel.show_setup()
            self.assertIsInstance(panel.screen, SetupWelcome)
            self.assertEqual(panel.screen.doc()["id"], "setup-welcome")
        finally:
            app._td.cleanup()

    async def test_pi4_offers_pippin_and_zero2w_keeps_clean_68k_path(self):
        app_pi4 = make_fake_app(
            board="pi4",
            families={"powermac", "quadra800", "pippin"},
            is_zero2w=False,
        )
        try:
            self.assertTrue(pippin_supported(app_pi4)[0])
            self.assertFalse(g5_supported(app_pi4)[0])
            panel = Panel(app_pi4)
            await panel.show_rpi_oobe()
            self.assertIsInstance(panel.screen, OobeWelcome)
            scr = ChooseSystemScreen(panel)
            doc = scr.doc()
            all_text = " ".join(str(x.get("text", "")) for x in _flatten_items(doc))
            self.assertIn("x86_64", all_text)
            lst = next(x for x in _flatten_items(doc) if x.get("type") == "list" and x.get("id") == "system")
            vals = [o["id"] for o in lst["items"]]
            self.assertEqual(vals, ["mac", "winpc", "pippin"])
        finally:
            app_pi4._td.cleanup()

        app_zero = make_fake_app(
            board="zero2w",
            families={"quadra800"},
            is_zero2w=True,
        )
        try:
            pip_ok, pip_reason = pippin_supported(app_zero)
            g5_ok, g5_reason = g5_supported(app_zero)
            self.assertFalse(pip_ok)
            self.assertFalse(g5_ok)
            self.assertIn("Pi 4", pip_reason or "")
            self.assertIn("x86_64", g5_reason or "")

            panel_z = Panel(app_zero)
            scr_z = ChooseSystemScreen(panel_z)
            doc_z = scr_z.doc()
            txt_z = " ".join(str(x.get("text", "")) for x in _flatten_items(doc_z))
            self.assertIn("68k Classic Macs", txt_z)
            self.assertIn("Raspberry Pi 4", txt_z)
            # Selecting pippin on Zero 2 W refuses cleanly and keeps user on ChooseSystemScreen
            await panel_z.show(scr_z)
            await scr_z.action("continue", {"system": "pippin"})
            self.assertIsInstance(panel_z.screen, ChooseSystemScreen)
        finally:
            app_zero._td.cleanup()

    async def test_startup_disk_and_live_installer_setup_mac_or_pippin(self):
        app = make_fake_app(arch="x86_64", machines=[SimpleNamespace(
            id="os921", name="Mac OS 9.2.1", family="powermac",
            osx=False, quadra=False, needs_cd=lambda: False, running=False,
            system="Mac OS 9.2.1", cpu_label="PowerPC G4", family_label="PowerPC",
            meta={"guest_os": "macos-9.2.1"}, disk_bytes=32 * 1024**3, disk_used_bytes=2 * 1024**3,
        )])
        try:
            panel = Panel(app)
            sd = StartupDisk(panel, back=lambda: None)
            doc = sd.doc()
            self.assertTrue(any(b.get("label") == "Set Up a System…" for b in _buttons(doc)))
            await sd.action("setup-system", {})
            self.assertIsInstance(panel.screen, ChooseSystemScreen)

            # Live installer ChooseMacs button + Tiger G5 step + install seed oobe=True
            st = InstallerState()
            st.target = {"is_boot_medium": False, "path": "/dev/sda", "model": "MockDisk", "size_bytes": 64 * 10**9}
            st.erase_confirmed = True
            panel.list_disks = mock.AsyncMock(return_value=[st.target])
            panel.st = st
            app.install_state = st
            app.mode = "installer"
            app.panel = panel
            panel.board = "pc"
            picker = Picker(panel)
            picker.found["catalog"] = [
                Choice(
                    key="catalog:osx-104",
                    source="catalog",
                    kind="catalog",
                    name="Mac OS X 10.4.11 Tiger",
                    os_version="10.4.11",
                    size=20 * 10**9,
                    download=10**9,
                    machine_id="osx-104",
                    entry={"id": "osx-104", "name": "Mac OS X 10.4.11 Tiger", "osVersion": "10.4.11", "guest_os": "macosx-10.4"},
                ),
            ]
            picker.status["catalog"] = {"state": "ready"}
            picker.status["disc"] = {"state": "absent"}
            picker.status["usb"] = {"state": "absent"}
            picker.checked.add("catalog:osx-104")
            st.picker = picker
            cm = ChooseMacs(panel)
            cm_doc = cm.doc()
            self.assertTrue(any(b.get("id") == "host-only" and b.get("label") == "Install RetroBoot Only…" for b in _buttons(cm_doc)))

            with mock.patch("retroboot.panel.installer.InstallSettings") as fake_dc:
                fake_dc.side_effect = lambda p, picker: cm
                await cm.action("continue", {})
                self.assertIsInstance(panel.screen, G5HardwareGraphicsScreen)
                await panel.screen.action("continue", {"family": "powermac-g5", "g5_graphics": "ati-radeon9800"})
                self.assertIsInstance(panel.screen, RomDownloadScreen)
                await panel.screen.action("standard", {})
                self.assertEqual(st.plan[0]["family"], "powermac-g5")
                self.assertEqual(st.plan[0]["settings"]["g5_cpus"], 2)

                await cm.action("pippin-oobe", {})
                self.assertTrue(st.host_only)
                self.assertTrue(st.oobe_after_install)
                self.assertEqual(st.plan, [])

            async def fake_run_tool(*a, **kw):
                return (0, "done", [])

            with mock.patch("retroboot.panel.installer._run_tool", side_effect=fake_run_tool), \
                 mock.patch("retroboot.panel.installer.network_profiles", return_value=[]), \
                 mock.patch("retroboot.panel.installer.target_args", return_value=[]), \
                 mock.patch("retroboot.bluetooth.stored_pairings", return_value=0):
                job = install_job(app, st)
                await asyncio.wait_for(job.done.wait(), 2)
            seed_path = app.paths.run / "install-seed.json"
            seed = json.loads(seed_path.read_text())
            self.assertTrue(seed.get("oobe"))
        finally:
            app._td.cleanup()


class TestG5HardwareGraphicsWizard(unittest.IsolatedAsyncioTestCase):
    def test_eligibility(self):
        app_x86 = make_fake_app(arch="x86_64")
        app_arm = make_fake_app(board="pi5", families={"powermac", "quadra800", "pippin"})
        try:
            self.assertTrue(is_osx_tiger(guest_os="macosx-10.4"))
            self.assertFalse(is_osx_tiger(guest_os="macosx-10.3", name="Mac OS X 10.3.9 Panther · Period Edition"))
            self.assertTrue(is_osx_tiger_or_panther(guest_os="macosx-10.4"))
            self.assertTrue(is_osx_tiger_or_panther(name="Mac OS X 10.3.9 Panther"))
            self.assertFalse(is_osx_tiger_or_panther(guest_os="macos-9.2.2", name="Mac OS 9.2.2"))
            self.assertTrue(g5_wizard_eligible(app_x86, guest_os="macosx-10.4"))
            self.assertFalse(g5_wizard_eligible(app_x86, guest_os="macosx-10.3", name="Mac OS X 10.3.9 Panther · Period Edition"))
            self.assertFalse(g5_wizard_eligible(app_arm, guest_os="macosx-10.4"))
        finally:
            app_x86._td.cleanup()
            app_arm._td.cleanup()

    def test_g5_host_gl_status_ignores_active_68k_message(self):
        from retroboot.panel.g5_oobe import g5_host_gl_status

        app = make_fake_app(arch="x86_64")
        try:
            app.graphics_state = None
            app.graphics = SimpleNamespace(
                ui_context=lambda: {
                    "available": False,
                    "message": "3D acceleration needs a PowerPC Mac; this Mac is a 68k Mac.",
                    "host_gl": {"ok": True, "renderer": "AMD Radeon 890M"},
                }
            )
            st = g5_host_gl_status(app)
            self.assertTrue(st["hardware_ready"])
            self.assertNotIn("68k Mac", str(st.get("reason") or ""))
        finally:
            app._td.cleanup()

    async def test_g5_wizard_rom_download_checkbox_and_standard_fallback(self):
        app = make_fake_app(arch="x86_64")
        try:
            panel = Panel(app)
            chosen = []

            async def on_selected(fam, settings):
                chosen.append((fam, settings))

            wiz = G5HardwareGraphicsScreen(
                panel,
                "Mac OS X 10.4.11 Tiger",
                back=lambda: panel.show(wiz),
                on_selected=on_selected,
            )
            await panel.show(wiz)
            doc = wiz.doc()
            txt = " ".join(str(x.get("text", "")) for x in _flatten_items(doc))
            self.assertIn("PowerMac7,3", txt)

            # With Radeon 9800 selected and ROM missing, Continue opens RomDownloadScreen
            await wiz.action("continue", {"family": "powermac-g5", "g5_graphics": "ati-radeon9800"})
            self.assertIsInstance(panel.screen, RomDownloadScreen)
            rom_scr: RomDownloadScreen = panel.screen
            self.assertEqual(rom_scr.doc()["id"], "g5-rom-download")

            # Download disabled until Copyright checkbox confirmed
            dl_btn = next(b for b in _flatten_items(rom_scr.doc()) if b.get("id") == "download")
            self.assertTrue(dl_btn.get("disabled"))

            await rom_scr.action("download", {"copyright_accepted": False})
            self.assertEqual(app.roms_download_calls, [])

            await rom_scr.change("copyright_accepted", True)
            dl_btn2 = next(b for b in _flatten_items(rom_scr.doc()) if b.get("id") == "download")
            self.assertFalse(dl_btn2.get("disabled"))

            await rom_scr.action("download", {"copyright_accepted": True})
            await asyncio.sleep(0.05)
            self.assertEqual(app.roms_download_calls, ["ati-radeon-9800"])
            self.assertEqual(chosen[-1][0], "powermac-g5")
            self.assertEqual(chosen[-1][1]["g5_graphics"], "ati-radeon9800")

            # Also check USB picker & Standard Graphics fallback
            await rom_scr.action("usb", {})
            self.assertIsInstance(panel.screen, UsbRomPickerScreen)
            await panel.screen.action("cancel", {})
            self.assertIsInstance(panel.screen, RomDownloadScreen)
            await rom_scr.action("standard", {})
            self.assertEqual(chosen[-1][1]["g5_graphics"], "standard")
        finally:
            app._td.cleanup()

    async def test_catalog_list_and_installer_present_g5_step_for_tiger(self):
        app = make_fake_app(arch="x86_64", roms_present={"ati-radeon-9800": {"kind": "ati-radeon-9800"}})
        try:
            panel = Panel(app)
            cat = CatalogList(panel, back=lambda: panel.show(cat))
            tiger_entry = {
                "id": "mac-os-x-10-4-11-tiger-v1",
                "name": "Mac OS X 10.4.11 Tiger",
                "summary": "Mac OS X 10.4.11 Tiger for Power Mac.",
                "osVersion": "10.4.11",
                "guest_os": "macosx-10.4",
                "machineFamily": "powerMacOSX",
                "archiveURL": "https://example.org/tiger.tgz",
                "archiveBytes": 2 * 10**9,
                "sha256": "f" * 64,
                "diskBytes": 20 * 10**9,
                "download_bytes": 2 * 10**9,
                "disk_bytes": 20 * 10**9,
            }
            cat.items = [catalogs.Listed(source="internet", entry=tiger_entry)]
            cat.selected = "internet:mac-os-x-10-4-11-tiger-v1"
            await panel.show(cat)
            await cat.action("install", {"list": "internet:mac-os-x-10-4-11-tiger-v1"})
            self.assertIsInstance(panel.screen, G5HardwareGraphicsScreen)
            await panel.screen.action("continue", {"family": "powermac-g5", "g5_graphics": "ati-radeon9800"})
            self.assertEqual(len(app.import_calls), 1)
            self.assertEqual(app.import_calls[0].get("family"), "powermac-g5")
            self.assertEqual(app.import_calls[0]["settings"]["g5_cpus"], 2)

            # Mac OS X 10.3.9 Panther uses Standard Power Mac G4 setup directly (not G5)
            panther_entry = {
                "id": "mac-os-x-10-3-9-panther-period-v1",
                "name": "Mac OS X 10.3.9 Panther · Period Edition",
                "summary": "Mac OS X 10.3.9 Panther for Power Mac G4.",
                "osVersion": "10.3.9",
                "guestOS": "macosx-10.3",
                "machineFamily": "powerMacOSX",
                "archiveURL": "https://example.org/panther.tgz",
                "archiveBytes": 2 * 10**9,
                "sha256": "e" * 64,
                "diskBytes": 20 * 10**9,
                "download_bytes": 2 * 10**9,
                "disk_bytes": 20 * 10**9,
            }
            cat.items.append(catalogs.Listed(source="internet", entry=panther_entry))
            cat.selected = "internet:mac-os-x-10-3-9-panther-period-v1"
            await panel.show(cat)
            await cat.action("install", {"entry": "internet:mac-os-x-10-3-9-panther-period-v1"})
            self.assertNotIsInstance(panel.screen, G5HardwareGraphicsScreen)
            self.assertEqual(len(app.import_calls), 2)
            self.assertIsNone(app.import_calls[1].get("family"))
        finally:
            app._td.cleanup()

    async def test_catalog_list_includes_pippin_to_switch_from_os9_and_hides_on_zero2w(self):
        app = make_fake_app(board="pi4", families={"powermac", "quadra800", "pippin"}, is_zero2w=False)
        try:
            os9 = SimpleNamespace(
                id="os922", name="Mac OS 9.2.2", family="powermac",
                osx=False, quadra=False, pippin=False, meta={"os_version": "9.2.2"},
            )
            app.machines._items["os922"] = os9
            panel = Panel(app)
            cat = CatalogList(panel, back=lambda: panel.show(cat))
            os9_entry = {
                "id": "os922-full-v6",
                "name": "Mac OS 9.2.2 (v6)",
                "summary": "Clean Mac OS 9.2.2 desktop.",
                "osVersion": "9.2.2",
                "machineFamily": "powerMacClassic",
                "archiveURL": "https://example.org/os9.tgz",
                "archiveBytes": 5 * 10**8,
                "sha256": "a" * 64,
                "diskBytes": 2 * 10**9,
                "download_bytes": 5 * 10**8,
                "disk_bytes": 2 * 10**9,
            }
            cat.items = [catalogs.Listed(source="internet", entry=os9_entry, known=True)]
            cat.selected = "internet:os922-full-v6"
            await panel.show(cat)

            doc = cat.doc()
            rows = next(n for n in _flatten_items(doc) if n.get("id") == "entry")["items"]
            pip_row = next((r for r in rows if r["id"] == "__pippin_console__"), None)
            self.assertIsNotNone(pip_row)
            self.assertEqual(pip_row["label"], "Apple / Bandai Pippin")
            self.assertEqual(pip_row["icon"], "pippin")
            self.assertNotIn("Installed", pip_row["detail"])

            await cat.change("entry", "__pippin_console__")
            doc_sel = cat.doc()
            inst_btn = next(b for b in _flatten_items(doc_sel) if b.get("id") == "install")
            self.assertEqual(inst_btn.get("label"), "Set Up…")
            self.assertFalse(inst_btn.get("disabled"))

            await cat.action("install", {"entry": "__pippin_console__"})
            self.assertIsInstance(panel.screen, PippinWelcomeScreen)

            # Once a Pippin machine exists, detail marks it Installed
            app.machines._items["pippin0"] = SimpleNamespace(
                id="pippin0", name="Apple Pippin", family="pippin",
                osx=False, quadra=False, pippin=True, meta={},
            )
            await panel.show(cat)
            rows2 = next(n for n in _flatten_items(cat.doc()) if n.get("id") == "entry")["items"]
            pip_row2 = next(r for r in rows2 if r["id"] == "__pippin_console__")
            self.assertIn("Installed", pip_row2["detail"])
        finally:
            app._td.cleanup()

        app_zero = make_fake_app(board="zero2w", families={"quadra800"}, is_zero2w=True)
        try:
            panel_z = Panel(app_zero)
            cat_z = CatalogList(panel_z, back=lambda: None)
            cat_z.items = [catalogs.Listed(source="internet", entry=os9_entry)]
            cat_z.selected = "internet:os922-full-v6"
            await panel_z.show(cat_z)
            rows_z = next(n for n in _flatten_items(cat_z.doc()) if n.get("id") == "entry")["items"]
            self.assertFalse(any(r["id"] == "__pippin_console__" for r in rows_z))
        finally:
            app_zero._td.cleanup()

    async def test_mac_options_and_display_sound_expose_g5_controls(self):
        tiger = SimpleNamespace(
            id="osx104", name="Mac OS X 10.4 Tiger", family="powermac-g5",
            osx=True, quadra=False, needs_cd=lambda: False, running=False,
            system="Mac OS X 10.4.11", cpu_label="PowerPC 970FX (G5)", family_label="Power Mac G5",
            disk_bytes=32 * 1024**3, disk_used_bytes=5 * 1024**3,
            meta={"guest_os": "macosx-10.4", "g5_cpus": 2, "g5_ram_mb": 2048, "g5_graphics": "ati-radeon9800", "g5_gl_mode": "fast"},
        )
        app = make_fake_app(arch="x86_64", machines=[tiger])
        app.settings.desired["machine.active"] = "osx104"
        app.settings.applied["machine.active"] = "osx104"
        try:
            panel = Panel(app)
            sd = StartupDisk(panel, back=lambda: None)
            mo = MacOptions(panel, machine_id="osx104", disk=sd)
            doc = mo.doc()
            ids = {x.get("id") for x in _flatten_items(doc) if x.get("id")}
            self.assertTrue({"family", "g5_cpus", "g5_ram_mb", "g5_graphics", "g5_gl_mode", "download-rom"} <= ids)
            await panel.show(mo)
            await mo.action("download-rom", {"g5_graphics": "ati-radeon9800"})
            self.assertIsInstance(panel.screen, RomDownloadScreen)

            ds = DisplaySound(panel)
            ds_doc = ds.doc()
            ds_ids = {x.get("id") for x in _flatten_items(ds_doc) if x.get("id")}
            self.assertTrue({"display.g5_graphics", "display.g5_gl_mode", "g5-download-rom"} <= ds_ids)
        finally:
            app._td.cleanup()


class TestPanelIconsValid(unittest.TestCase):
    def test_new_panel_screens_use_valid_presenter_icon_names(self):
        gfx_c = Path(__file__).resolve().parents[2] / "presenter" / "ui" / "src" / "gfx.c"
        valid = {
            "mac", "disk", "cd", "folder", "network", "wifi", "web", "wrench", "stop",
            "caution", "note", "display", "sound", "power", "usb", "lock", "bluetooth",
            "startup", "update", "clock", "profiler", "printer", "chip", "monitor_page",
            "sound_page", "keyboard", "speaker_low", "speaker_high", "pippin", "powermac_g5", "winpc",
        }
        if gfx_c.exists():
            src = gfx_c.read_text()
            self.assertIn("mac", src)
        loop = asyncio.new_event_loop()
        try:
            async def check():
                app = make_fake_app(arch="x86_64")
                try:
                    panel = Panel(app)
                    for scr in (
                        OobeWelcome(panel),
                        ChooseSystemScreen(panel),
                        G5HardwareGraphicsScreen(panel, "Mac OS X 10.4", back=lambda: None, on_selected=lambda *a: None),
                        RomDownloadScreen(panel, kind="ati-radeon-9800", back=lambda: None),
                        RomDownloadScreen(panel, kind="quadra800", back=lambda: None),
                        RomDownloadScreen(panel, kind="mac-128k", back=lambda: None),
                        RomDownloadScreen(panel, kind="mac-512k", back=lambda: None),
                        RomDownloadScreen(panel, kind="mac-plus", back=lambda: None),
                        RomDownloadScreen(panel, kind="mac-se-fdhd", back=lambda: None),
                        RomDownloadScreen(panel, kind="mac-classic", back=lambda: None),
                        RomDownloadScreen(panel, kind="pmac-7500", back=lambda: None),
                        RomDownloadScreen(panel, kind="pmac-g3-beige", back=lambda: None),
                    ):
                        doc = scr.doc()
                        for item in _flatten_items(doc):
                            ic = item.get("icon")
                            if ic:
                                self.assertIn(ic, valid, f"Unknown RBUI icon {ic!r} in {type(scr).__name__}")
                    await asyncio.sleep(0.05)
                finally:
                    app._td.cleanup()

            loop.run_until_complete(check())
        finally:
            loop.close()

    def test_quadra_rom_download_screen(self):
        async def run():
            app = make_fake_app(arch="x86_64")
            try:
                panel = Panel(app)
                scr = RomDownloadScreen(panel, kind="quadra800", back=lambda: panel.show(OobeWelcome(panel)))
                await panel.show(scr)
                doc = scr.doc()
                text = json.dumps(doc)
                self.assertIn("Quadra 800 Mac ROM", text)
                self.assertIn("1 MB Mac ROM", text)
                self.assertNotIn("Mac FCode ROM", text)
                self.assertIn("Apple Inc.", text)
                self.assertIn("mcchord.net", text)
                self.assertEqual([x.get("icon") for x in _flatten_items(doc) if x.get("icon")], ["mac"])
                dl_btn = next(x for x in _flatten_items(doc) if x.get("id") == "download")
                self.assertTrue(dl_btn.get("disabled"))

                await scr.change("copyright_accepted", True)
                dl_btn = next(x for x in _flatten_items(scr.doc()) if x.get("id") == "download")
                self.assertFalse(dl_btn.get("disabled"))

                calls = []
                def fake_job(kind, copyright_accepted=True, origin="panel"):
                    calls.append((kind, copyright_accepted, origin))
                    from retroboot.jobs import Job
                    j = Job("j1", "roms.download", ("roms",))
                    j.state = "succeeded"
                    j.done.set()
                    return j
                app.roms_download_job = fake_job
                await scr.action("download", {"copyright_accepted": True})
                self.assertEqual(calls, [("quadra800", True, "panel")])
            finally:
                app._td.cleanup()

        asyncio.run(run())

    def test_guided_rom_flow_and_compact_blank_disk(self):
        async def run():
            app = make_fake_app(
                arch="x86_64",
                families={"powermac", "quadra800", "compact68k", "oldworld-ppc"},
            )
            app.blank_kinds = lambda: [
                {"family": "powermac", "label": "Power Mac", "supported": True, "available": True,
                 "sizes_gb": [8, 32], "default_gb": 32, "guest_os_choices": [], "note": ""},
                {"family": "quadra800", "label": "68k Quadra 800", "supported": True, "available": True,
                 "sizes_gb": [2], "default_gb": 2, "guest_os_choices": [], "note": ""},
                {"family": "compact68k", "label": "Compact 68k", "supported": True, "available": False,
                 "reason": "Compact Macs need a Macintosh 128K–Classic ROM. Download or copy one below.",
                 "sizes_gb": [1], "default_gb": 1, "guest_os_choices": [], "note": "",
                 "compact_models": [{"value": "macclassic", "label": "Macintosh Classic",
                                     "has_scsi": True, "rom_kind": "mac-classic", "rom_available": False}]},
                {"family": "oldworld-ppc", "label": "Old World Power Mac 7500", "supported": True,
                 "available": False, "reason": "Power Mac 7500 needs a 4 MB Power Mac 7500 ROM.",
                 "sizes_gb": [4], "default_gb": 4, "guest_os_choices": [], "note": ""},
            ]
            app.paths.machines = app.paths.root / "machines"
            app.paths.machines.mkdir(parents=True, exist_ok=True)
            app.create_blank_machine = lambda *a, **kw: None
            try:
                panel = Panel(app)
                # 1. ChooseSystemScreen highlights System 1-9 & Mac OS X
                choose = ChooseSystemScreen(panel)
                self.assertIn("System 1", json.dumps(choose.doc()))
                self.assertIn("Mac OS X", json.dumps(choose.doc()))

                # 2. CatalogList: missing ROM redirects cleanly to RomDownloadScreen(kind="mac-plus")
                compact_entry = {
                    "catalog": "internet", "id": "sys11", "name": "System 1.1",
                    "summary": "System 1.1 on Macintosh Plus.", "osVersion": "1.1",
                    "archiveURL": "https://example.invalid/sys11.tar.gz",
                    "archiveBytes": 400_000, "installedBytes": 400_000, "sha256": "0" * 64,
                    "machineFamily": "compact68k", "compactModel": "macplus",
                }
                cat = CatalogList(panel, back=lambda: panel.show(choose))
                cat.items = [catalogs.Listed(source="internet", entry=compact_entry)]
                cat.selected = "internet:sys11"
                await panel.show(cat)
                await cat.action("install", {"entry": "internet:sys11", "era": "all"})
                self.assertIsInstance(panel.screen, RomDownloadScreen)
                self.assertEqual(panel.screen.kind, "mac-plus")

                # 3. NewBlankDisk exposes compact68k + oldworld-ppc when enabled, and guides to ROM if missing
                sd = StartupDisk(panel, back=lambda: panel.show(choose))
                nb = NewBlankDisk(panel, sd)
                await panel.show(nb)
                nb_doc = nb.doc()
                self.assertNotIn("Compact Macs need", json.dumps(nb_doc))
                self.assertNotIn("Power Mac 7500 needs", json.dumps(nb_doc))
                family_items = next(x for x in _flatten_items(nb_doc) if x.get("id") == "family")["options"]
                self.assertEqual([i["id"] for i in family_items], ["powermac", "quadra800", "compact68k", "oldworld-ppc"])
                await nb.change("family", "compact68k")
                await nb.change("compact_model", "macclassic")
                self.assertIn("Macintosh Classic needs its Mac ROM", json.dumps(nb.doc()))
                await nb.change("family", "oldworld-ppc")
                self.assertIn("Power Mac 7500 needs", json.dumps(nb.doc()))
                self.assertNotIn("Compact Macs need", json.dumps(nb.doc()))
                await nb.change("family", "compact68k")
                await nb.change("compact_model", "macclassic")
                await nb.action("create", {"name": "Classic Blank"})
                self.assertIsInstance(panel.screen, RomDownloadScreen)
                self.assertEqual(panel.screen.kind, "mac-classic")
            finally:
                app._td.cleanup()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
