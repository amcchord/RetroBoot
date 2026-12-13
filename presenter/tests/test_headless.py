"""Check the real Screen tap and control socket without a DRM device."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "tools"))
from ati_lab import Control, RemoteTap
from switch_scenario import Client, desktop


def frame(tap, view, width, height):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        surfaces = [r for r in tap.records if r.get("view") == view]
        if surfaces:
            gen = surfaces[-1]["surface"]
            for r in tap.records:
                if r.get("gen") == gen and r.get("sha"):
                    assert (r["w"], r["h"]) == (width, height), r
                    return r["sha"]
        time.sleep(.02)
    raise AssertionError(f"No {view} picture: {tap.records[-4:]}")


def check(root):
    ctl = Control(root / "ctl", io.StringIO())
    assert ctl.request("hello")["display"] is None
    guest = Client(str(root / "guest"))
    guest.surface(640, 480)
    desktop(guest, strip=True, icons=True)
    guest.damage()
    assert ctl.request("set_scene", scene="guest", reveal="now")["ok"]
    tap = RemoteTap(root / "screen", root / "guest.jsonl")
    try:
        before = frame(tap, "guest", 640, 480)
        doc = json.loads((HERE / "ui/examples/display-confirm.json").read_text())
        assert ctl.request("ui_show", doc=doc)["ok"]
        assert ctl.request("set_scene", scene="panel")["ok"]
        assert frame(tap, "panel", 800, 600) != before
    finally:
        tap.close()
    tap = RemoteTap(root / "screen", root / "reconnected.jsonl")
    try:
        frame(tap, "panel", 800, 600)
        assert ctl.request("set_scene", scene="guest", reveal="now")["ok"]
        assert frame(tap, "guest", 640, 480) == before
        status = ctl.request("status")
        assert status["display"] is None and status["frames_presented"] == 0
    finally:
        tap.close()
        guest.mm.close()
        guest.s.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        p = subprocess.Popen([sys.argv[1], "--device", str(root / "missing"),
                              "--no-vt", "--no-input", "--no-handoff",
                              "--display-socket", str(root / "guest"),
                              "--control-socket", str(root / "ctl"),
                              "--remote-socket", str(root / "screen")],
                             env={**os.environ, "RB_DIAG_CMDLINE": ""})
        try:
            check(root)
        finally:
            p.terminate()
            p.wait(timeout=5)
