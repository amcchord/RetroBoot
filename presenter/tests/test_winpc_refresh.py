"""Exercise Windows input sampling through the presenter's actual sockets."""
import io
import os
from pathlib import Path
import platform
import socket
import struct
import subprocess
import sys
import tempfile
import time

from test_dual import remote
from test_headless import Client, Control, RemoteTap, desktop


def refresh(guest, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        guest.s.settimeout(max(.001, deadline - time.monotonic()))
        try:
            packet = guest.s.recv(128)
        except socket.timeout:
            break
        if struct.unpack_from("=I", packet)[0] == 21:  # RBD_REFRESH_RATE
            return struct.unpack_from("=I", packet, 8)[0]
    return None


def check(root):
    ctl = Control(root / "ctl", io.StringIO())
    ctl.request("hello")
    assert ctl.request("set_config", guest_family="winpc")["input"]["guest_family"] == "winpc"
    guest = Client(str(root / "guest"))
    try:
        guest.surface(800, 600)
        desktop(guest, strip=True, icons=True)
        guest.damage()
        assert ctl.request("set_scene", scene="guest", reveal="now")["ok"]
        assert refresh(guest) == 16
        tap = RemoteTap(root / "screen", root / "tap.jsonl")
        try:
            generation = remote(tap, (800, 600))
            tap._send(17, generation, 201, 299)
            if platform.machine() == "x86_64":
                assert refresh(guest) == 4
                # Even if the guest never repaints, expire the faster interval.
                assert refresh(guest) == 16
                tap._send(16, 45, 1)
                tap._send(16, 45, 0)
                assert refresh(guest) == 4
                assert refresh(guest) == 16
            else:
                assert refresh(guest, .3) is None

            # Continuous game frames without any new input.
            for _ in range(3):
                guest.damage()
                time.sleep(.01)
            if platform.machine() == "x86_64":
                assert refresh(guest) == 4
                assert refresh(guest) == 16
            else:
                assert refresh(guest, .3) is None

            # A wheel step must not start a faster sampling window.
            tap._send(18, 4, 1)
            tap._send(18, 4, 0)
            assert refresh(guest, .3) is None
            if platform.machine() == "x86_64":
                tap._send(17, generation, 205, 305)
                assert refresh(guest) == 4
                tap._send(18, 3, 1)
                tap._send(18, 3, 0)
                assert refresh(guest) == 16

            assert ctl.request("guest_input", enabled=False)["ok"]
            tap._send(17, generation, 111, 222)
            assert refresh(guest, .3) is None
            assert ctl.request("guest_input", enabled=True)["ok"]
            assert ctl.request("set_config", guest_family="powermac")["ok"]
            tap._send(17, generation, 310, 210)
            assert refresh(guest, .3) is None
            assert ctl.request("set_scene", scene="panel")["ok"]
            assert refresh(guest) == 100
        finally:
            tap.close()
    finally:
        guest.mm.close()
        guest.s.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        p = subprocess.Popen([sys.argv[1], "--device", "virtual:1920x1080", "--no-input", "--no-vt",
                              "--no-handoff", "--display-socket", str(root / "guest"),
                              "--control-socket", str(root / "ctl"), "--remote-socket", str(root / "screen")],
                             env={**os.environ, "RB_DIAG_CMDLINE": ""})
        try:
            check(root)
        finally:
            p.terminate()
            p.wait(timeout=5)
