#!/usr/bin/env python3
"""Check the installed Hover! title against standard VGA and exercise steering."""
import hashlib
import json
from pathlib import Path
import time

from PIL import Image, ImageChops

from capture_graphics import arguments
from game_session import GameSession


def compare_title(title, control, box, windows):
    command = json.loads((control / "args.json").read_text())
    cpu = "pentium2" if windows == "98" else "pentium"
    if (command[command.index("-vga") + 1] != "std" or
            command[command.index("-cpu") + 1] != cpu):
        raise ValueError("Use a standard VGA control from the same Windows configuration")
    with Image.open(control / "title.png") as image:
        if image.size != (1024, 768) or title.size != image.size:
            raise ValueError("Unexpected title screen dimensions")
        expected = image.convert("RGB").crop(box)
    # This indexed title uses 163 colors on both Deluxe disks. Reject
    # blank windows, wallpaper and dialog boxes as reference images.
    colors = expected.getcolors(256)
    if not colors or len(colors) != 163:
        raise ValueError("Check the control capture and title origin")
    delta = ImageChops.difference(expected, title.crop(box))
    if delta.getbbox():
        raise ValueError(f"Wrong title pixels in {delta.getbbox()}")
    print("Hover! title matched all 196608 pixels")


def capture(args):
    session = GameSession(args)
    q = session.q

    def moving(name):
        frames = set()
        for i in range(16):
            image = session.shot(f"{name}{i:02}")
            frames.add(hashlib.sha256(image.crop(box).tobytes()).hexdigest())
            time.sleep(0.18)
        print(name, len(frames), "distinct playfield frames")
        return len(frames)

    with session.windows():
        # The standard VGA driver draws the pointer into its framebuffer.
        # Move it clear of the game so the comparison needs no cursor mask.
        if args.windows == "98":
            q.mouse_move_abs(32000, 32000)
        else:
            for _ in range(14):
                q.mouse_move_rel(100, 100)
                time.sleep(0.06)
        time.sleep(0.5)
        session.run(r"c:\games\hover\hover.exe")
        time.sleep(4)
        session.shot("warning")
        session.key("ret")
        time.sleep(4)
        session.shot("help")
        session.key("ret")
        time.sleep(2)
        title = session.shot("title")
        left, top = args.origin
        box = (left, top, left + 512, top + 384)
        if left < 0 or top < 0 or box[2] > title.width or box[3] > title.height:
            raise ValueError("Game rectangle outside the desktop")
        session.key("f2")
        time.sleep(3)
        q.send_key(["up"], hold_ms=1600)
        forward = moving("forward")
        q.send_key(["left"], hold_ms=1100)
        steer = moving("steer")
        session.key("alt", "f4")
        time.sleep(1)
        session.shot("exit")
        session.key("ret")
        time.sleep(3)
        session.wait_mode("return", (1024, 768))
    if min(forward, steer) < 2:
        raise ValueError("No motion in the playfield")
    if args.control:
        compare_title(title, args.control, box, args.windows)


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--origin", type=int, nargs=2, required=True, metavar=("LEFT", "TOP"))
    parser.add_argument("--control", type=Path, help="standard VGA run directory")
    args = parser.parse_args()
    if bool(args.rom) != bool(args.control):
        parser.error("Specify both --rom and --control for Radeon, or omit both for standard VGA")
    capture(args)
