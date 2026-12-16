#!/usr/bin/env python3
"""Exercise the OS X R100 2D engine against independent byte snapshots."""
import argparse
import random
import statistics
import struct
import time

from qtest_r100 import FB_BUS, MMIO_BUS, QTest, cfg_w, reg_w


def exercise(q, src, dst, sp, dp, *, reverse=False, clip=False, bpp=4):
    # Pitch units are 64 bytes. Offsets are 1 KiB units. Give each
    # row distinct bytes, including the padding outside the scissor.
    width, height = 12, 12
    base = 0x300000
    initial = random.Random(957).randbytes(8192)
    q.write(FB_BUS + base, initial)
    datatype = {1: 2, 2: 4, 4: 6}[bpp]
    gmc = ((datatype << 8) | (15 << 4) | (3 << 12) |
           (0xcc << 16) | (2 << 24) | (1 << 28) | 3)
    x, y = (width - 1, height - 1) if reverse else (0, 0)
    left, top = (2, 1) if clip else (0, 0)
    for reg, value in (
        (0x146c, gmc),
        (0x1428, (sp << 22) | ((base + src) >> 10)),
        (0x142c, (dp << 22) | ((base + dst) >> 10)),
        (0x16ec, (top << 16) | left),
        (0x16f0, (height << 16) | width),
        (0x16cc, 0xffffffff),
        (0x16c0, 0 if reverse else 3),
        (0x1590, (x << 16) | y),
        (0x1594, (x << 16) | y),
        (0x1598, (width << 16) | height),
    ):
        reg_w(q, reg, value)
    expected = bytearray(initial)
    for row in range(top, height):
        s = src + row * sp * 64 + left * bpp
        d = dst + row * dp * 64 + left * bpp
        size = (width - left) * bpp
        expected[d:d + size] = initial[s:s + size]
    actual = q.read(FB_BUS + base, len(expected))
    assert actual == expected, (src, dst, sp, dp, reverse, clip, bpp,
                                next(i for i, (a, b) in enumerate(zip(actual, expected)) if a != b))


def host_upload(q):
    # Cross the 32-row HOST_DATA band boundary with a scissor on both axes.
    base = 0x300000
    width, height = 8, 35
    pixels = random.Random(439).randbytes(width * height * 4)
    expected = bytearray(b'\x5a' * (64 * height))
    q.write(FB_BUS + base, bytes(expected))
    gmc = ((6 << 8) | (15 << 4) | (3 << 12) |
           (0xcc << 16) | (3 << 24) | (1 << 28) | 3)
    for reg, value in (
        (0x146c, gmc), (0x142c, (1 << 22) | (base >> 10)),
        (0x16ec, (3 << 16) | 2), (0x16f0, (height << 16) | width),
        (0x16cc, 0xffffffff), (0x16c0, 3), (0x1594, 0),
        (0x1598, (width << 16) | height),
    ):
        reg_w(q, reg, value)
    for (word,) in struct.iter_unpack('<I', pixels):
        reg_w(q, 0x17c0, word)
    for y in range(3, height):
        expected[y * 64 + 8:y * 64 + 32] = pixels[y * 32 + 8:y * 32 + 32]
    assert q.read(FB_BUS + base, len(expected)) == expected, 'clipped HOST_DATA upload'


def benchmark(q):
    # Stage 1024 x 768 x 32 bits through the aperture, one page per row.
    table, ram, mc = 0x1200000, 0x1300000, 0x02000000
    pages = 768
    q.write(table, b''.join(struct.pack('<I', ram + i * 4096) for i in range(pages)))
    q.write(ram, bytes(range(256)) * 16)
    q.write(ram + (pages - 1) * 4096, b'LAST')
    gmc = ((6 << 8) | (15 << 4) | (3 << 12) |
           (0xcc << 16) | (2 << 24) | (1 << 28) | 3)
    for reg, value in (
        (0x1d8, table), (0x1dc, mc), (0x1e0, mc + pages * 4096 - 1),
        (0x1d0, 1), (0x146c, gmc), (0x1428, (64 << 22) | (mc >> 10)),
        (0x142c, 64 << 22), (0x16ec, 0), (0x16f0, (768 << 16) | 1024),
        (0x16cc, 0xffffffff), (0x16c0, 3), (0x1590, 0), (0x1594, 0),
    ):
        reg_w(q, reg, value)
    for _ in range(4):
        reg_w(q, 0x1598, (1024 << 16) | 768)
    assert q.read(FB_BUS, 4096) == bytes(range(256)) * 16
    assert q.read(FB_BUS + (pages - 1) * 4096, 4) == b'LAST'
    samples = []
    for _ in range(64):
        start = time.perf_counter()
        reg_w(q, 0x1598, (1024 << 16) | 768)
        samples.append((time.perf_counter() - start) * 1000)
    print(f'R100 staged upload 64 samples, median {statistics.median(samples):.3f} ms, '
          f'p95 {sorted(samples)[60]:.3f} ms')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', required=True)
    parser.add_argument('--benchmark', action='store_true',
                        help='time staged uploads only, including on pre-fix builds')
    args = parser.parse_args()
    options = ',x-coherent-vram=on'
    if args.benchmark:
        options += ',x-depth-memory=on,x-selective-2d-sync=on,x-selective-2d-ram=on'
    q = QTest(args.qemu, ['-L', args.support], dev_extra=options)
    try:
        cfg_w(q, 0x10, FB_BUS)
        cfg_w(q, 0x18, MMIO_BUS)
        cfg_w(q, 4, 7)
        reg_w(q, 0x148, 0x01ff0000)
        if args.benchmark:
            benchmark(q)
            return
        host_upload(q)
        for bpp in (4, 2, 1):
            for clip in (False, True):
                exercise(q, 0, 1024, 4, 4, reverse=True, clip=clip, bpp=bpp)
                exercise(q, 1024, 0, 4, 4, clip=clip, bpp=bpp)
                exercise(q, 0, 1024, 4, 2, clip=clip, bpp=bpp)
                exercise(q, 0, 4096, 4, 4, clip=clip, bpp=bpp)
        print('PASS R100 HOST_DATA, copy aliases, unequal pitches, clipping and padding')
    finally:
        q.close()


if __name__ == '__main__':
    main()
