"""Session ownership, launch signals and user-visible names for mixed libraries."""
import asyncio
import json
import hashlib
from types import SimpleNamespace
import unittest
from unittest import mock

import helpers
from test_winpc import _make_win_machine, _make_x86_pkg
from retroboot.config import Config, Paths
from retroboot.guest_words import boot_events, guest_name
from retroboot.hostd import Hostd
from retroboot.panel.controller import Diagnostics, Checkpoints, RetroBootWindow


class GuestWords(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        Paths(root).ensure()
        _make_x86_pkg(root)
        helpers.make_machine(root, "mac")
        for key in ("win311", "win95", "win98"):
            _make_win_machine(root, key, key, size_mb=8)
        app = self.app = Hostd(Config(root=str(root), dev=True, allow_network_tools=False, guest_isolation=False))
        app.store.load()
        app.network.primary_address = mock.AsyncMock(return_value=None)
        app.network.address_records = mock.AsyncMock(return_value=[])
        app.network.all_addresses = mock.AsyncMock(return_value=[])
        app.cups.list_printers = mock.AsyncMock(return_value=[])
        app.web = mock.Mock(fingerprint="test")
        app.web.url_for.return_value = None
        app.settings.set_desired_and_applied({"machine.active": "mac"}, app.validation_context())
        sup = app.supervisor
        sup.session = "boot"
        sup.t_start = 20
        sup.state = "running"
        sup.content_seen = True
        sup.machine = app.machines.get("win98")

    async def test_timeline_session_survives_pending_selection_and_stop(self):
        app = self.app
        app.loop = asyncio.get_running_loop()
        sup = app.supervisor
        for key, name in (("win311", "Windows 3.11"), ("win95", "Windows 95"), ("win98", "Windows 98 SE")):
            sup.machine = app.machines.get(key)
            events = [(19, "guest_content"), (20.068, "guest_start"), (21, "guest_running"),
                      (32, "guest_content"), (70, "mac_os_started"), (163, "finder_detected")]
            app.lifecycle.since = mock.Mock(return_value=[
                dict(event=ev, t_mono=t, t_wall="", session="boot") for t, ev in events
            ] + [dict(event="guest_exited", t_mono=170, t_wall="", session="old")])
            for state in ("starting", "running", "stopping", "stopped", "paused"):
                sup.state = state
                status = await app.status()
                self.assertEqual(status["next_start"]["machine"], "mac")
                self.assertEqual(status["guest"]["guest_os"], key)
                self.assertEqual(status["boot"]["machine"], key)
                digest = hashlib.sha256(b"fake-qemu-i386").hexdigest()
                self.assertEqual(status["versions"]["Package manifest"], "sha256:" + digest[:16])
                steps = status["boot"]["events"]
                self.assertEqual([e["label"] for e in steps], [
                    f"{name} emulator launched", "Emulator running", f"First {name} video detected", "Idle detected"])
                self.assertEqual(steps[2]["t_ms"], 12000)
                self.assertNotIn("Mac OS", status["guest"]["detail"] or "")
            sup.state = "running"
            panel = json.dumps(Diagnostics(app.panel).doc())
            self.assertIn(f"{name} video", panel)
            self.assertNotRegex(panel, "Finder|desktop at|started at")
            self.assertIn("First video", json.dumps(RetroBootWindow(app.panel).doc()))
            self.assertNotIn("Mac", json.dumps(Checkpoints(app.panel, key, None).doc()))
        sup.machine = app.machines.get("mac")
        app.settings.set_desired_and_applied({"machine.active": "win311"}, app.validation_context())
        status = await app.status()
        self.assertIn("Finder detected", [e["label"] for e in status["boot"]["events"]])
        self.assertEqual(status["next_start"]["guest_os"], "win311")

    async def test_windows_never_probed_for_finder_or_missing_finder(self):
        sup = self.app.supervisor
        sup.cfg.finder_probe = True
        sup.probe_until = float("inf")
        sup.dump_frame = mock.AsyncMock()
        await asyncio.wait_for(sup._probe(sup.session), 1)
        sup.dump_frame.assert_not_awaited()
        self.assertFalse(sup.finder_timeout_logged)
        self.assertFalse(sup.public()["finder_visible"])

    async def test_stale_video_during_restart(self):
        sup = self.app.supervisor
        sup.content_seen = False
        sup.revealed = False
        for ev in ("guest_content", "guest_revealed"):
            await sup.on_presenter_event({"event": ev, "session": "old", "t_ms": 5})
        self.assertFalse(sup.content_seen)
        self.assertFalse(sup.revealed)
        self.app.lifecycle.since = mock.Mock(return_value=[
            dict(event="clean_request", t_mono=23, t_wall="", session="boot", kind="restart")])
        self.assertEqual(list(boot_events(sup.machine, sup.timeline()))[0]["label"], "Restart requested")

    def test_unknown_and_pippin(self):
        for m in (None, SimpleNamespace(family="other"), SimpleNamespace(family="pippin")):
            events = list(boot_events(m, [{"event": ev, "t": 1} for ev in
                                          ("guest_start", "finder_detected", "mac_os_started", "guest_exited")]))
            self.assertNotRegex(str(events), "Windows|Mac|Finder|ready")
        self.assertEqual(guest_name(None), "System")
