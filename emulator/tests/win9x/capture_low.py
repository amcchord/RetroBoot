#!/usr/bin/env python3
"""Check live Win9x GDI switches and RGB output using READY and C:\\GDILIVE.EXE."""
import json
import re
import time

from PIL import ImageChops

from capture_graphics import arguments
from game_session import GameSession


SIZES = ((320, 200), (320, 240), (400, 300), (512, 384), (640, 400), (640, 480))
EXPECTED = [f"{w}x{h}x{b}" for w, h in SIZES for b in (8, 16, 32)]
COLORS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]


def quadrants(frame, mode):
    w, h, _ = map(int, mode.split("x"))
    if frame.size != (w, h):
        return False
    return [frame.getpixel((x * w // 4, y * h // 4)) for y in (1, 3) for x in (1, 3)] == COLORS


def view_modes(session):
    observations = {}
    deadline = time.monotonic() + 100
    session.run(r"c:\gdilive.exe")
    while time.monotonic() < deadline:
        time.sleep(0.2)
        log = (session.out / "dbg").read_text(encoding="latin1")
        if not log.endswith("\n"):
            continue
        if "failed " in log or "mismatches " in log and log.endswith("end\n"):
            break
        match = re.fullmatch(r"request (\d+x\d+x\d+) result 0 drawn 1", log.splitlines()[-1])
        if not match:
            continue
        mode = match[1]
        if mode not in EXPECTED or observations.get(mode):
            continue
        # Catch up to the guest after the CRTC changes. Never count a fallback.
        frame = session.shot("frame-" + mode)
        observations[mode] = quadrants(frame, mode)
    else:
        session.shot("timeout")
        raise TimeoutError("GDI mode switches did not finish")
    (session.out / "observed.json").write_text(json.dumps(observations, indent=2) + "\n")
    return (re.findall(r"^request (\d+x\d+x\d+) ", log, re.M) == EXPECTED
            and log.endswith("mismatches 0\nend\n")
            and all(observations.get(mode) for mode in EXPECTED))


def check(session):
    with session.windows():
        passed = view_modes(session)
        back = session.wait_desktop("back", (1024, 768))
        session.key("ctrl", "esc")
        menu = session.shot("menu")
        session.key("esc")
        responsive = (menu.size == back.size
                      and ImageChops.difference(menu, back).crop((0, 400, 220, 740)).getbbox())
    if not passed or not responsive:
        raise ValueError("Check the GDI log, framebuffer captures and Start menu response")


if __name__ == "__main__":
    check(GameSession(arguments(__doc__).parse_args()))
