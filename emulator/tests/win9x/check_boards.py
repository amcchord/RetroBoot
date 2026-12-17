#!/usr/bin/env python3
"""Compare matching Win9x board-game states captured on VGA and Radeon.

Inspect the control captures first. The 1024x768 desktop must have the
same theme, window placement and board state in both runs. Exclude the
taskbar and the strip at the right where the pointer is parked.
"""
import argparse
from pathlib import Path

from PIL import Image, ImageChops


def board(path):
    with Image.open(path) as frame:
        if frame.size != (1024, 768):
            raise ValueError(f"{path} expected a 1024x768 desktop")
        area = frame.convert("RGB").crop((0, 0, 992, 725))
        if area.getcolors(2) is not None:
            raise ValueError(f"{path} blank or two-color capture")
        return area


def compare(control, radeon, frames):
    previous = None
    for name in frames:
        expected = board(control / name)
        actual = board(radeon / name)
        if previous is not None and not ImageChops.difference(previous, expected).getbbox():
            raise ValueError(f"{name} no change between consecutive control states")
        delta = ImageChops.difference(expected, actual)
        box = delta.getbbox()
        if box:
            red, green, blue = delta.split()
            mask = ImageChops.lighter(red, ImageChops.lighter(green, blue))
            count = actual.width * actual.height - mask.histogram()[0]
            raise ValueError(f"{name} pixel mismatch count {count} in {box}")
        print(name, actual.width * actual.height, "exact pixels")
        previous = expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("radeon", type=Path)
    parser.add_argument("frames", nargs="+", help="matching PNG filenames in action order")
    args = parser.parse_args()
    if args.control.samefile(args.radeon):
        parser.error("Use separate control and Radeon captures")
    if any(Path(name).name != name or not name.endswith(".png") for name in args.frames):
        parser.error("Use PNG filenames without a directory")
    compare(args.control, args.radeon, args.frames)
