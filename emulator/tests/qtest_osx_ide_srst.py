#!/usr/bin/env python3
"""Exercise MacIO SRST before the main loop can run the deferred reset."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile


def batch(proc, lines):
    # One small pipe write keeps the controller accesses in one qtest dispatch.
    data = ("\n".join(lines) + "\n").encode("ascii")
    assert len(data) < 512
    proc.stdin.write(data)
    proc.stdin.flush()
    results = []
    for _ in lines:
        response = proc.stdout.readline().split()
        assert response and response[0] == b"OK", response
        if len(response) > 1:
            results.append(int(response[1], 16))
    return results


def word(addr, val):
    return f"write {addr:#x} 4 0x{struct.pack('<I', val).hex()}"


def probe(qemu, support, disk, *, enabled):
    argv = [
        str(qemu), "-L", str(support), "-M", "mac99,via=pmu,usb=off,audiodev=snd0",
        "-audiodev", "none,id=snd0", "-cpu", "7400", "-m", "256",
        "-S", "-nodefaults", "-serial", "none", "-monitor", "none",
        "-nic", "none", "-display", "none", "-qtest", "stdio", "-qtest-log", os.devnull,
        "-drive", f"file={disk},format=raw,media=disk,index=0",
    ]
    if not enabled:
        argv += ["-global", "macio-ide.srst-complete-on-access=off"]
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            # Map the UniNorth MacIO function (00:0c.0), then enable PCI memory.
            base = 0x80000000
            batch(proc, [word(0xf2800000, 0x80006010), word(0xf2c00000, base),
                         word(0xf2800000, 0x80006004), word(0xf2c00000, 2)])
            ide = base + 0x20000
            control, status, count = ide + 0x80, ide + 0x70, ide + 0x20
            for write_first in (False, True):
                # Hold SRST, sample BUSY, release. A delayed reset previously
                # lost OpenBIOS's first write to the sector count register.
                actions = [f"writeb {control:#x} 0x06", f"readb {status:#x}",
                           f"writeb {control:#x} 0x02"]
                if write_first:
                    actions.append(f"writeb {count:#x} 0x55")
                read = [f"readb {status:#x}", f"readb {count:#x}"]
                value = 0x55 if enabled and write_first else 1
                expected = [0xd0, 0x50 if enabled else 0xd0, value]
                actual = batch(proc, actions + read)
                assert actual == expected, (enabled, write_first, actual, expected)
                # The deferred callback must leave a completed probe intact.
                settled = batch(proc, read)
                assert settled == [0x50, value], (enabled, write_first, settled)
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--support", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        disk = Path(work) / "empty.img"
        with disk.open("wb") as f:
            f.truncate(1024 * 1024)
        for enabled in (False, True):
            probe(args.qemu, args.support, disk, enabled=enabled)


if __name__ == "__main__":
    main()
