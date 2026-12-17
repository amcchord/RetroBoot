#!/usr/bin/env python3
"""Linux runtime check: python3 emulator/tests/x86_irq_poll.py PACKAGE_DIR (needs NASM)."""

from contextlib import closing
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from verify_package_x86 import QMP


def usage(tid, duration=2):
    stats = Path(f"/proc/{tid}/schedstat")
    start = time.monotonic()
    before = int(stats.read_text().split()[0])
    time.sleep(duration)
    elapsed = int(stats.read_text().split()[0]) - before
    return elapsed * 1e-9 / (time.monotonic() - start)


def trial(package, folder, enabled):
    debug = folder / "debug"
    debug.write_bytes(b"")
    sock = folder / "qmp"
    command = [
        package / "bin/qemu-system-i386", "-L", package / "share/qemu",
        "-accel", "tcg", "-cpu", "pentium2" + (",x-rb-irq-poll=on" if enabled else ""),
        "-display", "none", "-nodefaults", "-no-reboot",
        "-drive", f"format=raw,file={folder / 'boot'},readonly=on,if=floppy",
        "-boot", "a", "-qmp", f"unix:{sock},server=on,wait=off",
        "-debugcon", f"file:{debug}",
    ]

    def expect(marker, timeout):
        start = time.monotonic()
        while marker not in debug.read_bytes():
            if process.poll() is not None or time.monotonic() - start > timeout:
                raise RuntimeError(f"missing {marker!r}, got {debug.read_bytes()!r}")
            time.sleep(0.005)
        return time.monotonic() - start

    with subprocess.Popen(command) as process:
        try:
            with closing(QMP(sock)) as qmp:
                expect(b"IT", 10)
                tid = qmp("query-cpus-fast")[0]["thread-id"]
                start = debug.stat().st_size
                idle = usage(tid)
                ticks = debug.read_bytes()[start:].count(b"T")
                sent = time.monotonic()
                qmp("send-key", keys=[{"type": "qcode", "data": "a"}])
                expect(b"W", 1)
                wake = time.monotonic() - sent
                work = usage(tid)
                qmp("quit")
                if process.wait(timeout=5):
                    raise RuntimeError("emulator failed to shut down")
        finally:
            if process.poll() is None:
                process.kill()
    print(f"enabled={enabled} polling={idle:.1%} ticks={ticks} "
          f"key={wake * 1000:.0f}ms working={work:.1%}", flush=True)
    if ticks < 25 or work < 0.4:
        raise RuntimeError("missed timer interrupts or too little CPU for control")
    return idle, work


def main(package):
    with tempfile.TemporaryDirectory() as path:
        folder = Path(path)
        source = Path(__file__).with_suffix(".asm")
        subprocess.run(["nasm", "-f", "bin", source, "-o", folder / "boot"], check=True)
        control, _ = trial(package, folder, False)
        idle, work = trial(package, folder, True)
        if control < 0.4 or idle > 0.2 * min(work, control):
            raise RuntimeError("expected >80% reduction only during polling")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
