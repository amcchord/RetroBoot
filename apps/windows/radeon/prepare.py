"""Prepare timing data for a new private Win9x Radeon image.

Accept an operator-pinned ATI2I9AG.DLL. Replace surplus high refresh timings
and shorten blanking at 2048x1536 in the existing data table. Never modify
the input or ship a DLL.
"""
import argparse
import hashlib
from pathlib import Path
import re
import struct

# X/Y totals, visible dimensions, sync parameters, pixel clock in 10 kHz,
# timing properties and the associated width, height, depth and rate.
TIMING = struct.Struct("<17H4IH")
KEY = struct.Struct("<4I")
KEY_OFFSET = TIMING.size - KEY.size - 2
PROFILES = {"95": (165, 0), "98": (200, 4)}
# The controller addresses horizontal positions in units of eight pixels.
# The presenter resolves 1366-wide panels to 1360 guest pixels.
MODES = (
    (960, 540), (1440, 900), (1152, 870), (1680, 1050),
    (2560, 1440), (2560, 1600), (960, 600), (1600, 900),
    (1280, 720), (1280, 800), (1360, 768), (1400, 1050),
    (1920, 1080), (1920, 1200), (1280, 960), (1360, 1024),
    (960, 720), (1024, 600), (768, 1024), (1080, 1920),
    (1280, 768), (848, 480), (1152, 720), (720, 1280),
    (800, 1280), (1024, 1280), (1200, 1920), (896, 1440),
    (640, 960), (2048, 1536), (832, 624), (1856, 1392),
    (2560, 1080), (2256, 1504), (1128, 752), (1368, 912),
    (1440, 960), (1536, 1024), (1200, 800), (1280, 854),
    (2048, 1152), (1536, 864), (1600, 1000), (1600, 1024),
    (2048, 1280), (1280, 600), (1024, 480), (856, 480),
)


# Pixel grids for common panels at the integer scales offered by RetroBoot.
# Windows uses the horizontal dimension rounded down to eight pixels.
SCALED_MODES = (
    (1720, 720), (1144, 480), (840, 525), (640, 512), (848, 533),
    (1064, 600), (1496, 1000), (1000, 666), (744, 500), (960, 640),
    (1920, 1280), (720, 480), (1080, 720), (2160, 1440), (912, 608),
    (1280, 850), (848, 566), (752, 501), (2560, 720), (1704, 480),
    (1280, 540), (1704, 720), (1920, 800), (1280, 533), (1024, 576),
    (800, 500),
)
# Additional grids that previously required swapping out scaled modes.
EXTRA_GRIDS = (
    (1064, 666), (848, 640), (1080, 675), (2160, 1350), (720, 720),
    (1080, 1080), (2048, 1024), (1024, 512), (1536, 960), (1520, 960),
    (1360, 720), (1280, 832), (1344, 756), (1440, 810),
    # Rotated panels and their smaller integer grids.
    (720, 1080), (896, 1600), (1152, 2048), (1536, 2048),
    (1440, 2160), (1440, 2560), (1600, 2560),
)
SCALED_SLOTS = 72
COMBINED_SLOTS = SCALED_SLOTS + len(EXTRA_GRIDS)


# Unmodified 9031 and 9138 lists accept forty custom entries. The driver
# supplies these two sizes even when omitted from the custom list.
NATIVE_LIMITED = {(1920, 1080), (1920, 1200)}
EXTRA_98 = {(1280, 854), (1600, 1000), (1600, 1024), (1280, 600), (1024, 480), (856, 480)}


# Leave native Windows modes and RetroBoot's fixed-size choices available.
STANDARD = ((640, 480), (1280, 1024), (1024, 768), (800, 600), (1152, 864),
            (1600, 1200), (1792, 1344), (1800, 1440), (1920, 1440))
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


def timing(width, height, flags):
    # Short horizontal blanking keeps 2560x1600 below the CRT clock limit.
    total_x = width + 80
    total_y = height + max(24, (height * 29 + 999) // 1000)
    # RV100 stores a 12-bit vertical total. The Win9x desktop has the
    # same 2560 by 1600 limit in both orientations.
    if (width % 8 or width < 640 or height < 480 or
            max(width, height) > 2560 or min(width, height) > 1600 or total_y > 4096):
        raise ValueError(f"Invalid RV100 timing {width}x{height}")
    clock = (total_x * total_y * 60 + 5000) // 10000
    return TIMING.pack(total_x, width, width + 8, 32, total_y, height,
                       height + 3, 5, clock, 0, 0, 0, 0, 0, 0, 128, flags,
                       width, height, 0, 60, 4)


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
    end = start + count * TIMING.size
    records = [data[i:i + TIMING.size] for i in range(start, end, TIMING.size)]
    keys = [KEY.unpack_from(row, KEY_OFFSET) for row in records]
    extra = {}
    for w, h in modes:
        row = timing(w, h, flags)
        if (w, h, 0, 60) not in keys:
            extra[w, h] = row
        elif (w, h) == (2048, 1536):
            # The original 2048x1536 timing exceeds the emulated DAC limit.
            records[keys.index((w, h, 0, 60))] = row
    # Reclaim the highest refresh rates first. Keep at least one timing
    # for each dimension and all the rates up to the profile's threshold.
    preserve_hz = 80 if combined_modes else (85 if scaled_modes else 100)
    ordinary = {key[:2] for key in keys if key[3] <= preserve_hz}
    candidates = [i for i, key in enumerate(keys) if key[3] > preserve_hz and key[:2] in ordinary]
    if len(extra) > len(candidates):
        raise ValueError("Not enough spare refresh timings")
    drop = set(sorted(candidates, key=lambda i: -keys[i][3])[:len(extra)])
    keep = [(key[:2], row) for i, (key, row) in enumerate(zip(keys, records)) if i not in drop]
    for size, row in sorted(extra.items()):
        at = next((i for i, (key, _) in enumerate(keep) if key > size), len(keep))
        keep.insert(at, (size, row))
    return data[:start] + b"".join(row for _, row in keep) + data[end:]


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
