#!/usr/bin/env python3
"""Exercise Quake II Test or Quake III Arena Demo with ATI or 3dfx OpenGL.

Use the same snapshot setup as capture_graphics with the READY startup
probe. Review the captures for visual correctness separately.
"""
import hashlib
import json
import re
import time

from capture_graphics import arguments
from game_session import GameSession


def capture(args):
    session = GameSession(args)
    q = session.q

    def request(mode):
        q.qmp("qom-set", {"path": "/machine/peripheral/rbdisp",
                          "property": "host-resize-request", "value": mode})

    def counters(name):
        values = {}
        for dev, prop, field in [("rv", "x-accel-stats", "draws3d"), ("v2", "gl-stats", "swaps")]:
            if dev == "rv" and not args.rom:
                continue
            data = q.qmp("qom-get", {"path": f"/machine/peripheral/{dev}", "property": prop})
            (session.out / f"{name}-{dev}").write_text(data + "\n")
            match = re.search(rf"\b{field}=(\d+)", data)
            if not match:
                raise ValueError(f"Missing {field} counter")
            values[dev] = int(match[1])
        return values

    with session.windows():
        before = counters("before")
        if args.game == "quake3":
            options = "+set com_maxfps 125" if args.maxfps125 else "+set s_volume 0.5"
            session.run(r"c:\q3ademo\quake3.exe +set r_glDriver " + args.driver
                        + f" +set r_mode 3 +set com_introplayed 1 {options} +demo demo001")
        else:
            session.run(r"c:\games\quake2\q2test.exe +set vid_ref gl +set gl_driver "
                        + args.driver + " +set vid_fullscreen 1 +set s_volume 0.5")
        session.wait_mode("loading", (640, 480))
        device = "rv" if args.driver == "opengl32" else "v2"
        # The Quake III loading screen already exercises both draws and swaps.
        threshold = (90 if device == "v2" else 38000) if args.game == "quake3" else (
            10 if device == "v2" else 5000)
        for _ in range(120):
            time.sleep(1)
            if counters("start")[device] - before[device] >= threshold:
                break
        else:
            session.shot("failed")
            raise TimeoutError(f"No gameplay activity on {device}")
        frames = []
        for i in range(16):
            if i == 4:
                request("800x600")
            image = session.shot(f"game{i:02}")
            if image.size != (640, 480):
                raise ValueError(f"Game changed mode at frame {i}")
            frames.append(hashlib.sha256(image.tobytes()).hexdigest())
            time.sleep(0.45)
        after = counters("after")
        (session.out / "frames.json").write_text(json.dumps(frames, indent=2) + "\n")
        session.key("esc")
        time.sleep(2)
        session.shot("menu")
        if args.game == "quake2":
            session.key("esc")
        session.key("grave_accent")
        q.send_text("quit\n", 0.13)
        session.wait_mode("return", (800, 600))
        request("1024x768")
        session.wait_mode("back", (1024, 768))
        time.sleep(3)
    if len(set(frames)) < 8 or after[device] <= before[device]:
        raise ValueError("Insufficient distinct frames or device activity")
    print(args.driver, len(set(frames)), "distinct frames", before, after)


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--game", choices=["quake2", "quake3"], default="quake2")
    parser.add_argument("--driver", choices=["opengl32", "3dfxgl", "3dfxvgl"], required=True)
    parser.add_argument("--maxfps125", action="store_true",
                        help="repeat the Quake III high frame rate test on the disposable copy")
    args = parser.parse_args()
    if args.maxfps125 and args.game != "quake3":
        parser.error("--maxfps125 applies only to Quake III")
    if args.driver == "opengl32" and not args.rom:
        parser.error("Use --rom for the Radeon OpenGL test")
    if args.game == "quake3" and args.windows != "98":
        parser.error("The Quake III Arena Demo test requires the prepared Windows 98 SE image")
    if args.driver != "opengl32" and args.driver != {"quake2": "3dfxgl", "quake3": "3dfxvgl"}[args.game]:
        parser.error("Use 3dfxgl for Quake II or 3dfxvgl for Quake III")
    capture(args)
