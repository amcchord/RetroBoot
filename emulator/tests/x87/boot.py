#!/usr/bin/env python3
"""Boot a synthetic x87 test in two i386 system emulators and compare output.

Usage on Linux x86-64 with GNU as and ld installed:
  python3 boot.py /path/to/reference/qemu-system-i386 /path/to/candidate/qemu-system-i386
"""
from hashlib import sha256
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

COUNT = 512
RECORD = 34


def vectors():
    rng = random.Random(0x870238)
    result = bytearray(struct.pack('<5f', 1, 2, 3, 4, 5))
    special = [0, 0x80000000, 1, 0x7fffff, 0x800000, 0x7f7fffff,
               0x7f800000, 0xff800000, 0x7f800001, 0x7fc00077, 0x3f800000]
    for i in range(1, COUNT):
        if i < 64:
            vals = [rng.choice(special) for _ in range(5)]
        elif i < 256:
            vals = [rng.getrandbits(32) for _ in range(5)]
        else:
            vals = [(rng.getrandbits(32) & 0x807fffff) |
                    (rng.randint(116, 138) << 23) for _ in range(5)]
        result.extend(struct.pack('<5I', *vals))
    return result


def boot(qemu, work, firmware):
    output = work / 'output.bin'
    output.unlink(missing_ok=True)
    cmd = [qemu, '-L', firmware, '-no-user-config', '-nodefaults', '-no-reboot',
           '-machine', 'pc', '-accel', 'tcg', '-cpu', 'pentium2', '-m', '32',
           '-display', 'none', '-bios', 'guest.bin',
           '-chardev', 'file,id=debug,path=output.bin',
           '-device', 'isa-debugcon,iobase=0xe9,chardev=debug',
           '-device', 'isa-debug-exit,iobase=0xf4,iosize=4']
    process = subprocess.run(cmd, cwd=work, timeout=30)
    if process.returncode != 33:
        raise SystemExit(f'{qemu} failed to reach the debug exit')
    data = output.read_bytes()
    if len(data) != 12 * RECORD * COUNT:
        raise SystemExit(f'Unexpected debug output length {len(data)}')
    modes = set()
    for i in range(0, len(data), RECORD):
        status, single, extended, one, cw, reg, flags = struct.unpack_from(
            '<Hf10sfHIH', data, i)
        modes.add(cw & 0xf00)
        if (one != 1 or reg != 0x7cab7321 or flags & 0x8d5 != 0x44 or
                status & 0x3800):
            raise SystemExit(f'Stack or registers changed at record {i // RECORD}')
        if i % (COUNT * RECORD) == 0 and (single != 19 or
                extended != struct.pack('<QH', 19 << 59, 0x4003)):
            raise SystemExit('Incorrect first dot product')
    if len(modes) != 12:
        raise SystemExit('Missing x87 modes')
    print(qemu.name, sha256(qemu.read_bytes()).hexdigest(), 'output',
          sha256(data).hexdigest())
    return data


def main(reference, candidate):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / 'inputs.bin').write_bytes(vectors())
        source = Path(__file__).resolve().with_name('x87.S')
        subprocess.run(['as', '--32', source, '-o', 'guest.o'], cwd=work, check=True)
        subprocess.run(['ld', '-m', 'elf_i386', '-Ttext', '0', '--oformat', 'binary',
                        '-o', 'guest.bin', 'guest.o'], cwd=work, check=True)
        firmware = reference.parent.parent / 'share/qemu'
        before = boot(reference, work, firmware)
        after = boot(candidate, work, firmware)
        if before != after:
            i = next(i for i, pair in enumerate(zip(before, after))
                     if pair[0] != pair[1])
            raise SystemExit(f'Diverged in record {i // RECORD}, offset {i % RECORD}')
        print(f'{len(after) // RECORD} TCG records matched, {len(after)} bytes')


if __name__ == '__main__':
    main(*(Path(p).resolve() for p in sys.argv[1:]))
