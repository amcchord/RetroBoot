#!/usr/bin/env python3
"""Measure pointer input to changed Windows pixels on an isolated lab presenter.

Use an unobstructed desktop on a disposable PC with no other Screen client.
Connecting replaces any existing viewer. The test moves the pointer without
clicking. No pixels or guest files are saved. This excludes browser transport
and panel response. With --trace, also time DRM page flips on the same host.
"""
import argparse
import bisect
import json
import math
import random
import socket
import statistics
import struct
import time

# presenter/src/remote.h. Only update rectangles are needed, so recv()
# intentionally discards the surface file descriptor.
HELLO, REQUEST, SURFACE, UPDATE, POINTER = 1, 2, 4, 5, 17
GUEST = 1


def send(sock, kind, *values):
    sock.sendall(struct.pack(f"={2 + len(values)}I", kind, 4 * len(values), *values))


def flip_times(moves, lines):
    """Match a single guest's cursor updates to physical primary-output flips.

    moves contains monotonic (send, changed pixels) pairs in microseconds.
    Keep ambiguous, virtual and incomplete samples visible as nulls.
    """
    events = [[] for _ in moves]
    starts = [start for start, _ in moves]
    for line in lines:
        if not line.startswith("RBPRESENT "):
            continue
        event = json.loads(line[10:])
        if event["stage"] in ("damage", "submit", "flip"):
            pos = bisect.bisect_right(starts, event["us"]) - 1
            if pos >= 0:
                events[pos].append(event)

    result = [None] * len(moves)
    identity = None
    for i, ((start, changed), group) in enumerate(zip(moves, events)):
        damage = [e for e in group if e["stage"] == "damage" and e["us"] <= changed]
        if len(damage) != 1:
            continue
        d = damage[0]
        submit = next((e for e in group if e["stage"] == "submit" and e["us"] >= d["us"]), None)
        if (not submit or submit["pending"] < 0 or submit["guest_pid"] != d["guest_pid"]
                or submit["seq"] != d["seq"]):
            continue
        flip = next((e for e in group if e["stage"] == "flip" and e["present"] == submit["present"]
                     and e["guest_pid"] == d["guest_pid"] and e["us"] >= submit["us"]), None)
        if not flip:
            continue
        key = tuple(flip[k] for k in ("presenter_epoch_ms", "output_epoch_ms", "crtc", "guest_pid"))
        if identity is not None and key != identity:
            raise ValueError("Display or guest changed during page-flip measurement")
        identity = key
        stamp = flip["kernel_sec"] * 1_000_000 + flip["kernel_usec"]
        if stamp >= submit["us"] and abs(stamp - flip["us"]) <= 10_000:
            result[i] = round((stamp - start) / 1000, 3)
    return result


def summarize(samples):
    valid = sorted(x for x in samples if x is not None)
    return dict(samples_ms=samples, matched=len(valid),
                median_ms=statistics.median(valid) if valid else None,
                p95_ms=valid[math.ceil(.95 * len(valid)) - 1] if valid else None)


def measure(sock, trace=None):
    send(sock, HELLO, 1, 0)
    seq = 0
    generation = None

    def update(wait_ms):
        nonlocal seq, generation, width, height
        seq += 1
        send(sock, REQUEST, seq, wait_ms)
        while True:
            packet = sock.recv(4096)
            stamp = time.monotonic()
            if not packet:
                raise EOFError("Presenter disconnected")
            kind, length = struct.unpack_from("=II", packet)
            if length != len(packet) - 8:
                raise ValueError("Truncated presenter message")
            if kind == SURFACE:
                if generation is not None:
                    raise RuntimeError("Display changed during measurement")
                generation, view, width, height = struct.unpack_from("=4I", packet, 8)
                if view != GUEST:
                    raise RuntimeError("Show the Windows desktop before measuring")
            elif kind == UPDATE:
                reply, gen, count = struct.unpack_from("=3I", packet, 8)
                if reply != seq or gen != generation or length != 12 + count * 16:
                    raise ValueError("Invalid screen update")
                return stamp, struct.iter_unpack("=4i", packet[20:])

    width = height = 0
    update(0)
    send(sock, POINTER, generation, width // 2, height // 2)
    time.sleep(.5)
    rng = random.Random(19)
    moves = []
    for i in range(48):
        x = int(width * (.49 if i % 2 else .67))
        y = int(height * .6)
        update(0)  # drain damage that predates this move
        start = time.monotonic()
        send(sock, POINTER, generation, x, y)
        while True:
            stamp, rects = update(100)
            if stamp - start >= .5:
                raise TimeoutError(f"No cursor update at {x}, {y}")
            if any(a < x + 26 and a + w > x - 10 and b < y + 26 and b + h > y - 10
                   for a, b, w, h in rects):
                moves.append((round(start * 1e6), round(stamp * 1e6)))
                break
        time.sleep(rng.uniform(.035, .082))

    result = summarize([(end - start) / 1000 for start, end in moves])
    result["size"] = [width, height]
    if trace:
        with open(trace, encoding="utf-8", errors="replace") as lines:
            result["page_flip"] = summarize(flip_times(moves, lines))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", help="private --remote-socket of the test presenter")
    parser.add_argument("--trace", help="presenter stderr file with RB_PRESENT_TRACE=1, one session")
    args = parser.parse_args()
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(3)
        client.connect(args.socket)
        print(json.dumps(measure(client, args.trace)))
