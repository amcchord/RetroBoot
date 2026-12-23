#!/usr/bin/env python3
"""Measure completed refreshes with changed RGB samples during active play.

Use RB_PRESENT_TRACE=1 and RB_PRESENT_TRACE_GRID=1 on a single output. Pass
CLOCK_MONOTONIC times in microseconds from the same machine. A static camera,
a hidden view or a paused game cannot be used to measure animation throughput.
"""
import argparse
from bisect import bisect_left
import json
from pathlib import Path
from statistics import median


def fewest_changes_in_second(changed, start, end):
    """Minimum changed flips in a full one-second window, including quiet edges."""
    second = 1_000_000
    if end - start < second:
        return None
    # The count can only drop when a changed flip leaves the left edge.
    fewest = bisect_left(changed, start + second)
    for i, stamp in enumerate(changed, 1):
        stop = stamp + 1 + second
        if stop > end:
            break
        fewest = min(fewest, bisect_left(changed, stop, i) - i)
    return fewest


def timing_ms(samples):
    if not samples:
        return None
    samples = sorted(samples)
    return dict(count=len(samples), median=median(samples) / 1000,
                p99=samples[(len(samples)-1)*99//100] / 1000, maximum=samples[-1] / 1000)


def measure(lines, start, end):
    if end <= start:
        raise ValueError("Invalid play interval")
    grid = submit = previous = identity = None
    damage = submitted_damage = last_flip = None
    damage_counts = {}
    first_frame = None
    ready_to_submit, damage_to_flip = [], []
    flips, changed, costs, ticks = [], [], [], []
    repeats = []
    for line in lines:
        if not line.startswith("RBPRESENT "):
            continue
        r = json.loads(line[10:])
        stage = r["stage"]
        if stage == "damage":
            damage = r
            # Count every notification, even if the presenter coalesces it.
            if start <= r["us"] < end:
                pid = r["guest_pid"]
                damage_counts[pid] = damage_counts.get(pid, 0) + 1
        elif stage == "game-grid":
            grid = r
        elif stage == "submit":
            submit = r
            # Another guest update can arrive while this flip is pending.
            submitted_damage, damage = damage, None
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
                last_flip = r if valid and not virtual else None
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
            if (not virtual and submitted_damage and last_flip
                    and submitted_damage["guest_pid"] == submit["guest_pid"]
                    and submitted_damage["seq"] == submit["seq"] != previous["seq"]
                    and all(last_flip[k] == r[k] for k in
                            ("presenter_epoch_ms", "output_epoch_ms", "crtc", "guest_pid"))):
                # The presenter can submit only after the previous callback
                # frees the slot. Composition can start before that callback.
                received = submitted_damage["us"]
                ready = max(received, last_flip["us"])
                if ready <= submit["us"] and received <= stamp:
                    ready_to_submit.append(submit["us"] - ready)
                    damage_to_flip.append(stamp - received)
            last_flip = None if virtual else r
            if first_frame is None:
                # Input can start while a previously submitted flip is pending.
                # Keep that flip in every cadence check, including repeats.
                first_frame = dict(submit_offset_us=submit["us"] - start,
                                   flip_offset_us=stamp - start,
                                   repeated=grid["hash"] == previous["hash"])
            flips.append(stamp)
            ticks.append(stamp // r["period_us"] if virtual else r["kernel_seq"])
            costs.append(grid["hash_us"])
            if grid["hash"] != previous["hash"]:
                changed.append(stamp)
            else:
                # More guest damage messages do not guarantee new pixels.
                repeats.append((stamp, grid["seq"] != previous["seq"]))
            previous, grid, submit = grid, None, None
    if not flips:
        raise ValueError("No completed flips")
    boundaries = [start, *changed, end]
    intervals = list(zip(boundaries, boundaries[1:]))
    gaps = sorted(b - a for a, b in intervals)
    first, last = max(intervals, key=lambda pair: pair[1] - pair[0])
    held = [new for stamp, new in repeats if first <= stamp < last]
    repeated_with_damage = sum(new for _, new in repeats)
    skipped = [(b - a) % (1 << 32) - 1 for a, b in zip(ticks, ticks[1:])]
    if any(n < 0 or n > 60000 for n in skipped):
        raise ValueError("Invalid refresh sequence")
    # A nominal 60 Hz output can deliver 59 flips in a rolling second.
    # Count missing refreshes too when estimating the display's cadence.
    refresh_hz = None
    if len(flips) > 1:
        refresh_hz = round((len(skipped) + sum(skipped)) * 1e6 / (flips[-1] - flips[0]), 3)
    seconds = (end - start) / 1e6
    return dict(output=identity[0], size=identity[3], seconds=seconds, flips=len(flips),
                damage_messages=damage_counts.get(identity[2], 0),
                first_frame=first_frame,
                ready_to_submit_ms=timing_ms(ready_to_submit),
                damage_to_flip_ms=timing_ms(damage_to_flip),
                skipped_between_flips=sum(skipped), changed=len(changed),
                repeated_with_damage=repeated_with_damage,
                repeated_without_damage=len(flips) - len(changed) - repeated_with_damage,
                changed_per_second=round(len(changed) / seconds, 3),
                observed_refresh_hz=refresh_hz,
                fewest_flips_in_second=fewest_changes_in_second(flips, start, end),
                fewest_changes_in_second=fewest_changes_in_second(changed, start, end),
                median_gap_ms=median(gaps) / 1000,
                p99_gap_ms=gaps[(len(gaps)-1)*99//100] / 1000,
                max_gap_ms=gaps[-1] / 1000, gaps_over_25ms=sum(g > 25000 for g in gaps),
                max_gap_start_ms=(first - start) / 1000,
                max_gap_repeats=len(held), max_gap_repeats_with_damage=sum(held),
                max_gap_skipped_between_flips=sum(n for t, n in zip(flips[1:], skipped)
                                                  if first < t <= last),
                max_sample_us=max(costs))


def check_play(report, expect_size=None, every_refresh=False):
    """Reject guest mode fallbacks and gaps during continuous motion on 60 Hz output."""
    if expect_size is not None and tuple(report["size"]) != tuple(expect_size):
        w, h = report["size"]
        raise ValueError(f"Guest displayed {w}x{h}, expected {expect_size[0]}x{expect_size[1]}")
    if every_refresh:
        skipped = report["skipped_between_flips"]
        repeated = report["flips"] - report["changed"]
        # Include the start and end of the measurement. A missing first or
        # last flip may leave no sequence discontinuity inside the window.
        # 17 ms allows both 59.94 and 60 Hz panels and timestamp jitter.
        longest = report["max_gap_ms"]
        if skipped or repeated or longest > 17:
            raise ValueError(f"Skipped refreshes {skipped}, repeated samples {repeated}, "
                             f"longest gap {longest:.3f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("start_us", type=int)
    parser.add_argument("end_us", type=int)
    parser.add_argument("--expect-size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"),
                        help="Fail if the displayed guest size differs from the requested game mode")
    parser.add_argument("--every-refresh", action="store_true",
                        help="For continuous motion on a 60 Hz output, reject skips, repeats and gaps over 17 ms")
    args = parser.parse_args()
    with args.trace.open() as trace:
        report = measure(trace, args.start_us, args.end_us)
    print(json.dumps(report, indent=2))
    try:
        check_play(report, args.expect_size, args.every_refresh)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
