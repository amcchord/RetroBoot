#!/usr/bin/env python3
"""Check Win9x IRQ0 delivery with deterministic QEMU virtual time."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from qtest_x86_radeon import PCRadeon


def check(qemu, support, enabled):
    extra = ('-global', 'isa-i8259.x-rb-defer-ticks=on') if enabled else ()
    with TemporaryDirectory() as directory:
        card = PCRadeon(qemu, support, Path(directory), 'rv100', accel='qtest', extra=extra)
        try:
            def out(port, value):
                card.command(f'outb {port:#x} {value:#x}')

            def init_pic():
                # Edge triggered master, IRQ0 only, explicit end of interrupt.
                for port, value in ((0x20, 0x11), (0x21, 0x20), (0x21, 4),
                                    (0x21, 1), (0x21, 0xfe)):
                    out(port, value)

            def poll():
                out(0x20, 0x0c)
                return card.command('inb 0x20')

            def drain():
                count = 0
                while True:
                    pending = poll()
                    if not pending:
                        return count
                    assert pending == 0x80 and count < 17, (pending, count)
                    assert poll() == 0  # No further delivery until EOI.
                    out(0x20, 0x20)
                    count += 1

            # PCRadeon starts paused. Run the PIT, without executing guest code.
            card.qmp.cmd('cont')
            init_pic()
            out(0x43, 0x34)  # Channel 0, low/high byte, mode 2
            out(0x40, 1193 & 255)
            out(0x40, 1193 >> 8)
            assert drain() == 0
            for ms in (5, 1, 40, 1, 7):
                card.command(f'clock_step {ms * 1_000_000 + 20000}')
                count = drain()
                assert count == (min(17, ms) if enabled else 1), (enabled, ms, count)

            out(0x21, 0xff)
            card.command('clock_step 5000000')
            assert poll() == 0
            out(0x21, 0xfe)
            assert drain() == (5 if enabled else 1)
            card.command('clock_step 5000000')
            init_pic()
            assert drain() == 0
        finally:
            card.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, required=True)
    parser.add_argument('--support', type=Path, required=True)
    args = parser.parse_args()
    for enabled in (False, True):
        check(args.qemu, args.support, enabled)
        print('Win9x PIT checks passed, deferred IRQ0', enabled)
