#!/usr/bin/env python3
"""Exercise the installed DOS Quake PIF and the VGA to Windows handoff.

Copy the original game shortcut to C:\\RBTEST.PIF on the disposable disk.
Use a prepared desktop with the READY helper, like capture_game.py. Inspect
the gameplay, timedemo console output and returned desktop separately.
Verify both directions of the desktop resize and a clean Windows shutdown.
"""
import hashlib
import json
import re
import time

from PIL import ImageChops

from capture_graphics import arguments
from game_session import GameSession


def resize(session, size):
    mode = f"{size[0]}x{size[1]}"
    session.q.qmp("qom-set", {"path": "/machine/peripheral/rbdisp",
                               "property": "host-resize-request", "value": mode})
    session.wait_desktop(mode, size)


def capture(args):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,8}\.pif", args.shortcut, re.I):
        raise ValueError("Use a root-level DOS PIF with an 8.3 filename")
    session = GameSession(args)
    q = session.q
    frames = []
    with session.windows():
        session.run("c:\\" + args.shortcut)
        session.wait_mode("vga", (640, 400))
        time.sleep(3)
        for i in range(12):
            frame = session.shot(f"play{i:02}")
            if frame.size != (640, 400):
                raise ValueError(f"Unexpected VGA mode at frame {i}")
            frames.append(hashlib.sha256(frame.tobytes()).hexdigest())
            time.sleep(0.35)
        (session.out / "frames.json").write_text(json.dumps(frames, indent=2) + "\n")
        if args.windowed_exit:
            # Isolate task switching from the fullscreen VGA-to-text path.
            # Keep the game and timedemo measurements fullscreen by default.
            session.key("alt", "ret")
            session.wait_desktop("windowed", (1024, 768))
        session.key("grave_accent")
        session.shot("console")
        if args.timedemo:
            q.send_text("timedemo demo1\n", 0.14)
            # The console reports client throughput. The capture interval and
            # number of distinct frames cannot measure physical presentation.
            for i in range(15):
                time.sleep(2)
                session.shot(f"timed{i:02}")
        q.send_text("quit\n", 0.15)
        time.sleep(3)
        if session.shot("exit").size == (640, 400):
            session.key("grave_accent")
            q.send_text("quit\n", 0.15)
        desktop = session.wait_desktop("restored", (1024, 768), require_start=True)
        session.key("ctrl", "esc")
        menu = session.shot("menu")
        if menu.size != desktop.size or not ImageChops.difference(
                desktop, menu).crop((0, 400, 220, 740)).getbbox():
            raise ValueError("Start menu did not respond after DOS exit")
        session.key("esc")
        resize(session, (800, 600))
        resize(session, (1024, 768))
    if len(set(frames)) < 6:
        raise ValueError("Insufficient distinct frames")
    print("DOS Quake", len(set(frames)), "distinct captures")


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--shortcut", default="rbtest.pif")
    parser.add_argument("--windowed-exit", action="store_true",
                        help="use Alt+Enter after fullscreen play, before console commands")
    parser.add_argument("--timedemo", action="store_true",
                        help="also run timedemo demo1 and capture the result")
    options = parser.parse_args()
    if options.windowed_exit and options.timedemo:
        parser.error("Measure timedemo in fullscreen separately from the windowed exit test")
    capture(options)
