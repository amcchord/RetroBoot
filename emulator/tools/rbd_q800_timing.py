#!/usr/bin/env python3
"""Time a Quadra 800 cold start and application launches on a RetroBoot device (device, root; lab).

    rbd_q800_timing.py boot [--timeout 180] [--drop-caches]
        Wait for the next qemu-system-m68k to start (restart Mac OS from hostd
        after starting this), then report seconds from that process's start to
        the Finder becoming the current application and to Mac OS being ready.
        --drop-caches empties Linux's page cache as that process appears, so
        the disk image comes from the SD card as at power-on.
    rbd_q800_timing.py launch X Y [--activate X,Y] [--expect NAME]
        Click the Launcher icon at Mac pixel (X, Y) and report seconds from the
        click to the application becoming current and to the screen settling.
    rbd_q800_timing.py app
        Print the current application's name.
    rbd_q800_timing.py quit
        Command-Q the current application ("No" to a save dialog is the
        caller's business) and wait for the Finder to be current again.

Both read Mac OS's own state from QEMU's guest RAM, nothing guest-side:
CurApName ($910, a Pascal string: the current application) for "current", and
the display surface QEMU shares with the presenter (memfd:displaysurface) for
"ready": the last 100 ms sample in which Mac OS showed the watch cursor
(TheCrsr, $844) or more than --rows rows of the screen changed, once --quiet
seconds pass without such a sample.
A blinking insertion point or the menu-bar clock touch fewer rows than that.  Output is
one JSON line.  Clicks use rbd_q800_drive.py's uinput mouse (same directory).
Mind the Zero 2 W's memory: this uses ~15 MB and reads 2 MB per sample.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

CURAPNAME = 0x910
THECRSR = 0x844          # the current cursor: 16 data words, 16 mask words, hot spot
WATCH = bytes.fromhex('3f003f003f003f00')   # the watch's strap: first four data words of every frame
CLK_TCK = os.sysconf('SC_CLK_TCK')


def qemu_pid():
    out = subprocess.run(['pgrep', '-o', '-f', 'qemu-system-m68k'], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def since_start(pid):
    """Seconds since the process started (CLOCK_BOOTTIME against its starttime)."""
    start = int(open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()[19]) / CLK_TCK
    return time.clock_gettime(time.CLOCK_BOOTTIME) - start


class Guest:
    def __init__(self, pid, width=960, height=540, bpp=4):
        self.pid, self.w, self.h, self.stride = pid, width, height, width * bpp
        argv = open(f'/proc/{pid}/cmdline', 'rb').read().split(b'\0')
        mb = int(argv[argv.index(b'-m') + 1])
        self.mb, self.ram = mb, None
        self.surface = self.find_surface()
        self.mem = open(f'/proc/{pid}/mem', 'rb', buffering=0)

    def find_surface(self):
        """Guest RAM, and the (address, size) of the display surface QEMU shares with the presenter.
        QEMU replaces the surface when the display connects or resizes, so look it up again each time."""
        found = None
        for line in open(f'/proc/{self.pid}/maps'):
            f = line.split()
            a, b = (int(v, 16) for v in f[0].split('-'))
            if b - a == self.mb << 20 and f[1].startswith('rw') and len(f) == 5:
                self.ram = a
            if len(f) > 5 and f[5] == '/memfd:retroboot-display':
                inode = int(f[4])
                if found is None or inode > found[2]:     # the newest surface (memfd inodes only grow)
                    found = (a, b - a, inode)
        return found[:2] if found else None

    def app(self):
        self.mem.seek(self.ram + CURAPNAME)
        raw = self.mem.read(32)
        n = raw[0]
        if not 0 < n < 32:
            return ''
        name = raw[1:1 + n].decode('mac_roman', 'replace')
        return name if name.isprintable() else ''

    def busy_cursor(self):
        """True while Mac OS shows the watch (applications and the Finder show it while they work)."""
        self.mem.seek(self.ram + THECRSR)
        return self.mem.read(8) == WATCH

    def rows(self):
        """One CRC per screen row, or None while there is no readable surface."""
        self.surface = self.find_surface()
        if self.surface is None:
            return None
        a, size = self.surface
        n = min(self.h, size // self.stride)
        try:
            self.mem.seek(a)
            d = self.mem.read(self.stride * n)
        except OSError:
            return None
        return [zlib.crc32(d[i * self.stride:(i + 1) * self.stride]) for i in range(n)]


def mem_available_mb():
    for line in open('/proc/meminfo'):
        if line.startswith('MemAvailable:'):
            return int(line.split()[1]) // 1024
    return 0


def watch(g, t0, want, args, clock):
    """Poll until want(app) holds, then until Mac OS is ready: the arrow cursor and a still screen
    for args.quiet seconds; times relative to t0 on clock()."""
    t_app = None
    while t_app is None:
        if clock() - t0 > args.timeout:
            return {'error': 'timeout waiting for the application', 'app': g.app()}
        if g.app() and want(g.app()):
            t_app = clock() - t0
            break
        time.sleep(0.02)
    name = g.app()
    prev, last_change, changes, last_busy = g.rows(), clock() - t0, 0, clock() - t0
    while True:
        time.sleep(0.1)
        now = clock() - t0
        cur = g.rows()
        n = g.h if cur is None or prev is None or len(cur) != len(prev) else sum(a != b for a, b in zip(prev, cur))
        prev = cur
        if n > args.rows:
            last_change, changes = now, changes + 1
        if g.busy_cursor():
            last_busy = now
        if now - max(last_change, last_busy) >= args.quiet:
            break
        if now > args.timeout:
            return {'app': name, 'current_s': round(t_app, 2), 'error': 'never ready'}
        if mem_available_mb() < 20:
            return {'app': name, 'current_s': round(t_app, 2), 'error': 'MemAvailable below 20 MB'}
    return {'app': name, 'current_s': round(t_app, 2), 'ready_s': round(max(last_change, last_busy, t_app), 2),
            'screen_changes': changes}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('mode', choices=('boot', 'launch', 'quit', 'app'))
    ap.add_argument('xy', nargs='*', type=int)
    ap.add_argument('--activate', help='X,Y to click first (an inactive Launcher takes one click to activate)')
    ap.add_argument('--expect', help='application name to wait for (default: anything but the Finder)')
    ap.add_argument('--timeout', type=float, default=120.0)
    ap.add_argument('--quiet', type=float, default=2.0)
    ap.add_argument('--rows', type=int, default=24)
    ap.add_argument('--drop-caches', action='store_true')
    args = ap.parse_args()

    if args.mode == 'app':
        print(Guest(qemu_pid()).app())
        return

    if args.mode == 'boot':
        old = qemu_pid()
        t_wait = time.monotonic()
        while True:
            pid = qemu_pid()
            if pid and pid != old:
                break
            if time.monotonic() - t_wait > args.timeout:
                raise SystemExit('no new qemu-system-m68k')
            time.sleep(0.05)
        if args.drop_caches:
            os.sync()
            with open('/proc/sys/vm/drop_caches', 'w') as f:
                f.write('3\n')
        while True:
            try:
                g = Guest(pid)
                if g.ram is not None:
                    break
            except (OSError, ValueError, IndexError):
                pass
            time.sleep(0.05)
        surface_wait = time.monotonic()
        while g.surface is None and time.monotonic() - surface_wait < 20:
            time.sleep(0.2)
            g = Guest(pid)
        out = watch(g, 0.0, lambda n: n == 'Finder', args, lambda: since_start(pid))
        out['pid'] = pid
        print(json.dumps(out), flush=True)
        return

    from rbd_q800_drive import HOLD, Mac
    m = Mac()
    try:
        g = Guest(qemu_pid())
        before = g.app()
        if args.mode == 'launch':
            x, y = args.xy
            if args.activate:
                ax, ay = (int(v) for v in args.activate.split(','))
                m.click(ax, ay)
                time.sleep(1.0)
            m.move(x, y)
            want = (lambda n: n == args.expect) if args.expect else (lambda n: n not in ('Finder', before))
            m.button(True); time.sleep(HOLD)    # RBD_CLICK_MS (the 3.5.0 package drops 60 ms clicks)
            t0 = time.monotonic()
            m.button(False)
            out = watch(g, t0, want, args, time.monotonic)
        else:
            t0 = time.monotonic()
            for attempt in range(3):
                if g.app() == 'Finder':
                    break
                m.key('esc') if attempt else None
                m.key('opt+q')                 # Command-Q (Command is the Alt key)
                t1 = time.monotonic()
                while g.app() != 'Finder' and time.monotonic() - t1 < 6:
                    time.sleep(0.05)
                if g.app() != 'Finder':
                    m.key('opt+d')             # "Don't Save"
                    time.sleep(1)
            out = watch(g, t0, lambda n: n == 'Finder', args, time.monotonic)
        out['from'] = before
        print(json.dumps(out), flush=True)
    finally:
        m.close()


if __name__ == '__main__':
    main()
