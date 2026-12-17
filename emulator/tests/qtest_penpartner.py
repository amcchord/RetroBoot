#!/usr/bin/env python3
"""Exercise the private pen bridge through a Mac99 OHCI controller, without a guest OS."""
import argparse
import json
import socket
import struct
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

OHCI = 0x81000000
HCCA, ED, TD, BUF = 0x10000, 0x11000, 0x12000, 0x13000


def exercise(qemu, support):
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        def listen(name, kind):
            sock = stack.enter_context(socket.socket(socket.AF_UNIX, kind))
            sock.bind(str(Path(tmp) / name))
            sock.listen(1)
            sock.settimeout(4)
            return sock

        qtest = listen("q", socket.SOCK_STREAM)
        display = listen("d", socket.SOCK_SEQPACKET)
        proc = stack.enter_context(subprocess.Popen([
            qemu, "-L", support, "-M", "mac99,via=cuda,usb=on,audiodev=snd0",
            "-audiodev", "none,id=snd0", "-nodefaults", "-accel", "qtest",
            "-vga", "std", "-display", f"retroboot,socket={tmp}/d",
            "-device", "usb-wacom-tablet,id=rb-pen,retroboot=on,port=1",
            "-device", "virtio-tablet-pci", "-device", "usb-mouse,port=2",
            "-qtest", f"unix:{tmp}/q", "-qtest-log", "/dev/null",
        ]))
        stack.callback(proc.terminate)
        sock = stack.enter_context(qtest.accept()[0])
        sock.settimeout(4)
        stream = stack.enter_context(sock.makefile("rw"))
        rbd = stack.enter_context(display.accept()[0])
        rbd.settimeout(3)

        def cmd(text):
            stream.write(text + "\n")
            stream.flush()
            line = stream.readline().strip()
            assert line.startswith("OK"), (text, line)
            return line[2:].strip()

        def put(addr, *words):
            data = struct.pack("<" + "I" * len(words), *words)
            cmd(f"write {addr:#x} {len(data)} 0x{data.hex()}")

        def get(addr):
            return int.from_bytes(bytes.fromhex(cmd(f"read {addr:#x} 4")[2:]), "little")

        def step():
            cmd("clock_step 1000000")

        def mode(expected):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                msg = rbd.recv(65536)
                if struct.unpack_from("<I", msg)[0] == 4:
                    event = json.loads(msg[8:])
                    if event.get("event") == "pen-mode":
                        assert event["ready"] is expected, event
                        return
            raise AssertionError("missing mode change")

        # UniNorth PCI configuration space. Find the OHCI class and map BAR0.
        for slot in range(32):
            cfg = 0x80000000 | slot << 11
            put(0xf2800000, cfg | 8)
            if get(0xf2c00000) >> 8 == 0x0c0310:
                break
        else:
            raise AssertionError("Mac99 OHCI not found")
        put(0xf2800000, cfg | 16)
        put(0xf2c00000, OHCI)
        put(0xf2800000, cfg | 4)
        put(0xf2c00000, 6)
        assert get(OHCI) == 0x10, hex(get(OHCI))
        put(OHCI + 0x18, HCCA)
        put(OHCI + 0x54, 0x10)  # reset just the tablet port
        put(OHCI + 4, 0x80)
        step()
        assert get(OHCI + 0x54) & 2

        def transfer(address, endpoint, packets):
            # ED followed by one TD per packet and a dummy tail.
            put(ED, address | endpoint << 7 | 8 << 16, TD + 16 * len(packets), TD, 0)
            for i, (direction, length) in enumerate(packets):
                buf = BUF + 8 * i
                put(TD + 16 * i, 0xf0040000 | direction << 19,
                    buf if length else 0, TD + 16 * (i + 1), buf + length - 1 if length else 0)
            if endpoint:
                put(HCCA, *([ED] * 32))
                put(OHCI + 4, 0x84)  # periodic list
            else:
                put(OHCI + 0x20, ED)
                put(OHCI + 4, 0x90)  # control list
                put(OHCI + 8, 2)
            for _ in range(40):
                step()
                if get(ED + 8) & ~3 == get(ED + 4):
                    break
            else:
                raise AssertionError(("USB transfer failed", hex(get(ED + 8)), hex(get(TD))))
            put(OHCI + 4, 0x80)
            put(OHCI + 0xc, 0xffffffff)

        def control(addr, request, value, data=None):
            put(BUF, request | value << 16, 0 if data is None else 2 << 16)
            packets = [(0, 8)]
            if data is not None:
                put(BUF + 8, data)
                packets.append((1, 2))
            transfer(addr, 0, packets + [(2, 0)])

        control(0, 0x0500, 1)  # SET_ADDRESS
        control(1, 0x0900, 1)  # SET_CONFIGURATION

        # The Mac USB stack issues Set_Protocol before feature negotiation.
        # Neither boot protocol nor report protocol enables tablet input.
        def protocol(value):
            control(1, 0x0b21, value)
            put(BUF, 0x03a1, 1 << 16)
            transfer(1, 0, [(0, 8), (2, 1), (1, 0)])
            assert get(BUF + 8) & 255 == value

        # Apple HID reads descriptor zero. Wacom 4.5.0 on Mac OS 9 reads
        # descriptor one at length 102 and skips the feature write.
        def descriptor(number, length):
            put(BUF, 0x22000681 | number << 16, length << 16)
            transfer(1, 0, [(0, 8), (2, length), (1, 0)])
            assert get(BUF + 8) == 0x02090105

        def feature():
            put(BUF, 0x030201a1, 2 << 16)  # read back HID feature 2
            transfer(1, 0, [(0, 8), (2, 2), (1, 0)])
            return get(BUF + 8) & 0xffff

        def pen(xy, state):
            rbd.send(struct.pack("<4I", 24, 8, xy, state))

        def report(x, y, barrel, force, prox=True):
            transfer(1, 1, [(2, 8)])
            data = bytes.fromhex(cmd(f"read {BUF:#x} 7")[2:])
            value = struct.unpack("<BHHBb", data)
            assert value == (2, x, y, 128 * prox + 64 * barrel, force), value

        descriptor(1, 102)
        assert feature() == 0x0102
        protocol(0)
        protocol(1)
        descriptor(0, 110)
        assert feature() == 0x0102
        descriptor(1, 110)
        assert feature() == 0x0102
        descriptor(1, 102)
        mode(True)
        assert feature() == 0x0202
        # Mac OS 9's default Inset Mapping Mode clips the outer 200 counts.
        # Entering range adds exactly one neutral report before the sample.
        for xy, x, y in [(0, 200, 200), (0xffff, 4839, 200),
                         (0xffff0000, 200, 3579), (0xffffffff, 4839, 3579),
                         (0x80008000, 2520, 1890)]:
            pen(xy, 0x100)
            if xy == 0:
                report(x, y, False, -127)
            report(x, y, False, -127)
        pen(0x80008000, 0x197)
        report(2520, 1890, False, 24)
        put(BUF, 0x010201a1, 7 << 16)  # HID GET_REPORT, input 2
        transfer(1, 0, [(0, 8), (2, 7), (1, 0)])
        data = bytes.fromhex(cmd(f"read {BUF + 8:#x} 7")[2:])
        assert struct.unpack("<BHHBb", data) == (2, 2520, 1890, 128, 24)
        pen(0, 0)
        report(2520, 1890, False, -127, prox=False)
        # A tip and button already down on entry must survive a quick lift.
        pen(0xffff, 0x3fe)
        pen(0, 0)
        report(4839, 200, False, -127)
        report(4839, 200, True, 127)
        report(4839, 200, False, -127, prox=False)
        protocol(0)
        mode(False)
        assert feature() == 0x0102
        protocol(1)
        control(1, 0x0921, 0x0302, 0x0202)
        mode(True)
        assert feature() == 0x0202

        # Invalid reports must not become touches. Then hover, stationary
        # pressure ramp and button changes at known PenPartner coordinates.
        pen(0, 0x1ff)
        pen(0, 0x40f)
        rbd.send(struct.pack("<3I", 24, 4, 0))
        pen(0, 0x100)
        report(0, 0, False, -127)
        for force in (48, 64, 127, 151, 254):
            pen(0x80008000, 0x100 | force)
            report(2520, 1890, False, force - 127)
        pen(0xffffffff, 0x3fe)
        report(5040, 3780, True, 127)
        pen(0, 0)
        report(5040, 3780, False, -127, prox=False)

        # Tip down and up in a single frame. A global release and a
        # disconnected presenter must also terminate an active stroke.
        pen(0xffff, 0x1fe)
        pen(0xffff, 0x100)
        report(5040, 0, False, 127)
        report(5040, 0, False, -127)
        pen(0xffff0000, 0x3fe)
        report(0, 3780, True, 127)
        rbd.send(struct.pack("<2I", 20, 0))
        report(0, 3780, False, -127, prox=False)

        # The generic mouse retains button events alongside the pen.
        put(OHCI + 0x58, 0x10)
        step()
        control(0, 0x0500, 2)
        control(2, 0x0900, 1)
        # GET_REPORT activates the generic mouse's input handler.
        put(BUF, 0x010001a1, 4 << 16)
        transfer(2, 0, [(0, 8), (2, 4), (1, 0)])
        for down in (1, 0):
            rbd.send(struct.pack("<4I", 18, 8, 0, down))
            transfer(2, 1, [(2, 8)])
            assert get(BUF) & 7 == down

        # Driver switches back to HID, then enables tablet mode again.
        control(1, 0x0921, 0x0302, 0x0102)
        mode(False)
        pen(0, 0x3fe)
        control(1, 0x0921, 0x0302, 0x0202)
        mode(True)
        pen(0xffff, 0x1fe)
        report(5040, 0, False, 127)
        rbd.close()
        report(5040, 0, False, -127, prox=False)
        print("Mac99 OHCI pen reports, release, mode changes and USB mouse passed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--qemu", required=True)
    ap.add_argument("--support", required=True)
    args = ap.parse_args()
    exercise(args.qemu, args.support)
