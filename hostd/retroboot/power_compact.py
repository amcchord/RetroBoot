"""Compact 68k (System 1.1–7.1) native Special-menu power control over QMP.

Compact Macs (mac128k, mac512k, macplus, macse, macclassic) have no soft-power
ADB Shut Down dialog.  This module drives the 512x342 monochrome Finder menu
bar closed-loop via QMP relative mouse events and screendumps:

* System 1.1 (Finder 1.1g, ``mac128k``/``mac512k``): ``Special`` has no
  ``Restart`` or ``Shut Down`` items. Ask Finder to eject the floppies and
  verify the icons are dimmed before issuing QMP quit.
* System 3.2 (Finder 5.3, ``macplus``): ``Special`` ends with ``---`` and
  ``Shut Down`` (no ``Restart`` item); ``Shut Down`` triggers ``RESET``
  (``guest-reset``).
* System 5.0–7.1 (``macse``, ``macclassic``, ``macplus``): ``Special`` ends
  with ``Restart`` (triggers ``guest-reset``) above ``Shut Down`` (shows
  "You may now switch off your Macintosh safely.").
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable

from . import finder, powerdlg

SCREEN_SIZE = (512, 342)
Frame = tuple[int, int, bytes]
DumpFn = Callable[[], Awaitable[Frame | None]]
AliveFn = Callable[[], bool]

HOME_STEPS = 12
HOME_DELTA = (-45, -32)
MENU_Y = 7
ROW_H = 16


def _pixel_luma(rgb: bytes, offset: int) -> int:
    return (rgb[offset] + rgb[offset + 1] + rgb[offset + 2]) // 3


def _black_fraction(frame: Frame, x0: int, y0: int, x1: int, y1: int) -> float:
    w, h, rgb = frame
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w, x1), min(h, y1)
    if cx1 <= cx0 or cy1 <= cy0 or len(rgb) < w * h * 3:
        return 0.0
    tot = (cx1 - cx0) * (cy1 - cy0)
    dark = sum(
        1
        for y in range(cy0, cy1)
        for x in range(cx0, cx1)
        if _pixel_luma(rgb, (y * w + x) * 3) < 128
    )
    return dark / tot


def _frames_equal(a: Frame | None, b: Frame | None) -> bool:
    return a is not None and b is not None and a[0] == b[0] and a[1] == b[1] and a[2] == b[2]


def find_special_span(frame: Frame) -> tuple[int, int] | None:
    """Return ``(x0, x1)`` of the rightmost left-group menu title (``Special``)."""
    layout = finder._compact_layout(*frame)
    if layout and layout.get("items"):
        return layout["items"][-1]
    return None


def find_desktop_special_items(frame: Frame) -> list[tuple[int, int]] | None:
    """Return left-group menu titles ending with ``Special`` on any classic Finder (>= 512x384)."""
    w, h, rgb = frame
    if w < 512 or h < 384 or len(rgb) < w * h * 3:
        return None
    if not powerdlg.menu_bar_light(frame):
        return None
    cols = finder.ink_columns(w, rgb, 0, min(w - finder.CORNER, max(w // 2, 345)))
    all_items = finder.items(cols, finder.ITEM_GAP)
    left: list[tuple[int, int]] = []
    for it in all_items:
        if it[1] > 340 or not (6 <= (it[1] - it[0] + 1) <= 72):
            break
        if left and it[0] - left[-1][1] > 17:
            break
        left.append(it)
    if len(left) not in (5, 6) or left[0][0] >= finder.APPLE_X:
        return None
    # System 7 ends in Label, Special. Mac OS 8.1 ends in Special, Help.
    # In the stock English Finder the two titles on 8.1 span 46 and 28
    # pixels. Never drive the last row of the shorter Help menu.
    if len(left) == 6 and 23 <= left[-1][1] - left[-1][0] + 1 <= 33:
        left.pop()
    if not 40 <= left[-1][1] - left[-1][0] + 1 <= 60:
        return None
    return left


def find_dropdown_box(before: Frame, after: Frame, sx0: int, sx1: int) -> tuple[int, int, int, int] | None:
    """Locate the changed dropdown rectangle opened beneath ``Special``."""
    w, h, rgb0 = before
    w1, h1, rgb1 = after
    if (w, h) != (w1, h1) or len(rgb0) < w * h * 3 or len(rgb1) < w * h * 3:
        return None
    # Finder 1.1g's short Special menu can blend into the white background
    # of an open folder. Verify both side borders and the bottom edge.
    if (w, h) == SCREEN_SIZE and (sx0, sx1) == (161, 206):
        if (_black_fraction(after, 152, 20, 153, 84) == 1
                and _black_fraction(after, 249, 20, 250, 84) == 1
                and _black_fraction(after, 152, 84, 250, 85) == 1
                and _black_fraction(before, 152, 84, 250, 85) < 1):
            return 152, 20, 250, 85
    scan_x0 = max(0, sx0 - 16)
    scan_x1 = min(w, sx1 + 130)
    scan_y0 = 20
    scan_y1 = min(h, 240)
    row_hits: list[int] = []
    col_counts = [0] * (scan_x1 - scan_x0)
    for y in range(scan_y0, scan_y1):
        rc = 0
        base = y * w * 3
        for idx, x in enumerate(range(scan_x0, scan_x1)):
            off = base + x * 3
            if (abs(rgb1[off] - rgb0[off])
                    + abs(rgb1[off + 1] - rgb0[off + 1])
                    + abs(rgb1[off + 2] - rgb0[off + 2])) > 90:
                rc += 1
                col_counts[idx] += 1
        if rc >= 24:
            row_hits.append(y)
    if len(row_hits) < 30:
        return None
    cols = [scan_x0 + i for i, c in enumerate(col_counts) if c >= 20]
    if len(cols) < 48:
        return None
    bx0, bx1 = cols[0], cols[-1] + 1
    by0, by1 = row_hits[0], row_hits[-1] + 1
    if bx1 - bx0 < 50 or by1 - by0 < 36:
        return None
    return (bx0, by0, bx1, by1)


def _row_has_text(frame: Frame, x0: int, x1: int, y0: int, y1: int) -> bool:
    """Distinguish a real menu item row from a 1px divider rule (System 3.2)."""
    w, h, rgb = frame
    cx0, cx1 = max(0, x0 + 8), min(w, x1 - 8)
    cy0, cy1 = max(0, y0), min(h, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return False
    rows_with_ink = 0
    for y in range(cy0, cy1):
        cols = sum(1 for x in range(cx0, cx1) if _pixel_luma(rgb, (y * w + x) * 3) < 128)
        if cols >= 3:
            rows_with_ink += 1
    return rows_with_ink >= 4


def is_safe_switch_off_dialog(frame: Frame) -> bool:
    """Detect the Compact 68k 'You may now switch off your Macintosh safely.' modal."""
    w, h, _ = frame
    if (w, h) != SCREEN_SIZE:
        return False
    for box in powerdlg.find_boxes(frame):
        bx0, by0, bx1, by1 = box["box"]
        bw, bh = bx1 - bx0, by1 - by0
        buttons = box.get("buttons", 0)
        if bw >= 280 and bh >= 70 and by0 >= 12 and by1 <= 260 and buttons <= 1:
            return True
    return False


async def _send_rel(qmp, dx: int, dy: int) -> None:
    await qmp.execute(
        "input-send-event",
        {
            "events": [
                {"type": "rel", "data": {"axis": "x", "value": dx}},
                {"type": "rel", "data": {"axis": "y", "value": dy}},
            ]
        },
    )


async def _send_abs(qmp, px: int, py: int, width: int, height: int) -> None:
    ax = max(0, min(32767, round(px * 32767 / max(1, width - 1))))
    ay = max(0, min(32767, round(py * 32767 / max(1, height - 1))))
    await qmp.execute(
        "input-send-event",
        {
            "events": [
                {"type": "abs", "data": {"axis": "x", "value": ax}},
                {"type": "abs", "data": {"axis": "y", "value": ay}},
            ]
        },
    )


async def _has_abs_tablet(qmp) -> bool:
    try:
        mice = await qmp.execute("query-mice")
    except Exception:
        return False
    return isinstance(mice, list) and any(
        isinstance(m, dict) and m.get("current") and m.get("absolute") for m in mice
    )


def _changed_fraction(before: Frame, after: Frame, x0: int, y0: int, x1: int, y1: int, threshold: int = 60) -> float:
    w, h, rgb0 = before
    w1, h1, rgb1 = after
    if (w, h) != (w1, h1) or len(rgb0) < w * h * 3 or len(rgb1) < w * h * 3:
        return 0.0
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w, x1), min(h, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return 0.0
    tot = (cx1 - cx0) * (cy1 - cy0)
    changed = 0
    for y in range(cy0, cy1):
        row = y * w * 3
        for x in range(cx0, cx1):
            off = row + x * 3
            if (abs(rgb1[off] - rgb0[off])
                    + abs(rgb1[off + 1] - rgb0[off + 1])
                    + abs(rgb1[off + 2] - rgb0[off + 2])) > threshold:
                changed += 1
    return changed / tot


def _title_highlighted(before: Frame, after: Frame, x0: int, x1: int) -> bool:
    if _black_fraction(after, x0, 3, x1 + 1, 16) >= 0.55:
        return True
    return _changed_fraction(before, after, x0, 2, x1 + 1, 17, threshold=90) >= 0.45


def _row_highlighted(pressed: Frame, current: Frame, x0: int, y0: int, x1: int, y1: int) -> bool:
    if _black_fraction(current, x0, y0, x1, y1) >= 0.55:
        return True
    return _changed_fraction(pressed, current, x0, y0, x1, y1, threshold=60) >= 0.45


async def _send_btn(qmp, down: bool) -> None:
    await qmp.execute(
        "input-send-event",
        {"events": [{"type": "btn", "data": {"button": "left", "down": down}}]},
    )


async def _home_pointer(qmp) -> None:
    for _ in range(HOME_STEPS):
        await _send_rel(qmp, HOME_DELTA[0], HOME_DELTA[1])
        await asyncio.sleep(0.025)
    await asyncio.sleep(0.7)


async def _move_rel_small(qmp, dx: int, dy: int, step: int = 2, delay: float = 0.02) -> None:
    rx, ry = int(dx), int(dy)
    while rx != 0 or ry != 0:
        sx = max(-step, min(step, rx))
        sy = max(-step, min(step, ry))
        await _send_rel(qmp, sx, sy)
        rx -= sx
        ry -= sy
        await asyncio.sleep(delay)


def _inverted_menu_item(
    frame: Frame,
    items: list[tuple[int, int]],
    before: Frame | None = None,
    allow_color: bool = False,
) -> int | None:
    for idx, (x0, x1) in enumerate(items):
        if allow_color and before is not None:
            if _title_highlighted(before, frame, x0, x1):
                return idx
        elif _black_fraction(frame, x0, 3, x1 + 1, 16) >= 0.55:
            return idx
    return None


async def _open_menu(
    qmp,
    dump_frame: DumpFn,
    alive: AliveFn,
    desktop: Frame,
    items: list[tuple[int, int]],
    *,
    allow_color: bool = False,
) -> tuple[tuple[int, int], tuple[int, int, int, int], Frame] | None:
    """Home the pointer and press the final supplied title with closed-loop X correction."""
    sp = items[-1]
    target_x = (sp[0] + sp[1]) // 2
    scale = 1.0
    attempts = 3 if allow_color else 4
    # System 1.1 shows the first disk up to 20 s before the second is
    # usable. Allow two further centered probes at the end of that mount.
    if not allow_color and len(items) == 5 and _selected_floppies(desktop):
        attempts += 2
    for attempt in range(attempts):
        if not alive():
            return None
        await _home_pointer(qmp)
        # Move horizontally along y=0 first, then step down 1 px at a time to MENU_Y so
        # vertical acceleration can never overshoot past row 19 below the menu bar.
        await _move_rel_small(qmp, round(target_x * scale), 0, step=2, delay=0.025)
        await _move_rel_small(qmp, 0, MENU_Y, step=1, delay=0.03)
        await _send_btn(qmp, True)
        await asyncio.sleep(0.3)
        pressed = await dump_frame()
        if pressed is None:
            await _send_btn(qmp, False)
            return None
        box = find_dropdown_box(desktop, pressed, sp[0], sp[1])
        inv = _inverted_menu_item(pressed, items, desktop, allow_color=allow_color)
        if box is not None and inv == len(items) - 1:
            return sp, box, pressed
        # If another left-bar title inverted instead, slide horizontally across the bar while held.
        if inv is not None and inv != len(items) - 1:
            cur_x = (items[inv][0] + items[inv][1]) // 2
            await _move_rel_small(qmp, target_x - cur_x, 0, step=2, delay=0.02)
            await asyncio.sleep(0.25)
            pressed = await dump_frame()
            if pressed is not None:
                box = find_dropdown_box(desktop, pressed, sp[0], sp[1])
                if box is not None and _inverted_menu_item(pressed, items, desktop, allow_color=allow_color) == len(items) - 1:
                    return sp, box, pressed
        await _send_btn(qmp, False)
        await asyncio.sleep(0.3)
        if inv is not None:
            cur_x = max(1, (items[inv][0] + items[inv][1]) // 2)
            scale = max(0.5, min(1.5, scale * (target_x / cur_x)))
        elif attempt == 0:
            scale = 0.8
        elif attempt == 1:
            scale = 1.15
        else:
            scale = 1.0
    return None


async def _drag_and_verify_item(
    qmp,
    dump_frame: DumpFn,
    alive: AliveFn,
    sp: tuple[int, int],
    box: tuple[int, int, int, int],
    pressed: Frame,
    target_y: int,
    *,
    allow_color: bool = False,
) -> bool:
    """Drag down into ``target_y`` and verify highlight before releasing click."""
    bx0, by0, bx1, by1 = box
    hl_x0 = max(bx0 + 2, sp[0] + 2)
    hl_x1 = min(bx1 - 4, sp[1] + 75)

    def _hit(fr: Frame, y: int) -> bool:
        if allow_color:
            return _row_highlighted(pressed, fr, hl_x0, y - 5, hl_x1, y + 5)
        return _black_fraction(fr, hl_x0, y - 5, hl_x1, y + 5) >= 0.55

    # Approach 75% of the drop quickly, then 1 px steps so mouse acceleration cannot overshoot by1.
    bulk = max(0, int((target_y - MENU_Y) * 0.75))
    await _move_rel_small(qmp, 0, bulk, step=2, delay=0.025)
    await _move_rel_small(qmp, 0, (target_y - MENU_Y) - bulk, step=1, delay=0.02)
    await asyncio.sleep(0.2)
    for attempt in range(6):
        if not alive():
            await _send_btn(qmp, False)
            return False
        fr = await dump_frame()
        if fr is not None and _hit(fr, target_y):
            return True
        # Scan the entire dropdown column to see which row (if any) is currently highlighted.
        found_y = None
        if fr is not None:
            for probe_y in range(max(24, by0 + 5), by1 - 2, 4):
                if _hit(fr, probe_y):
                    found_y = probe_y
                    break
        if found_y is None:
            # Overshot past the bottom edge of the dropdown: step upward in 1 px increments.
            await _move_rel_small(qmp, 0, -14 if attempt < 4 else 10, step=1, delay=0.02)
        else:
            delta = target_y - found_y
            await _move_rel_small(qmp, 0, max(-24, min(24, delta)), step=1, delay=0.02)
        await asyncio.sleep(0.18)
    fr = await dump_frame()
    return fr is not None and _hit(fr, target_y)


async def _wait_settled_desktop(dump_frame: DumpFn, alive: AliveFn, detect_fn: Callable[[Frame], object]) -> Frame | None:
    desktop: Frame | None = None
    prev: Frame | None = None
    steady = 0
    settle_until = time.monotonic() + 6.0
    while time.monotonic() < settle_until and alive():
        fr = await dump_frame()
        if fr is not None and detect_fn(fr) is not None:
            steady = steady + 1 if _frames_equal(fr, prev) else 1
            desktop = fr
            if steady >= 4:
                break
        else:
            steady = 0
        prev = fr
        await asyncio.sleep(0.45)
    return desktop


def _multi_button_alert_on_screen(frame: Frame) -> bool:
    for cand in powerdlg.find_boxes(frame):
        inner = cand["interior"]
        if (cand.get("buttons", 0) >= 2 and inner["share"] >= 0.45
                and powerdlg._neutral_light(inner["color"]) and 0.004 <= inner["dark"] <= 0.35):
            return True
    return False


async def _open_desktop_special_menu(
    qmp,
    dump_frame: DumpFn,
    alive: AliveFn,
    desktop: Frame,
    items: list[tuple[int, int]],
) -> tuple[tuple[int, int], tuple[int, int, int, int], Frame, bool] | None:
    """Open ``Special`` via absolute tablet click when present, falling back to relative homing."""
    sp = items[-1]
    cx = (sp[0] + sp[1]) // 2
    w, h, _ = desktop
    if await _has_abs_tablet(qmp):
        await _send_abs(qmp, cx, 10, w, h)
        await asyncio.sleep(0.05)
        await _send_btn(qmp, True)
        await asyncio.sleep(0.25)
        pressed = await dump_frame()
        if pressed is not None:
            box = find_dropdown_box(desktop, pressed, sp[0], sp[1])
            if box is not None and _title_highlighted(desktop, pressed, sp[0], sp[1]):
                return sp, box, pressed, True
        await _send_btn(qmp, False)
        await asyncio.sleep(0.2)
    opened = await _open_menu(qmp, dump_frame, alive, desktop, items, allow_color=True)
    if opened is None:
        return None
    return opened[0], opened[1], opened[2], False


async def execute_desktop_power_action(
    qmp,
    kind: str,
    dump_frame: DumpFn,
    alive: AliveFn,
    timeout_s: float = 20.0,
) -> tuple[bool, str | None]:
    """Execute ``restart`` or ``shutdown`` via Finder's ``Special`` menu on classic color/grayscale Macs."""
    assert kind in ("restart", "shutdown")
    desktop = await _wait_settled_desktop(dump_frame, alive, find_desktop_special_items)
    if desktop is None:
        return False, "busy"
    items = find_desktop_special_items(desktop)
    if not items:
        return False, "busy"

    opened = await _open_desktop_special_menu(qmp, dump_frame, alive, desktop, items)
    if opened is None:
        return False, "no-response"
    sp, box, pressed, used_abs = opened
    bx0, by0, bx1, by1 = box
    w, h, _ = desktop
    cx = (sp[0] + sp[1]) // 2

    # Both supported desktop Finders end Special with Restart and Shut Down.
    # A partial draw or an unrelated dropdown is not permission to click.
    has_power_rows = (
        by1 - by0 >= 5 * ROW_H
        and _row_has_text(pressed, bx0, bx1, by1 - 30, by1 - 18)
        and _row_has_text(pressed, bx0, bx1, by1 - 14, by1 - 3)
    )
    if not has_power_rows:
        if used_abs:
            await _send_abs(qmp, cx, 0, w, h)
        else:
            await _move_rel_small(qmp, 0, -40, step=3, delay=0.02)
        await _send_btn(qmp, False)
        return False, "no-response"
    target_y = (by1 - 25) if kind == "restart" else (by1 - 9)

    hl_x0 = max(bx0 + 2, sp[0] + 2)
    hl_x1 = min(bx1 - 4, sp[1] + 75)
    highlighted = False
    if used_abs:
        for dy in (0, -3, 3):
            if not alive():
                await _send_btn(qmp, False)
                return False, "no-response"
            await _send_abs(qmp, cx, target_y + dy, w, h)
            await asyncio.sleep(0.25)
            fr = await dump_frame()
            if fr is not None and _row_highlighted(pressed, fr, hl_x0, target_y - 5, hl_x1, target_y + 5):
                highlighted = True
                break
    else:
        highlighted = await _drag_and_verify_item(
            qmp, dump_frame, alive, sp, box, pressed, target_y, allow_color=True
        )

    if not highlighted:
        if used_abs:
            await _send_abs(qmp, cx, 0, w, h)
        else:
            await _move_rel_small(qmp, 0, -(target_y + 20), step=3, delay=0.02)
        await _send_btn(qmp, False)
        return False, "no-response"

    await _send_btn(qmp, False)

    wait_until = time.monotonic() + timeout_s
    while time.monotonic() < wait_until and alive():
        fr = await dump_frame()
        if fr is not None and _multi_button_alert_on_screen(fr):
            return False, "alert"
        await asyncio.sleep(0.25)
    if not alive():
        return True, None
    return False, "no-response"


def _selected_floppies(frame: Frame) -> dict[tuple[int, int], bool]:
    """Map selected System 1.1 disk positions to their Finder ejected state."""
    w, h, rgb = frame
    if (w, h) != SCREEN_SIZE or len(rgb) != w * h * 3:
        return {}
    pixels = rgb[::3]
    disks = {}
    # Look for the top and bottom edges and the label on a selected 32 px
    # floppy anywhere on the desktop. Its solid black areas become stippled
    # (one white pixel in four) once Finder has written and ejected the disk.
    for edge in re.finditer(b"\x00\xff{29}\x00", pixels):
        p = edge.start()
        y, x = divmod(p, w)
        if y < 20 or y > h - 32 or x > w - 32:
            continue
        if not (pixels.startswith(b"\xff" * 30, p + 31 * w + 1)
                and pixels.startswith(b"\xff" * 22, p + 18 * w + 5)):
            continue
        rows = (p + dy * w + 5 for dy in (*range(11, 18), *range(19, 30)))
        white = [pixels[row:row + 22].count(255) for row in rows]
        if not any(white):
            disks[x, y] = False
        elif all(4 <= count <= 7 for count in white):
            disks[x, y] = True
    return disks


async def _floppy_menu(qmp, dump_frame: DumpFn, alive: AliveFn, menu: int, y: int) -> bool:
    """Choose a verified Finder 1.1g menu row, without typing into a volume name."""
    frame = await dump_frame()
    if not frame:
        return False
    items = (finder._compact_layout(*frame) or {}).get("items", [])
    if not items and alive():
        # The released arrow can bridge View and Special into one title.
        # Park it away from the text, then require a fresh Finder reading.
        await _home_pointer(qmp)
        await _send_rel(qmp, 0, 40)
        await asyncio.sleep(0.3)
        frame = await dump_frame()
        items = (finder._compact_layout(*frame) or {}).get("items", []) if frame else []
    if len(items) != 5 or items[1:3] != [(42, 64), (78, 102)]:
        return False
    # File and Edit have different sizes. A disabled item never highlights.
    expected = (33, 20, 145, 182) if menu == 1 else (69, 20, 189, 166)
    opened = await _open_menu(qmp, dump_frame, alive, frame, items[:menu + 1])
    if not opened:
        return False
    span, box, pressed = opened
    confirmed = False
    try:
        if box == expected:
            confirmed = await _drag_and_verify_item(qmp, dump_frame, alive, span, box, pressed, y)
        return confirmed
    finally:
        if alive():
            if not confirmed:
                await _move_rel_small(qmp, 0, -200, step=3)
            await _send_btn(qmp, False)


async def _select_floppies(qmp, dump_frame: DumpFn, alive: AliveFn, count: int) -> dict[tuple[int, int], bool]:
    if not await _floppy_menu(qmp, dump_frame, alive, 2, 123):  # Edit > Select All
        return {}
    # Select All redraws each icon in turn.
    previous = None
    for _ in range(10):
        if not alive():
            return {}
        await asyncio.sleep(0.3)
        selected = await dump_frame()
        if selected and find_special_span(selected) and _frames_equal(selected, previous):
            disks = _selected_floppies(selected)
            if len(disks) == count:
                return disks
        previous = selected
    return {}


async def _eject_floppies(qmp, dump_frame: DumpFn, alive: AliveFn) -> bool:
    # System 1.1 buffers MFS metadata until File > Eject. Exiting on a
    # quiet Finder alone leaves the next boot asking to repair the disk.
    count = sum(1 for b in await qmp.query_block()
                if b.get("device") in ("floppy0", "floppy1") and b.get("inserted"))
    if not count:
        return False
    disks = await _select_floppies(qmp, dump_frame, alive, count)
    if not disks:
        # Select All acts inside the front folder even after clicking the desktop.
        if not await _floppy_menu(qmp, dump_frame, alive, 1, 123):  # File > Close All
            return False
        await asyncio.sleep(1.4)
        disks = await _select_floppies(qmp, dump_frame, alive, count)
        if not disks:
            return False
    if not all(disks.values()) and not await _floppy_menu(qmp, dump_frame, alive, 1, 171):  # File > Eject
        return False
    expected = dict.fromkeys(disks, True)
    until = time.monotonic() + 30
    while alive() and time.monotonic() < until:
        await asyncio.sleep(0.4)
        current = await dump_frame()
        if current and _selected_floppies(current) == expected and find_special_span(current):
            return True
    return False


async def execute_power_action(
    qmp,
    kind: str,
    dump_frame: DumpFn,
    alive: AliveFn,
    on_arm_clean_quit: Callable[[], None],
    timeout_s: float = 20.0,
) -> tuple[bool, str | None]:
    """Execute ``restart`` or ``shutdown`` cleanly on a Compact 68k guest.

    Returns ``(ok, failure_reason)`` where ``failure_reason`` is ``None`` on
    success (guest exited / emitted reset / QMP quit issued) or one of
    ``"busy"``, ``"alert"``, ``"no-response"``.
    """
    assert kind in ("restart", "shutdown")
    # Wait briefly for a settled Finder desktop (>= 3 identical frames ~0.45 s apart) before moving the mouse.
    desktop: Frame | None = None
    prev: Frame | None = None
    steady = 0
    settle_until = time.monotonic() + 6.0
    while time.monotonic() < settle_until and alive():
        fr = await dump_frame()
        if fr is not None and find_special_span(fr) is not None:
            steady = steady + 1 if _frames_equal(fr, prev) else 1
            desktop = fr
            if steady >= 4:
                break
        else:
            steady = 0
        prev = fr
        await asyncio.sleep(0.45)
    if desktop is None:
        return False, "busy"
    layout = finder._compact_layout(*desktop)
    items = (layout or {}).get("items") or []
    if not items:
        return False, "busy"

    opened = await _open_menu(qmp, dump_frame, alive, desktop, items)
    if opened is None:
        return False, "no-response"
    sp, box, pressed = opened
    bx0, by0, bx1, by1 = box

    # System 1.1 (Finder 1.1g): Special ends at Set Startup (dropdown height < 90px, by1 < 110).
    if by1 < 110:
        await _move_rel_small(qmp, 0, -40, step=3, delay=0.02)
        await _send_btn(qmp, False)
        await asyncio.sleep(0.8)
        if not await _eject_floppies(qmp, dump_frame, alive):
            return False, "busy"
        on_arm_clean_quit()
        await qmp.execute("quit")
        return True, None

    # System 5.0-7.1 have Restart (second-to-last row) above Shut Down (last row).
    # System 3.2 has a 1px divider above Shut Down instead of Restart.
    shut_y = by1 - 9
    restart_y = by1 - 25
    has_restart = _row_has_text(pressed, bx0, bx1, by1 - 30, by1 - 18)

    if kind == "restart" and has_restart:
        target_y = restart_y
        expect_quit_modal = False
    else:
        target_y = shut_y
        # System 3.2 Shut Down executes RESET (guest-reset); 5.0-7.1 show safe-to-switch-off modal.
        expect_quit_modal = has_restart

    highlighted = await _drag_and_verify_item(qmp, dump_frame, alive, sp, box, pressed, target_y)
    if not highlighted:
        await _move_rel_small(qmp, 0, -(target_y + 20), step=3, delay=0.02)
        await _send_btn(qmp, False)
        return False, "no-response"

    if not expect_quit_modal and kind == "shutdown":
        # System 3.2 Shut Down fires RESET immediately on release; arm clean flag before release.
        on_arm_clean_quit()

    await _send_btn(qmp, False)

    if not expect_quit_modal:
        # Guest should exit quickly via RESET -> guest-reset.
        wait_until = time.monotonic() + min(timeout_s, 12.0)
        while time.monotonic() < wait_until and alive():
            await asyncio.sleep(0.25)
        return (not alive()), (None if not alive() else "no-response")

    # Wait for "You may now switch off your Macintosh safely." modal to stabilize, then quit.
    wait_until = time.monotonic() + timeout_s
    stable = 0
    prev_modal: Frame | None = None
    while time.monotonic() < wait_until and alive():
        fr = await dump_frame()
        if fr is not None:
            if is_safe_switch_off_dialog(fr):
                stable = stable + 1 if _frames_equal(fr, prev_modal) else 1
                prev_modal = fr
                if stable >= 2:
                    on_arm_clean_quit()
                    await qmp.execute("quit")
                    return True, None
            elif powerdlg.alert_on_screen(fr):
                # Multi-button Save/application dialog blocked shutdown.
                return False, "alert"
        await asyncio.sleep(0.3)
    if not alive():
        return True, None
    return False, "no-response"
