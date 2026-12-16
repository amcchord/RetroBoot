#!/usr/bin/env python3
"""Drive a disposable Finder window and time its moving edge at DRM flips.

See docs/dev/osx-frame-delivery.md. Both processes must use the same host
monotonic clock. Input starts immediately before the QMP request. A flip is
the kernel event timestamp, not the time at which a pixel emits light.
"""
import argparse
import json
import math
import socket
import time
from pathlib import Path


def us():
    return time.monotonic_ns() // 1000


def drive(path, x, y, width, height, step, cycles):
    if not (0 < x < x + 60 * step < width and 0 < y < height and cycles > 0):
        raise ValueError("drag leaves the desktop or has no cycles")
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(str(path))
        stream = sock.makefile("rb")
        if "QMP" not in json.loads(stream.readline()):
            raise ValueError("expected QMP greeting")

        def execute(command, **args):
            packet = json.dumps({"execute": command, "arguments": args}).encode() + b"\n"
            before = us()
            sock.sendall(packet)
            while True:
                answer = json.loads(stream.readline())
                if "event" not in answer:
                    if "return" not in answer:
                        raise ValueError(answer)
                    return before, answer["return"]

        def move(px):
            axes = [dict(type="abs", data=dict(axis=a, value=int(32767 * v / (n - 1))))
                    for a, v, n in [("x", px, width), ("y", y, height)]]
            return execute("input-send-event", events=axes)[0]

        def button(down):
            execute("input-send-event", events=[dict(type="btn", data=dict(button="left", down=down))])

        execute("qmp_capabilities")
        if not any(m["current"] and m["absolute"] for m in execute("query-mice")[1]):
            raise ValueError("requires an active absolute tablet")

        def sweep(count):
            move(x)
            time.sleep(.32)
            try:
                button(True)
                time.sleep(.25)
                start = us()
                moves = []
                for i in range(120 * count):
                    position = 60 - abs(i % 120 - 60)
                    moves.append([move(x + step * position), position])
                    target = start + (i + 1) * 1_000_000 / 60
                    time.sleep(max(0, (target - us()) / 1_000_000))
                end = move(x)
                time.sleep(.13)
            finally:
                button(False)
            return dict(start=start, end=end, moves=moves, step=step, size=[width, height], y=y)

        time.sleep(1)
        sweep(1)
        time.sleep(1)
        return sweep(cycles)


def distribution(values):
    """Nearest-rank percentiles in milliseconds."""
    data = sorted(values)
    return {"n": len(data), **{f"p{p}": round(data[math.ceil(len(data)*p/100)-1] / 1000, 3)
                             for p in (50, 95, 99, 100) if data}}


def edge(colors, right=False):
    # Gray Finder frame or white sidebar against a blue desktop.
    for index, color in enumerate(reversed(colors) if right else colors):
        if abs(int(color[:2], 16) - int(color[4:], 16)) < 5:
            return len(colors) - 1 - index if right else index
    raise ValueError("window edge left the observation row")


def analyze(motion, lines, right=False):
    start, end = motion["start"], motion["end"]
    samples, submit, damage, frames = {}, {}, {}, []
    identity = None
    id_fields = ("presenter_epoch_ms", "output_epoch_ms", "crtc", "guest_pid")
    for line in lines:
        if not line.startswith("RBPRESENT "):
            continue
        obs = json.loads(line[10:])
        stage = obs["stage"]
        if stage == "damage":
            damage[obs["guest_pid"], obs["seq"]] = obs["us"]
        elif stage == "submit":
            submit[obs["present"]] = obs
        elif stage == "submitted-samples":
            samples[obs["present"]] = obs
        elif stage == "flip":
            flip = obs["kernel_sec"] * 1_000_000 + obs["kernel_usec"]
            if not start - 2_000_000 <= flip < end:
                continue
            n = obs["present"]
            row = samples.get(n)
            if row is None or n not in submit:
                raise ValueError("missing sample or submission")
            key = tuple(obs[k] for k in id_fields)
            x, y, step, count = row["native_row"]
            binding = key, x, y, step, count, row["viewport"]
            if identity is None:
                identity = binding
            if (identity != binding or not row["geometry_qualified"] or not row["flip_expected"]
                    or row["cursor_overlap"] or abs(y - motion["y"]) < 64
                    or row.get("input_events", 0) or row.get("format") != "XRGB8888"
                    or row["viewport"][2:] != motion["size"]
                    or step != motion["step"] or count != len(row["rgb"])
                    or key != tuple(row[k] for k in id_fields)
                    or submit[n]["guest_pid"] != key[-1] or row["seq"] != submit[n]["seq"]
                    or abs(flip - obs["us"]) > 100_000):
                raise ValueError("invalid geometry, identity or timestamp")
            frames.append((flip, edge(row["rgb"], right), damage.get((key[-1], row["seq"])), obs["kernel_seq"]))
    before = [pos for t, pos, _, _ in frames if t < start]
    if not before or not 0 < before[-1] <= 3:
        raise ValueError("set the first sample one to three steps left of the idle edge")
    origin = previous = before[-1]
    inputs = [[] for _ in range(61)]
    for t, pos in motion["moves"]:
        inputs[pos].append(t)
    changes, latency, arrival, display, seqs = [], [], [], [], []
    changed_seqs = []
    for t, pos, received, seq in frames:
        if t < start:
            continue
        if seqs and seq <= seqs[-1]:
            raise ValueError("non-increasing flip sequence")
        seqs.append(seq)
        if previous == pos:
            continue
        previous = pos
        changes.append(t)
        changed_seqs.append(seq)
        index = pos - origin
        if not 0 <= index <= 60:
            raise ValueError("motion outside calibrated range")
        # Exclude reversals where the same position could mean either leg.
        candidates = [u for u in inputs[index] if 0 <= t - u < 250_000]
        if len(candidates) == 1 and received is not None and candidates[0] <= received <= t:
            latency.append(t - candidates[0])
            arrival.append(received - candidates[0])
            display.append(t - received)
    if not latency:
        raise ValueError("no matched changes")
    if max(p for _, p in motion["moves"]) == 60 and max(p for t, p, _, _ in frames if t >= start) - origin < 50:
        raise ValueError("window did not traverse the calibrated row")
    gaps = [b - a for a, b in zip(changes, changes[1:])]
    # Count refresh periods too. Three nominal 60 Hz refreshes can measure
    # just above or just below 50 ms, depending on the display clock.
    holds = [b - a for a, b in zip(changed_seqs, changed_seqs[1:])]
    return dict(seconds=(end-start)/1e6, moves=len(motion["moves"]), flips=len(seqs),
                refreshes_without_flip=seqs[-1]-seqs[0]+1-len(seqs),
                changes=len(changes), repeats=len(seqs)-len(changes),
                holds_over_three_refreshes=sum(h > 3 for h in holds), longest_hold=max(holds, default=0),
                gaps_over_50ms=sum(g > 50_000 for g in gaps), change_ms=distribution(gaps),
                input_to_flip_ms=distribution(latency), input_to_damage_ms=distribution(arrival),
                damage_to_flip_ms=distribution(display))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    drag = commands.add_parser("drag")
    drag.add_argument("socket", type=Path)
    for name, default in dict(x=350, y=84, width=1920, height=1080, step=12, cycles=5).items():
        drag.add_argument("--" + name, type=int, default=default)
    report = commands.add_parser("report")
    report.add_argument("--right", action="store_true", help="track the right edge during live resize")
    report.add_argument("motion", type=Path)
    report.add_argument("trace", type=Path)
    args = parser.parse_args()
    if args.command == "drag":
        result = drive(args.socket, args.x, args.y, args.width, args.height, args.step, args.cycles)
    else:
        with args.trace.open() as stream:
            result = analyze(json.loads(args.motion.read_text()), stream, args.right)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
