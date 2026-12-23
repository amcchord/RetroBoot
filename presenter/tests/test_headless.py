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


def check_speed_preview(ctl, tap, other_doc):
    slider = {"type": "slider", "id": "input.pointer_speed", "min": .25,
              "max": 4, "step": .25, "value": 1.5}
    doc = {"id": "display-sound", "items": [slider], "focus": slider["id"]}
    assert ctl.request("input_config", pointer_speed=1.5)["ok"]

    def speeds(panel, applied):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            s = ctl.request("status")
            assert s["config"]["pointer_speed"] == applied
            if s["input"]["pointer"]["panel_speed"] == panel:
                return
            time.sleep(.01)
        raise AssertionError(s["input"]["pointer"])

    def adjust(code):
        tap._send(16, code, 1)
        tap._send(16, code, 0)

    assert ctl.request("ui_show", doc=doc)["ok"]
    adjust(106)  # Right
    speeds(1.75, 1.5)
    slider["value"] = 1.75
    assert ctl.request("ui_show", doc=doc)["ok"]  # hostd redraws the buttons
    speeds(1.75, 1.5)
    adjust(107)  # End
    speeds(4, 1.5)
    assert ctl.request("ui_show", doc=other_doc)["ok"]  # Cancel
    speeds(1.5, 1.5)
    assert ctl.request("ui_show", doc=doc)["ok"]
    adjust(102)  # Home
    speeds(.25, 1.5)
    assert ctl.request("ui_show", doc={**doc, "reset": True})["ok"]
    speeds(1.5, 1.5)
    adjust(107)
    speeds(4, 1.5)
    assert ctl.request("input_config", pointer_speed=4)["ok"]  # Apply
    assert ctl.request("ui_show", doc=other_doc)["ok"]
    speeds(4, 4)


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
        check_speed_preview(ctl, tap, doc)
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
