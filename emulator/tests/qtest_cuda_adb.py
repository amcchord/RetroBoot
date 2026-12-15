#!/usr/bin/env python3
"""Hold a Cuda packet unread across several ADB polls on a diskless Mac99."""

import argparse
import time

from qtest_osx_sleep import Probe, begin_cpu


def receive(q):
    deadline = time.monotonic() + 2
    while q.rreg(0) & 8:  # TREQ is active low
        assert time.monotonic() < deadline, "missing Cuda packet"
        time.sleep(.005)
    data = []
    for index in range(16):
        q.wreg(0, (index & 1) << 4)
        data.append(q.rreg(10))
        if q.rreg(0) & 8:
            q.wreg(0, 0x30)
            return data
    raise AssertionError(data)


def run(q):
    q.wreg(2, 0x30)
    q.wreg(0, 0x30)
    q.wreg(11, 0x10)  # shift out
    for index, byte in enumerate((1, 1, 1)):  # Cuda, AUTOPOLL, enable
        q.wreg(10, byte)
        q.wreg(0, (index & 1) << 4)
    q.wreg(0, 0x30)
    q.wreg(11, 0)  # shift in
    reply = receive(q)
    assert reply == [1, 0, 1], reply
    for down in (True, False):
        for code in ("ctrl", "alt"):
            key = {"key": {"type": "qcode", "data": code}, "down": down}
            q.execute("input-send-event", {"events": [{"type": "key", "data": key}]})
        time.sleep(.15)
        for expected in (0x36, 0x3A):
            packet = receive(q)
            assert packet == [0, 0x40, 0x2C, expected | (0 if down else 0x80), 0xFF], packet


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--support", required=True)
    args = parser.parse_args()
    q = Probe(args.qemu, args.support, False, cpu="7400", via="cuda",
              extra_args=["-qtest-log", "/dev/null"])
    try:
        rsp = begin_cpu(q)
        try:
            run(q)
        finally:
            rsp.s.close()
    finally:
        q.close()
    print("PASS: Ctrl and Option press and release survived delayed guest reads")


if __name__ == "__main__":
    main()
