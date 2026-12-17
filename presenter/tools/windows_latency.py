#!/usr/bin/env python3
"""Measure pointer input to changed Windows pixels on an isolated lab presenter.

Use an unobstructed desktop on a disposable PC with no other Screen client.
Connecting replaces any existing viewer. The test moves the pointer without
clicking. No pixels or guest files are saved. This excludes browser transport
and monitor scanout.
"""
import argparse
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


def measure(sock):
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
    samples = []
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
                samples.append(round(1000 * (stamp - start), 3))
                break
        time.sleep(rng.uniform(.035, .082))

    return dict(size=[width, height], samples_ms=samples,
                median_ms=statistics.median(samples),
                p95_ms=sorted(samples)[math.ceil(.95 * len(samples)) - 1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", help="private --remote-socket of the test presenter")
    args = parser.parse_args()
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
        client.settimeout(3)
        client.connect(args.socket)
        print(json.dumps(measure(client)))
