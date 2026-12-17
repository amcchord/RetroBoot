"""Tests for Compact 68k menu-bar power control and supervisor older-Mac power paths."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from retroboot import finder, power_compact  # noqa: E402
from retroboot.machines import COMPACT_68K, OLDWORLD_PPC, POWERMAC, QUADRA800  # noqa: E402
from retroboot.supervisor import Supervisor  # noqa: E402


def _canvas(w: int = 512, h: int = 342, bg: int = 128) -> bytearray:
    return bytearray([bg] * (w * h * 3))


def _fill_rect(buf: bytearray, w: int, x0: int, y0: int, x1: int, y1: int, val: int) -> None:
    for y in range(max(0, y0), min(342, y1)):
        row = y * w * 3
        for x in range(max(0, x0), min(w, x1)):
            off = row + x * 3
            buf[off] = buf[off + 1] = buf[off + 2] = val


def _draw_compact_finder(items: list[tuple[int, int]] | None = None) -> tuple[int, int, bytes]:
    w, h = 512, 342
    buf = _canvas(w, h, 160)
    # White menu bar (y=0..18) + solid black bottom border (y=19)
    _fill_rect(buf, w, 0, 0, w, 19, 255)
    _fill_rect(buf, w, 0, 19, w, 20, 0)
    titles = items or [(12, 26), (38, 66), (78, 106), (118, 152), (164, 218)]
    for x0, x1 in titles:
        # Realistic letter ink columns inside INK_ROWS (6..15) so titles_ink >= 0.5
        for x in range(x0, x1 + 1):
            if (x - x0) % 2 == 0:
                _fill_rect(buf, w, x, 6, x + 1, 14, 0)
    return w, h, bytes(buf)


def _with_dropdown(
    base: tuple[int, int, bytes],
    bx0: int,
    by0: int,
    bx1: int,
    by1: int,
    *,
    has_restart: bool = True,
    has_shutdown: bool = True,
    invert_title: tuple[int, int] | None = None,
    highlight_row: tuple[int, int] | None = None,
) -> tuple[int, int, bytes]:
    w, h, rgb = base
    buf = bytearray(rgb)
    if invert_title is not None:
        _fill_rect(buf, w, invert_title[0], 1, invert_title[1] + 1, 19, 0)
    # White dropdown interior + 1px border
    _fill_rect(buf, w, bx0, by0, bx1, by1, 255)
    _fill_rect(buf, w, bx0, by0, bx0 + 1, by1, 0)
    _fill_rect(buf, w, bx1 - 1, by0, bx1, by1, 0)
    _fill_rect(buf, w, bx0, by1 - 1, bx1, by1, 0)
    if has_shutdown:
        # Draw dark letter strokes in Shut Down (by1-15..by1-3)
        for y in range(by1 - 13, by1 - 5):
            for x in range(bx0 + 10, bx1 - 12, 3):
                _fill_rect(buf, w, x, y, x + 2, y + 1, 0)
        if has_restart:
            # Draw Restart text at by1-29..by1-19
            for y in range(by1 - 28, by1 - 20):
                for x in range(bx0 + 10, bx1 - 12, 3):
                    _fill_rect(buf, w, x, y, x + 2, y + 1, 0)
        else:
            # 1px divider line for System 3.2
            _fill_rect(buf, w, bx0 + 1, by1 - 21, bx1 - 1, by1 - 20, 0)
    if highlight_row is not None:
        hx0 = max(bx0 + 1, invert_title[0] if invert_title else bx0 + 1)
        _fill_rect(buf, w, hx0, highlight_row[0], bx1 - 1, highlight_row[1], 0)
    return w, h, bytes(buf)


def _draw_safe_switch_off_modal(base: tuple[int, int, bytes]) -> tuple[int, int, bytes]:
    w, h, rgb = base
    buf = bytearray(rgb)
    _fill_rect(buf, w, 35, 22, 477, 186, 255)
    _fill_rect(buf, w, 35, 22, 477, 24, 0)
    _fill_rect(buf, w, 35, 184, 477, 186, 0)
    _fill_rect(buf, w, 35, 22, 37, 186, 0)
    _fill_rect(buf, w, 475, 22, 477, 186, 0)
    return w, h, bytes(buf)


class FakeCompactQMP:
    def __init__(self, spec: dict):
        self.spec = spec
        self.x = 250
        self.y = 180
        self.down = False
        self.alive = True
        self.quit_called = False
        self.exit_reason: str | None = None
        items = spec.get("items")
        if spec["by1"] < 110:
            items = [(18, 28), (43, 63), (79, 101), (116, 148), (162, 206)]
        self.desktop = _draw_compact_finder(items)
        self.sp = finder._compact_layout(*self.desktop)["items"][-1]
        self.opened_menu: int | None = None
        self.commands: list[str] = []

    async def query_block(self):
        return [{"device": f"floppy{i}", "inserted": {"ro": False}}
                for i in range(self.spec.get("drives", 2))] + [{"device": "floppy2"}]

    async def execute(self, cmd: str, args: dict | None = None):
        if cmd == "quit":
            self.quit_called = True
            self.alive = False
            self.exit_reason = "host-qmp-quit"
            return {}
        if cmd != "input-send-event":
            return {}
        for ev in (args or {}).get("events", []):
            et = ev["type"]
            data = ev["data"]
            if et == "rel":
                scale = self.spec.get("accel", 1.0)
                dx = round(data["value"] * scale) if abs(data["value"]) <= 3 else data["value"] * 2
                if data["axis"] == "x":
                    self.x = max(0, min(511, self.x + dx))
                else:
                    self.y = max(0, min(341, self.y + dx))
            elif et == "btn" and data["button"] == "left":
                was_down = self.down
                self.down = bool(data["down"])
                if not was_down and self.down:
                    if self.spec.get("busy_clicks", 0):
                        self.spec["busy_clicks"] -= 1
                        continue
                    items = finder._compact_layout(*self.desktop)["items"]
                    self.opened_menu = next(
                        (i for i, (x0, x1) in enumerate(items) if x0 <= self.x <= x1 and self.y <= 19),
                        None,
                    )
                elif was_down and not self.down:
                    by1 = self.spec["by1"]
                    if self.opened_menu == len(finder._compact_layout(*self.desktop)["items"]) - 1:
                        if by1 >= 110 and by1 - 15 <= self.y <= by1 - 3:
                            if not self.spec.get("has_restart", True):
                                self.alive = False
                                self.exit_reason = "guest-reset"
                            else:
                                self.spec["modal"] = True
                        elif self.spec.get("has_restart", True) and by1 >= 110 and by1 - 31 <= self.y <= by1 - 19:
                            self.alive = False
                            self.exit_reason = "guest-reset"
                    if by1 < 110 and self.opened_menu in (1, 2):
                        if self.opened_menu == 2 and abs(self.y - 123) < 8:
                            self.commands.append("select")
                        elif self.opened_menu == 1 and abs(self.y - 123) < 8:
                            self.commands.append("close")
                            self.spec["folder"] = False
                        elif self.opened_menu == 1 and abs(self.y - 171) < 8:
                            self.commands.append("eject")
                    self.opened_menu = None
        return {}

    async def dump_frame(self):
        if not self.alive:
            return None
        if self.spec.get("modal"):
            return _draw_safe_switch_off_modal(self.desktop)
        if self.spec.get("bridge") and not self.down and self.y < 19:
            w, h, rgb = self.desktop
            buf = bytearray(rgb)
            _fill_rect(buf, w, 148, 6, 164, 14, 0)
            return w, h, bytes(buf)
        if (self.commands or self.spec.get("mounting")) and not self.down and not self.spec.get("folder"):
            if self.spec.get("flashing", 0):
                self.spec["flashing"] -= 1
                return self.desktop
            w, h, rgb = self.desktop
            buf = bytearray(rgb)
            count = self.spec.get("drives", 2)
            visible = self.spec.get("visible", count) if self.commands else 1
            for i in range(visible):
                # Synthetic edges and fill regions, independent of disk position.
                x, y = 370 + 60 * i, 150
                _fill_rect(buf, w, x, y, x + 32, y + 32, 0)
                _fill_rect(buf, w, x + 1, y, x + 30, y + 1, 255)
                _fill_rect(buf, w, x + 1, y + 31, x + 31, y + 32, 255)
                _fill_rect(buf, w, x + 5, y + 18, x + 27, y + 19, 255)
                if "eject" in self.commands and i < self.spec.get("ejected", count):
                    for col in range(x + 5, x + 27, 4):
                        _fill_rect(buf, w, col, y + 10, col + 1, y + 30, 255)
            if "eject" in self.commands and self.spec.get("disconnect"):
                self.alive = False
            return w, h, bytes(buf)
        if not self.down or self.opened_menu is None:
            return self.desktop
        items = finder._compact_layout(*self.desktop)["items"]
        bx0 = max(0, items[self.opened_menu][0] - 4)
        bx1 = min(511, bx0 + 130)
        by1 = self.spec["by1"]
        hl = None
        if by1 < 110 and self.opened_menu in (1, 2):
            bx0, bx1, by1 = (33, 145, 182) if self.opened_menu == 1 else (69, 189, 166)
            if self.spec.get("partial") and self.opened_menu == 1:
                by1 -= 18
            if self.opened_menu == 2 and abs(self.y - 123) < 8:
                hl = (116, 132)
            elif self.opened_menu == 1 and self.spec.get("folder") and abs(self.y - 123) < 8:
                hl = (116, 132)
            elif self.opened_menu == 1 and abs(self.y - 171) < 8:
                hl = (164, 180)
        elif self.opened_menu == len(items) - 1 and 20 <= self.y <= by1 - 2:
            hl = (max(20, self.y - 6), min(by1 - 1, self.y + 6))
        return _with_dropdown(
            self.desktop,
            bx0,
            20,
            bx1,
            by1,
            has_restart=self.spec.get("has_restart", True),
            has_shutdown=self.spec["by1"] >= 110,
            invert_title=items[self.opened_menu],
            highlight_row=hl,
        )


class PowerCompactHelpersTests(unittest.TestCase):
    def test_early_system_1_menu_needs_more_than_the_watch_cursor(self):
        width, height, rgb = _draw_compact_finder()
        buf = bytearray(rgb)
        for y in range(20, height):
            offset = y * width * 3
            pair = bytes(3) + b"\xff" * 3
            buf[offset:offset + width * 3] = (pair if y % 2 else pair[::-1]) * (width // 2)
        _fill_rect(buf, width, 240, 180, 256, 196, 0)
        self.assertIsNone(finder.finder_on_screen(width, height, bytes(buf)))
        _fill_rect(buf, width, 450, 36, 482, 68, 255)
        self.assertIsNotNone(finder.finder_on_screen(width, height, bytes(buf)))

    def test_safe_switch_off_detection_and_row_divider(self):
        desk = _draw_compact_finder()
        self.assertIsNotNone(power_compact.find_special_span(desk))
        dd32 = _with_dropdown(desk, 160, 20, 290, 140, has_restart=False, has_shutdown=True)
        self.assertFalse(power_compact._row_has_text(dd32, 160, 290, 110, 122))
        dd608 = _with_dropdown(desk, 160, 20, 290, 152, has_restart=True, has_shutdown=True)
        self.assertTrue(power_compact._row_has_text(dd608, 160, 290, 122, 134))
        modal = _draw_safe_switch_off_modal(desk)
        self.assertTrue(power_compact.is_safe_switch_off_dialog(modal))
        self.assertFalse(power_compact.is_safe_switch_off_dialog(desk))

    def test_eyeballs_da_excluded_from_special_span(self):
        desk608 = _draw_compact_finder([(6, 28), (42, 64), (78, 102), (116, 147), (161, 206), (226, 262)])
        layout = finder._compact_layout(*desk608)
        self.assertIsNotNone(layout)
        self.assertEqual(len(layout["items"]), 5)
        self.assertEqual(layout["items"][-1], (160, 206))


class PowerCompactFlowTests(unittest.IsolatedAsyncioTestCase):
    async def _run(self, spec: dict, kind: str):
        qmp = FakeCompactQMP(spec)
        armed = []
        with patch("retroboot.power_compact.asyncio.sleep", new=AsyncMock()):
            ok, err = await power_compact.execute_power_action(
                qmp,
                kind,
                qmp.dump_frame,
                lambda: qmp.alive,
                lambda: armed.append(True),
                timeout_s=5.0,
            )
        return qmp, armed, ok, err

    async def test_system_1_1_quiesced_quit_on_shutdown_and_restart(self):
        for kind, drives in (("shutdown", 1), ("restart", 2)):
            qmp, armed, ok, err = await self._run(
                {"by1": 90, "has_restart": False, "drives": drives, "flashing": 5}, kind)
            self.assertTrue(ok, err)
            self.assertIsNone(err)
            self.assertTrue(qmp.quit_called)
            self.assertTrue(armed)
            self.assertEqual(qmp.commands, ["select", "eject"])
            self.assertFalse(qmp.down)

    async def test_system_1_1_missing_disk_does_not_eject_or_quit(self):
        qmp, armed, ok, err = await self._run({"by1": 90, "visible": 1}, "shutdown")
        self.assertEqual((ok, err), (False, "busy"))
        self.assertEqual(qmp.commands, ["select"])
        self.assertFalse(armed or qmp.quit_called or qmp.down)

    async def test_system_1_1_waits_for_both_ejections(self):
        qmp, armed, ok, err = await self._run({"by1": 90, "ejected": 1, "disconnect": True}, "shutdown")
        self.assertEqual((ok, err), (False, "busy"))
        self.assertEqual(qmp.commands, ["select", "eject"])
        self.assertFalse(armed or qmp.quit_called or qmp.down)

    async def test_system_1_1_closes_folders_before_ejecting_disks(self):
        qmp, armed, ok, err = await self._run({"by1": 90, "folder": True}, "restart")
        self.assertTrue(ok, err)
        self.assertTrue(armed and qmp.quit_called)
        self.assertEqual(qmp.commands, ["select", "close", "select", "eject"])

    async def test_system_1_1_rejects_partial_file_menu(self):
        qmp, armed, ok, err = await self._run({"by1": 90, "partial": True}, "shutdown")
        self.assertEqual((ok, err), (False, "busy"))
        self.assertEqual(qmp.commands, ["select"])
        self.assertFalse(armed or qmp.quit_called or qmp.down)

    async def test_system_1_1_moves_arrow_away_from_menu_titles(self):
        qmp, armed, ok, err = await self._run({"by1": 90, "bridge": True}, "restart")
        self.assertTrue(ok, err)
        self.assertTrue(armed and qmp.quit_called)
        self.assertEqual(qmp.commands, ["select", "eject"])

    async def test_system_3_2_shutdown_arms_clean_and_emits_reset(self):
        qmp, armed, ok, err = await self._run({"by1": 140, "has_restart": False}, "shutdown")
        self.assertTrue(ok, err)
        self.assertEqual(qmp.exit_reason, "guest-reset")
        self.assertTrue(armed)
        self.assertFalse(qmp.quit_called)

    async def test_floppy_mount_ignores_initial_clicks(self):
        for mounting, clicks, expected in ((False, 3, True), (False, 4, False), (True, 5, True), (True, 6, False)):
            qmp, armed, ok, err = await self._run(
                {"by1": 90, "busy_clicks": clicks, "mounting": mounting}, "shutdown")
            self.assertEqual(ok, expected)
            self.assertEqual(bool(armed), expected)
            self.assertEqual(qmp.quit_called, expected)
            self.assertEqual(err, None if expected else "no-response")

    async def test_system_3_2_restart_does_not_arm_clean_quit(self):
        qmp, armed, ok, err = await self._run({"by1": 140, "has_restart": False}, "restart")
        self.assertTrue(ok, err)
        self.assertEqual(qmp.exit_reason, "guest-reset")
        self.assertFalse(armed)

    async def test_system_6_and_7_with_label_menu_and_accel_correction(self):
        # 6 left menus (including Label before Special) + slightly skewed mouse acceleration
        items6 = [(12, 26), (38, 66), (78, 106), (118, 152), (164, 200), (212, 266)]
        qmp, armed, ok, err = await self._run(
            {"by1": 152, "has_restart": True, "items": items6, "accel": 0.78}, "shutdown"
        )
        self.assertTrue(ok, err)
        self.assertTrue(qmp.quit_called)
        self.assertTrue(armed)

        qmp2, armed2, ok2, err2 = await self._run(
            {"by1": 152, "has_restart": True, "items": items6}, "restart"
        )
        self.assertTrue(ok2, err2)
        self.assertEqual(qmp2.exit_reason, "guest-reset")
        self.assertFalse(armed2)


class OlderMacSupervisorUnitTests(unittest.IsolatedAsyncioTestCase):
    def _sup(self, family: str) -> Supervisor:
        sup = object.__new__(Supervisor)
        sup.family = family
        sup.cfg = SimpleNamespace(power_ready_quiet_s=2.0, power_idle_busy=0.5)
        sup._guest_load = lambda: SimpleNamespace(peak=lambda now, q: 0.99)
        return sup

    def test_idle_now_treats_busy_older_families_as_unmeasurable(self):
        for fam in (QUADRA800, COMPACT_68K, OLDWORLD_PPC):
            self.assertIsNone(self._sup(fam)._idle_now(), fam)
        self.assertIs(self._sup(POWERMAC)._idle_now(), False)

    async def test_compact_button_dialog_shows_power_alert(self):
        sup = object.__new__(Supervisor)
        sup.power_lock = asyncio.Lock()
        sup.session = "s1"
        sup.state = "running"
        sup.intent = None
        sup.finder_seen = True
        sup.started_seen = True
        sup.family = COMPACT_68K
        sup.machine = SimpleNamespace(osx=False, pippin=False)
        alerts = []

        async def show_power_alert():
            alerts.append(True)

        sup.app = SimpleNamespace(panel=SimpleNamespace(visible=False, show_power_alert=show_power_alert))
        await sup._button_dialog("s1")
        self.assertEqual(alerts, [True])

    async def test_compact_relayout_timeout_skips_manual_resize_notice(self):
        sup = object.__new__(Supervisor)
        sup.state = "running"
        sup.family = COMPACT_68K
        sup.machine = SimpleNamespace(osx=False, pippin=False)
        sup.manual_resize_notice = None
        await sup._handle_relayout_timeout()
        self.assertIsNone(sup.manual_resize_notice)

    def _minimal_sup_for_exit(self, family: str, intent: str | None, armed_quit: bool):
        sup = object.__new__(Supervisor)
        sup.family = family
        sup.session = "s1"
        sup.state = "stopping"
        sup.intent = intent
        sup.compact_clean_quit = "s1" if armed_quit else None
        sup.restart_by_shutdown = None
        sup.late_stop = None
        sup.t_start = 10.0
        sup.attempts = 1
        sup.content_seen = True
        sup.launch_disk = None
        sup.launch_clean = (False, None)
        sup.qmp = None
        sup.paused = False
        sup.handle = None
        sup.qmp_ok = sup.display_ok = None
        sup.unresponsive_since = sup.unresponsive_evidence = sup.freeze_check = None
        sup.exit_event = asyncio.Event()
        sup.started = []
        sup.powered_off = []
        sup.machine_states = []
        sup.machine = SimpleNamespace(
            osx=False, pippin=False, disk=None,
            set_state=lambda **kw: sup.machine_states.append(kw),
        )
        sup._cancel_session = lambda: None
        sup._sync_cpu_limit = AsyncMock()
        sup._release_cd_drives = AsyncMock()
        sup.start_guest = lambda reason: asyncio.sleep(0, result=sup.started.append(reason))
        sup.poweroff = lambda reason: asyncio.sleep(0, result=sup.powered_off.append(reason))
        sup.log = SimpleNamespace(event=lambda *a, **kw: None)
        sup.app = SimpleNamespace(
            stopping=False,
            cpuplace=SimpleNamespace(guest_stopped=lambda s: None),
            keys=SimpleNamespace(guest_stopped=AsyncMock()),
            panel=SimpleNamespace(show_stopped=AsyncMock()),
            show_scene=AsyncMock(),
        )
        return sup

    async def test_compact_on_exit_clean_and_restart_routing(self):
        # 1. System 5.0-7.1 / 1.1 clean shutdown (host-qmp-quit + compact_clean_quit) -> clean poweroff, no restart
        sup1 = self._minimal_sup_for_exit(COMPACT_68K, "shutdown-poweroff", True)
        await sup1._on_exit({"reason": "host-qmp-quit", "code": 0})
        self.assertTrue(sup1.last_exit.get("compact_clean"))
        self.assertTrue(sup1.machine_states[-1]["clean"])
        self.assertEqual(sup1.powered_off, ["guest-shutdown"])
        self.assertEqual(sup1.started, [])

        # 2. System 3.2 clean shutdown (guest-reset + compact_clean_quit + shutdown intent) -> poweroff, no restart
        sup2 = self._minimal_sup_for_exit(COMPACT_68K, "shutdown-poweroff", True)
        await sup2._on_exit({"reason": "guest-reset", "code": 0})
        self.assertTrue(sup2.last_exit.get("compact_clean"))
        self.assertEqual(sup2.powered_off, ["guest-shutdown"])
        self.assertEqual(sup2.started, [])

        # 3. System 1.1 clean restart (host-qmp-quit + compact_clean_quit + restart intent) -> relaunches
        sup3 = self._minimal_sup_for_exit(COMPACT_68K, "restart", True)
        await sup3._on_exit({"reason": "host-qmp-quit", "code": 0})
        self.assertTrue(sup3.last_exit.get("compact_clean"))
        self.assertEqual(sup3.started, ["guest-reset"])

        # 4. System 3.2-7.1 restart (guest-reset, compact_clean_quit not armed) -> relaunches
        sup4 = self._minimal_sup_for_exit(COMPACT_68K, "restart", False)
        await sup4._on_exit({"reason": "guest-reset", "code": 0})
        self.assertNotIn("compact_clean", sup4.last_exit)
        self.assertEqual(sup4.started, ["guest-reset"])

    async def test_oldworld_job_clean_restart_uses_by_shutdown(self):
        sup = object.__new__(Supervisor)
        sup.family = OLDWORLD_PPC
        sup.machine = SimpleNamespace(family=OLDWORLD_PPC, osx=False, pippin=False)
        sup.state = "running"
        sup.active_start_job = None
        sup.qmp = object()
        sup.qmp_ok = True
        sup.session = "s1"
        sup.power_lock = asyncio.Lock()
        sup.exit_event = asyncio.Event()
        sup.cfg = SimpleNamespace(clean_stop_timeout=5.0, guest_content_timeout=5.0)
        sup.last_exit = {"reason": "guest-shutdown", "restart_by_shutdown": True}
        sup.log = SimpleNamespace(event=lambda *a, **kw: None)
        sup.wait_ready = AsyncMock(return_value=True)
        sup.wait_started = AsyncMock(return_value={"finder": True})
        sup.app = SimpleNamespace(panel=SimpleNamespace(close=AsyncMock()), show_scene=AsyncMock())
        calls = []

        async def fake_power_dialog(key, kind, job, *, restart_by_shutdown=False):
            calls.append((key, kind, restart_by_shutdown))
            sup.exit_event.set()
            return True

        sup._power_dialog = fake_power_dialog
        job = SimpleNamespace(id="j1", update=lambda *a, **kw: None, outcome="")
        with patch("retroboot.supervisor.asyncio.sleep", new=AsyncMock()):
            res = await sup.job_clean(job, "restart", False, "restart")
        self.assertEqual(calls, [("ret", "restart", True)])
        self.assertEqual(job.outcome, "Mac OS restarted.")
        self.assertTrue(res["finder"])


def _fill_rgb(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]) -> None:
    r, g, b = rgb
    for y in range(max(0, y0), min(h, y1)):
        row = y * w * 3
        for x in range(max(0, x0), min(w, x1)):
            off = row + x * 3
            buf[off], buf[off + 1], buf[off + 2] = r, g, b


def _draw_desktop_finder(w: int = 800, h: int = 600, bg: tuple[int, int, int] = (70, 120, 175),
                         titles: list[tuple[int, int]] | None = None) -> tuple[int, int, bytes]:
    buf = bytearray(bg * (w * h))
    _fill_rgb(buf, w, h, 0, 0, w, 19, (255, 255, 255))
    _fill_rgb(buf, w, h, 0, 19, w, 20, (0, 0, 0))
    titles = titles or [(12, 26), (38, 66), (78, 106), (118, 152), (164, 200), (212, 266)]
    for x0, x1 in titles:
        for x in range(x0, x1 + 1):
            if (x - x0) % 2 == 0:
                _fill_rgb(buf, w, h, x, 6, x + 1, 14, (0, 0, 0))
    # Right-edge application menu / clock
    _fill_rgb(buf, w, h, w - 40, 6, w - 12, 14, (0, 0, 0))
    return w, h, bytes(buf)


def _with_desktop_dropdown(
    base: tuple[int, int, bytes],
    bx0: int,
    by0: int,
    bx1: int,
    by1: int,
    *,
    invert_title: tuple[int, int],
    highlight_row: tuple[int, int] | None = None,
    highlight_rgb: tuple[int, int, int] = (153, 153, 204),
) -> tuple[int, int, bytes]:
    w, h, rgb = base
    buf = bytearray(rgb)
    _fill_rgb(buf, w, h, invert_title[0], 1, invert_title[1] + 1, 19, highlight_rgb)
    _fill_rgb(buf, w, h, bx0, by0, bx1, by1, (255, 255, 255))
    _fill_rgb(buf, w, h, bx0, by0, bx0 + 1, by1, (0, 0, 0))
    _fill_rgb(buf, w, h, bx1 - 1, by0, bx1, by1, (0, 0, 0))
    _fill_rgb(buf, w, h, bx0, by1 - 1, bx1, by1, (0, 0, 0))
    for y in range(by1 - 13, by1 - 5):
        for x in range(bx0 + 10, bx1 - 12, 3):
            _fill_rgb(buf, w, h, x, y, x + 2, y + 1, (0, 0, 0))
    for y in range(by1 - 28, by1 - 20):
        for x in range(bx0 + 10, bx1 - 12, 3):
            _fill_rgb(buf, w, h, x, y, x + 2, y + 1, (0, 0, 0))
    if highlight_row is not None:
        hx0 = max(bx0 + 1, invert_title[0])
        _fill_rgb(buf, w, h, hx0, highlight_row[0], bx1 - 1, highlight_row[1], highlight_rgb)
    return w, h, bytes(buf)


class FakeDesktopQMP:
    def __init__(self, *, w: int = 800, h: int = 600, has_abs: bool = True, alert: bool = False):
        self.w = w
        self.h = h
        self.has_abs = has_abs
        self.alert = alert
        self.x = w // 2
        self.y = h // 2
        self.down = False
        self.alive = True
        self.exit_reason: str | None = None
        self.desktop = _draw_desktop_finder(w, h)
        self.items = power_compact.find_desktop_special_items(self.desktop)
        self.opened = False
        self.by1 = 152

    async def execute(self, cmd: str, args: dict | None = None):
        if cmd == "query-mice":
            return [{"current": True, "absolute": self.has_abs}]
        if cmd != "input-send-event":
            return {}
        for ev in (args or {}).get("events", []):
            et, data = ev["type"], ev["data"]
            if et == "abs":
                if data["axis"] == "x":
                    self.x = round(data["value"] * max(1, self.w - 1) / 32767)
                else:
                    self.y = round(data["value"] * max(1, self.h - 1) / 32767)
            elif et == "rel":
                if data["axis"] == "x":
                    self.x = max(0, min(self.w - 1, self.x + data["value"]))
                else:
                    self.y = max(0, min(self.h - 1, self.y + data["value"]))
            elif et == "btn" and data["button"] == "left":
                was_down = self.down
                self.down = bool(data["down"])
                sp = self.items[-1]
                if not was_down and self.down:
                    self.opened = sp[0] <= self.x <= sp[1] and self.y <= 19
                elif was_down and not self.down and self.opened:
                    if self.by1 - 15 <= self.y <= self.by1 - 3:
                        if self.alert:
                            self.show_alert = True
                        else:
                            self.alive = False
                            self.exit_reason = "guest-shutdown"
                    elif self.by1 - 31 <= self.y <= self.by1 - 19:
                        self.alive = False
                        self.exit_reason = "guest-reset"
                    self.opened = False
        return {}

    async def dump_frame(self):
        if not self.alive:
            return None
        if getattr(self, "show_alert", False):
            buf = bytearray(self.desktop[2])
            _fill_rgb(buf, self.w, self.h, 200, 140, 560, 260, (220, 220, 220))
            _fill_rgb(buf, self.w, self.h, 200, 140, 560, 141, (0, 0, 0))
            _fill_rgb(buf, self.w, self.h, 200, 259, 560, 260, (0, 0, 0))
            _fill_rgb(buf, self.w, self.h, 200, 140, 201, 260, (0, 0, 0))
            _fill_rgb(buf, self.w, self.h, 559, 140, 560, 260, (0, 0, 0))
            _fill_rgb(buf, self.w, self.h, 220, 170, 380, 185, (20, 20, 20))
            for bx0 in (320, 440):
                _fill_rgb(buf, self.w, self.h, bx0, 220, bx0 + 80, 240, (20, 20, 20))
            return self.w, self.h, bytes(buf)
        if not self.down or not self.opened:
            return self.desktop
        sp = self.items[-1]
        bx0 = max(0, sp[0] - 4)
        bx1 = min(self.w - 1, bx0 + 130)
        hl = (max(20, self.y - 6), min(self.by1 - 1, self.y + 6)) if 20 <= self.y <= self.by1 - 2 else None
        return _with_desktop_dropdown(
            self.desktop, bx0, 20, bx1, self.by1, invert_title=sp, highlight_row=hl
        )


class DesktopSpecialPowerTests(unittest.IsolatedAsyncioTestCase):
    async def test_mac_os_81_special_precedes_help(self):
        # Finder's stock English titles. Use letter strokes, not guest assets.
        titles = [(15, 29), (43, 63), (78, 100), (114, 144), (159, 203), (218, 244)]
        for kind, expected in (("shutdown", "guest-shutdown"), ("restart", "guest-reset")):
            q = FakeDesktopQMP()
            q.desktop = _draw_desktop_finder(titles=titles)
            q.items = power_compact.find_desktop_special_items(q.desktop)
            self.assertEqual(q.items[-1], (158, 204))
            q.by1 = 114
            with patch("retroboot.power_compact.asyncio.sleep", new=AsyncMock()):
                result = await power_compact.execute_desktop_power_action(q, kind, q.dump_frame, lambda: q.alive)
            self.assertEqual(result, (True, None))
            self.assertEqual(q.exit_reason, expected)
            self.assertFalse(q.down)

    async def test_short_desktop_dropdown_cancels_without_selecting_a_row(self):
        for kind in ("shutdown", "restart"):
            q = FakeDesktopQMP()
            q.by1 = 82  # Height of the 8.1 Help menu, even if both rows have text.
            with patch("retroboot.power_compact.asyncio.sleep", new=AsyncMock()):
                result = await power_compact.execute_desktop_power_action(q, kind, q.dump_frame, lambda: q.alive)
            self.assertEqual(result, (False, "no-response"))
            self.assertTrue(q.alive)
            self.assertFalse(q.down)
            self.assertEqual(q.y, 0)

    def test_reject_unknown_desktop_titles(self):
        prefix = [(15, 29), (43, 63), (78, 100), (114, 144)]
        for suffix in ([(159, 185)], [(159, 185), (199, 225)], [(159, 203), (218, 244), (257, 299)]):
            self.assertIsNone(power_compact.find_desktop_special_items(_draw_desktop_finder(titles=prefix + suffix)))

    def test_find_desktop_special_items_at_multiple_resolutions(self):
        for w, h in ((512, 384), (800, 600), (1024, 768)):
            items = power_compact.find_desktop_special_items(_draw_desktop_finder(w, h))
            self.assertIsNotNone(items, (w, h))
            self.assertEqual(len(items), 6)
            self.assertEqual(items[-1], (211, 267))
        self.assertIsNone(power_compact.find_desktop_special_items(_draw_compact_finder()))
        dark = bytearray([20] * (800 * 600 * 3))
        self.assertIsNone(power_compact.find_desktop_special_items((800, 600, bytes(dark))))

    async def test_desktop_special_abs_and_rel_restart_and_shutdown(self):
        for has_abs in (True, False):
            for kind, expected_exit in (("restart", "guest-reset"), ("shutdown", "guest-shutdown")):
                qmp = FakeDesktopQMP(w=1024, h=768, has_abs=has_abs)
                with patch("retroboot.power_compact.asyncio.sleep", new=AsyncMock()):
                    ok, err = await power_compact.execute_desktop_power_action(
                        qmp, kind, qmp.dump_frame, lambda: qmp.alive, timeout_s=5.0
                    )
                self.assertTrue(ok, (has_abs, kind, err))
                self.assertIsNone(err)
                self.assertEqual(qmp.exit_reason, expected_exit)

    async def test_desktop_special_reports_alert_when_save_dialog_blocks(self):
        qmp = FakeDesktopQMP(has_abs=True, alert=True)
        with patch("retroboot.power_compact.asyncio.sleep", new=AsyncMock()):
            ok, err = await power_compact.execute_desktop_power_action(
                qmp, "shutdown", qmp.dump_frame, lambda: qmp.alive, timeout_s=0.3
            )
        self.assertFalse(ok)
        self.assertEqual(err, "alert")

    async def test_quadra_71_supervisor_dispatch_fallback_and_button_dialog(self):
        from retroboot.supervisor import _quadra_uses_special_menu

        self.assertTrue(_quadra_uses_special_menu(SimpleNamespace(family=QUADRA800, meta={"os_version": "7.1"})))
        self.assertTrue(_quadra_uses_special_menu(SimpleNamespace(family=QUADRA800, id="system-7-1-deluxe-v1", meta={})))
        self.assertFalse(_quadra_uses_special_menu(SimpleNamespace(family=QUADRA800, meta={"os_version": "8.1"})))

        # Direct Special menu dispatch for System 7.1
        sup = object.__new__(Supervisor)
        sup.family = QUADRA800
        sup.machine = SimpleNamespace(family=QUADRA800, osx=False, pippin=False, meta={"os_version": "7.1"})
        sup.state = "running"
        sup.intent = None
        sup.finder_seen = True
        sup.started_seen = True
        sup.active_start_job = None
        sup.qmp = object()
        sup.qmp_ok = True
        sup.session = "s1"
        sup.power_lock = asyncio.Lock()
        sup.exit_event = asyncio.Event()
        sup.cfg = SimpleNamespace(clean_stop_timeout=5.0, guest_content_timeout=5.0)
        sup.last_exit = {"reason": "guest-reset"}
        sup.log = SimpleNamespace(event=lambda *a, **kw: None)
        sup.wait_ready = AsyncMock(return_value=True)
        sup.wait_started = AsyncMock(return_value={"finder": True})
        alerts = []
        sup.app = SimpleNamespace(
            panel=SimpleNamespace(visible=False, close=AsyncMock(), show_power_alert=AsyncMock(side_effect=lambda: alerts.append(True))),
            show_scene=AsyncMock(),
        )
        special_calls = []

        async def fake_special(kind, job, session):
            special_calls.append(kind)
            sup.exit_event.set()
            return True

        sup._quadra_special_ui = fake_special
        sup._power_dialog = AsyncMock()
        job = SimpleNamespace(id="j1", update=lambda *a, **kw: None, outcome="")
        with patch("retroboot.supervisor.asyncio.sleep", new=AsyncMock()):
            res = await sup.job_clean(job, "restart", False, "restart")
        self.assertEqual(special_calls, ["restart"])
        sup._power_dialog.assert_not_awaited()
        self.assertIsNone(sup.restart_by_shutdown)
        self.assertTrue(res["finder"])

        sup.intent = None
        await sup._button_dialog("s1")
        self.assertEqual(alerts, [True])

        # Fallback when QUADRA800 _power_dialog gets no-dialog
        sup2 = object.__new__(Supervisor)
        sup2.family = QUADRA800
        sup2.machine = SimpleNamespace(family=QUADRA800, osx=False, pippin=False, meta={"os_version": "8.1"})
        sup2.state = "running"
        sup2.active_start_job = None
        sup2.qmp = object()
        sup2.qmp_ok = True
        sup2.session = "s2"
        sup2.power_lock = asyncio.Lock()
        sup2.exit_event = asyncio.Event()
        sup2.cfg = SimpleNamespace(clean_stop_timeout=5.0, guest_content_timeout=5.0)
        sup2.last_exit = {"reason": "guest-shutdown"}
        sup2.log = SimpleNamespace(event=lambda *a, **kw: None)
        sup2.wait_ready = AsyncMock(return_value=True)
        sup2.app = SimpleNamespace(panel=SimpleNamespace(close=AsyncMock()), show_scene=AsyncMock())
        sup2._session_alive = lambda s: s == "s2"

        async def fail_no_dialog(*a, **kw):
            sup2.power_failure = "no-dialog"
            sup2.restart_by_shutdown = {"session": "s2", "mono": 0.0}
            return False

        async def ok_special(kind, job, session):
            sup2.exit_event.set()
            return True

        sup2._power_dialog = fail_no_dialog
        sup2._quadra_special_ui = ok_special
        job2 = SimpleNamespace(id="j2", update=lambda *a, **kw: None, outcome="")
        await sup2.job_clean(job2, "shutdown", False, "shutdown")
        self.assertIsNone(sup2.restart_by_shutdown)
        self.assertEqual(job2.outcome, "Mac OS shut down. RetroBoot is still on.")


if __name__ == "__main__":
    unittest.main()
