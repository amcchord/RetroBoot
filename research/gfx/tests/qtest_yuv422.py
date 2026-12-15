#!/usr/bin/env python3
"""Independent packed-YUV controls through the actual R100 texture pipeline.

R100's VYUY422 is a little-endian YUY2 word; YVYU422 is UYVY. The Xorg R100
textured-video driver independently maps those FourCCs to these register modes.
Reference colors use floating-point studio-range BT.601, not the decoder's
integer coefficients. No guest software or video fixture is included.
"""
import argparse
import hashlib
import json
from pathlib import Path

from qtest_r100 import QTest, cfg_w, reg_w, FB_BUS, MMIO_BUS
from qtest_texture_edges import sample


ROWS = (
    ((30, 218, 128, 128), (81, 145, 90, 240)),
    ((16, 235, 240, 90), (100, 150, 220, 17)),
)


def reference(y, u, v):
    y = 255.0 / 219.0 * (y - 16)
    u, v = u - 128, v - 128
    rgb = (y + 1.596026786 * v,
           y - .391762290 * u - .812967647 * v,
           y + 2.017232143 * u)
    return tuple(max(0, min(255, round(c))) for c in rgb) + (255,)


def permute(logical, endian, aperture):
    # R100 endian selector: no swap, bytes in 16-bit words, full 32-bit
    # reversal, and exchange of 16-bit halves. These are independent bus
    # permutations; texture addressing and the decoder are exercised normally.
    permutation = ((0, 1, 2, 3), (1, 0, 3, 2),
                   (3, 2, 1, 0), (2, 3, 0, 1))[endian]
    result = bytearray(len(logical))
    for start in range(0, len(logical), 4):
        for i, target in enumerate(permutation):
            result[start + (target ^ aperture)] = logical[start + i]
    return bytes(result)


def texture(fmt, endian, native_view=False):
    result = bytearray()
    for row in ROWS:
        logical = bytearray()
        for y0, y1, u, v in row:
            logical.extend((y0, u, y1, v) if fmt == 10 else (u, y0, v, y1))
        logical.extend([0xda] * (32 - len(logical)))
        # The retained native packed-YUV producer stores 16-bit component
        # pairs in the legacy CPU view. This is a separate compatibility
        # contract, not a claim that the two CPU apertures are emulated.
        result.extend(permute(logical, endian, 1 if native_view else 0))
    return bytes(result)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    ap.add_argument('--coherent', action='store_true')
    ap.add_argument('--native-view', action='store_true')
    ap.add_argument('--compat', choices=('on', 'off'))
    ap.add_argument('--json', type=Path)
    a = ap.parse_args()
    device = ',x-coherent-vram=on' if a.coherent else ''
    if a.compat:
        device += ',x-yuv16-aperture-view=' + a.compat
    q = QTest(a.qemu, ['-L', a.support], device)
    records = []
    try:
        cfg_w(q, 0x10, FB_BUS)
        cfg_w(q, 0x18, MMIO_BUS)
        cfg_w(q, 0x04, 7)
        for reg, value in {
            0x148: 0x01ff0000, 0xb00: 0x00800000 if a.native_view else 0,
            0x1c40: 0x100000, 0x1c48: 16 | (2 << 18),
            0x1c3c: 6 << 10, 0x26c0: 0,
            0x1c44: 15 | (15 << 16),
            0x1d84: 0xffffffff, 0x1c4c: (2 << 8) | 30,
            0x2140: 1 << 8, 0x1c50: 0, 0x740: 15 << 28,
            0x1c5c: 0x200000, 0x1c60: 10 << 10,
            0x1c64: 5 << 8, 0x1c38: (1 << 4) | (1 << 12),
        }.items():
            reg_w(q, reg, value)
        q.write(FB_BUS + 0x100000, bytes(16 * 16 * 4))
        for fmt in (10, 11):
            for endian in range(4):
                reg_w(q, 0x1c58, fmt | (2 << 8) | (1 << 12) | (endian << 26))
                q.write(FB_BUS + 0x200000, texture(fmt, endian, a.native_view))
                for row, pairs in enumerate(ROWS):
                    for pair, (y0, y1, u, v) in enumerate(pairs):
                        for within, y in enumerate((y0, y1)):
                            x = pair * 2 + within
                            expected = reference(y, u, v)
                            actual = sample(q, (x + .5) / 4, (row + .5) / 2,
                                            (2, 2), False)
                            records.append({
                                'kind': 'YUV',
                                'format': fmt, 'endian': endian,
                                'pixel': [x, row], 'source_yuv': [y, u, v],
                                'expected': expected, 'actual': actual,
                                'pass': all(abs(p - r) <= 2
                                            for p, r in zip(actual, expected)),
                            })
        # The optional packed-YUV conversion must not change ordinary 16-bit
        # RGB textures. Their existing global-aperture handling is retained.
        colors = ((255, 0, 0, 255), (0, 255, 0, 255),
                  (0, 0, 255, 255), (255, 255, 255, 255))
        for fmt, words in ((4, (0xf800, 0x07e0, 0x001f, 0xffff)),
                           (3, (0xfc00, 0x83e0, 0x801f, 0xffff))):
            for endian in range(4):
                logical = bytearray()
                for word in words:
                    logical.extend(word.to_bytes(2, 'little'))
                logical.extend([0xda] * 24)
                wire = permute(logical, endian, 3 if a.native_view else 0)
                reg_w(q, 0x1c58, fmt | (2 << 8) | (1 << 12) | (endian << 26))
                q.write(FB_BUS + 0x200000, wire + wire)
                for x, expected in enumerate(colors):
                    actual = sample(q, (x + .5) / 4, .25, (2, 2), False)
                    records.append({'kind': 'RGB', 'format': fmt,
                                    'endian': endian, 'pixel': [x, 0],
                                    'expected': expected, 'actual': actual,
                                    'pass': tuple(actual) == expected})
    finally:
        q.close()
    record = {
        'binary_sha256': hashlib.sha256(Path(a.qemu).read_bytes()).hexdigest(),
        'coherent': a.coherent, 'native_cpu_view': a.native_view,
        'compat': a.compat, 'cases': records,
        'failures': sum(not r['pass'] for r in records),
    }
    if a.json:
        a.json.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps({'coherent': a.coherent, 'native_cpu_view': a.native_view,
                      'compat': a.compat, 'cases': len(records),
                      'failures': record['failures']}))
    return bool(record['failures'])


if __name__ == '__main__':
    raise SystemExit(main())
