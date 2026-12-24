"""Radeon 7000 display timings for factory Windows 95 and 98 SE images."""
from __future__ import annotations

from dataclasses import dataclass
import struct

# X/Y totals, visible dimensions, sync parameters, pixel clock in 10 kHz,
# timing properties and the associated width, height, depth and rate.
TIMING = struct.Struct("<17H4IH")
KEY = struct.Struct("<4I")
KEY_OFFSET = TIMING.size - KEY.size - 2
PROFILES = {"95": (165, 0), "98": (200, 4)}
# The controller addresses horizontal positions in units of eight pixels.
# Factory profiles keep full characters. New panel records can add a partial one.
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


@dataclass(frozen=True)
class PreparedPanel:
    """Timings written and verified on a private disk before registration."""
    sizes: tuple[tuple[int, int], ...]
    large_gl: bool = False


def large_gl_mode(sizes):
    """The Win98 ICD already accepts both dimensions up to 2560."""
    return any(panel_size(w, h) and w % 8 == 0 and max(w, h) > 2560 for w, h in sizes)


def panel_size(width, height):
    return (type(width) is int and type(height) is int
            and width >= 640 and height >= 480 and max(width, height) <= 3840
            and min(width, height) <= 2160)


def timing(width, height, flags, *, panel=False):
    # Short horizontal blanking keeps 2560x1600 below the CRT clock limit.
    total_x = width + 80
    total_y = height + max(24, (height * 29 + 999) // 1000)
    if width % 8:
        # The CRT register counts whole eight-pixel characters. Signal
        # the final one to seven pixels in the blanking intervals, using
        # the sync pulses checked by ati_pc_resolution in the emulator.
        total_x = (width & ~7) + 144 + 8 * (width % 8)
        total_y += 13
    # RV100 stores a 12-bit vertical total. Only a prepared panel can
    # exceed the original desktop range. Keep factory profiles unchanged.
    extended = max(width, height) > 2560 or min(width, height) > 1600
    if not panel_size(width, height) or ((extended or width % 8) and not panel) or total_y > 4096:
        raise ValueError(f"Invalid RV100 timing {width}x{height}")
    clock = (total_x * total_y * 60 + 5000) // 10000
    if extended or width % 8:
        # The Win9x CRT driver rejects high DAC clocks. The emulated RV100
        # times each scan from vblank_hz, independent of the analog PLL.
        # Keep the PLL at or below the known 2560x1600 setting (260.88 MHz).
        clock = min(clock, 26088)
    return TIMING.pack(total_x, width, width + 8, 32, total_y, height,
                       height + 3, 5, clock, 0, 0, 0, 0, 0, 0, 128, flags,
                       width, height, 0, 60, 4)


def insert_timings(data, start, count, flags, modes, preserve_hz, *, panel=False):
    """Keep the driver table length and at least one timing for every size."""
    end = start + count * TIMING.size
    records = [data[i:i + TIMING.size] for i in range(start, end, TIMING.size)]
    keys = [KEY.unpack_from(row, KEY_OFFSET) for row in records]
    extra = {}
    for w, h in modes:
        row = timing(w, h, flags, panel=panel)
        if (w, h, 0, 60) not in keys:
            extra[w, h] = row
        elif (w, h) == (2048, 1536):
            # The original 2048x1536 timing exceeds the emulated DAC limit.
            records[keys.index((w, h, 0, 60))] = row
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
