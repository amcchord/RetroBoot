"""OS X gets one monitor timing at connect, even with a mirrored output."""
import io
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time

from test_dual import remote
from test_headless import Client, Control, RemoteTap


def receive(guest, kind, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        guest.s.settimeout(max(.001, deadline - time.monotonic()))
        try:
            packet = guest.s.recv(128)
        except socket.timeout:
            break
        if struct.unpack_from("=I", packet)[0] == kind:
            return struct.unpack_from("=II", packet, 8)
    return None


def resize(guest, timeout=3):
    return receive(guest, 19, timeout)  # RBD_RESIZE


def headless(root):
    ctl = Control(root / "ctl", io.StringIO())
    assert ctl.request("hello")["display"] is None
    assert ctl.request("display_config", guest_size=[1024, 768], osx_auto=True)["ok"]
    guest = Client(str(root / "guest"))
    try:
        assert resize(guest) == (1024, 768)
    finally:
        guest.s.close()


def check(root):
    ctl = Control(root / "ctl", io.StringIO())
    info = ctl.request("hello")["display"]
    assert [o["role"] for o in info["outputs"]] == ["primary", "mirror"]
    assert info["scale"] == 2
    assert not ctl.request("display_config", osx_auto=True, guest_size=None)["ok"]
    cfg = dict(osx_auto=True, guest_size=[1920, 1080], pixel_scale="auto")
    assert ctl.request("display_config", **cfg)["ok"]
    guest = Client(str(root / "guest"))
    try:
        assert resize(guest) == (1920, 1080)
        # First the firmware, then a mode selected in System Preferences.
        guest.surface(640, 480)
        guest.mm.close()
        guest.surface(1920, 1080, b"\x30\x50\x90\x00" * (1920 * 1080))
        guest.damage()
        assert ctl.request("set_scene", scene="guest", reveal="now")["ok"]
        tap = RemoteTap(root / "screen", root / "tap.jsonl")
        try:
            generation = remote(tap, (1920, 1080))
            display = ctl.request("status")["display"]
            assert display["scale"] == 2 and display["guest_scale"] == 1
            for point in [(22, 10), (1919, 1079)]:
                tap._send(17, generation, *point)
                assert receive(guest, 17) == point
        finally:
            tap.close()
        guest.mm.close()
        guest.surface(1280, 800)
        guest.damage()
        assert ctl.request("display_config", second_scaling="fit", **cfg)["ok"]
        assert resize(guest, .3) is None
        assert ctl.request("display_config", guest_size=[1280, 720], osx_auto=True)["ok"]
        assert resize(guest) == (1280, 720)
        # A fixed size still takes effect, even at the previous target.
        assert ctl.request("display_config", guest_size=[1280, 720])["ok"]
        assert resize(guest) == (1280, 720)
    finally:
        if guest.mm:
            guest.mm.close()
        guest.s.close()


if __name__ == "__main__":
    for test in (check, headless):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = "virtual:1920x1080" if test == check else str(root / "missing")
            env = {**os.environ, "RB_DIAG_CMDLINE": ""}
            if test == check:
                env["RB_VIRTUAL_SECOND"] = "virtual:800x600"
            p = subprocess.Popen([sys.argv[1], "--device", device, "--no-input", "--no-vt",
                                  "--no-handoff", "--display-socket", str(root / "guest"),
                                  "--control-socket", str(root / "ctl"), "--remote-socket", str(root / "screen")], env=env)
            try:
                test(root)
            finally:
                p.terminate()
                p.wait(timeout=5)
