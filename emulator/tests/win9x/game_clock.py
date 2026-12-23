"""Compare RBTIMER's Win9x clocks to monotonic time on the RetroBoot host."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import time


@dataclass(frozen=True)
class Sample:
    host_us: int
    mm: int
    tick: int
    hz: int
    counter: int
    tsc: int
    wall: int


def record(debug, output):
    """Follow a fresh debugcon log on the same host as the input recorder."""
    partial = ""
    while True:
        partial += debug.read()
        while "\n" in partial:
            line, partial = partial.split("\n", 1)
            if line.startswith("clock "):
                print(time.monotonic_ns() // 1000, line, file=output, flush=True)
        time.sleep(0.025)


def samples(lines):
    result = []
    for i, line in enumerate(lines):
        us, kind, seq, mm, tick, hz, counter, tsc, wall = line.split()
        if kind != "clock" or int(seq) != i:
            raise ValueError("Expected one complete sequence from RBTIMER")
        row = Sample(int(us), int(mm), int(tick),
                     *(int(v, 16) for v in (hz, counter, tsc, wall)))
        if row.hz <= 0 or (result and row.hz != result[0].hz):
            raise ValueError("Missing or changing performance counter frequency")
        if result and (row.host_us <= result[-1].host_us or
                       row.counter < result[-1].counter or row.tsc <= result[-1].tsc):
            raise ValueError("Host or guest counter moved backwards or stalled")
        result.append(row)
    return result


def intervals(rows, events):
    """Use only complete samples inside each play interval."""
    start = None
    end = -1
    for event in events:
        if event["phase"] == "start":
            if start is not None or event["us"] < end:
                raise ValueError("Overlapping play intervals")
            start = event
        elif event["phase"] == "end":
            if start is None or start["mode"] != event["mode"]:
                raise ValueError("Unmatched play interval")
            end = event["us"]
            selected = [r for r in rows if start["us"] <= r.host_us < end]
            if len(selected) < 2:
                raise ValueError("Need at least two clock samples during play")
            a, b = selected[0], selected[-1]
            us = b.host_us - a.host_us
            yield (start["mode"], len(selected), us / 1e6,
                   ((b.mm - a.mm) & 0xffffffff) / 1000,
                   ((b.tick - a.tick) & 0xffffffff) / 1000,
                   (b.counter - a.counter) / a.hz, (b.wall - a.wall) / 1e7,
                   (b.tsc - a.tsc) / us)
            start = None
    if start is not None or end < 0:
        raise ValueError("Expected a complete play interval")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clocks", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", type=Path, metavar="DEBUGCON")
    mode.add_argument("--play-events", type=Path, metavar="JSONL")
    args = parser.parse_args()
    if args.record:
        with args.record.open(encoding="latin1") as debug, args.clocks.open("x") as output:
            try:
                record(debug, output)
            except KeyboardInterrupt:
                pass
    else:
        with args.clocks.open() as clock, args.play_events.open() as phases:
            report = list(intervals(samples(clock), map(json.loads, phases)))
        print("map samples host_s timeGetTime_s GetTickCount_s QPC_s wall_s TSC_MHz")
        for name, count, *values in report:
            print(name, count, *(f"{value:.3f}" for value in values))
