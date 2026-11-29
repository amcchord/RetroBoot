#!/usr/bin/env python3
"""Quadra 800 pointer latency and rate on a RetroBoot device (runs on the device, root; lab).

    scp -F private/lab/ssh_config emulator/tools/rbd_q800_pointer_probe.py rb-zero:/run/
    ssh -F private/lab/ssh_config rb-zero python3 -I /run/rbd_q800_pointer_probe.py [--steps 20] [--seconds 3]

Creates a temporary uinput relative mouse (the presenter picks it up like any
USB mouse) and watches Mac OS's own cursor globals in QEMU's guest RAM:
RawMouse ($82C) and Mouse ($830), big-endian (v, h) words.  Nothing is drawn
or clicked; every motion is undone, so the pointer ends where it started.

* latency: one horizontal step, time until Mouse.h changes (median/p90/max of
  --steps steps, alternating direction).
* rate: a 2 Hz circle at 125 Hz reports for --seconds; distinct Mouse values
  per second (the guest's cursor update rate).
* --surface WIDTHxHEIGHT also times changes around the old cursor in the
  frame QEMU shares with the presenter. Place the arrow in open space on a
  still desktop. --settle 1.2 exercises the first movement after idle.

The guest RAM is QEMU's anonymous mapping of exactly -m MiB.  Results are
host-and-guest measurements of the whole input path (evdev -> presenter ->
display socket -> QEMU main loop -> ADB/virtio -> Mac OS). The optional
frame timing covers publication, before HDMI scanout.
"""
import argparse
import fcntl
import json
import math
import os
import statistics
import struct
import subprocess
import threading
import time

UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT = 0x40045564, 0x40045565, 0x40045566
UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405c5503, 0x5501, 0x5502
EV_SYN, EV_KEY, EV_REL = 0, 1, 2
REL_X, REL_Y, BTN_LEFT, BTN_RIGHT = 0, 1, 0x110, 0x111
RAW_MOUSE, MOUSE = 0x82C, 0x830


def qemu_ram():
    pid = int(subprocess.run(['pgrep', '-o', '-f', 'qemu-system-m68k'], capture_output=True,
                             text=True).stdout.split()[0])
    argv = open(f'/proc/{pid}/cmdline', 'rb').read().split(b'\0')
    mb = int(argv[argv.index(b'-m') + 1])
    for line in open(f'/proc/{pid}/maps'):
        f = line.split()
        a, b = (int(v, 16) for v in f[0].split('-'))
        if b - a == mb << 20 and f[1].startswith('rw') and len(f) == 5:
            return pid, a
    raise SystemExit('no guest RAM mapping')


class Guest:
    def __init__(self):
        self.pid, self.base = qemu_ram()
        self.mem = open(f'/proc/{self.pid}/mem', 'rb', buffering=0)

    def mouse(self):
        self.mem.seek(self.base + RAW_MOUSE)
        rv, rh, v, h = struct.unpack('>hhhh', self.mem.read(8))
        return (rh, rv), (h, v)

    def surface(self, geometry):
        """Read just the old cursor's rectangle from the live RBD frame."""
        w, h = geometry
        stride = w * 4
        addresses = []
        with open(f'/proc/{self.pid}/maps') as maps:
            for line in maps:
                fields = line.split()
                if len(fields) < 6 or fields[5] != '/memfd:retroboot-display':
                    continue
                start, end = (int(n, 16) for n in fields[0].split('-'))
                if end - start >= stride * h:
                    addresses.append((int(fields[4]), start))
        if not addresses:
            raise SystemExit('no RBD surface for the supplied guest dimensions')
        _, base = max(addresses)

        def region(position):
            x, y = position
            x0, x1 = max(0, x - 16), min(w, x + 16)
            y0, y1 = max(0, y - 16), min(h, y + 16)
            if x0 >= x1 or y0 >= y1:
                raise SystemExit('cursor is outside the supplied guest dimensions')
            return b''.join(os.pread(self.mem.fileno(), (x1 - x0) * 4, base + row * stride + x0 * 4)
                            for row in range(y0, y1))

        return region


def make_mouse():
    fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
    fcntl.ioctl(fd, UI_SET_EVBIT, EV_REL)
    for k in (BTN_LEFT, BTN_RIGHT):
        fcntl.ioctl(fd, UI_SET_KEYBIT, k)
    fcntl.ioctl(fd, UI_SET_RELBIT, REL_X)
    fcntl.ioctl(fd, UI_SET_RELBIT, REL_Y)
    setup = struct.pack('HHHH80sI', 3, 0x1234, 0x5679, 1, b'RetroBoot lab pointer probe', 0)
    fcntl.ioctl(fd, UI_DEV_SETUP, setup)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    return fd


def emit(fd, dx, dy):
    ev = b''
    if dx:
        ev += struct.pack('llHHi', 0, 0, EV_REL, REL_X, dx)
    if dy:
        ev += struct.pack('llHHi', 0, 0, EV_REL, REL_Y, dy)
    ev += struct.pack('llHHi', 0, 0, EV_SYN, 0, 0)
    os.write(fd, ev)


def latency(g, fd, steps, step, timeout, settle, region=None):
    guest_times, frame_times = [], []
    for i in range(steps):
        time.sleep(settle)
        d = step if i % 2 == 0 else -step
        _, before = g.mouse()
        old_pixels = region(before) if region else None
        t0 = time.monotonic()
        emit(fd, d, 0)
        guest_ms = None
        while time.monotonic() - t0 < timeout:
            _, now = g.mouse()
            if guest_ms is None and now[0] != before[0]:
                guest_ms = (time.monotonic() - t0) * 1000
                guest_times.append(guest_ms)
                if region is None:
                    break
            if guest_ms is not None and region(before) != old_pixels:
                frame_times.append((time.monotonic() - t0) * 1000)
                break
            time.sleep(0.0005)
    return guest_times, frame_times


def summarize(times, steps):
    ordered = sorted(times)
    return {'n': len(ordered), 'lost': steps - len(ordered),
            'median': round(statistics.median(ordered), 1) if ordered else None,
            'p90': round(ordered[math.ceil(len(ordered) * 0.9) - 1], 1) if ordered else None,
            'max': round(ordered[-1], 1) if ordered else None}


def parse_geometry(value):
    try:
        width, height = (int(part) for part in value.lower().split('x'))
    except ValueError:
        raise argparse.ArgumentTypeError('expected WIDTHxHEIGHT') from None
    if not (0 < width <= 3840 and 0 < height <= 2160):
        raise argparse.ArgumentTypeError('dimensions are out of range')
    return width, height


def rate(g, fd, seconds, radius=30, hz=125, turns=2.0, scale=1):
    samples, stop = [], threading.Event()

    def watch():
        last = None
        while not stop.is_set():
            _, m = g.mouse()
            if m != last:
                samples.append((time.monotonic(), m))
                last = m
            time.sleep(0.001)

    th = threading.Thread(target=watch, daemon=True)
    th.start()
    t0 = time.monotonic()
    n, px, py, sent = 0, 0, 0, 0
    while True:
        t = n / hz
        if t >= seconds:
            break
        a = 2 * math.pi * turns * t
        x, y = round(scale * radius * math.cos(a)) - scale * radius, round(scale * radius * math.sin(a))
        dx, dy = x - px, y - py
        px, py = x, y
        while time.monotonic() - t0 < t:
            time.sleep(0.0005)
        if dx or dy:
            emit(fd, dx, dy)
            sent += 1
        n += 1
    emit(fd, -px, -py)
    time.sleep(0.5)
    stop.set()
    th.join()
    moving = [s for s in samples if t0 <= s[0] <= t0 + seconds]
    return {'hz': hz, 'reports': sent, 'guest_updates': len(moving), 'updates_per_s': round(len(moving) / seconds, 1)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--steps', type=int, default=20)
    ap.add_argument('--step', type=int, default=40, help='counts per latency step')
    ap.add_argument('--seconds', type=float, default=3.0)
    ap.add_argument('--timeout', type=float, default=2.0)
    ap.add_argument('--hz', type=int, default=125, help='report rate of the circle (a 1000-8000 Hz gaming mouse)')
    ap.add_argument('--scale', type=int, default=1, help='counts per pixel of circle (high-DPI mouse)')
    ap.add_argument('--settle', type=float, default=0.15, help='seconds between latency steps')
    ap.add_argument('--surface', type=parse_geometry, metavar='WIDTHxHEIGHT', help='also time the RBD frame')
    a = ap.parse_args()
    if not (a.steps > 0 and a.step > 0 and 0 < a.seconds < math.inf and 0 < a.timeout < math.inf and a.hz > 0
            and a.scale > 0 and 0 <= a.settle < math.inf):
        ap.error('step, steps, seconds, timeout, Hz and scale must be positive, and settle nonnegative')
    g = Guest()
    region = g.surface(a.surface) if a.surface else None
    fd = make_mouse()
    try:
        time.sleep(1.5)     # presenter hotplug
        lat, frames = latency(g, fd, a.steps, a.step, a.timeout, a.settle, region)
        r = rate(g, fd, a.seconds, hz=a.hz, scale=a.scale)
    finally:
        fcntl.ioctl(fd, UI_DEV_DESTROY)
        os.close(fd)
    res = {'latency_ms': summarize(lat, a.steps), 'rate': r}
    if region:
        res['rbd_frame_ms'] = summarize(frames, a.steps)
    print(json.dumps(res))


if __name__ == '__main__':
    main()
