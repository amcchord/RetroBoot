#!/usr/bin/env python3
"""Drive actual R100 I8 uploads, including padding and explicit endian modes.

The framebuffer aperture setting is independent of a byte-valued texture.
Expected byte addresses come from the documented texture endian permutations;
the test does not call the device decoder or reuse its state mapping.
"""
import argparse
import json

from qtest_r100 import QTest, cfg_w, reg_w, FB_BUS, MMIO_BUS
from qtest_texture_edges import sample, TARGET, TEX, W


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    ap.add_argument('--device-extra', default=',x-i8-byte-order=on')
    ap.add_argument('--json')
    a = ap.parse_args()
    q = QTest(a.qemu, ['-L', a.support], a.device_extra)
    results = []
    try:
        cfg_w(q, 0x10, FB_BUS)
        cfg_w(q, 0x18, MMIO_BUS)
        cfg_w(q, 0x04, 7)
        for r, v in {0x148: 0x01ff0000, 0x1c40: TARGET,
                     0x1c48: W | (2 << 18), 0x1c3c: 6 << 10,
                     0x26c0: 0, 0x1c44: (W-1) | ((W-1) << 16),
                     0x1d84: 0xffffffff, 0x1c4c: (2 << 8) | 30,
                     0x2140: 1 << 8, 0x1c50: 0, 0x740: 15 << 28,
                     0x1c60: 10 << 10, 0x1c64: 5 << 8,
                     0x1c38: (1 << 4) | (1 << 12)}.items():
            reg_w(q, r, v)
        q.write(FB_BUS + TARGET, bytes(W * W * 4))
        width, height, pitch = 150, 3, 160
        raw = bytearray([0xcc] * (pitch * height))
        for y in range(height):
            for x in range(width):
                raw[y*pitch+x] = (x*3+y*7) % 256 if x < width-2 else 0
        q.write(FB_BUS + TEX, raw)
        reg_w(q, 0x1d04, (width-1) | ((height-1) << 16))
        reg_w(q, 0x1d08, pitch-32)
        # I8 receives the same byte addresses under AP0/AP1 pixel swaps.
        # Explicit texture format and offset endian fields still compose.
        for aperture in (0, 1 << 20, 2 << 20, 1 << 22, 2 << 22):
            reg_w(q, 0xb00, aperture)
            for fmt_endian, fmt_xor in enumerate((0, 1, 3, 2)):
                reg_w(q, 0x1c58, 0xc0 | (fmt_endian << 26))
                for off_endian, off_xor in enumerate((0, 1, 3, 2)):
                    reg_w(q, 0x1c5c, TEX | off_endian)
                    for x in (0, 1, 2, 3, 72, 147, 148, 149):
                        expected = (raw[pitch + (x ^ fmt_xor ^ off_xor)],) * 4
                        actual = sample(q, (x+.5)/width, 1.5/height,
                                        (2, 2), False)
                        results.append(dict(aperture=aperture, x=x,
                            format_endian=fmt_endian, offset_endian=off_endian,
                            expected=expected, actual=actual,
                            ok=actual == expected))
        # Adjacent byte formats retain their existing aperture behavior.
        # The correction is deliberately restricted to native I8 shadows.
        for fmt in (2, 8):  # RGB332, Y8
            reg_w(q, 0x1c58, 0xc0 | fmt)
            reg_w(q, 0x1c5c, TEX)
            for aperture, xor in ((0, 0), (1 << 20, 1), (2 << 20, 3),
                                  (1 << 22, 1), (2 << 22, 3)):
                reg_w(q, 0xb00, aperture)
                for x in (0, 1, 2, 3, 72, 147, 148, 149):
                    value = raw[pitch + (x ^ xor)]
                    expected = ((value, value, value, 255) if fmt == 8 else
                        (round((value >> 5) * 255 / 7),
                         round(((value >> 2) & 7) * 255 / 7),
                         round((value & 3) * 255 / 3), 255))
                    actual = sample(q, (x+.5)/width, 1.5/height,
                                    (2, 2), False)
                    results.append(dict(guard_format=fmt, aperture=aperture,
                        x=x, expected=expected, actual=actual,
                        ok=all(abs(a-b) <= 1 for a,b in zip(actual, expected))))
        if a.json:
            with open(a.json, 'w') as f:
                json.dump(results, f, indent=2)
        passed = sum(r['ok'] for r in results)
        print('RESULT I8 byte order %d/%d pass' % (passed, len(results)))
        return passed != len(results)
    finally:
        print(q.close()[-500:])


if __name__ == '__main__':
    raise SystemExit(main())
