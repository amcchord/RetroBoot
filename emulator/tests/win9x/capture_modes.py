#!/usr/bin/env python3
"""Compare resize acknowledgments with actual Win9x desktop dimensions.

Use the READY startup helper and a private disk prepared for the selected
adapter. Record every request, even if an earlier mode fell back. Exit with
failure after shutdown if any mode did not produce the requested desktop.
"""
import json
import re
import time

from PIL import ImageChops

from capture_graphics import arguments
from game_session import GameSession


MODES = ("1920x1080", "1600x900", "1280x720", "960x540",
         "1280x1024", "800x600", "1024x768")


def acknowledged(log, mode):
    # A display reconnect can reissue the same size before Windows
    # acknowledges it. Only the most recent request is still current.
    request = None
    for match in re.finditer(r"host-resize-request (\d+x\d+) -> serial=(\d+)", log):
        request = match
    if not request or request[1] != mode:
        return False
    serial = request[2]
    return f"guest ack_serial={serial} (serial={serial})" in log[request.end():]


def measure(session, mode):
    log = session.out / "qemu.log"
    with log.open("rb") as stream:
        stream.seek(0, 2)
        session.q.qmp("qom-set", {"path": "/machine/peripheral/rbdisp",
                                  "property": "host-resize-request", "value": mode})
        trace = ""
        for _ in range(40):
            time.sleep(0.25)
            trace += stream.read().decode("latin-1")
            if acknowledged(trace, mode):
                break
    frames = []
    for i in range(2):
        time.sleep(1)
        frames.append(session.shot(f"{mode}-{i}"))
    sizes = [f"{im.width}x{im.height}" for im in frames]
    visible = all(im.getcolors(2) is None for im in frames)
    ack = acknowledged(trace, mode)
    return {"requested": mode, "acknowledged": ack, "observed": sizes,
            "visible": visible, "passed": ack and visible and sizes == [mode, mode]}


def bottom_start(image):
    # Compare the left end of the taskbar to a known, idle factory desktop.
    # A correct CRTC size can still leave Explorer at the old Y coordinate.
    return image.crop((0, image.height - 26, 50, image.height)).convert("RGB")


def taskbar_matches(reference, image):
    diff = ImageChops.difference(reference, bottom_start(image))
    return sum(diff.convert("L").histogram()[1:]) <= 100


def radeon_modes(windows, replace_mode=(), *, display_9138=False, expand_modes=False,
                 scaled_modes=False, combined_modes=False, only=()):
    from radeon.prepare import STANDARD, desktop_modes
    custom = desktop_modes(windows, replace_mode, display_9138=display_9138,
                           expand_modes=expand_modes, scaled_modes=scaled_modes,
                           combined_modes=combined_modes)
    sizes = dict.fromkeys((STANDARD[0], *custom, *STANDARD[1:]))
    modes = [f"{w}x{h}" for w, h in sizes]
    if only:
        if len(set(only)) != len(only) or not set(only).issubset(modes):
            raise ValueError("Select distinct desktop sizes from the installed profile")
        modes = [mode for mode in only if mode != "1024x768"]
        if not modes:
            raise ValueError("Select at least one size other than the starting desktop")
    return modes + ["1024x768"]


def capture(args):
    if args.replace_mode and not args.radeon_matrix:
        raise ValueError("--replace-mode requires --radeon-matrix")
    display_9138 = getattr(args, "display_9138", False)
    expand_modes = getattr(args, "expand_modes", False)
    scaled_modes = getattr(args, "scaled_modes", False)
    combined_modes = getattr(args, "combined_modes", False)
    only = getattr(args, "only", ())
    if (display_9138 or expand_modes or scaled_modes or combined_modes or only) and not args.radeon_matrix:
        raise ValueError("Driver profile options require --radeon-matrix")
    modes = radeon_modes(args.windows, args.replace_mode,
                         display_9138=display_9138, expand_modes=expand_modes,
                         scaled_modes=scaled_modes, combined_modes=combined_modes,
                         only=only) if args.radeon_matrix else MODES
    session = GameSession(args)
    results = []
    with session.windows():
        session.device_stats("before")
        if args.radeon_matrix:
            start = bottom_start(session.shot("taskbar"))
            if start.getcolors(2) is not None:
                raise ValueError("Expected a visible Start button on the initial desktop")
        for mode in modes:
            result = measure(session, mode)
            if args.radeon_matrix:
                time.sleep(0.5)
                later = session.shot(f"{mode}-settled")
                match = taskbar_matches(start, later)
                result["taskbar"] = match
                result["passed"] &= match and f"{later.width}x{later.height}" == mode
            results.append(result)
            print(result, flush=True)
            (session.out / "modes.json").write_text(json.dumps(results, indent=2) + "\n")
        desktop = session.shot("restored")
        session.key("ctrl", "esc")
        menu = session.shot("menu")
        session.key("esc")
        session.device_stats("after")
    if desktop.size != (1024, 768) or menu.size != desktop.size or not ImageChops.difference(
            desktop, menu).crop((0, 400, 220, 740)).getbbox():
        raise ValueError("Start menu check failed after returning to 1024x768")
    failed = [r["requested"] for r in results if not r["passed"]]
    if failed:
        raise ValueError("Unconfirmed desktop modes " + ", ".join(failed))


if __name__ == "__main__":
    from radeon.prepare import mode_option
    parser = arguments(__doc__)
    mode_option(parser)
    parser.add_argument("--display-9138", action="store_true",
                        help="Check the Windows 98 low-mode profile")
    parser.add_argument("--expand-modes", action="store_true",
                        help="Include all 57 desktop sizes on an expanded 9031 or 9138 image")
    parser.add_argument("--scaled-modes", action="store_true",
                        help="Check all 83 desktop sizes on the scaled 9031 or 9138 image")
    parser.add_argument("--combined-modes", action="store_true",
                        help="Check all 104 desktop sizes on the combined 9031 or 9138 image")
    parser.add_argument("--only", nargs="+", metavar="WIDTHxHEIGHT",
                        help="Check the named profile sizes in order, then restore 1024x768")
    parser.add_argument("--radeon-matrix", action="store_true",
                        help="Check the extended driver sizes and the factory bottom taskbar")
    capture(parser.parse_args())
