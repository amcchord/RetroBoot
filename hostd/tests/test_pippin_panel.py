"""Apple Pippin Console 6-step Wizard, PippinGameChooser, and Pippin-aware in-game overlay tests."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest import mock

from retroboot import schema
from retroboot.panel.bluetooth import BluetoothDevices
from retroboot.panel.controller import Panel, RetroBootWindow
from retroboot.panel.pippin_oobe import (
    PippinButtonsScreen,
    PippinConsoleSettingsScreen,
    PippinControllersScreen,
    PippinControlsScreen,
    PippinGameChooser,
    PippinGamesScreen,
    PippinRomScreen,
    PippinSettingsScreen,
    PippinUsbDiscScreen,
    PippinWelcomeScreen,
    PippinWizardState,
    applejack_reference,
    pippin_gamepad_map,
)
from test_oobe_400 import _buttons, _flatten_items, make_fake_app


def make_pippin_app():
    app = make_fake_app(arch="x86_64")
    app.presenter.input = {
        "gamepads": [
            {"name": "8BitDo Pro 2", "devnode": "/dev/input/js0", "bus": "bluetooth"},
        ]
    }
    app.presenter.status = app.presenter.input
    catalog_items = [
        {
            "id": "gundam-jp",
            "title": "Gundam Tactics",
            "display_name": "Gundam Tactics (Japan)",
            "region": "japan",
            "region_label": "Japan",
            "source_label": "Archive.org",
            "archive_bytes": 520 * 1024 * 1024,
            "sha1": "c" * 40,
            "suggested_video_out": "ntsc",
            "featured": False,
            "featured_rank": 99,
            "installed": False,
        },
        {
            "id": "racing-days",
            "title": "Racing Days",
            "display_name": "Racing Days (USA)",
            "region": "usa",
            "region_label": "USA",
            "source_label": "Archive.org",
            "archive_bytes": 412 * 1024 * 1024,
            "sha1": "a" * 40,
            "suggested_video_out": "ntsc",
            "featured": True,
            "featured_rank": 1,
            "installed": False,
        },
        {
            "id": "marathon",
            "title": "Super Marathon",
            "display_name": "Super Marathon (USA)",
            "region": "usa",
            "region_label": "USA",
            "source_label": "Archive.org",
            "archive_bytes": 380 * 1024 * 1024,
            "sha1": "b" * 40,
            "suggested_video_out": "ntsc",
            "featured": True,
            "featured_rank": 2,
            "installed": False,
        },
    ]
    installed = [
        {"id": "racing-days", "title": "Racing Days", "file_name": "Racing_Days.iso", "size_bytes": 412 * 1024 * 1024, "active": True},
        {"id": "marathon", "title": "Super Marathon", "file_name": "Super_Marathon.iso", "size_bytes": 380 * 1024 * 1024, "active": False},
    ]
    usb_discs = [
        {"id": "usb-pegasus", "name": "Pegasus_Prime.iso", "label": "Pegasus Prime (USB)", "size_bytes": 450 * 1024 * 1024, "path": "/mnt/usb/Pegasus_Prime.iso", "drive": "USB_DISC"},
    ]
    app.pippin_catalog = SimpleNamespace(
        list_catalog=lambda refresh=False: list(catalog_items),
        list_installed=lambda: list(installed),
        list_usb_discs=lambda: list(usb_discs),
    )
    app.pippin_downloaded_ids = []

    def pippin_download_job(ids, copyright_accepted=True, origin="panel"):
        if not copyright_accepted:
            raise ValueError("copyright_accepted required")
        app.pippin_downloaded_ids.extend(ids)

        async def _body(job):
            for gid in ids:
                if not any(g["id"] == gid for g in installed):
                    installed.append({"id": gid, "title": gid, "file_name": f"{gid}.iso", "size_bytes": 100 * 1024**2, "active": False})
            return {"ids": list(ids)}

        return app.jobs.start("pippin.download", _body)

    app.pippin_download_job = pippin_download_job

    def pippin_import_usb_job(source, origin="panel"):
        async def _body(job):
            installed.append({"id": "usb-pegasus", "title": "Pegasus Prime", "file_name": "Pegasus_Prime.iso", "size_bytes": 450 * 1024**2, "active": False})
            return {"id": "usb-pegasus"}

        return app.jobs.start("pippin.import_usb", _body)

    app.pippin_import_usb_job = pippin_import_usb_job
    app.created_pippins = []

    def create_pippin_machine(**kwargs):
        m = SimpleNamespace(id="pippin0", name="Apple Pippin", family="pippin", meta={"guest_os": "pippin", **kwargs})
        app.created_pippins.append(dict(kwargs))
        app.machines._items[m.id] = m
        app.settings.desired["machine.active"] = m.id
        app.settings.applied["machine.active"] = m.id
        return m

    app.create_pippin_machine = create_pippin_machine
    app.launched_games = []

    def launch_pippin_game(disc_id, machine_id=None, origin="panel"):
        app.launched_games.append((disc_id, machine_id))

        async def _body(job):
            return {"disc": disc_id}

        return app.jobs.start("pippin.play", _body)

    app.launch_pippin_game = launch_pippin_game
    return app


class TestPippinWizardSixSteps(unittest.IsolatedAsyncioTestCase):
    async def test_steps_1_through_6_and_chooser_launch(self):
        app = make_pippin_app()
        try:
            panel = Panel(app)
            wiz = PippinWizardState()

            # Step 1: Welcome & Copyright checkbox
            s1 = PippinWelcomeScreen(panel, wiz=wiz)
            await panel.show(s1)
            doc1 = s1.doc()
            cont1 = next(b for b in _flatten_items(doc1) if b.get("id") == "continue")
            self.assertTrue(cont1.get("disabled"))

            await s1.action("continue", {"copyright_accepted": False})
            self.assertIsInstance(panel.screen, PippinWelcomeScreen)

            await s1.change("copyright_accepted", True)
            await s1.action("continue", {"copyright_accepted": True})
            self.assertIsInstance(panel.screen, PippinRomScreen)

            # Step 2: Kinka 1.3 ROM absent -> download -> present -> continue
            s2: PippinRomScreen = panel.screen
            cont2 = next(b for b in _flatten_items(s2.doc()) if b.get("id") == "continue")
            self.assertTrue(cont2.get("disabled"))

            await s2.action("download", {})
            await asyncio.sleep(0.05)
            self.assertEqual(app.roms_download_calls, ["pippin"])
            await s2.action("continue", {})
            self.assertIsInstance(panel.screen, PippinControllersScreen)

            # Step 3: Controllers + Bluetooth pairing roundtrip
            s3: PippinControllersScreen = panel.screen
            txt3 = " ".join(str(x.get("text", "")) for x in _flatten_items(s3.doc()))
            self.assertIn("8BitDo Pro 2", txt3)
            await s3.action("pair-bt", {})
            self.assertIsInstance(panel.screen, BluetoothDevices)
            await panel.screen.back()
            self.assertIsInstance(panel.screen, PippinControllersScreen)

            await s3.action("continue", {})
            self.assertIsInstance(panel.screen, PippinGamesScreen)

            # Step 4: Featured sort, search/region filter, select game & USB screen
            s4: PippinGamesScreen = panel.screen
            await s4._load()
            doc4 = s4.doc()
            lst4 = next(x for x in _flatten_items(doc4) if x.get("type") == "list")
            row_ids = [r["id"] for r in lst4["items"]]
            # Featured games ('racing-days', 'marathon') appear before non-featured ('gundam-jp')
            self.assertLess(row_ids.index("racing-days"), row_ids.index("gundam-jp"))

            await s4.change("region", "japan")
            lst_jp = next(x for x in _flatten_items(s4.doc()) if x.get("type") == "list")
            self.assertEqual([r["id"] for r in lst_jp["items"]], ["gundam-jp"])

            await s4.change("region", "all")
            await s4.change("search", "Marathon")
            lst_m = next(x for x in _flatten_items(s4.doc()) if x.get("type") == "list")
            self.assertEqual([r["id"] for r in lst_m["items"]], ["marathon"])

            await s4.change("search", "")
            await s4.action("toggle", {"games": "marathon"})
            self.assertIn("marathon", wiz.selected_game_ids)

            await s4.action("continue", {})
            self.assertIsInstance(panel.screen, PippinConsoleSettingsScreen)

            # Step 5 -> Step 6: Console settings -> Download & launch into Chooser
            s5: PippinConsoleSettingsScreen = panel.screen
            await s5.action("launch", {"boot_mode": "chooser", "video_out": "ntsc", "ram_mb": "13"})
            for _ in range(30):
                if isinstance(panel.screen, PippinGameChooser):
                    break
                await asyncio.sleep(0.05)
            self.assertIn("marathon", app.pippin_downloaded_ids)
            self.assertEqual(len(app.created_pippins), 1)
            self.assertEqual(app.created_pippins[0]["ram_mb"], 13)
            self.assertTrue(app.oobe_completed)
            self.assertIsInstance(panel.screen, PippinGameChooser)
        finally:
            app._td.cleanup()

    async def test_direct_boot_launches_selected_game(self):
        app = make_pippin_app()
        app.roms.present["pippin"] = {"kind": "pippin", "sha256": "e" * 64}
        try:
            panel = Panel(app)
            wiz = PippinWizardState()
            wiz.copyright_accepted = True
            wiz.boot_mode = "direct"
            wiz.active_disc = "racing-days"
            s5 = PippinConsoleSettingsScreen(panel, wiz=wiz, back=lambda: None)
            await panel.show(s5)
            await s5.action("launch", {"boot_mode": "direct", "active_disc": "racing-days", "video_out": "vga", "ram_mb": "13"})
            await asyncio.sleep(0.1)
            self.assertEqual(app.launched_games, [("racing-days", "pippin0")])
        finally:
            app._td.cleanup()


class TestPippinChooserAndInGameOverlay(unittest.IsolatedAsyncioTestCase):
    async def test_pippin_game_chooser_and_overlay_controls(self):
        app = make_pippin_app()
        pippin = SimpleNamespace(
            id="pippin0", name="Apple Pippin", family="pippin",
            osx=False, quadra=False, needs_cd=lambda: False, running=False,
            system="Pippin System 7.5.2 (Taos)", cpu_label="PowerPC 603 (66 MHz)", family_label="Apple Pippin",
            meta={"guest_os": "pippin", "ram_mb": 13, "video_out": "ntsc", "boot_mode": "chooser"},
        )
        app.machines._items["pippin0"] = pippin
        app.settings.desired["machine.active"] = "pippin0"
        app.settings.applied["machine.active"] = "pippin0"
        extra_keys = {
            "pippin.video_out": object(),
            "pippin.ram_mb": object(),
            "pippin.boot_mode": object(),
            "input.pippin_stick_mode": object(),
            "input.pippin_keyboard_mode": object(),
        }
        try:
            panel = Panel(app)
            chooser = PippinGameChooser(panel)
            await panel.show(chooser)
            doc = chooser.doc()
            items = _flatten_items(doc)
            self.assertTrue(any(i.get("icon") == "pippin" for i in items))
            labels = {b.get("label") for b in _buttons(doc)}
            self.assertTrue({
                "Play Game", "Download More Games…", "Add from USB…",
                "Bluetooth Controllers…", "Pippin Settings…", "Shut Down",
            } <= labels)

            await chooser.action("play", {"game": "marathon"})
            await asyncio.sleep(0.05)
            self.assertEqual(app.launched_games[-1][0], "marathon")

            # Add from USB screen
            await chooser.action("usb", {})
            self.assertIsInstance(panel.screen, PippinUsbDiscScreen)

            # Pippin Settings & Controller Mapping screens
            with mock.patch.dict(schema.BY_KEY, extra_keys):
                await chooser.action("settings", {})
                self.assertIsInstance(panel.screen, PippinSettingsScreen)
                await panel.screen.action("save", {"pippin.video_out": "pal", "pippin.ram_mb": "16", "pippin.boot_mode": "direct", "input.pippin_stick_mode": "leftTrackball"})
                self.assertEqual(app.settings.desired["pippin.video_out"], "pal")
                self.assertEqual(app.settings.desired["pippin.ram_mb"], 16)

                ctrl = PippinControlsScreen(panel, back=lambda: asyncio.sleep(0))
                await panel.show(ctrl)
                await ctrl.action("save", {"input.pippin_stick_mode": "dpad", "input.pippin_keyboard_mode": False})
                self.assertEqual(app.settings.desired["input.pippin_stick_mode"], "dpad")
                self.assertIs(app.settings.desired["input.pippin_keyboard_mode"], False)

            # In-game RetroBootWindow is Pippin-aware when Pippin machine is active
            app.supervisor.active = True
            app.supervisor.paused = False
            app.supervisor.state = "running"
            app.supervisor.machine = pippin
            ov = RetroBootWindow(panel, kind="recovery")
            ov_doc = ov.doc()
            ov_btns = {b.get("label") for b in _buttons(ov_doc)}
            ov_rows = {
                r.get("label")
                for n in _flatten_items(ov_doc)
                if n.get("type") in ("list", "icon_view")
                for r in (n.get("items") or [])
            }
            self.assertTrue({"Switch Game…", "Controller Mapping…", "Bluetooth Controllers…", "Pippin Settings…"} <= ov_rows)
            self.assertTrue({"Restart Pippin", "Shut Down…", "Return to Pippin"} <= ov_btns)
            await panel.show(ov)
            await ov.open("pippin-switch")
            self.assertIsInstance(panel.screen, PippinGameChooser)
        finally:
            app._td.cleanup()

    async def test_pippin_game_chooser_click_selects_without_launching(self):
        app = make_pippin_app()
        try:
            panel = Panel(app)
            chooser = PippinGameChooser(panel)
            await panel.show(chooser)
            doc = chooser.doc()
            game_list = next(n for n in _flatten_items(doc) if n.get("type") == "list" and n.get("id") == "game")
            self.assertNotIn("activate", game_list)
            self.assertEqual(chooser.selected, "racing-days")

            await chooser.change("game", "marathon")
            await asyncio.sleep(0.05)
            self.assertEqual(chooser.selected, "marathon")
            self.assertEqual(app.launched_games, [])

            await chooser.action("game", {"game": "racing-days"})
            await asyncio.sleep(0.05)
            self.assertEqual(app.launched_games, [])

            await chooser.action("play", {"game": "marathon"})
            await asyncio.sleep(0.05)
            self.assertEqual(app.launched_games, [("marathon", None)])
        finally:
            app._td.cleanup()

    async def test_connected_gamepads_reads_presenter_input_and_merged_gamepads(self):
        from retroboot.panel.pippin_oobe import connected_gamepads

        app = make_fake_app(arch="x86_64")
        try:
            app.presenter.input = {
                "gamepads": [
                    {"name": "RetroBoot Virtual Xbox Pad", "devnode": "/dev/input/event5", "bus": "usb", "battery": None},
                ]
            }
            app.presenter.status = {}
            app.presenter.gamepads = []
            pads = connected_gamepads(app)
            self.assertEqual([p["name"] for p in pads], ["RetroBoot Virtual Xbox Pad"])
            panel = Panel(app)
            s3 = PippinControllersScreen(panel, PippinWizardState(), back=lambda: asyncio.sleep(0))
            txt = " ".join(str(x.get("text", "")) for x in _flatten_items(s3.doc()))
            self.assertIn("RetroBoot Virtual Xbox Pad", txt)

            app._merged_gamepads = lambda: [
                {"name": "Merged USB Pad", "devnode": "/dev/input/event6", "bus": "usb", "battery": None},
            ]
            pads2 = connected_gamepads(app)
            self.assertEqual([p["name"] for p in pads2], ["Merged USB Pad", "RetroBoot Virtual Xbox Pad"])
        finally:
            app._td.cleanup()

    async def test_pippin_games_error_state_has_unique_widget_ids(self):
        app = make_pippin_app()

        def failing_catalog(refresh=False):
            raise RuntimeError("Could not load Pippin games from archive.org: gzip error")

        app.pippin_catalog = SimpleNamespace(
            list_catalog=failing_catalog,
            list_installed=lambda: [],
            list_usb_discs=lambda: [],
        )
        try:
            panel = Panel(app)
            scr = PippinGamesScreen(panel, wiz=PippinWizardState(), back=lambda: asyncio.sleep(0))
            await panel.show(scr)
            await scr._load()
            doc = scr.doc()
            seen_ids = []
            for node in _flatten_items(doc):
                nid = node.get("id")
                if nid and node.get("type") in ("button", "list", "field", "popup", "checkbox", "radio"):
                    seen_ids.append(nid)
            for b in _buttons(doc):
                if b.get("id"):
                    seen_ids.append(b["id"])
            self.assertIn("retry", seen_ids)
            self.assertEqual(seen_ids.count("usb"), 1)
            self.assertEqual(len(seen_ids), len(set(seen_ids)), f"Duplicate IDs in error doc: {seen_ids}")
        finally:
            app._td.cleanup()

    async def test_connected_gamepads_deduplicates_usb_pad_across_presenter_and_bluetooth(self):
        from retroboot.panel.pippin_oobe import connected_gamepads

        app = make_fake_app(arch="x86_64")
        try:
            usb_pad = {"name": "RetroBoot Virtual Xbox Pad", "devnode": "/dev/input/event5", "bus": "usb", "battery": None}
            app.presenter.input = {"gamepads": [dict(usb_pad)]}
            app.presenter.status = {"gamepads": [dict(usb_pad)]}
            app.bluetooth.public = lambda *a: {
                "available": False,
                "powered": False,
                "state": "unavailable",
                "devices": [],
                "gamepads": [dict(usb_pad, connected=True, kind="gamepad")],
            }
            pads = connected_gamepads(app)
            self.assertEqual(len(pads), 1)
            self.assertEqual(pads[0]["name"], "RetroBoot Virtual Xbox Pad")
            self.assertEqual(pads[0]["bus"], "usb")
        finally:
            app._td.cleanup()

    async def test_pippin_setup_chooser_passes_none_string_and_direct_boot_extracts_installed_dict_id(self):
        from retroboot.panel.pippin_oobe import _run_pippin_setup_finish

        # 1. Chooser mode with wiz.active_disc=None and catalog ID containing "/" -> active_disc="none"
        app1 = make_pippin_app()
        try:
            panel1 = Panel(app1)
            wiz1 = PippinWizardState()
            wiz1.boot_mode = "chooser"
            wiz1.active_disc = None
            wiz1.catalog_entries = [{"id": "bandai-pippin-redump/Racing Days (USA).zip", "title": "Racing Days"}]
            await _run_pippin_setup_finish(panel1, wiz1, back=lambda: asyncio.sleep(0))
            for _ in range(30):
                if app1.created_pippins:
                    break
                await asyncio.sleep(0.05)
            self.assertEqual(app1.created_pippins[0]["active_disc"], "none")
        finally:
            app1._td.cleanup()

        # 2. Direct Boot where pippin_download_job returns dict list [{"id": "Super Marathon (USA).iso", ...}]
        app2 = make_pippin_app()
        cat_id = "bandai-pippin-redump/Super Marathon (USA).zip"

        def dl_dicts(ids, copyright_accepted=True, origin="panel"):
            async def _body(job):
                return {"installed": [{"id": "Super Marathon (USA).iso", "title": "Super Marathon", "file_name": "Super Marathon (USA).iso"}]}

            return app2.jobs.start("pippin.download", _body)

        app2.pippin_download_job = dl_dicts
        try:
            panel2 = Panel(app2)
            wiz2 = PippinWizardState()
            wiz2.boot_mode = "direct"
            wiz2.selected_game_ids = {cat_id}
            wiz2.catalog_entries = [{"id": cat_id, "title": "Super Marathon"}]
            wiz2.active_disc = cat_id
            await _run_pippin_setup_finish(panel2, wiz2, back=lambda: asyncio.sleep(0))
            for _ in range(40):
                if app2.launched_games:
                    break
                await asyncio.sleep(0.05)
            self.assertEqual(app2.created_pippins[0]["active_disc"], "Super Marathon (USA).iso")
            self.assertEqual(app2.launched_games[0][0], "Super Marathon (USA).iso")
        finally:
            app2._td.cleanup()

    async def test_step5_keeps_active_disc_none_in_chooser_mode(self):
        app = make_pippin_app()
        try:
            panel = Panel(app)
            wiz = PippinWizardState()
            wiz.installed_games = [
                {"id": "@World Basics (USA) (Pippin).iso", "title": "@World Basics", "file_name": "@World Basics (USA) (Pippin).iso"},
            ]
            wiz.boot_mode = "chooser"
            s5 = PippinConsoleSettingsScreen(panel, wiz, back=lambda: asyncio.sleep(0))
            await panel.show(s5)
            doc = s5.doc()
            self.assertEqual(wiz.active_disc, "none")
            disc_popup = next(n for n in _flatten_items(doc) if n.get("id") == "active_disc")
            self.assertEqual(disc_popup.get("value"), "none")
            self.assertTrue(disc_popup.get("disabled"))

            await s5.change("boot_mode", "direct")
            self.assertEqual(wiz.boot_mode, "direct")
            self.assertEqual(wiz.active_disc, "@World Basics (USA) (Pippin).iso")

            await s5.change("boot_mode", "chooser")
            self.assertEqual(wiz.boot_mode, "chooser")
            self.assertEqual(wiz.active_disc, "none")
        finally:
            app._td.cleanup()

    async def test_direct_boot_restarts_when_another_guest_is_running(self):
        from retroboot.panel.pippin_oobe import _run_pippin_setup_finish

        app = make_pippin_app()
        lifecycle_calls: list[tuple[str, str]] = []

        def fake_lifecycle(action, origin="panel"):
            lifecycle_calls.append((action, origin))

            async def _noop(job):
                return {"action": action}

            return app.jobs.start(f"guest.{action}", _noop)

        app.lifecycle_job = fake_lifecycle
        app.supervisor.active = True
        app.pippin_catalog.list_installed = lambda: []
        app.machines._items["os9"] = SimpleNamespace(id="os9", name="Mac OS 9.2.2", pippin=False)
        try:
            panel = Panel(app)
            wiz = PippinWizardState()
            wiz.copyright_accepted = True
            wiz.boot_mode = "direct"
            wiz.active_disc = "none"
            await _run_pippin_setup_finish(panel, wiz, back=lambda: asyncio.sleep(0))
            for _ in range(40):
                if lifecycle_calls:
                    break
                await asyncio.sleep(0.05)
            self.assertEqual(lifecycle_calls, [("restart", "panel")])
        finally:
            app._td.cleanup()


class TestAppleJackButtonChart(unittest.IsolatedAsyncioTestCase):
    """The AppleJack button chart (GitHub issue #14): AppleJack button -> controller -> keyboard."""

    @staticmethod
    def _table(doc: dict) -> list[tuple[str, str, str]]:
        cols = [n for n in _flatten_items(doc) if n.get("type") == "stack" and n.get("width")]
        texts = [[t["text"] for t in c["items"]] for c in cols]
        return list(zip(*texts))

    def test_default_rows(self):
        ref = applejack_reference(dict(schema.defaults()))
        rows = {r[0]: r[1:] for r in ref["rows"]}
        self.assertEqual(rows["D-Pad"], ("D-pad", "Arrow keys"))
        self.assertEqual(rows["Red (bottom)"], ("A / Cross", "Z"))
        self.assertEqual(rows["Yellow (left)"], ("X / Square", "X"))
        self.assertEqual(rows["Green (right)"], ("B / Circle", "C"))
        self.assertEqual(rows["Blue (top)"], ("Y / Triangle", "V"))
        self.assertEqual(rows["Left Trigger"], ("LT / L2", "Q"))
        self.assertEqual(rows["Right Trigger"], ("RT / R2", "E"))
        self.assertEqual(rows["Square"], ("Select / View", "1"))
        self.assertEqual(rows["Circle"], ("LB / L1", "2"))
        self.assertEqual(rows["Triangle"], ("Start / Menu", "3"))
        self.assertEqual(rows["Trackball"], ("Left or right stick", "Mouse or trackpad"))
        self.assertEqual(rows["RetroBoot menu"], ("Home, or Select + Start", "Control-Alt-Delete"))
        self.assertFalse(ref["numbered"])
        # every AppleJack button the presenter can press appears once
        self.assertEqual(len(ref["rows"]), 12)

    def test_custom_map_stick_mode_keyboard_and_numbered_pad(self):
        settings = dict(schema.defaults())
        settings.update({
            "input.pippin_gamepad_map": {"tr": "blue", "south": "none", "dpad_up": "triangle"},
            "input.pippin_stick_mode": "leftDpadRightTrackball",
            "input.pippin_keyboard_mode": False,
            "input.recovery_chord": "ctrl+alt+backspace",
        })
        gmap = pippin_gamepad_map(settings)
        self.assertNotIn("south", gmap)
        self.assertEqual(gmap["tr"], "blue")
        pads = [{"name": "Logitech Logitech Dual Action", "bus": "usb", "layout": "joystick"}]
        ref = applejack_reference(settings, pads)
        rows = {r[0]: r[1:] for r in ref["rows"]}
        # A changed D-pad lists the four directions separately.
        self.assertNotIn("D-Pad", rows)
        self.assertEqual(rows["D-Pad Up"], ("left stick", "-"))
        self.assertEqual(rows["D-Pad Down"], ("D-pad down or left stick", "-"))
        self.assertEqual(rows["Red (bottom)"], ("Not mapped", "-"))
        self.assertEqual(rows["Blue (top)"], ("Y / Triangle, button 4 or RB / R1, button 6", "-"))
        self.assertEqual(rows["Triangle"], ("D-pad up or Start / Menu, button 10", "-"))
        self.assertEqual(rows["Trackball"], ("Right stick", "Mouse or trackpad"))
        self.assertEqual(rows["RetroBoot menu"], ("Home, or Select + Start (9 + 10)", "Control-Alt-Backspace"))
        self.assertTrue(ref["numbered"])
        self.assertFalse(ref["keyboard"])

    async def test_chart_screen_from_controller_mapping_and_wizard(self):
        app = make_pippin_app()
        try:
            app.settings.desired["input.gamepad_mode"] = "pippin"
            app.presenter.input = {"gamepads": [{"name": "Logitech Logitech Dual Action", "devnode": "/dev/input/event7",
                                                 "bus": "usb", "layout": "joystick"}]}
            app.presenter.status = app.presenter.input
            panel = Panel(app)
            back_calls = []

            async def back():
                back_calls.append(True)

            controls = PippinControlsScreen(panel, back=back)
            await panel.show(controls)
            self.assertIn("applejack", {b.get("id") for b in _buttons(controls.doc())})
            # A choice not yet applied shows in the chart.
            await controls.action("applejack", {"input.pippin_keyboard_mode": False})
            self.assertIsInstance(panel.screen, PippinButtonsScreen)
            chart = panel.screen
            doc = chart.doc()
            self.assertEqual(doc["id"], "pippin-buttons")
            table = self._table(doc)
            self.assertEqual(table[0], ("AppleJack", "Game controller", "Keyboard"))
            self.assertIn(("Red (bottom)", "A / Cross, button 2", "-"), table)
            txt = " ".join(str(n.get("text", "")) for n in _flatten_items(doc))
            self.assertIn("1 controller connected: Logitech Logitech Dual Action (USB)", txt)
            self.assertIn("Keyboard play is off", txt)
            self.assertEqual([b["id"] for b in _buttons(doc)], ["cancel"])
            self.assertTrue(app.settings.desired["input.pippin_keyboard_mode"])  # nothing applied
            await chart.action("cancel", {})
            self.assertIs(panel.screen, controls)

            s3 = PippinControllersScreen(panel, PippinWizardState(), back=back)
            await panel.show(s3)
            await s3.action("applejack", {})
            self.assertIsInstance(panel.screen, PippinButtonsScreen)
            self.assertIn(("Red (bottom)", "A / Cross, button 2", "Z"), self._table(panel.screen.doc()))
            await panel.screen.action("cancel", {})
            self.assertIs(panel.screen, s3)
        finally:
            app._td.cleanup()

    async def test_controller_mapping_shows_what_the_pippin_uses(self):
        """input.gamepad_mode is shared with Mac OS; on the Pippin anything but Off is AppleJack."""
        app = make_pippin_app()
        try:
            applied = []

            async def change_and_apply(changes, origin="panel"):
                applied.append(dict(changes))
                app.settings.desired.update(changes)

            app.apply_engine = SimpleNamespace(change_and_apply=change_and_apply)
            panel = Panel(app)

            async def back():
                pass

            app.settings.desired["input.gamepad_mode"] = "wasd"
            scr = PippinControlsScreen(panel, back=back)
            doc = scr.doc()
            popup = next(n for n in _flatten_items(doc) if n.get("id") == "pippin_controllers")
            self.assertEqual(popup["value"], "on")
            self.assertEqual([o["label"] for o in popup["options"]], ["AppleJack (Pippin)", "Off"])
            self.assertIsNone(next((n for n in _flatten_items(doc) if n.get("id") == "input.gamepad_mode"), None))
            txt = " ".join(str(n.get("text", "")) for n in _flatten_items(doc))
            self.assertIn("In Mac OS, controllers send WASD", txt)
            await scr.action("save", {"pippin_controllers": "on"})
            self.assertEqual(applied[-1]["input.gamepad_mode"], "wasd")      # the Mac's choice is kept
            await scr.action("save", {"pippin_controllers": "off"})
            self.assertEqual(applied[-1]["input.gamepad_mode"], "off")
            scr2 = PippinControlsScreen(panel, back=back)
            off_popup = next(n for n in _flatten_items(scr2.doc()) if n.get("id") == "pippin_controllers")
            self.assertEqual(off_popup["value"], "off")
            await scr2.action("save", {"pippin_controllers": "on"})
            self.assertEqual(applied[-1]["input.gamepad_mode"], "arrows")    # back on: the default
            # The chart shows the pending choice.
            await scr2.action("applejack", {"pippin_controllers": "off"})
            self.assertTrue(panel.screen.overrides["input.gamepad_mode"] == "off")
        finally:
            app._td.cleanup()


if __name__ == "__main__":
    unittest.main()
