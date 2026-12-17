#!/usr/bin/env python3
"""Exercise Quake II Test with system OpenGL or the installed 3dfx MiniGL.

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
        session.run(r"c:\games\quake2\q2test.exe +set vid_ref gl +set gl_driver "
                    + args.driver + " +set vid_fullscreen 1 +set s_volume 0.5")
        session.wait_mode("loading", (640, 480))
        device = "v2" if args.driver == "3dfxgl" else "rv"
        for _ in range(60):
            time.sleep(1)
            if counters("start")[device] - before[device] >= (10 if device == "v2" else 5000):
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
    parser.add_argument("--driver", choices=["opengl32", "3dfxgl"], required=True)
    args = parser.parse_args()
    if args.driver == "opengl32" and not args.rom:
        parser.error("Use --rom for the Radeon OpenGL test")
    capture(args)
