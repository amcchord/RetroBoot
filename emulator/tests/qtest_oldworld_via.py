#!/usr/bin/env python3
"""Exercise Power Mac VIA calibration with original PowerPC code and no guest media."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile
import time


def firmware(path):
    # Configure Grand Central BAR 0, slot 16 on Bandit. PCI config is little endian.
    code = [
        0x3C80F280, 0x3CA0F2C0,              # lis r4,0xf280; lis r5,0xf2c0
        0x3C601000, 0x60630100, 0x90640000,  # config address for register 0x10
        0x386000F3, 0x90650000,              # BAR = 0xf3000000
        0x3C600400, 0x60630100, 0x90640000,  # config address for register 0x04
        0x3C600200, 0x90650000,              # enable PCI memory
    ]
    code.extend(timer_program(0xF301))
    with path.open('wb') as out:
        out.seek(0xFFF00100 - 0xFFC00000)
        out.write(struct.pack('>' + 'I' * len(code), *code))


def timer_program(base_hi):
    code = [
        0x3C800000 | base_hi,                # lis r4,base_hi
        0x386000A0, 0x98647C00,              # enable T2 interrupt
    ]
    for offset in range(0x1000, 0x1048, 8):
        code.extend([
            0x3860000C, 0x98647000,          # T2CL = 12
            0x38600003, 0x98647200,          # T2CH = 3
            0x88A47200,                      # lbz r5,T2CH(r4)
            0x38C00000,                      # li r6,0
            0x38C60001,                      # addi r6,r6,1
            0x88E47A00,                      # lbz r7,IFR(r4)
            0x70E70020,                      # andi. r7,r7,32
            0x4182FFF4,                      # beq -12
            0x90C00000 | offset,             # save poll count
            0x90A00004 | offset,             # save initial high byte
            0x88E47000,                      # read T2CL, clear IRQ
        ])
    # Count completed passes in RAM, which survives a soft reset, then spin.
    code.extend([0x80601048, 0x38630001, 0x90601048, 0x48000000])
    return code


def check_counts(words):
    counts = words[0:18:2]
    high = words[1:18:2]
    print('IRQ polls', counts, 'initial high bytes', high)
    # Each poll takes four PPC instructions. The first eight loads have
    # a bounded 200,000-instruction interval. The ninth runs in real time.
    assert all(value == 3 for value in high[:8])
    assert all(49995 <= count <= 50005 for count in counts[:8])
    assert counts[8] > 0


def exercise_mac99(qemu, support):
    from qtest_osx_sleep import Probe, begin_cpu
    q = Probe(qemu, support, False, cpu='7400', via='cuda',
              extra_args=['-qtest-log', '/dev/null'])
    try:
        for attempt in range(2):
            if attempt:
                q.execute('stop')
                q.execute('system_reset')
                q.cfg(q.slot, 0x10, 0x80000000)
                q.cfg(q.slot, 4, 2)
            rsp = begin_cpu(q)
            try:
                rsp.stop()
                code = timer_program(q.base >> 16)
                q.wr(0x1100, struct.pack('>' + 'I' * len(code), *code))
                q.wr(0x1000, bytes(76))
                assert rsp.send('P40=00001100') == 'OK'
                rsp.send('c', response=False)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    time.sleep(.05)
                    words = struct.unpack('>19I', q.rd(0x1000, 76))
                    if words[-1] == 1:
                        break
                else:
                    raise AssertionError(words)
                check_counts(words)
            finally:
                rsp.s.close()
    finally:
        q.close()


def exercise(qmp):
    def execute(command, **args):
        qmp.write((json.dumps({'execute': command, 'arguments': args}) + '\n').encode())
        while True:
            reply = json.loads(qmp.readline())
            if 'return' in reply:
                return reply['return']
            if 'error' in reply:
                raise RuntimeError(reply)

    greeting = json.loads(qmp.readline())
    assert 'QMP' in greeting
    execute('qmp_capabilities')
    for attempt in range(2):
        if attempt:
            execute('stop')
            execute('system_reset')
        execute('cont')
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            time.sleep(.05)
            ram = execute('human-monitor-command', **{'command-line': 'xp /19wx 0x1000'})
            words = [int(w, 16) for w in re.findall(r'0x[0-9a-f]+', ram)]
            if words[-1] == attempt + 1:
                break
        else:
            raise AssertionError(ram)
        check_counts(words)
    execute('quit')


@contextmanager
def machine(qemu, write_rom, support=None):
    with tempfile.TemporaryDirectory() as folder:
        rom = Path(folder) / 'probe.bin'
        write_rom(rom)
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(10)
            proc = subprocess.Popen([
                qemu, *(['-L', support] if support else []),
                '-M', 'pmac7500,audiodev=snd', '-accel', 'tcg', '-S',
                '-nodefaults', '-display', 'none', '-audiodev', 'none,id=snd',
                '-bios', str(rom), '-chardev', f'socket,id=control,fd={server.fileno()}',
                '-mon', 'chardev=control,mode=control',
            ], pass_fds=(server.fileno(),))
            try:
                server.close()
                with client.makefile('rwb', buffering=0) as qmp:
                    yield qmp
                status = proc.wait(timeout=5)
                assert status == 0
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', help='also check Mac99 with this QEMU firmware directory')
    args = parser.parse_args()
    if args.support:
        exercise_mac99(args.qemu, args.support)
    with machine(args.qemu, firmware, args.support) as qmp:
        exercise(qmp)


if __name__ == '__main__':
    main()
