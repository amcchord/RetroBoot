#!/usr/bin/env python3
"""Is RetroBoot Idle active in a running 68k Mac?  (lab check, no guest UI)

    rbidle_check.py --qmp RUN/qmp.sock [--ram-mb 128] [--json]
    rbidle_check.py --dump RAM.bin [--json]
    sudo rbidle_check.py --pid QEMU_PID [--sample-seconds 10] --json

With --qmp it saves the guest's RAM with QMP ``pmemsave`` (physical address
0; Mac OS on a 68040 with virtual memory off maps RAM one to one) and reads
it; with --dump it reads an existing dump.  It finds RetroBoot Idle's info
block by its magic ("RBidIdle", guest/rbidle/rbidle.c), checks the layout,
and verifies that every recorded site holds ``jsr <handler>.l ; nop``
(4EB9 hhhh hhhh 4E71) pointing at the block's handler.  It also counts
unpatched signature sites (Basilisk II's SynchIdleTime signature) so a Mac
without RetroBoot Idle reports where it would patch.

Exit status 0 when RetroBoot Idle is active with every site verified, 1
otherwise.  The counters (idle calls, STOPs) grow while the guest idles;
take two readings to see it working.

On Linux, --pid scans guest RAM in bounded chunks without creating a RAM dump
or stopping QEMU, and samples each emulation thread and the guest STOP counter.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

MAGIC = b"RBidIdle"
HANDLER_OFFSET = 48
SITE = bytes.fromhex("207802b641e80080")       # movea.l $2B6.w,a0 ; lea $80(a0),a0
POWER = bytes.fromhex("7003a09f")              # moveq #3,d0 ; _PowerDispatch
SEARCH_BACK = 0x80


def parse_block(ram: bytes, at: int) -> dict | None:
    b = ram[at:at + HANDLER_OFFSET]
    if len(b) < HANDLER_OFFSET or b[:8] != MAGIC:
        return None
    layout, nsites, calls, stops, tick, run, min_run = struct.unpack(">HHIIIHH", b[8:28])
    sites = list(struct.unpack(">4I", b[28:44]))
    version = struct.unpack(">I", b[44:48])[0]
    if layout != 1 or not 0 < nsites <= 4:
        return None
    return {"address": at, "layout": layout, "sites_patched": nsites, "idle_calls": calls, "stops": stops,
            "min_run": min_run, "version": f"{version >> 8 & 0xFF}.{version >> 4 & 0xF}",
            "sites": sites[:nsites]}


def signature_sites(ram: bytes) -> list[int]:
    found = set()
    i = ram.find(POWER)
    while i != -1:
        if i % 2 == 0:
            lo = max(0, i - SEARCH_BACK)
            j = ram.find(SITE, lo, i)
            while j != -1:
                if j % 2 == 0:
                    found.add(j)
                j = ram.find(SITE, j + 2, i)
        i = ram.find(POWER, i + 2)
    return sorted(found)


def check(ram: bytes) -> dict:
    blocks = []
    i = ram.find(MAGIC)
    while i != -1:
        blk = parse_block(ram, i)
        if blk:
            blocks.append(blk)
        i = ram.find(MAGIC, i + 2)
    report = {"ram_bytes": len(ram), "unpatched_signature_sites": [hex(s) for s in signature_sites(ram)]}
    # The INIT resource itself (purged after startup, or still in RAM) carries
    # the template block with no sites; only filled-in blocks count.
    if not blocks:
        report.update(active=False, reason="no RetroBoot Idle info block in RAM")
        return report
    if len(blocks) > 1:
        report["note"] = f"{len(blocks)} info blocks found; using the last"
    blk = blocks[-1]
    handler = blk["address"] + HANDLER_OFFSET
    want = b"\x4e\xb9" + struct.pack(">I", handler) + b"\x4e\x71"
    verified = []
    for s in blk["sites"]:
        ok = ram[s:s + 8] == want
        verified.append({"site": hex(s), "patched": ok, "bytes": ram[s:s + 8].hex()})
    report.update(active=all(v["patched"] for v in verified), block=hex(blk["address"]),
                  handler=hex(handler), version=blk["version"], min_run=blk["min_run"],
                  sites=verified, idle_calls=blk["idle_calls"], stops=blk["stops"])
    return report


def dump_via_qmp(sock: str, ram_mb: int) -> bytes:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "apps"))
    from rbapps import guestio
    q = guestio.QMP(sock)
    try:
        with tempfile.TemporaryDirectory(prefix="rbidle-") as d:
            path = os.path.join(d, "ram.bin")
            q.cmd("pmemsave", val=0, size=ram_mb << 20, filename=path, timeout=120)
            return Path(path).read_bytes()
    finally:
        q.close()


def live_ram(proc: Path) -> tuple[int, int]:
    argv = (proc / "cmdline").read_bytes().split(b"\0")
    if os.path.basename(argv[0]) != b"qemu-system-m68k" or b"q800" not in argv[argv.index(b"-M") + 1].split(b","):
        raise ValueError("PID does not identify a Quadra 800 emulator")
    size = int(argv[argv.index(b"-m") + 1]) << 20
    matches = []
    for line in (proc / "maps").read_text().splitlines():
        fields = line.split()
        a, b = (int(n, 16) for n in fields[0].split("-"))
        if len(fields) == 5 and fields[1].startswith("rw") and b - a == size:
            matches.append(a)
    if len(matches) != 1:
        raise ValueError(f"expected one anonymous {size >> 20} MiB guest RAM mapping, found {len(matches)}")
    return matches[0], size


def find_live_block(read, size: int) -> dict | None:
    """Find the resident block and verify its patch sites through small reads."""
    chunk = 64 * 1024
    for start in range(0, size, chunk):
        data = read(start, min(size - start, chunk + len(MAGIC) - 1))
        at = data.find(MAGIC)
        while 0 <= at < chunk:
            address = start + at
            block = parse_block(read(address, min(size - address, HANDLER_OFFSET)), 0)
            if block:
                want = struct.pack(">HIH", 0x4EB9, address + HANDLER_OFFSET, 0x4E71)
                if all(0 <= s <= size - len(want) and read(s, len(want)) == want for s in block["sites"]):
                    return {**block, "address": address}
            at = data.find(MAGIC, at + len(MAGIC))
    return None


def thread_stats(proc: Path) -> dict:
    stats = {}
    for task in (proc / "task").iterdir():
        try:
            stat = (task / "stat").read_text()
        except FileNotFoundError:
            continue
        name, fields = stat.split(" (", 1)[1].rsplit(") ", 1)
        fields = fields.split()
        stats[task.name] = (name, int(fields[19]), int(fields[11]) + int(fields[12]))
    return stats


def check_live(pid: int, seconds: float) -> dict:
    proc = Path("/proc") / str(pid)
    base, size = live_ram(proc)
    with (proc / "mem").open("rb", buffering=0) as mem:
        def read(address, count):
            return os.pread(mem.fileno(), count, base + address)

        block = find_live_block(read, size)
        first = thread_stats(proc)
        t0 = time.monotonic()
        time.sleep(seconds)
        elapsed = time.monotonic() - t0
        last = thread_stats(proc)
        if str(pid) not in last or first[str(pid)][1] != last[str(pid)][1]:
            raise ValueError("QEMU exited or restarted during sampling")
        rate = os.sysconf("SC_CLK_TCK") * elapsed
        report = {"pid": pid, "sample_s": round(elapsed, 3), "active": False,
                  "threads": [{"tid": int(tid), "name": last[tid][0],
                               "cpu_pct_one_core": round(100 * (last[tid][2] - first[tid][2]) / rate, 1)}
                              for tid in first.keys() & last.keys() if last[tid][1] == first[tid][1]]}
        report["threads"].sort(key=lambda thread: thread["tid"])
        if not block:
            return {**report, "reason": "no verified RetroBoot Idle block in RAM"}
        end = parse_block(read(block["address"], HANDLER_OFFSET), 0)
        if end is None:
            return {**report, "reason": "RetroBoot Idle block changed during sampling"}
        return {**report, "active": True, "block": hex(block["address"]), "version": end["version"],
                "min_run": end["min_run"], "idle_calls": end["idle_calls"], "stops": end["stops"],
                "idle_calls_delta": (end["idle_calls"] - block["idle_calls"]) & 0xFFFFFFFF,
                "stops_delta": (end["stops"] - block["stops"]) & 0xFFFFFFFF}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--qmp", help="QMP socket of the running guest")
    src.add_argument("--dump", help="raw RAM dump (pmemsave from address 0)")
    src.add_argument("--pid", type=int, help="read a live Linux Quadra process without a RAM dump")
    ap.add_argument("--ram-mb", type=int, default=128)
    ap.add_argument("--sample-seconds", type=float, default=10)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.pid is not None:
        if not (a.pid > 0 and 0 < a.sample_seconds <= 60):
            ap.error("--pid must be positive and --sample-seconds must be in (0, 60]")
        try:
            report = check_live(a.pid, a.sample_seconds)
        except (OSError, ValueError, IndexError, KeyError) as exc:
            ap.exit(2, f"Unable to sample the Quadra: {exc}\n")
        print(json.dumps(report, indent=1 if a.json else None))
        return 0 if report["active"] else 1
    ram = Path(a.dump).read_bytes() if a.dump else dump_via_qmp(a.qmp, a.ram_mb)
    report = check(ram)
    if a.json:
        print(json.dumps(report, indent=1))
    else:
        if report["active"]:
            print(f"RetroBoot Idle {report['version']} active: block {report['block']}, "
                  f"{len(report['sites'])} site(s) {', '.join(s['site'] for s in report['sites'])}, "
                  f"min_run {report['min_run']}, idle calls {report['idle_calls']}, STOPs {report['stops']}")
        else:
            print("RetroBoot Idle not active:", report.get("reason", report.get("sites")))
        if report["unpatched_signature_sites"]:
            print("unpatched signature sites:", ", ".join(report["unpatched_signature_sites"]))
    return 0 if report["active"] else 1


if __name__ == "__main__":
    sys.exit(main())
