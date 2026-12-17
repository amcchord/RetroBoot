#!/usr/bin/env python3
"""Test pmac7500 idle and decrementer wake with original PowerPC test code."""

import argparse
import json
import re
import struct
import time

from qtest_oldworld_via import machine


def load(reg, value):
    # lis / ori
    return [0x3C000000 | reg << 21 | value >> 16,
            0x60000000 | reg << 21 | reg << 16 | (value & 0xFFFF)]


def spr(number, value):
    # load r3, then mtspr
    return load(3, value) + [0x7C6003A6 | (number & 31) << 16 | (number >> 5) << 11]


def probe(path, native, busy):
    # Count loop passes in r7, mirror to RAM, and capture r7 and SRR0 on IRQ.
    start = 0xB948C if native else 0xD06DC
    code = load(6, start)
    loop = {0: 0x38E70001, 4: 0x90E01000}  # addi r7,r7,1 and stw r7,4096(0)
    if native:
        code += load(19, 0x69646C65)
        code += load(20, 0 if busy else 0x7461736B)
        loop[8] = 0x480000A0  # branch to end of task
        loop[168] = 0x48000000 | (-168 & 0x03FFFFFC)
        pc, msr = start, 0x8040
    else:
        code += load(24, 0xFFC15C94) + load(25, 0x20)
        if busy:
            code += [0x90C0014C]  # nonempty EventQueue
        # User instruction BAT maps 0x68000000 to RAM. Data BAT is identity.
        code += spr(529, 2) + spr(528, 0x6800007F)
        code += spr(537, 2) + spr(536, 0x7F)
        loop[8] = 0x60000000  # nop
        loop[12] = 0x4BFFFFF4  # branch to start of poll
        pc, msr = 0x68000000 + start, 0xC070
    for offset, word in loop.items():
        code += load(3, word) + [0x90660000 | offset]
    code += spr(26, pc) + spr(27, msr) + spr(22, 2500000) + [0x4C000064]  # rfi
    irq = [0x7D3A02A6, 0x91201004, 0x90E01008]  # mfsrr0 r9, save r9 and r7
    irq += spr(22, 0x7FFFFFFF) + [0x4C000064]
    with path.open('wb') as out:
        for vector, instructions in ((0x100, code), (0x900, irq)):
            out.seek(0x300000 + vector)
            out.write(struct.pack(f'>{len(instructions)}I', *instructions))


def exercise(qmp, native, busy):
    def execute(command, **args):
        qmp.write((json.dumps({'execute': command, 'arguments': args}) + '\n').encode())
        while True:
            reply = json.loads(qmp.readline())
            if 'error' in reply:
                raise RuntimeError(reply)
            if 'return' in reply:
                return reply['return']

    assert 'QMP' in json.loads(qmp.readline())
    execute('qmp_capabilities')
    execute('cont')
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(.05)
        ram = execute('human-monitor-command', **{'command-line': 'xp /3wx 0x1000'})
        passes, resume, irq_passes = [int(x, 16) for x in re.findall(r'0x[0-9a-f]+', ram)]
        if irq_passes and passes > irq_passes:
            break
    else:
        raise AssertionError(('IRQ or resume missing', ram))
    execute('quit')
    print('native' if native else '68k', 'busy' if busy else 'idle', ram.strip())
    if busy:
        assert irq_passes > 4
    elif native:
        assert (irq_passes, resume, passes) == (1, 0xB948C, 2)
    else:
        # The original instruction is retried after the interrupt.
        assert (irq_passes, resume, passes) == (4, 0x680D06E8, 7)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', help='QEMU firmware directory')
    args = parser.parse_args()
    for native in (True, False):
        for busy in (False, True):
            with machine(args.qemu, lambda path: probe(path, native, busy), args.support) as qmp:
                exercise(qmp, native, busy)
