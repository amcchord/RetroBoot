"""Arm the display observer after loading, with the presenter still running."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from test_headless import Client, Control


def events(log):
    return [json.loads(line[10:]) for line in log.read_text().splitlines(keepends=True)
            if line.startswith("RBPRESENT ") and line.endswith("\n")]


def check(root, marker, log):
    ctl = Control(root / "ctl", io.StringIO())
    ctl.request("hello")
    guest = Client(str(root / "guest"))
    guest.surface(640, 480)
    assert ctl.request("set_scene", scene="guest", reveal="now")["ok"]

    def paint(value):
        guest.mm[:] = bytes([value]) * len(guest.mm)
        guest.damage()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            rows = events(log)
            if any(r["stage"] == "submit" and r["seq"] == guest.seq for r in rows):
                return [r for r in rows if r["stage"] == "game-compare"]
            time.sleep(.01)
        raise AssertionError(f"Missing submission {guest.seq}")

    try:
        assert not paint(32)
        assert not paint(64)
        marker.touch()
        first = paint(96)
        assert first and first[0]["seq"] >= 2 and first[-1]["seq"] == 3, first
        marker.unlink()
        later = paint(128)
        assert later[-1]["seq"] == 4 and later[-1]["before"] != later[-1]["after"], later
    finally:
        guest.mm.close()
        guest.s.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        marker, log = root / "ready", root / "trace"
        env = dict(os.environ, RB_DIAG_CMDLINE="", RB_PRESENT_TRACE="1",
                   RB_PRESENT_TRACE_GRID="adaptive", RB_PRESENT_TRACE_GRID_ARM=str(marker))
        with log.open("wb") as output:
            p = subprocess.Popen([sys.argv[1], "--device", "virtual:640x480", "--no-vt",
                                  "--no-input", "--no-handoff", "--display-socket", str(root / "guest"),
                                  "--control-socket", str(root / "ctl"), "--remote-socket", str(root / "screen")],
                                 env=env, stderr=output)
            try:
                check(root, marker, log)
            finally:
                p.terminate()
                p.wait(timeout=5)
