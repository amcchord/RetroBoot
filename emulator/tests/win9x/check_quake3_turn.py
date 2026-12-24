#!/usr/bin/env python3
"""Locate blank or stationary bands in two saved views of a Quake III turn."""
import argparse
from pathlib import Path
import re

from PIL import Image, ImageChops


def bands(size):
    width, height = size
    for axis, length in (("rows", height), ("columns", width)):
        for start in range(0, length, 64):
            end = min(start + 64, length)
            box = (0, start, width, end) if axis == "rows" else (start, 0, end, height)
            yield axis, start, end, box


def suspect_bands(before, after, expected):
    """Return inclusive ranges for review. Ignore alpha and small RGB differences."""
    if before.size != expected or after.size != expected:
        raise ValueError(f"Expected {expected}, got {before.size} and {after.size}")
    first, second = before.convert("RGB"), after.convert("RGB")
    red, green, blue = ImageChops.difference(first, second).split()
    change = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    found = []
    for axis, start, end, box in bands(expected):
        # Alternating a painted page and a blank page gives a large
        # difference. Check both pages before counting changed pixels.
        if any(view.crop(box).getcolors(1) for view in (first, second)):
            issue = "solid color"
        else:
            counts = change.crop(box).histogram()
            if sum(counts[4:]) * 8 >= sum(counts):
                continue
            issue = "little change"
        if found and found[-1][:2] == (issue, axis) and found[-1][3] == start - 1:
            start = found.pop()[2]
        found.append((issue, axis, start, end - 1))
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("size", help="expected fullscreen size, e.g. 1440x2560")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[1-9]\d{2,3}x[1-9]\d{2,3}", args.size):
        parser.error("Expected WIDTHxHEIGHT")
    try:
        with Image.open(args.before) as before, Image.open(args.after) as after:
            findings = suspect_bands(before, after, tuple(map(int, args.size.split("x"))))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    for issue, axis, start, end in findings:
        print(f"Review {axis} {start}–{end} ({issue})")
    if findings:
        parser.exit(1)
    print(f"No suspect bands at {args.size}")
