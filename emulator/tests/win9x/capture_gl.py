#!/usr/bin/env python3
"""Exercise full-screen Radeon OpenGL using READY, GLMODES.EXE and RBGL.INI."""
import argparse
import json
from pathlib import Path
import re
import sys
import time

from PIL import ImageChops

from capture_graphics import arguments
from capture_low import COLORS
from game_session import GameSession


def ini(sizes):
    if not 1 <= len(sizes) <= 128 or len(set(sizes)) != len(sizes):
        raise ValueError("Expected 1 to 128 distinct sizes")
    text = []
    for index, size in enumerate(sizes, 1):
        if not re.fullmatch(r"[1-9]\d{2,3}x[1-9]\d{2,3}", size):
            raise ValueError(f"Invalid size {size}")
        w, h = map(int, size.split("x"))
        if (w < 320 or h < 200 or max(w, h) > 3840 or min(w, h) > 2160
                or (w % 8 and (w < 640 or h < 480))):
            raise ValueError(f"Invalid size {size}")
        text.append(f"[{index}]\r\nw={w}\r\nh={h}\r\n")
    return "".join(text).encode("ascii")


def complete_frame(image, size):
    w, h = map(int, size.split("x"))
    if image.size != (w, h):
        return False
    # Check every pixel, including the last columns. Four point samples can
    # miss a truncated stride or a repeated strip on the right. An odd
    # dimension puts the shared edge exactly on pixel centers. Require
    # one consistent split per axis and include every pixel in a box.
    for x in dict.fromkeys((w // 2, (w + 1) // 2)):
        for y in dict.fromkeys((h // 2, (h + 1) // 2)):
            boxes = [(0, 0, x, y), (x, 0, w, y), (0, y, x, h), (x, y, w, h)]
            if all(image.crop(box).getcolors(1) == [((box[2]-box[0]) * (box[3]-box[1]), color)]
                   for box, color in zip(boxes, COLORS)):
                return True
    return False


def verify(log, sizes, checks, *, fresh=False, windows="98", desktop="1024x768"):
    renderer = {"95": "Radeon 7000 SDR x86", "98": "RADEON 7000 DDR x86"}[windows]
    lines = log.splitlines()
    expected = ["begin glmodes"]
    for index, size in enumerate(sizes, 1):
        if fresh:
            expected.append(f"fresh {index} {desktop}")
        expected.extend([f"request {size}", f"renderer {size} {renderer}", f"shown {size}"])
    expected.append("end glmodes")
    if lines.count(expected[0]) != 1 or lines[lines.index(expected[0]):] != expected:
        raise ValueError("Incomplete sequence, rejected mode or unexpected OpenGL renderer")
    if checks != dict.fromkeys(sizes, True):
        raise ValueError("Incorrect or missing fullscreen pixels")


def capture(session, sizes, *, fresh=False, windows="98"):
    ini(sizes)
    checks = {}
    with session.windows():
        session.device_stats("before")
        session.run(r"c:\glmodes.exe" + (" fresh" if fresh else ""))
        deadline = time.monotonic() + 60 + (12 if fresh else 6) * len(sizes)
        while time.monotonic() < deadline:
            time.sleep(0.12)
            log = (session.out / "dbg").read_text(encoding="latin1")
            if not log.endswith("\n"):
                continue
            if "end glmodes" in log or "failed " in log:
                break
            match = re.fullmatch(r"shown (\d+x\d+)", log.splitlines()[-1])
            if match and match[1] in sizes and not checks.get(match[1]):
                size = match[1]
                # A fresh child can already be back at the desktop while
                # its last "shown" line is still the latest trace record.
                # Preserve the last sample of the requested geometry.
                frame = session.shot("sample")
                if frame.size == tuple(map(int, size.split("x"))):
                    (session.out / "sample.png").replace(session.out / f"frame-{size}.png")
                checks[size] = complete_frame(frame, size)
                print(size, frame.size, checks[size], flush=True)
        else:
            raise TimeoutError("GLMODES did not finish")
        (session.out / "pixels.json").write_text(json.dumps(checks, indent=2))
        session.device_stats("after")
        desktop = session.wait_desktop("restored", (1024, 768))
        session.key("ctrl", "esc")
        menu = session.shot("menu")
        if menu.size != desktop.size or not ImageChops.difference(
                menu, desktop).crop((0, 400, 220, 740)).getbbox():
            raise ValueError("Start menu did not respond after OpenGL")
        session.key("esc")
    verify(log, sizes, checks, fresh=fresh, windows=windows)


if __name__ == "__main__":
    if "--prepare" in sys.argv:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--prepare", type=Path, required=True)
        parser.add_argument("--sizes", nargs="+", required=True)
        args = parser.parse_args()
        data = ini(args.sizes)
        with args.prepare.open("xb") as f:
            f.write(data)
    else:
        parser = arguments(__doc__)
        parser.add_argument("--fresh-process", action="store_true",
                            help="Start a separate application at each size from the restored desktop")
        parser.add_argument("--sizes", nargs="+", required=True)
        args = parser.parse_args()
        if not args.rom:
            parser.error("The Radeon test requires --rom")
        capture(GameSession(args), args.sizes, fresh=args.fresh_process, windows=args.windows)
