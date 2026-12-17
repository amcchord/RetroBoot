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
    # Only consider the trace written after this request. In particular, the
    # acknowledgment of the initial boot size is not a resize acknowledgment.
    request = re.search(rf"host-resize-request {re.escape(mode)} -> serial=(\d+)", log)
    if not request:
        return False
    serial = request[1]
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


def capture(args):
    session = GameSession(args)
    results = []
    with session.windows():
        session.device_stats("before")
        for mode in MODES:
            result = measure(session, mode)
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
    capture(arguments(__doc__).parse_args())
