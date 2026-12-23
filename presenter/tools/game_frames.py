#!/usr/bin/env python3
"""Measure completed refreshes with changed RGB samples during active play.

Use RB_PRESENT_TRACE=1 and RB_PRESENT_TRACE_GRID=1 on a single output. Pass
CLOCK_MONOTONIC times in microseconds from the same machine. A static camera,
a hidden view or a paused game cannot be used to measure animation throughput.
"""
import argparse
import json
from pathlib import Path
from statistics import median


def measure(lines, start, end):
    if end <= start:
        raise ValueError("Invalid play interval")
    grid = submit = previous = identity = None
    flips, changed, costs, ticks = [], [], [], []
    repeated_with_damage = 0
    for line in lines:
        if not line.startswith("RBPRESENT "):
            continue
        r = json.loads(line[10:])
        stage = r["stage"]
        if stage == "game-grid":
            grid = r
        elif stage == "submit":
            submit = r
        elif stage in ("flip", "virtual-flip"):
            virtual = stage == "virtual-flip"
            stamp = r["due_us"] if virtual else r["kernel_sec"] * 1_000_000 + r["kernel_usec"]
            if stamp >= end:
                continue
            valid = (grid and submit and submit["pending"] >= 0 and submit["scene"] == 1
                     and grid["present"] == submit["present"] == r["present"]
                     and grid["guest_pid"] == submit["guest_pid"] == r["guest_pid"] != 0
                     and grid["seq"] == submit["seq"])
            if stamp < start:
                previous = grid if valid else None
                continue
            if not valid:
                raise ValueError("Incomplete guest pixel trace")
            output = ((r["period_us"],) if virtual else
                      (r["presenter_epoch_ms"], r["output_epoch_ms"], r["crtc"]))
            key = (stage, output, r["guest_pid"], grid["guest"], grid["viewport"])
            if identity is not None and identity != key:
                raise ValueError("Display, guest or geometry changed during play")
            identity = key
            if not virtual and grid["crtc"] != r["crtc"]:
                raise ValueError("Unexpected display controller")
            if abs(r["us"] - stamp) > 10_000 or (flips and stamp <= flips[-1]):
                raise ValueError("Check display clock and callback delays")
            if not previous or any(previous[k] != grid[k] for k in ("guest_pid", "guest", "viewport")):
                raise ValueError("Include a preceding frame with the same geometry")
            flips.append(stamp)
            ticks.append(stamp // r["period_us"] if virtual else r["kernel_seq"])
            costs.append(grid["hash_us"])
            if grid["hash"] != previous["hash"]:
                changed.append(stamp)
            elif grid["seq"] != previous["seq"]:
                # More guest damage messages do not guarantee new pixels.
                repeated_with_damage += 1
            previous, grid, submit = grid, None, None
    if not flips:
        raise ValueError("No completed flips")
    gaps = sorted(b - a for a, b in zip([start, *changed], [*changed, end]))
    skipped = [(b - a) % (1 << 32) - 1 for a, b in zip(ticks, ticks[1:])]
    if any(n < 0 or n > 60000 for n in skipped):
        raise ValueError("Invalid refresh sequence")
    seconds = (end - start) / 1e6
    return dict(output=identity[0], size=identity[3], seconds=seconds, flips=len(flips),
                skipped_between_flips=sum(skipped), changed=len(changed),
                repeated_with_damage=repeated_with_damage,
                repeated_without_damage=len(flips) - len(changed) - repeated_with_damage,
                changed_per_second=round(len(changed) / seconds, 3),
                median_gap_ms=median(gaps) / 1000,
                p99_gap_ms=gaps[(len(gaps)-1)*99//100] / 1000,
                max_gap_ms=gaps[-1] / 1000, gaps_over_25ms=sum(g > 25000 for g in gaps),
                max_sample_us=max(costs))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("start_us", type=int)
    parser.add_argument("end_us", type=int)
    args = parser.parse_args()
    with args.trace.open() as trace:
        print(json.dumps(measure(trace, args.start_us, args.end_us), indent=2))
