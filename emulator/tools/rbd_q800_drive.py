#!/usr/bin/env python3
"""Drive a Quadra 800 Mac on a RetroBoot device with a temporary uinput mouse and keyboard (device, root; lab).

    rbd_q800_drive.py 'click 71 300' 'wait 8' 'key cmd+q' 'dclick 900 50' 'move 480 300' 'down' 'up' 'type abc'

The pointer is aimed in closed loop: Mac OS's Mouse global ($830, big-endian
v,h words in QEMU's guest RAM) is read after each relative step until it is on
the target pixel of the Mac screen, so it works in the presenter's relative and
absolute pointer modes alike.  Keys use Linux key names (``cmd`` is the left
Meta key, which RetroBoot maps to Command; ``opt`` is Alt).  Lab tooling only.
"""
import fcntl
import os
import struct
import subprocess
import sys
import time

UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT = 0x40045564, 0x40045565, 0x40045566
UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x405c5503, 0x5501, 0x5502
EV_SYN, EV_KEY, EV_REL = 0, 1, 2
REL_X, REL_Y, BTN_LEFT = 0, 1, 0x110
MOUSE = 0x830
HOLD = float(os.environ.get('RBD_CLICK_MS', '60')) / 1000   # button and key hold time
KEYS = {'esc': 1, 'enter': 28, 'return': 28, 'space': 57, 'tab': 15, 'backspace': 14, 'cmd': 125, 'opt': 56,
        'ctrl': 29, 'shift': 42, 'up': 103, 'down': 108, 'left': 105, 'right': 106, 'period': 52, 'comma': 51,
        'minus': 12, 'semicolon': 39, 'slash': 53}
TYPED = {' ': 'space', '.': 'period', ',': 'comma', '-': 'minus', '/': 'slash', ';': 'semicolon',
         ':': 'shift+semicolon', '_': 'shift+minus', '?': 'shift+slash'}    # US layout
for i, c in enumerate('1234567890'):
    KEYS[c] = 2 + i
for row, base in (('qwertyuiop', 16), ('asdfghjkl', 30), ('zxcvbnm', 44)):
    for i, c in enumerate(row):
        KEYS[c] = base + i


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


class Mac:
    def __init__(self):
        pid, self.base = qemu_ram()
        self.mem = open(f'/proc/{pid}/mem', 'rb', buffering=0)
        self.fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
        for ev in (EV_KEY, EV_REL):
            fcntl.ioctl(self.fd, UI_SET_EVBIT, ev)
        for k in set(KEYS.values()) | {BTN_LEFT}:
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, k)
        for r in (REL_X, REL_Y):
            fcntl.ioctl(self.fd, UI_SET_RELBIT, r)
        fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack('HHHH80sI', 3, 0x1234, 0x567a, 1, b'RetroBoot lab driver', 0))
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(1.5)

    def close(self):
        fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        os.close(self.fd)

    def pos(self):
        self.mem.seek(self.base + MOUSE)
        v, h = struct.unpack('>hh', self.mem.read(4))
        return h, v

    def ev(self, *events):
        out = b''.join(struct.pack('llHHi', 0, 0, t, c, v) for t, c, v in events)
        os.write(self.fd, out + struct.pack('llHHi', 0, 0, EV_SYN, 0, 0))

    def move(self, x, y, timeout=8.0):
        t0 = time.monotonic()
        gain = 1.0
        while time.monotonic() - t0 < timeout:
            h, v = self.pos()
            dx, dy = x - h, y - v
            if dx == 0 and dy == 0:
                return True
            step = lambda d: max(-60, min(60, int(round(d * gain)) or (1 if d > 0 else -1)))
            before = (h, v)
            self.ev(*(e for e in ((EV_REL, REL_X, step(dx)) if dx else None, (EV_REL, REL_Y, step(dy)) if dy else None) if e))
            t1 = time.monotonic()
            while self.pos() == before and time.monotonic() - t1 < 0.25:
                time.sleep(0.002)
            nh, nv = self.pos()
            moved = abs(nh - h) + abs(nv - v)
            want = abs(dx) + abs(dy)
            if moved > want:
                gain = max(0.1, gain * 0.6)
        print('move: did not reach', (x, y), 'at', self.pos(), file=sys.stderr)
        return False

    def button(self, down):
        self.ev((EV_KEY, BTN_LEFT, 1 if down else 0))

    def click(self, x, y, n=1):
        self.move(x, y)
        for _ in range(n):
            self.button(True); time.sleep(HOLD); self.button(False); time.sleep(HOLD + 0.02)

    def key(self, combo):
        codes = [KEYS[k] for k in combo.split('+')]
        for c in codes:
            self.ev((EV_KEY, c, 1)); time.sleep(HOLD / 2)
        for c in reversed(codes):
            self.ev((EV_KEY, c, 0)); time.sleep(HOLD / 2)


def main():
    m = Mac()
    try:
        for step in sys.argv[1:]:
            w = step.split()
            if w[0] == 'move':
                m.move(int(w[1]), int(w[2]))
            elif w[0] in ('click', 'dclick'):
                m.click(int(w[1]), int(w[2]), 2 if w[0] == 'dclick' else 1)
            elif w[0] == 'down':
                m.button(True)
            elif w[0] == 'up':
                m.button(False)
            elif w[0] == 'key':
                m.key(w[1])
            elif w[0] == 'type':
                for ch in step[5:]:
                    m.key(TYPED.get(ch, ch))
            elif w[0] == 'wait':
                time.sleep(float(w[1]))
            elif w[0] == 'pos':
                print('pos', m.pos())
            print('done', step, m.pos(), flush=True)
    finally:
        m.close()


if __name__ == '__main__':
    main()
