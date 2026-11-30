"""Tests for live emulator CPU speed limiter (GitHub Issue #3)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import helpers
from retroboot import schema
from retroboot.apply import ApplyEngine
from retroboot.config import Config, Paths
from retroboot.cpulimit import CpuLimiter
from retroboot.hostd import Hostd
from retroboot.lifecycle import LifecycleLog
from retroboot.machines import PIPPIN, POWERMAC, POWERMAC_G5, QUADRA800, MachineRegistry
from retroboot.panel.controller import PANES, Panel, RetroBootWindow, SpeedLimit
from retroboot.settings import SettingsService, SettingsStore
from retroboot.supervisor import STARTING, RUNNING, STOPPED, Supervisor


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for x in node:
            yield from _walk(x)


def _find_id(doc: dict, control_id: str) -> dict | None:
    for n in _walk(doc):
        if n.get("id") == control_id:
            return n
    return None


def _all_text(doc: dict) -> str:
    parts = []
    for n in _walk(doc):
        for key in ("text", "label", "title", "message", "detail"):
            v = n.get(key)
            if isinstance(v, str):
                parts.append(v)
    return "\n".join(parts)


class SchemaCpuLimitTests(unittest.TestCase):
    def test_schema_definition_and_validation(self):
        s = schema.BY_KEY["machine.cpu_limit"]
        self.assertEqual(s.type, "enum")
        self.assertEqual(s.default, 100)
        self.assertEqual(s.choices, (100, 75, 50, 25, 10))
        self.assertEqual(
            s.choice_labels,
            {
                100: "Full speed (no limit)",
                75: "75% CPU",
                50: "50% CPU",
                25: "25% CPU",
                10: "10% CPU",
            },
        )
        self.assertEqual(s.apply, schema.LIVE)
        self.assertEqual(s.capability, "cpu_limit")
        self.assertEqual(s.group, "machine")
        self.assertIsNone(s.families)
        self.assertEqual(s.label, "CPU speed limit")
        self.assertIn("Applied after Mac OS starts", s.help)

        cur = schema.defaults()
        self.assertEqual(cur["machine.cpu_limit"], 100)

        ctx_ok = schema.ValidationContext(capabilities={"cpu_limit": True})
        for pct in (100, 75, 50, 25, 10):
            out = schema.validate_changes(cur, {"machine.cpu_limit": pct}, ctx_ok)
            self.assertEqual(out["machine.cpu_limit"], pct)

        for bad in ("50", True, False, 0, -10, 30, 101, None):
            with self.subTest(bad=bad), self.assertRaises(schema.ValidationError):
                schema.validate_changes(cur, {"machine.cpu_limit": bad}, ctx_ok)

        ctx_no = schema.ValidationContext(capabilities={"cpu_limit": False})
        with self.assertRaises(schema.ValidationError) as cm:
            schema.validate_changes(cur, {"machine.cpu_limit": 50}, ctx_no)
        self.assertIn("machine.cpu_limit", cm.exception.fields)

        desc_ok = s.describe(ctx_ok)
        desc_no = s.describe(ctx_no)
        self.assertTrue(desc_ok["available"])
        self.assertFalse(desc_no["available"])
        self.assertEqual([c["value"] for c in desc_ok["choices"]], [100, 75, 50, 25, 10])


class CpuLimiterUnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.ctrl = self.root / "cgroup.controllers"
        self.lifecycle = LifecycleLog(self.root / "lifecycle.jsonl")

    def test_available_checks_runner_and_cgroup_controllers(self):
        self.ctrl.write_text("cpuset cpu io memory pids\n", encoding="utf-8")
        cfg_sys = Config(root=str(self.root), guest_runner="systemd")
        cfg_sub = Config(root=str(self.root), guest_runner="subprocess")

        self.assertTrue(CpuLimiter(cfg_sys, cgroup_controllers_path=self.ctrl).available())
        self.assertFalse(CpuLimiter(cfg_sub, cgroup_controllers_path=self.ctrl).available())

        # "cpuset" alone must not match "cpu"
        self.ctrl.write_text("cpuset io memory\n", encoding="utf-8")
        self.assertFalse(CpuLimiter(cfg_sys, cgroup_controllers_path=self.ctrl).available())

        # Missing file (macOS or unmounted cgroupfs) fails gracefully
        missing = self.root / "does-not-exist"
        self.assertFalse(CpuLimiter(cfg_sys, cgroup_controllers_path=missing).available())

    def test_effective_quota(self):
        self.assertIsNone(CpuLimiter.effective_quota(100))
        self.assertIsNone(CpuLimiter.effective_quota(150, 2))
        self.assertIsNone(CpuLimiter.effective_quota(0))
        self.assertIsNone(CpuLimiter.effective_quota(-25))
        self.assertIsNone(CpuLimiter.effective_quota(True))  # type: ignore[arg-type]
        self.assertIsNone(CpuLimiter.effective_quota("50"))  # type: ignore[arg-type]
        self.assertEqual(CpuLimiter.effective_quota(75, 1), "75%")
        self.assertEqual(CpuLimiter.effective_quota(50, 2), "100%")
        self.assertEqual(CpuLimiter.effective_quota(25, 4), "100%")
        self.assertEqual(CpuLimiter.effective_quota(75, 2), "150%")
        self.assertEqual(CpuLimiter.effective_quota(10, 0), "10%")

    async def test_apply_quota_unavailable_noop(self):
        calls = []

        async def fake_run(argv, timeout=10):
            calls.append(argv)
            return 0, "", ""

        cfg = Config(root=str(self.root), guest_runner="subprocess")
        lim = CpuLimiter(cfg, lifecycle=self.lifecycle, run_cmd=fake_run, cgroup_controllers_path=self.ctrl)
        res = await lim.apply_quota(50, active=True, ready=True, vcpus=1, reason="setting")
        self.assertEqual(res, {"available": False, "applied": False})
        self.assertEqual(calls, [])
        pub = lim.public()
        self.assertFalse(pub["available"])
        self.assertFalse(pub["active"])
        self.assertIsNone(pub["effective_quota"])

    async def test_apply_clear_and_error_handling(self):
        self.ctrl.write_text("cpuset cpu memory\n", encoding="utf-8")
        calls = []

        async def fake_run(argv, timeout=10):
            calls.append(argv)
            return 0, "", ""

        cfg = Config(root=str(self.root), guest_runner="systemd", guest_unit="retroboot-guest.service")
        lim = CpuLimiter(cfg, lifecycle=self.lifecycle, run_cmd=fake_run, cgroup_controllers_path=self.ctrl)

        # Booting (active=True, ready=False) clears CPUQuota and sets waiting_for_boot
        res_boot = await lim.apply_quota(50, active=True, ready=False, vcpus=2, reason="start")
        self.assertTrue(res_boot["applied"])
        self.assertFalse(res_boot["active"])
        self.assertTrue(res_boot["waiting_for_boot"])
        self.assertEqual(calls[-1], ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota="])
        self.assertEqual(self.lifecycle.last("cpu_limit_cleared")["waiting_for_boot"], True)

        # Ready engages CPUQuota=pct*vcpus% CPUQuotaPeriodSec=20ms
        res_ready = await lim.apply_quota(50, active=True, ready=True, vcpus=2, reason="ready")
        self.assertTrue(res_ready["applied"])
        self.assertTrue(res_ready["active"])
        self.assertEqual(res_ready["effective_quota"], "100%")
        self.assertFalse(res_ready["waiting_for_boot"])
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=100%", "CPUQuotaPeriodSec=20ms"],
        )
        self.assertEqual(self.lifecycle.last("cpu_limit_applied")["quota"], "100%")
        self.assertEqual(
            lim.public(),
            {
                "available": True,
                "limit_pct": 50,
                "active": True,
                "effective_quota": "100%",
                "waiting_for_boot": False,
            },
        )

        # Setting back to 100 clears CPUQuota
        res_full = await lim.apply_quota(100, active=True, ready=True, vcpus=2, reason="setting")
        self.assertTrue(res_full["applied"])
        self.assertFalse(res_full["active"])
        self.assertIsNone(res_full["effective_quota"])
        self.assertFalse(res_full["waiting_for_boot"])
        self.assertEqual(calls[-1], ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota="])

        # Error from systemctl never raises and logs cpu_limit_failed
        def failing_run(argv):
            return 1, "", "permission denied"

        lim_err = CpuLimiter(cfg, lifecycle=self.lifecycle, run_cmd=failing_run, cgroup_controllers_path=self.ctrl)
        res_err = await lim_err.apply_quota(25, active=True, ready=True, vcpus=1, reason="setting")
        self.assertFalse(res_err["applied"])
        self.assertFalse(res_err["active"])
        self.assertIn("permission denied", res_err["error"])
        self.assertEqual(self.lifecycle.last("cpu_limit_failed")["quota"], "25%")

        def raising_run(argv):
            raise OSError("systemctl missing")

        lim_exc = CpuLimiter(cfg, lifecycle=self.lifecycle, run_cmd=raising_run, cgroup_controllers_path=self.ctrl)
        res_exc = await lim_exc.apply_quota(25, active=True, ready=True, vcpus=1, reason="setting")
        self.assertFalse(res_exc["applied"])
        self.assertIn("systemctl missing", res_exc["error"])

    def test_guest_service_has_cpu_accounting(self):
        unit_file = Path(__file__).resolve().parents[1] / "packaging" / "retroboot-guest.service"
        text = unit_file.read_text(encoding="utf-8")
        self.assertIn("CPUAccounting=yes", text)


class HostdApplySupervisorCpuLimitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        helpers.make_machine(self.root, mid="mac-os-9", name="Mac OS 9")
        self.ctrl = self.root / "cgroup.controllers"
        self.ctrl.write_text("cpuset cpu memory\n", encoding="utf-8")

    def _make_hostd(self) -> tuple[Hostd, list[list[str]]]:
        calls: list[list[str]] = []

        async def fake_run(argv, timeout=10):
            calls.append(argv)
            return 0, "", ""

        cfg = Config(root=str(self.root), guest_runner="systemd", allow_network_tools=False, finder_probe=False)
        with (
            patch.object(os, "sched_setaffinity", lambda *a: None, create=True),
            patch.object(os, "sched_getaffinity", lambda *a: {0}, create=True),
        ):
            app = Hostd(cfg)
        app.settings.store.load()
        app.web = SimpleNamespace(url_for=lambda a: f"https://{a}/", fingerprint="00:11")
        app.cpulimit = CpuLimiter(cfg, lifecycle=app.lifecycle, run_cmd=fake_run, cgroup_controllers_path=self.ctrl)
        app.cpulimit.limit_pct = app.settings.applied.get("machine.cpu_limit", 100)
        return app, calls

    async def test_capabilities_status_and_apply_live_keys(self):
        app, calls = self._make_hostd()
        self.assertTrue(app.capabilities()["cpu_limit"])
        st = await app.status()
        self.assertEqual(st["cpu_limit"]["available"], True)
        self.assertEqual(st["cpu_limit"]["limit_pct"], 100)

        # Guest running and ready (Finder seen) -> live change applies immediately
        app.supervisor.state = RUNNING
        app.supervisor.finder_seen = True
        app.supervisor.machine = app.machines.get("mac-os-9")
        await app.apply_engine.change_and_apply({"machine.cpu_limit": 50}, origin="web")
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=50%", "CPUQuotaPeriodSec=20ms"],
        )
        st2 = await app.status()
        self.assertTrue(st2["cpu_limit"]["active"])
        self.assertEqual(st2["cpu_limit"]["effective_quota"], "50%")

        # G5 with 2 vCPUs scales quota by vcpus
        g5_machine = SimpleNamespace(id="g5-tiger", family=POWERMAC_G5, osx=True, pippin=False, guest_os="macosx-10.4", settings=lambda: {"g5_cpus": 2})
        app.supervisor.machine = g5_machine
        app.supervisor.osx_finder_visible = True
        await app.apply_engine.change_and_apply({"machine.cpu_limit": 75}, origin="web")
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=150%", "CPUQuotaPeriodSec=20ms"],
        )

    async def test_supervisor_lifecycle_hooks(self):
        app, calls = self._make_hostd()
        app.settings.set_desired_and_applied({"machine.cpu_limit": 50}, app.validation_context())
        sup = app.supervisor

        # 1. on_finder engages quota
        calls.clear()
        sup.state = RUNNING
        sup.session = "sess-1"
        sup.t_start = 1.0
        sup.machine = app.machines.get("mac-os-9")
        sup.finder_seen = False
        await sup.on_finder(800, 600)
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=50%", "CPUQuotaPeriodSec=20ms"],
        )

        # 2. _started_watch engages quota when mac_os_started fires
        calls.clear()
        sup.finder_seen = False
        sup.started_seen = False
        sup.content_mono = 0.001
        sup.t_start = 0.0
        sup._idle_now = lambda: True
        app.cfg.power_started_after_s = 0.0
        app.cfg.power_started_idle_s = 0.0
        await sup._started_watch("sess-1")
        self.assertTrue(sup.started_seen)
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=50%", "CPUQuotaPeriodSec=20ms"],
        )

        # 3. on_osx_finder_visible engages quota for OS X
        calls.clear()
        sup.machine = SimpleNamespace(id="tiger", family=POWERMAC, osx=True, pippin=False, guest_os="macosx-10.4")
        sup.osx_finder_visible = False
        sup.finder_seen = False
        sup.started_seen = False
        await sup.on_osx_finder_visible(1024, 768, "ref")
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=50%", "CPUQuotaPeriodSec=20ms"],
        )

        # 4. on_guest_content engages ONLY for pippin_m, NOT classic Mac
        calls.clear()
        sup.machine = app.machines.get("mac-os-9")
        sup.content_seen = False
        sup.finder_seen = False
        sup.started_seen = False
        await sup.on_guest_content(100, "fb")
        self.assertEqual(calls, [])

        sup.machine = SimpleNamespace(id="pippin-1", family=PIPPIN, osx=False, pippin=True, state=lambda: {}, set_state=lambda **kw: None)
        sup.content_seen = False
        await sup.on_guest_content(200, "fb")
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=50%", "CPUQuotaPeriodSec=20ms"],
        )

        # 5. _on_exit clears CPU limit
        calls.clear()
        app.stopping = True  # stop after clearing without triggering retry/poweroff
        await sup._on_exit({"reason": "guest-shutdown", "code": 0})
        self.assertEqual(calls[-1], ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota="])
        self.assertFalse(app.cpulimit.active)

    async def test_supervisor_start_clears_and_try_adopt_syncs(self):
        app, calls = self._make_hostd()
        app.settings.set_desired_and_applied(
            {"machine.active": "mac-os-9", "machine.cpu_limit": 25},
            app.validation_context(),
        )
        sup = app.supervisor
        app.loop = asyncio.get_running_loop()

        # _start_locked clears quota just before runner.start
        app.presenter = SimpleNamespace(display={"mode": [1024, 768, 60], "suggested_scale": 1}, try_request=AsyncMock(return_value={}))
        app.show_scene = AsyncMock()
        app.panel.forget = lambda: None
        app.wait_for_sound = AsyncMock()
        app.audio_capable = lambda: False
        app.choose_audio_output = lambda: None
        app.startup = SimpleNamespace(on_start=AsyncMock(), push_config=AsyncMock(), on_launched=AsyncMock())
        app.battery = SimpleNamespace(launch_socket=lambda *a, **kw: None, launched=lambda *a, **kw: None)
        app.keys = SimpleNamespace(launch_buttons=lambda *a, **kw: None, launched=lambda *a, **kw: None, guest_stopped=AsyncMock())
        app.graphics = SimpleNamespace(launched=lambda *a, **kw: None)
        app.cpuplace = SimpleNamespace(guest_started=lambda *a, **kw: None, guest_stopped=lambda *a, **kw: None)
        sup.prepare_disk = AsyncMock(return_value=None)
        sup.mac_cities = AsyncMock(return_value=None)
        sup.usb_pointer = AsyncMock(return_value=(False, None))

        seen_at_start = []

        async def fake_start(session):
            seen_at_start.append((list(calls), app.cpulimit.waiting_for_boot))
            return SimpleNamespace(
                session=session,
                pid=1234,
                status=lambda: {"session": session, "state": "starting", "pid": 1234},
                wait=AsyncMock(return_value={"reason": "guest-shutdown", "code": 0}),
            )

        app.runner = SimpleNamespace(start=fake_start)
        with patch("retroboot.supervisor.launch_spec", return_value={"session": "s", "argv": []}):
            ok = await sup._start_locked("boot")
        self.assertTrue(ok)
        self.assertEqual(len(seen_at_start), 1)
        self.assertEqual(
            seen_at_start[0][0][-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota="],
        )
        self.assertTrue(seen_at_start[0][1])

        # Cancel background monitor/qmp tasks spawned by _start_locked
        sup._cancel_session()

        # If runner.start raises, waiting_for_boot is cleared immediately
        calls.clear()
        sup.state = STOPPED
        app.panel.show_failure = AsyncMock()
        app.runner = SimpleNamespace(start=AsyncMock(side_effect=RuntimeError("boom")))
        with patch("retroboot.supervisor.launch_spec", return_value={"session": "s2", "argv": []}):
            ok_fail = await sup._start_locked("boot")
        self.assertFalse(ok_fail)
        self.assertFalse(app.cpulimit.waiting_for_boot)
        self.assertFalse(app.cpulimit.active)
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota="],
        )

        # try_adopt engages when settled, clears when not settled
        calls.clear()
        sup.state = STOPPED
        settled_handle = SimpleNamespace(
            session="adopt-1",
            pid=999,
            status=lambda: {"session": "adopt-1", "machine": "mac-os-9", "started_mono": 0.0, "state": "running", "pid": 999},
            wait=AsyncMock(return_value={"reason": "guest-shutdown", "code": 0}),
        )
        app.runner = SimpleNamespace(adopt=AsyncMock(return_value=settled_handle))
        app.loop = asyncio.get_running_loop()
        with patch.object(sup, "_spawn", side_effect=lambda coro, name="": coro.close()):
            adopted = await sup.try_adopt()
        self.assertTrue(adopted)
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=25%", "CPUQuotaPeriodSec=20ms"],
        )

        # try_adopt on a recently started (unsettled) guest clears quota and marks waiting_for_boot
        calls.clear()
        sup.state = STOPPED
        from retroboot.util import mono
        young_handle = SimpleNamespace(
            session="adopt-2",
            pid=1000,
            status=lambda: {"session": "adopt-2", "machine": "mac-os-9", "started_mono": mono(), "state": "running", "pid": 1000},
            wait=AsyncMock(return_value={"reason": "guest-shutdown", "code": 0}),
        )
        app.runner = SimpleNamespace(adopt=AsyncMock(return_value=young_handle))
        with patch.object(sup, "_spawn", side_effect=lambda coro, name="": coro.close()):
            adopted2 = await sup.try_adopt()
        self.assertTrue(adopted2)
        self.assertEqual(
            calls[-1],
            ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota="],
        )
        self.assertTrue(app.cpulimit.waiting_for_boot)


class PanelSpeedLimitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        helpers.make_machine(self.root, mid="mac-os-9", name="Mac OS 9")
        self.ctrl = self.root / "cgroup.controllers"
        self.ctrl.write_text("cpuset cpu memory\n", encoding="utf-8")

    def _make_panel_app(self, cap_enabled: bool = True):
        calls: list[list[str]] = []

        async def fake_run(argv, timeout=10):
            calls.append(argv)
            return 0, "", ""

        cfg = Config(root=str(self.root), guest_runner="systemd" if cap_enabled else "subprocess", allow_network_tools=False, finder_probe=False)
        with (
            patch.object(os, "sched_setaffinity", lambda *a: None, create=True),
            patch.object(os, "sched_getaffinity", lambda *a: {0}, create=True),
        ):
            app = Hostd(cfg)
        app.settings.store.load()
        app.loop = asyncio.get_running_loop()
        app.cpulimit = CpuLimiter(cfg, lifecycle=app.lifecycle, run_cmd=fake_run, cgroup_controllers_path=self.ctrl)
        app.presenter = SimpleNamespace(
            connected=asyncio.Event(),
            display={"mode": [1024, 768, 60], "suggested_scale": 1},
            input={},
            hello={"version": "1.0"},
            docs=[],
            try_request=AsyncMock(return_value={}),
        )
        app.network = SimpleNamespace(primary_address=AsyncMock(return_value=None))
        app.cups = None
        app.show_scene = AsyncMock()
        app.supervisor.state = RUNNING
        app.supervisor.finder_seen = True
        app.supervisor.machine = app.machines.get("mac-os-9")
        return app, calls

    async def test_retroboot_window_and_speed_limit_screen_live_apply(self):
        app, calls = self._make_panel_app(cap_enabled=True)
        panel = Panel(app)
        try:
            self.assertIn("speed", PANES)

            # Normal Mac panes include Speed Limit with "chip" icon
            win = RetroBootWindow(panel)
            rows = {r["id"]: r for r in win.panes()}
            self.assertIn("speed", rows)
            self.assertEqual(rows["speed"]["label"], "Speed Limit")
            self.assertEqual(rows["speed"]["detail"], "Full speed")
            self.assertEqual(rows["speed"]["icon"], "chip")

            # Pippin panes also include Speed Limit
            app.supervisor.machine = SimpleNamespace(id="pippin", name="Pippin", family=PIPPIN, pippin=True, osx=False, meta={})
            pippin_rows = {r["id"]: r for r in win.panes()}
            self.assertIn("speed", pippin_rows)
            self.assertEqual(pippin_rows["speed"]["icon"], "chip")
            app.supervisor.machine = app.machines.get("mac-os-9")

            # Open SpeedLimit screen
            await win.open("speed")
            self.assertIsInstance(panel.screen, SpeedLimit)
            doc = panel.screen.doc()
            self.assertEqual(doc["id"], "speed-limit")
            self.assertEqual(doc["title"], "Speed Limit")
            self.assertIn("Applied after Mac OS starts", _all_text(doc))

            # Has host + guest CPU meters
            meters = [n for n in _walk(doc) if n.get("type") == "meters"]
            self.assertEqual(len(meters), 1)
            self.assertEqual(len(meters[0]["items"]), 2)
            self.assertEqual(meters[0]["items"][1]["icon"], "chip")

            popup = _find_id(doc, "machine.cpu_limit")
            self.assertIsNotNone(popup)
            self.assertFalse(popup.get("disabled", False))
            self.assertEqual(popup["label"], "Emulator CPU limit:")
            self.assertEqual(popup["value"], "100")

            # Selecting 50% applies LIVE via ApplyEngine
            await panel.screen.change("machine.cpu_limit", "50")
            self.assertEqual(app.settings.applied["machine.cpu_limit"], 50)
            self.assertEqual(
                calls[-1],
                ["systemctl", "set-property", "--runtime", "retroboot-guest.service", "CPUQuota=50%", "CPUQuotaPeriodSec=20ms"],
            )
            doc2 = panel.screen.doc()
            self.assertIn("50%", _all_text(doc2))

            # Done returns to RetroBootWindow with updated summary
            await panel.screen.action("done", {})
            self.assertIsInstance(panel.screen, RetroBootWindow)
            rows2 = {r["id"]: r for r in panel.screen.panes()}
            self.assertEqual(rows2["speed"]["detail"], "50% CPU")
            await asyncio.sleep(0)
        finally:
            panel.forget()

    async def test_speed_limit_screen_when_unavailable(self):
        app, calls = self._make_panel_app(cap_enabled=False)
        panel = Panel(app)
        try:
            screen = SpeedLimit(panel, back=panel.show_recovery)
            await panel.show(screen)
            doc = screen.doc()
            popup = _find_id(doc, "machine.cpu_limit")
            self.assertTrue(popup.get("disabled"))
            self.assertIn("not available", _all_text(doc).lower())

            await screen.change("machine.cpu_limit", "50")
            self.assertEqual(app.settings.applied["machine.cpu_limit"], 100)
            self.assertEqual(calls, [])
        finally:
            panel.forget()


if __name__ == "__main__":
    unittest.main()
