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


QUAKE3_MODES = (
    (320, 240), (400, 300), (512, 384), (640, 480), (800, 600), (960, 720),
    (1024, 768), (1152, 864), (1280, 1024), (1600, 1200), (2048, 1536), (856, 480),
)


def sample_rate(session, device, seconds, require_gl=False):
    """Measure submission counters with no screenshot I/O in the timed interval."""
    def sample(name):
        raw = session.device_stats(name)
        now = time.monotonic()
        if require_gl and not re.search(r"\bgl=on\b", raw[device]):
            raise ValueError(f"GL unavailable on {device}")
        values = {}
        for dev, data in raw.items():
            keys = ("swaps", "tris", "drawn", "fallback") if dev == "v2" else ("rb_scanout", "draws3d")
            fields = dict(re.findall(r"\b(\w+)=(\d+)", data))
            if dev == "rv" and "gl_presents" in fields:
                keys += ("gl_presents",)
            if not set(keys).issubset(fields):
                raise ValueError(f"Missing {dev} counters")
            values[dev] = {key: int(fields[key]) for key in keys}
        return now, values

    field = "rb_scanout" if device == "rv" else "swaps"
    start, first = sample("rate-start")
    time.sleep(seconds)
    end, last = sample("rate-end")
    elapsed = end - start
    if first.keys() != last.keys() or any(first[d].keys() != last[d].keys() for d in first):
        raise ValueError("Device counters changed during capture")
    delta = {dev: {k: v - first[dev][k] for k, v in counts.items()}
             for dev, counts in last.items()}
    # In 320x240 the 9031 ICD blits to the front buffer. At higher
    # resolutions it uses page flips. Do not count both paths as frames.
    if device == "rv" and delta["rv"].get("gl_presents", 0):
        if delta["rv"]["rb_scanout"]:
            raise ValueError("Mixed Radeon presentation paths during capture")
        field = "gl_presents"
    count = delta[device][field]
    draws = delta["rv"]["draws3d"] if device == "rv" else delta["v2"]["tris"]
    other = delta["v2"]["swaps"] if device == "rv" else delta.get("rv", {}).get("draws3d", 0)
    if count <= 0 or draws <= 0 or other or any(n < 0 for v in delta.values() for n in v.values()):
        raise ValueError(f"Unexpected game activity on {device}: {delta}")
    result = dict(device=device, counter=field, seconds=elapsed,
                  per_second=count / elapsed, delta=delta)
    return result


def capture(args):
    session = GameSession(args)
    q = session.q

    def request(mode):
        q.qmp("qom-set", {"path": "/machine/peripheral/rbdisp",
                          "property": "host-resize-request", "value": mode})

    def counters(name):
        values = {}
        for dev, data in session.device_stats(name).items():
            field = "draws3d" if dev == "rv" else "swaps"
            match = re.search(rf"\b{field}=(\d+)", data)
            if not match:
                raise ValueError(f"Missing {field} counter")
            values[dev] = int(match[1])
        return values

    mode = 3 if args.quake3_mode is None else args.quake3_mode
    size = QUAKE3_MODES[mode] if args.game == "quake3" else (640, 480)
    restore = (800, 600) if size != (800, 600) else (640, 480)
    with session.windows():
        before = counters("before")
        if args.game == "quake3":
            options = "+set com_maxfps 125" if args.maxfps125 else "+set s_volume 0.5"
            session.run(r"c:\q3ademo\quake3.exe +set r_glDriver " + args.driver
                        + f" +set r_mode {mode} +set com_introplayed 1 {options} +demo demo001")
        else:
            session.run(r"c:\games\quake2\q2test.exe +set vid_ref gl +set gl_driver "
                        + args.driver + " +set vid_fullscreen 1 +set s_volume 0.5")
        session.wait_mode("loading", size)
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
        if args.rate:
            time.sleep(2)
            first = session.shot("rate-start")
            rate = sample_rate(session, device, args.rate, device == "rv" or args.voodoo_gl)
            last = session.shot("rate-end")
            if first.size != size or last.size != first.size or first == last:
                raise ValueError(f"No distinct images at {size} across the sample")
        frames = []
        for i in range(16):
            if i == 4:
                request(f"{restore[0]}x{restore[1]}")
            image = session.shot(f"game{i:02}")
            if image.size != size:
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
        session.wait_desktop("return", restore)
        request("1024x768")
        session.wait_desktop("back", (1024, 768))
        time.sleep(3)
    if len(set(frames)) < 8 or after[device] <= before[device]:
        raise ValueError("Insufficient distinct frames or device activity")
    if args.rate:
        (session.out / "rate.json").write_text(json.dumps(rate, indent=2) + "\n")
        print(rate["counter"], round(rate["per_second"], 2), "/s")
    print(args.driver, len(set(frames)), "distinct frames", before, after)


if __name__ == "__main__":
    parser = arguments(__doc__)
    parser.add_argument("--game", choices=["quake2", "quake3"], default="quake2")
    parser.add_argument("--driver", choices=["opengl32", "3dfxgl", "3dfxvgl"], required=True)
    parser.add_argument("--quake3-mode", type=int, choices=range(len(QUAKE3_MODES)),
                        help="Require this Quake III fullscreen mode during playback (default 3)")
    parser.add_argument("--maxfps125", action="store_true",
                        help="repeat the Quake III high frame rate test on the disposable copy")
    parser.add_argument("--voodoo-gl", action="store_true", help="request host GL for Voodoo2")
    parser.add_argument("--irq-poll", action="store_true", help="enable Windows 98 TCG IRQ polling")
    parser.add_argument("--rate", type=int, choices=range(1, 61), metavar="SECONDS",
                        help="measure display submissions over 1 to 60 seconds")
    args = parser.parse_args()
    if args.irq_poll and args.windows != "98":
        parser.error("--irq-poll requires Windows 98")
    if args.quake3_mode is not None and args.game != "quake3":
        parser.error("--quake3-mode applies only to Quake III")
    if args.maxfps125 and args.game != "quake3":
        parser.error("--maxfps125 applies only to Quake III")
    if args.driver == "opengl32" and not args.rom:
        parser.error("Use --rom for the Radeon OpenGL test")
    if args.game == "quake3" and args.windows != "98":
        parser.error("The Quake III Arena Demo test requires the prepared Windows 98 SE image")
    if args.driver != "opengl32" and args.driver != {"quake2": "3dfxgl", "quake3": "3dfxvgl"}[args.game]:
        parser.error("Use 3dfxgl for Quake II or 3dfxvgl for Quake III")
    capture(args)
