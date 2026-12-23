"""Print explicit timing substitutions for a fresh scaled Radeon image."""
import argparse
from pathlib import Path
import re
import sys

from prepare import MODES, SCALED_MODES, STANDARD, desktop_modes

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hostd"))
from retroboot.display import PIXEL_SCALES, guest_geometry


def substitutions(panels):
    """Preserve the original 57 sizes and every requested panel's pixel grids."""
    required = set()
    for panel in panels:
        if not re.fullmatch(r"[1-9][0-9]{2,4}x[1-9][0-9]{2,4}", panel):
            raise ValueError("Expected a panel size such as 3200x2000")
        width, height = map(int, panel.split("x"))
        if width < 640 or height < 480:
            raise ValueError("A Windows desktop needs at least 640x480")
        for scale in ("auto", *PIXEL_SCALES):
            required.add(guest_geometry({"mode": (width, height)}, "auto", scale, "winpc"))
    extra = sorted(required.difference(STANDARD, MODES, SCALED_MODES))
    slots = [size for size in SCALED_MODES if size not in required]
    if len(extra) > len(slots):
        raise ValueError("Selected panels need more than 26 extra sizes")
    pairs = [f"{x}x{y}={w}x{h}" for (x, y), (w, h) in zip(slots, extra)]
    # Both scaled profiles use the same desktop limits and slot order.
    desktop_modes("95", pairs, scaled_modes=True)
    return pairs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panels", metavar="WIDTHxHEIGHT", nargs="+")
    try:
        changes = substitutions(parser.parse_args().panels)
    except ValueError as error:
        parser.error(str(error))
    print("--scaled-modes", *(f"--replace-mode={pair}" for pair in changes))
