"""Measured native OS X power UI; unknown pixels never authorize Return.

The references are hashes of threshold masks, not guest pixels or software.
English Tiger 10.4.6/8I128, Panther 10.3.9/7W98 and Jaguar 10.2.8/6R73 were
measured in private native captures. Navigation and actual clean exit remain
separate runtime checks.
"""
from __future__ import annotations

import hashlib

REFERENCE = "tiger-8I128-en"
SHARED = (
    ((10, 0, 44, 22), "blue", "eef0d54857a272b88f7149d901945817467346845dd860c6adbd0c7f264ea736"),
    ((30, 226, 80, 243), "dark", "2d0a40de324ad08526c2d99445f7d40cd373bb56fbdc8fb2435166a781260126"),
    ((30, 246, 115, 263), "dark", "3e74be511439d4a5ebecf268b336372aa361529255fb1f3e0193b0a5c8defd8f"),
)
TIGER_8S165_SHARED = (
    SHARED[0],
    (SHARED[1][0], SHARED[1][1], (SHARED[1][2],
     # Measured C9q ATI menu: Sleep edge pixel (64, 232) is 94, not 99.
     "71e0136e77a064924b2e13b48421b18b8af0f3b044adf1187d56b3e3a4216e97")),
    SHARED[2],
)
MENU = ((30, 266, 128, 282), "dark", (
    "a6edc9faf95ee4d06aa7698e04273826547f9deae3d5f15b312fceba0b038686",
    "6f984e651c73e05c4f7beb61e02428f2d5f7258b7c6e464ba14bd22e2801be17",
))
MENU_VARIANTS = {
    ("macosx-10.4", "10.4.11", "8S165"): (
        MENU[0], MENU[1], (*MENU[2],
        # Measured post-wake ATI label: six gray edge pixels round95 to96.
        "e1e7ee25c4552c826e1e050397e27d0ef126d2b666bbc36dac24f8c761044c48"),
    ),
}
SELECTED = (
    ((30, 266, 128, 282), "light", "c61e3ff88effff54a3a1668a6944413116ee5cab4426dde16cf29cd8d7b1b62e"),
    # Apple-menu width changes with the foreground application's shortcuts.
    # Check the selection beneath the measured label, never its variable right edge.
    ((10, 264, 128, 283), "blue", "97aec955eeccd0872fe8964091c721c90a070c40d657d8b2a2ae59bcade16891"),
)
QUESTION = "4c5dbb9e3775e1f4782e583adb4b907c6f8236cfcfb6a9dd6830a89d7a84e591"
BUTTONS = (
    ((247, 75, 317, 90), "dark", "545111c06c341bfcbfc7b7efc518a1499e90523e3e2a4e1e9755af9530d09d10"),
    ((154, 75, 198, 90), "dark", "3e71222e38df3410f472988b3baab80be691f09c5993507fb8d70fab2fe8f0f9"),
)

# The blue default button pulses while the alert is open. Panther 7W98
# changes two edge pixels in the Shut Down label as it pulses. Only these
# measured masks qualify, with the same question and Panther Cancel label.
PANTHER_SHUT_DOWN = (
    BUTTONS[0][2],
    "7b02f60f8ed60dffff6170b5bee85e61becd1f2275fb345e37a2a4fca5ccc7b6",
    "2991e286b7dfd450096cb95327c7bf8b9691e4189cad45cf98d925aaeb2f900d",
)

# Panther 10.3.9/7W98 uses the same measured text and alert geometry, with
# its own Aqua Apple-menu highlight and striped selection background.
REFERENCES = {
    ("macosx-10.4", "10.4.6", "8I128"): (REFERENCE, SHARED, SELECTED, BUTTONS),
    ("macosx-10.4", "10.4.11", "8S165"): (
        "tiger-8S165-en", TIGER_8S165_SHARED, SELECTED,
        ((BUTTONS[0][0], "dark", (BUTTONS[0][2],
          "fe9ec441312d9e408ce536b28c10eda16f68a0112e11913e6dc5d4c8636a0b0a",
          # Native final-edition ATI confirmation; question and Cancel unchanged.
          "2991e286b7dfd450096cb95327c7bf8b9691e4189cad45cf98d925aaeb2f900d")), BUTTONS[1]),
    ),
    ("macosx-10.3", "10.3.9", "7W98"): (
        "panther-7W98-en",
        ((SHARED[0][0], "blue", "7159e1d5dd4ba1a82ab366858a1ceaa87854572fe3bbc918f2145481e97a6c07"),
         *SHARED[1:]),
        (SELECTED[0], (SELECTED[1][0], "blue",
                       "e9be69478cad544430d39b29ef193ea55b50e29ee9e2df68edbaa1f895a37514")),
        ((BUTTONS[0][0], "dark", PANTHER_SHUT_DOWN),
         (BUTTONS[1][0], "dark", "81181007aa2a9836039635e99ea607dc04d4f1898e1a3d2386629a082b02e418")),
    ),
}

# Jaguar 10.2.8/6R73 (English) has Full Keyboard Access off out of the box, so
# Control-F2 never reaches its menu bar, and its only pointer is a relative USB
# mouse. Its USB keyboard's power key opens the native Shut Down alert (Restart,
# Sleep, Cancel, Shut Down), as a Mac's power key does; Return is its default
# Shut Down. Apple menu > Shut Down... opens the same alert without Restart and
# Sleep. Measured December 3 2026 (5.2.0 debug appliance, 1024 x 768): the alert
# came 0.3 s after the key at the Finder. Its question uses Tiger's stripe
# geometry. Cancel is static; Shut Down pulses, so only its label's near-black
# core is checked, which stayed identical through 54 captures of both alerts.
JAGUAR_6R73 = ("macosx-10.2", "10.2.8", "6R73")
REFERENCES[JAGUAR_6R73] = (
    "jaguar-6R73-en", None, None,
    (((154, 73, 199, 87), "dark", "445e6fd497dcaec784e3ffd1916240704796bfec99333b1f231365665970d8de"),
     ((245, 73, 319, 87), "black", "b80d7049a27e2a5102c5b1d20f7df384389f6da62d58fbc6ef434070fcd84c23")),
    "9edc1172d5f8307153e97c9aaec6de5a49314198658bc7d7a9e28316e23a4ca9",
)
# Builds whose Shut Down alert hostd opens with the power key instead of the Apple menu.
POWER_KEY = {JAGUAR_6R73, ("macosx-10.3", "10.3.9", "7W98"), ("macosx-10.4", "10.4.11", "8S165")}


def menu_bar(frame) -> bool:
    """Startup gate only. A gray Apple, spinner or plain blue screen isn't ready."""
    if not frame:
        return False
    w, h, rgb = frame
    if w < 400 or h < 22 or len(rgb) != w * h * 3:
        return False
    strip = b"".join(rgb[(y*w+40)*3:(y*w+300)*3] for y in range(2, 20))
    return (sum(max(p) < 85 for p in zip(strip[::3], strip[1::3], strip[2::3])) > 120
            and sum(min(p) > 165 for p in zip(strip[::3], strip[1::3], strip[2::3])) > 1800)


def supported(profile: str, version: str | None, build: str | None = None) -> bool:
    return (profile, version, build) in REFERENCES


def power_key(profile: str, version: str | None, build: str | None = None) -> bool:
    """Whether hostd opens this build's measured Shut Down alert with the keyboard's
    power key (no Apple-menu navigation, no pointer)."""
    return (profile, version, build) in POWER_KEY


FALLBACK_PROFILES = {"macosx-10.2", "macosx-10.3", "macosx-10.4", "macosx-10.5"}
APPLE_MENU_CLICK = (22, 10)
TYPE_AHEAD = {
    "shutdown": ("s", "h", "u"),
    "restart": ("r", "e", "s"),
}


def type_ahead_keys(action: str = "shutdown") -> tuple[str, ...]:
    """Return Apple-menu type-ahead key sequence for ``shutdown`` or ``restart``."""
    return TYPE_AHEAD.get(action, TYPE_AHEAD["shutdown"])


def fallback_supported(profile: str, version: str | None = None, build: str | None = None) -> bool:
    """Whether keyboard Apple-menu navigation fallback may attempt clean shutdown on
    unrecognized themes (e.g. Graphite) or Power Mac G5 when Aqua screenshots don't
    match (#45, 5.2.5). Measured Jaguar 6R73 uses ``power_key`` instead: Control-F2
    does nothing there unless the user turned on Full Keyboard Access."""
    if profile not in FALLBACK_PROFILES:
        return False
    if version is not None and not (version == profile[7:] or version.startswith(profile[7:] + ".")):
        return False
    return True


def reference(profile: str, version: str | None, build: str | None = None) -> str | None:
    ref = REFERENCES.get((profile, version, build))
    return ref[0] if ref else None


def _box_diff_stats(width: int, height: int, before: bytes, current: bytes,
                    box: tuple[int, int, int, int], threshold: int = 24) -> tuple[int, int]:
    x0 = max(0, box[0])
    y0 = max(0, box[1])
    x1 = min(width, box[2])
    y1 = min(height, box[3])
    if x1 <= x0 or y1 <= y0 or len(before) != width * height * 3 or len(current) != width * height * 3:
        return 0, 0
    changed = 0
    total = (x1 - x0) * (y1 - y0)
    for y in range(y0, y1):
        row = y * width * 3
        start, stop = row + x0 * 3, row + x1 * 3
        # The desktop outside the menu is usually still. Compare its rows
        # in native code before doing any per-pixel work on the event loop.
        if before[start:stop] == current[start:stop]:
            continue
        for off in range(start, stop, 3):
            if (abs(before[off] - current[off]) + abs(before[off + 1] - current[off + 1]) +
                    abs(before[off + 2] - current[off + 2])) > threshold:
                changed += 1
    return changed, total


def detect_menu_opened(width: int, height: int, before: bytes, current: bytes) -> bool:
    """Verify Ctrl+F2 + Down visibly opened the Apple menu dropdown cleanly (#45)."""
    if width < 640 or height < 480 or len(before) != width * height * 3 or len(current) != width * height * 3:
        return False
    if before == current:
        return False
    menu_changed, menu_total = _box_diff_stats(width, height, before, current, (0, 22, min(260, width), min(340, height)))
    if menu_total == 0 or menu_changed < 300 or menu_changed / menu_total < 0.03:
        return False
    rest_changed, rest_total = _box_diff_stats(width, height, before, current, (min(300, width), 22, width, height))
    return rest_total == 0 or rest_changed / rest_total < 0.20


def detect_menu_selection_moved(width: int, height: int, prev_menu: bytes, current: bytes) -> bool:
    """Verify End + Up moved the selection highlight inside the open Apple menu (#45)."""
    if width < 640 or height < 480 or len(prev_menu) != width * height * 3 or len(current) != width * height * 3:
        return False
    if prev_menu == current:
        return False
    changed, total = _box_diff_stats(width, height, prev_menu, current, (4, 180, min(250, width), min(340, height)))
    if not total or changed < 80:
        return False
    rest_changed, rest_total = _box_diff_stats(width, height, prev_menu, current, (min(300, width), 22, width, height))
    return rest_total == 0 or rest_changed / rest_total < 0.15


def detect_confirmation_dialog(width: int, height: int, before: bytes, current: bytes) -> bool:
    """Check the shape of an alert on a build without a measured question (#45).

    A changed center alone also matches Finder windows and open menus. Sample
    the extent of the change, ignoring isolated cursor and menu-bar updates.
    The native Aqua alerts including their shadows measure about 476 x 176.
    """
    if width < 640 or height < 480 or len(before) != width * height * 3 or len(current) != width * height * 3:
        return False
    if before == current:
        return False
    center = width // 2
    rows = []
    for y in range(32, height - 48, 4):
        start = (y * width + center - 300) * 3
        if before[start:start + 1800] == current[start:start + 1800]:
            continue
        changed = []
        for x in range(-300, 300, 4):
            i = start + (x + 300) * 3
            if (abs(before[i] - current[i]) + abs(before[i + 1] - current[i + 1])
                    + abs(before[i + 2] - current[i + 2])) > 24:
                changed.append(x)
        if len(changed) < 40:
            continue
        left, right = changed[0], changed[-1]
        if right - left > 540 or abs(left + right) > 100:
            return False
        rows.append(y)
        if y - rows[0] > 220:
            return False
    return len(rows) >= 20 and rows[-1] + rows[0] <= height * 1.25


_DARK_CHANNEL = bytes(value < 96 for value in range(256))


def _mask(width: int, height: int, rgb: bytes, box: tuple, kind: str) -> bytes | None:
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height) or len(rgb) != width * height * 3:
        return None
    data = bytearray()
    if kind == "dark":
        # The alert search covers a full-height stripe. Translate each
        # channel to 0 or 1 and AND the three packed rows, preserving one
        # byte per pixel (including trailing zeros) for the reference hash.
        for y in range(y0, y1):
            start = (y * width + x0) * 3
            row = rgb[start:start + (x1 - x0) * 3].translate(_DARK_CHANNEL)
            r = int.from_bytes(row[0::3], "little")
            g = int.from_bytes(row[1::3], "little")
            b = int.from_bytes(row[2::3], "little")
            data.extend((r & g & b).to_bytes(x1 - x0, "little"))
        return bytes(data)
    for y in range(y0, y1):
        for x in range(x0, x1):
            offset = (y * width + x) * 3
            r, g, b = rgb[offset], rgb[offset + 1], rgb[offset + 2]
            if kind == "black":
                data.append(r < 16 and g < 16 and b < 16)
            elif kind == "light":
                data.append(r > 220 and g > 220 and b > 220)
            else:
                data.append(b > 150 and b - r > 70 and g - r > 20)
    return bytes(data)


def _matches(width: int, height: int, rgb: bytes, checks: tuple) -> bool:
    for box, kind, expected in checks:
        mask = _mask(width, height, rgb, box, kind)
        known = expected if isinstance(expected, tuple) else (expected,)
        if mask is None:
            return False
        if hashlib.sha256(mask).hexdigest() in known:
            continue
        # GPU readback can round an antialiased pixel by one color value.
        # Accept only one such threshold-sensitive bit, and only if the
        # entire resulting mask exactly matches an existing reference.
        candidate = bytearray(mask)
        x0, y0, x1, y1 = box
        matched = False
        for y in range(y0, y1):
            for x in range(x0, x1):
                offset = (y * width + x) * 3
                r, g, b = rgb[offset:offset + 3]
                lo = (max(0, r - 1), max(0, g - 1), max(0, b - 1))
                hi = (min(255, r + 1), min(255, g + 1), min(255, b + 1))
                if kind == "dark":
                    uncertain = all(v < 96 for v in lo) != all(v < 96 for v in hi)
                elif kind == "black":
                    uncertain = all(v < 16 for v in lo) != all(v < 16 for v in hi)
                elif kind == "light":
                    uncertain = all(v > 220 for v in lo) != all(v > 220 for v in hi)
                else:
                    low = lo[2] > 150 and lo[2] - hi[0] > 70 and lo[1] - hi[0] > 20
                    high = hi[2] > 150 and hi[2] - lo[0] > 70 and hi[1] - lo[0] > 20
                    uncertain = low != high
                if not uncertain:
                    continue
                index = (y - y0) * (x1 - x0) + x - x0
                candidate[index] ^= 1
                matched = hashlib.sha256(candidate).hexdigest() in known
                candidate[index] ^= 1
                if matched:
                    break
            if matched:
                break
        if not matched:
            return False
    return True


def menu_labels_match(profile: str, version: str | None, build: str | None,
                      width: int, height: int, rgb: bytes, *, highlighted: bool) -> bool:
    """Verify Sleep, Restart and Shut Down without assuming a blue selection.

    Used during fallback navigation. Graphite changes the highlight colour,
    and a tablet click can place the guest cursor directly over the Apple.
    """
    ref = REFERENCES.get((profile, version, build))
    if ref is None or ref[1] is None or width < 640 or height < 480:
        return False
    shared, selected = ref[1:3]
    label = selected[0] if highlighted else MENU_VARIANTS.get((profile, version, build), MENU)
    return _matches(width, height, rgb, (*shared[1:], label))


def state(profile: str, version: str | None, width: int, height: int, rgb: bytes, *, build: str | None = None) -> str | None:
    if not supported(profile, version, build) or width < 640 or height < 480 or len(rgb) != width * height * 3:
        return None
    ref = REFERENCES[(profile, version, build)]
    _, shared, selected, buttons = ref[:4]
    question = ref[4] if len(ref) > 4 else QUESTION
    menu = MENU_VARIANTS.get((profile, version, build), MENU)
    # Power-key builds (Jaguar) have no measured Apple menu: only their alert counts.
    if shared is not None and _matches(width, height, rgb, shared):
        if _matches(width, height, rgb, selected):
            return "shutdown-selected"
        if _matches(width, height, rgb, (menu,)):
            return "apple-menu"
    # Alerts center horizontally. Search vertically because the Dock/visible
    # frame changes their position. The countdown body is intentionally omitted.
    x0 = width // 2 - 123
    stripe = _mask(width, height, rgb, (x0, 0, x0 + 310, height), "dark")
    if stripe is None:
        return None
    for y in range(22, height - 110):
        if hashlib.sha256(stripe[y * 310:(y + 34) * 310]).hexdigest() != question:
            continue
        checks = tuple(((x0 + a, y + b, x0 + c, y + d), kind, expected)
                       for (a, b, c, d), kind, expected in buttons)
        if _matches(width, height, rgb, checks):
            return "shutdown-confirmation"
    return None
