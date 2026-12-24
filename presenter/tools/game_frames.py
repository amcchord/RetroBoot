#!/usr/bin/env python3
"""Measure completed refreshes with changed RGB samples during active play.

Use RB_PRESENT_TRACE=1 and RB_PRESENT_TRACE_GRID=compare or adaptive on one output.
Adaptive sampling checks one extra pair of displayed colors on a fixed-grid tie.
The older RB_PRESENT_TRACE_GRID=1 hash records are also supported. Pass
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


def compared_pixels(grid, previous, submit, last_flip, flip):
    """Check that the outgoing buffer was the last completed submission."""
    if (previous["present"] + 1 != grid["present"] or
            previous["pending"] != grid["front"] or
            grid["pending"] != submit["pending"] or
            (grid["front"], grid["pending"]) not in ((0, 1), (1, 0)) or
            last_flip is None or last_flip["stage"] != flip["stage"]):
        raise ValueError("Missing consecutive display buffers")
    keys = ("period_us",) if flip["stage"] == "virtual-flip" else (
        "presenter_epoch_ms", "output_epoch_ms", "crtc")
    if any(last_flip[k] != flip[k] for k in keys):
        raise ValueError("Display changed between buffers")
    a, b, pairs = grid["before"], grid["after"], grid["pairs"]
    if (any(type(x) is not int or not 0 <= x <= 0xffffff for x in (a, b)) or
            type(pairs) is not int or not 1 <= pairs <= 512 or
            (a == b and pairs != 512) or not 0 <= grid["compare_us"] <= 1000):
        raise ValueError("Incomplete RGB comparison")
    if ("localized" in grid) != ("localized" in previous):
        raise ValueError("Pixel sampling changed during play")
    local = grid.get("localized", [])
    if local == []:
        return a != b
    if (a != b or not isinstance(local, list) or len(local) != 4 or
            any(type(n) is not int for n in local)):
        raise ValueError("Invalid localized comparison")
    x, y, old, new = local
    left, top, w, h = grid["viewport"]
    if (old == new or not 0 <= old <= 0xffffff or not 0 <= new <= 0xffffff or
            min(left, top) < 0 or min(w, h) < 128 or
            not any(x == left + w * i // 480 for i in range(61, 418, 4)) or
            not any(y == top + h * j // 300 for j in range(39, 262, 2))):
        raise ValueError("Invalid localized comparison")
    return True


def measure(lines, start, end):
    if end <= start:
        raise ValueError("Invalid play interval")
    grid = submit = previous = identity = None
    damage = submitted_damage = last_flip = None
    damage_counts = {}
    first_frame = None
    ready_to_submit, damage_to_flip = [], []
    scaling, flushing = [], []
    flips, changed, costs, ticks = [], [], [], []
    localized = 0
    pairs = []
    repeats = []
    source_pairs = same_source = changed_source = 0
    source_updates = []
    first_changed_with_same_source = None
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
        elif stage in ("game-grid", "game-compare"):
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
                     and grid["seq"] == submit["seq"]
                     and (grid["stage"] != "game-compare" or
                          (grid["pending"] == submit["pending"] and
                           (virtual or grid["crtc"] == r["crtc"]))))
            if stamp < start:
                previous = grid if valid else None
                last_flip = r if valid else None
                grid = submit = None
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
            if previous["stage"] != grid["stage"]:
                raise ValueError("Pixel sampling changed during play")
            source = -1
            if grid["stage"] == "game-compare":
                source = grid.get("source_changes", -1)
                if type(source) is not int or not -1 <= source <= 512:
                    raise ValueError("Invalid guest grid comparison")
                source_pairs += source >= 0
                different = compared_pixels(grid, previous, submit, last_flip, r)
                localized += bool(grid.get("localized"))
                pairs.append(grid["pairs"])
                costs.append(grid["compare_us"])
            else:
                different = grid["hash"] != previous["hash"]
                costs.append(grid["hash_us"])
            if (not virtual and submitted_damage and last_flip and last_flip["stage"] == "flip"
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
                    if "scale_us" in submit or "flush_us" in submit:
                        scale, flush = submit.get("scale_us"), submit.get("flush_us")
                        if any(type(x) is not int or x < 0 for x in (scale, flush)):
                            raise ValueError("Invalid presenter timings")
                        scaling.append(scale)
                        flushing.append(flush)
            last_flip = r
            if first_frame is None:
                # Input can start while a previously submitted flip is pending.
                # Keep that flip in every cadence check, including repeats.
                first_frame = dict(submit_offset_us=submit["us"] - start,
                                   flip_offset_us=stamp - start,
                                   repeated=not different)
            flips.append(stamp)
            ticks.append(stamp // r["period_us"] if virtual else r["kernel_seq"])
            if source > 0:
                source_updates.append(stamp)
            if different:
                changed.append(stamp)
                # A different filtered pixel can be the only evidence of
                # motion. Keep the first mismatch available for inspection.
                if source == 0 and first_changed_with_same_source is None:
                    first_changed_with_same_source = dict(
                        flip_offset_us=stamp - start, pairs=grid["pairs"],
                        before=grid["before"], after=grid["after"])
                    if grid.get("localized"):
                        x, y, old, new = grid["localized"]
                        first_changed_with_same_source.update(x=x, y=y, before=old, after=new)
            else:
                # Source and output grids use their own pixel coordinates.
                # Equal samples cannot prove that the whole scene was still.
                same_source += source == 0
                changed_source += source > 0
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
    source_gap_ms = None
    if source_pairs == len(flips):
        bounds = [start, *source_updates, end]
        source_gap_ms = max(b - a for a, b in zip(bounds, bounds[1:])) / 1000
    seconds = (end - start) / 1e6
    return dict(output=identity[0], size=identity[3], seconds=seconds, flips=len(flips),
                damage_messages=damage_counts.get(identity[2], 0),
                first_frame=first_frame,
                ready_to_submit_ms=timing_ms(ready_to_submit),
                damage_to_flip_ms=timing_ms(damage_to_flip),
                scale_ms=timing_ms(scaling), flush_ms=timing_ms(flushing),
                skipped_between_flips=sum(skipped), changed=len(changed),
                source_pairs=source_pairs, source_changed=len(source_updates),
                max_source_gap_ms=source_gap_ms,
                changed_with_same_source=source_pairs - len(source_updates) - same_source,
                first_changed_with_same_source=first_changed_with_same_source,
                repeated_with_same_source=same_source,
                repeated_with_changed_source=changed_source,
                repeated_unknown_source=len(repeats) - same_source - changed_source,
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
                sample_method=("adaptive" if "localized" in previous else
                               "compare" if pairs else "hash"),
                localized_changes=localized,
                fixed_grid_repeats=len(repeats) + localized if pairs else None,
                median_pairs=median(pairs) if pairs else None,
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
