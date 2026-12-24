"""Prepare timing data for a new private Win9x Radeon image.

Accept an operator-pinned ATI2I9AG.DLL. Replace surplus high refresh timings
and shorten blanking at 2048x1536 in the existing data table. Never modify
the input or ship a DLL.
"""
import argparse
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hostd"))
from retroboot.radeon_modes import (COMBINED_SLOTS, EXTRA_GRIDS, KEY, KEY_OFFSET,
                                    MODES, NATIVE_LIMITED, PROFILES, SCALED_MODES,
                                    SCALED_SLOTS, STANDARD, TIMING, EXTRA_98,
                                    insert_timings, timing)

RESERVED = NATIVE_LIMITED | {(1152, 870), (1024, 1280), (768, 1024), (2048, 1536)}
GAME_MODES = ((320, 200), (320, 240), (400, 300), (512, 384), (640, 400))


def desktop_modes(windows, replace_mode=(), *, display_9138=False, expand_modes=False,
                  scaled_modes=False, combined_modes=False):
    """Assign scarce DAL slots explicitly on machines with unusual displays."""
    if display_9138 and windows != "98":
        raise ValueError("The 9138 display files require the Windows 98 profile")
    if combined_modes and (scaled_modes or expand_modes):
        raise ValueError("Use --combined-modes on its own")
    if (combined_modes or scaled_modes) and windows != "95" and not display_9138:
        raise ValueError("Use --scaled-modes or --combined-modes with Windows 95 or the Windows 98 9138 display files")
    if expand_modes and windows != "95" and not display_9138:
        raise ValueError("Use --expand-modes with Windows 95 or the Windows 98 9138 display files")
    full = combined_modes or scaled_modes or expand_modes or (windows == "98" and not display_9138)
    modes = [m for m in MODES if full or m not in EXTRA_98]
    if scaled_modes or combined_modes:
        modes.extend(SCALED_MODES)
    if combined_modes:
        modes.extend(EXTRA_GRIDS)
    original = set(modes)
    for pair in replace_mode:
        match = re.fullmatch(r"([0-9]{3,4})x([0-9]{3,4})=([0-9]{3,4})x([0-9]{3,4})", pair)
        if not match:
            raise ValueError("Expected a timing pair such as 896x1440=1472x928")
        x, y, w, h = map(int, match.groups())
        old, new = (x, y), (w, h)
        if old in RESERVED or old not in original or old not in modes:
            raise ValueError(f"Unavailable timing slot {x}x{y}")
        if new in original or new in modes or new in STANDARD:
            raise ValueError(f"Already included {w}x{h}")
        if h > 1920 and not combined_modes:
            raise ValueError(f"Outside the desktop limits {w}x{h}")
        timing(w, h, PROFILES[windows][1])
        modes[modes.index(old)] = new
    return tuple(modes)


def mode_option(parser):
    parser.add_argument("--replace-mode", action="append", default=[], metavar="OLD=NEW",
                        help="Reuse a custom timing slot, e.g. 896x1440=1472x928. Repeat as needed.")


def find_table(data, count):
    """Identify one complete timing table by its geometry and terminator."""
    found = []
    offset = 0
    while True:
        pos = data.find(KEY.pack(800, 600, 0, 60), offset)
        if pos == -1:
            break
        offset = pos + 1
        start = pos - KEY_OFFSET
        if start < 0 or pos + count * TIMING.size + KEY.size > len(data):
            continue
        if KEY.unpack_from(data, pos + count * TIMING.size) != (0, 0, 0, 0):
            continue
        for i in range(count):
            r = TIMING.unpack_from(data, start + i * TIMING.size)
            if r[17:20] != (r[1], r[5], 0) or not 1 <= r[20] <= 240:
                break
        else:
            found.append(start)
    if len(found) != 1:
        raise ValueError("Expected one intact ATI timing table for this driver")
    return found[0]


def add_modes(data, windows, modes=MODES, *, scaled_modes=False, combined_modes=False):
    count, flags = PROFILES[windows]
    start = find_table(data, count)
    preserve_hz = 80 if combined_modes else (85 if scaled_modes else 100)
    return insert_timings(data, start, count, flags, modes, preserve_hz)


def registry(adapter, windows, replace_mode=(), *, display_9138=False, expand_modes=False,
             scaled_modes=False, combined_modes=False):
    """Return REGEDIT4 data for the selected newly installed ATI adapter."""
    if not re.fullmatch(r"[0-9]{4}", adapter) or windows not in PROFILES:
        raise ValueError("Expected a four-digit adapter and a Windows profile")
    display = rf"HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\Class\Display\{adapter}"
    driver = rf"HKEY_LOCAL_MACHINE\Software\ATI Technologies\Driver\{adapter}"
    modes = desktop_modes(windows, replace_mode, display_9138=display_9138,
                          expand_modes=expand_modes, scaled_modes=scaled_modes,
                          combined_modes=combined_modes)
    scaled = scaled_modes or combined_modes
    limited = (windows == "95" or display_9138) and not (expand_modes or scaled)
    # Both drivers supply these two native timings without DAL entries.
    dal = [m for m in modes if not (limited or scaled) or m not in NATIVE_LIMITED]
    capacity = SCALED_SLOTS if scaled_modes else (40 if limited else 48)
    if combined_modes:
        capacity = COMBINED_SLOTS
    if len(dal) > capacity:
        raise ValueError("Too many nonstandard modes for this profile")
    if display_9138:
        # Game sizes have native timings. Give them MODES keys at all
        # three depths without using any custom DAL entries.
        modes += GAME_MODES
    lines = ["REGEDIT4", ""]
    for key in (driver + r"\DAL", display + r"\INFO\INFO\DAL"):
        lines.append(f"[{key}]")
        if (windows == "95" or display_9138) and key == driver + r"\DAL":
            # The 9031 factory profile restricts 1280x960 at every depth.
            lines.append('"DALRestrictedModesBCD1"=hex:00,00,00,00,00,00,00,00')
        if display_9138:
            lines.extend(['"DALOPTION_MinResBCD"=hex:03,20,02,00',
                          '"DALRULE_ALLOWLOWRESAT60FORDDCCRT"=hex:01,00,00,00'])
        # Both registry readers stop after the ninth numbered value.
        per_key = 11 if combined_modes else 8
        for i in range(0, len(dal), per_key):
            values = b"".join(bytes.fromhex(f"{w:04d}{h:04d}00000060") for w, h in dal[i:i+per_key])
            lines.append(f'"DALNonStandardModesBCD{i//per_key+1}"=hex:{values.hex(",")}')
        lines.extend([
            '"DALRULE_ADDNATIVEMODESTOMODETABLE"=hex:01,00,00,00',
            '"DALRULE_CRTSUPPORTSALLMODES"=hex:01,00,00,00',
            '"DALRULE_DONOTUSEEDIDMAXPIXCLK"=hex:01,00,00,00',
            '"DALRULE_DISPLAYSRESTRICTMODES"=hex:00,00,00,00',
            '"DALRULE_ENUMDISPLAYSRESTRICTMODES"=hex:00,00,00,00',
            '"DALOPTION_MaxResBCD"=hex:25,60,' + ('25,60' if combined_modes else '19,20'),
            '"DALRULE_BANDWIDTHMODEENUM"=hex:00,00,00,00', "",
        ])
    for depth in (8, 16, 32):
        for w, h in modes:
            lines.extend([rf"[{display}\MODES\{depth}\{w},{h}]", '@="60"', ""])
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def driver_modes(windows, replace_mode, *, display_9138=False, expand_modes=False,
                 scaled_modes=False, combined_modes=False):
    # Preserve 9031's extra table rows outside the configured DAL list on
    # the standard image. A selected profile needs only its listed rows.
    if replace_mode or expand_modes or scaled_modes or combined_modes:
        return desktop_modes(windows, replace_mode, display_9138=display_9138,
                             expand_modes=expand_modes, scaled_modes=scaled_modes,
                             combined_modes=combined_modes)
    return MODES


def prepare(driver, expected, windows, adapter, out, replace_mode=()):
    if driver.is_symlink() or not driver.is_file() or out.exists():
        raise ValueError("Expected a regular driver file and a new output directory")
    data = driver.read_bytes()
    if not data.startswith(b"MZ") or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Input driver does not match the private fixture")
    updated = add_modes(data, windows, driver_modes(windows, replace_mode))
    reg = registry(adapter, windows, replace_mode)
    out.mkdir(mode=0o700)
    (out / "ATI2I9AG.DLL").write_bytes(updated)
    (out / "MODES.REG").write_bytes(reg)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--windows", choices=PROFILES, required=True)
    p.add_argument("--adapter", required=True, help="Number of the installed Radeon display key")
    p.add_argument("--driver", type=Path, required=True)
    p.add_argument("--sha256", required=True, help="Expected input digest from the private registry")
    p.add_argument("--out", type=Path, required=True)
    mode_option(p)
    args = p.parse_args()
    prepare(args.driver, args.sha256, args.windows, args.adapter, args.out, args.replace_mode)
