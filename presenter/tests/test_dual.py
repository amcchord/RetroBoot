"""Two virtual scanouts, the actual presenter sockets and synthetic QEMU surfaces."""
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

from test_headless import Client, Control, HERE, RemoteTap
from framelog import read


def wait_for(fn):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError("Timed out waiting for display change")


def remote(tap, size):
    def matches():
        latest = next((r for r in reversed(tap.records) if "surface" in r), None)
        if latest and (latest["w"], latest["h"]) == size:
            return latest["surface"]
    return wait_for(matches)


def check(root):
    ctl = Control(root / "ctl", io.StringIO())
    info = ctl.request("hello")["display"]
    assert info["second_socket"] and not info["extended"]
    assert [x["role"] for x in info["outputs"]] == ["primary", "mirror"]
    a = Client(str(root / "guest"))
    a.surface(800, 600, b"\x00\x00\xff\x00" * (800 * 600))
    a.damage()
    assert ctl.request("set_scene", scene="guest", classic_guest=True, reveal="now")["ok"]
    tap = RemoteTap(root / "screen", root / "tap.jsonl")
    try:
        remote(tap, (800, 600))
        b = Client(str(root / "guest.2"))
        b.surface(640, 480, b"\xff\x00\x00\x00" * (640 * 480))
        b.damage()
        gen = remote(tap, (1440, 600))
        assert ctl.request("status")["display"]["outputs"][1]["role"] == "extended"
        a.drain()
        tap._send(17, gen, 100, 550)
        a.s.settimeout(3)
        while True:
            msg = a.s.recv(128)
            if struct.unpack_from("=I", msg)[0] == 17:
                assert struct.unpack_from("=ii", msg, 8) == (-540, 479)
                break
        assert not ctl.request("display_config", arrangement="diagonal")["ok"]
        assert ctl.request("display_config", arrangement="above", second_scaling="fit")["ok"]
        remote(tap, (800, 1080))
        assert ctl.request("display_config", arrangement="left", second_mode=[640, 480, 60])["ok"]
        remote(tap, (1440, 600))
        for port, actual in [("Virtual-2", "Virtual-2"), ("auto", "Virtual-1")]:
            r = ctl.request("display_config", main_port=port)
            assert r["display"]["connector"] == actual, r
        time.sleep(.2)
        assert ctl.request("display_power", output="Virtual-1", on=False)["ok"]
        time.sleep(.2)
        assert ctl.request("display_power", output="Virtual-1", on=True)["ok"]
        time.sleep(.2)
        doc = json.loads((HERE / "ui/examples/display-confirm.json").read_text())
        assert ctl.request("ui_show", doc=doc)["ok"]
        assert ctl.request("set_scene", scene="panel")["ok"]
        remote(tap, (800, 600))
        assert ctl.request("set_scene", scene="guest", reveal="now")["ok"]
        remote(tap, (1440, 600))
        unplugged = ctl.request("virtual_unplug_primary")["display"]
        assert unplugged["connector"] == "Virtual-2" and unplugged["combined"]
        assert len(unplugged["outputs"]) == 1
        remote(tap, (1440, 600))
        time.sleep(.2)
        b.s.close()
        b.mm.close()
        remote(tap, (800, 600))
        assert not ctl.request("status")["display"]["extended"]
        time.sleep(.2)
    finally:
        tap.close()
        a.s.close()
        a.mm.close()


def samples(path):
    for f in read(path):
        # Inside each half of the folded desktop, clear of borders and badges.
        yield tuple(bytes(f.canvas[j:j + 3]) for j in
                    (4 * (f.h // 2 * f.w + x) for x in (f.w // 4, 3 * f.w // 4)))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        p = subprocess.Popen([sys.argv[1], "--device", "virtual:800x600", "--no-input", "--no-vt",
                              "--no-handoff", "--record", str(root / "first"),
                              "--display-socket", str(root / "guest"), "--control-socket", str(root / "ctl"),
                              "--remote-socket", str(root / "screen")],
                             env={**os.environ, "RB_DIAG_CMDLINE": "", "RB_VIRTUAL_SECOND": "virtual:640x480",
                                  "RB_VIRTUAL_SECOND_RECORD": str(root / "second")})
        try:
            check(root)
        finally:
            p.terminate()
            p.wait(timeout=5)
        red, blue = b"\x00\x00\xff", b"\xff\x00\x00"
        assert (red, red) in samples(root / "first")
        second = list(samples(root / "second"))
        folded = second.index((blue, red))
        assert (blue, blue) in second[:folded] and (blue, blue) in second[folded + 1:]
        assert (blue, red) in second[folded + 2:]
        assert second[-1] == (red, red)
