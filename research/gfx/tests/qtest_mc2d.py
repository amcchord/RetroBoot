#!/usr/bin/env python3
"""Check pitched MC-memory 2D uploads and sample them through the GPU."""
import argparse
import struct
from qtest_r100 import QTest, FB_BUS, cfg_w, reg_w, reg_r, f2u
from qtest_agp import bridge_write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', required=True)
    args = parser.parse_args()
    q = QTest(args.qemu, ['-L', args.support, '-global',
                          'uni-north-pci-pcihost.x-agp-compat=on'],
              dev_extra=',x-agp=on')
    destination, result = 0x300000, 0x400000
    source, table, host_table = 0x01300000, 0x01200000, 0x01000000
    rows = [bytes.fromhex('ffff0000ff00ff00'), bytes.fromhex('ff0000ffffffffff')]
    sentinel = bytes.fromhex('a5') * 512

    def upload(mc, reverse=False, clip=False, mono=False, x=0):
        q.write(FB_BUS + destination, sentinel)
        gmc = ((6 << 8) | (15 << 4) | ((1 if mono else 3) << 12) |
               (0xcc << 16) | (2 << 24) | (1 << 28) | 3)
        reg_w(q, 0x146c, gmc)
        reg_w(q, 0x1428, (1 << 22) | (mc >> 10))
        reg_w(q, 0x142c, (4 << 22) | (destination >> 10))
        reg_w(q, 0x16ec, 1 if clip else 0)
        reg_w(q, 0x16f0, (8 << 16) | 8)
        reg_w(q, 0x16cc, 0xffffffff)
        reg_w(q, 0x15d8, 0x11223344)
        reg_w(q, 0x16c0, 0 if reverse else 3)
        reg_w(q, 0x1590, ((1 if reverse else x) << 16) | (1 if reverse else 0))
        reg_w(q, 0x1594, (1 << 16) | 1 if reverse else 0)
        reg_w(q, 0x1598, ((4 if mono else 2) << 16) | 2)
        return q.read(FB_BUS + destination, 512)

    try:
        cfg_w(q, 0x10, FB_BUS)
        cfg_w(q, 0x18, 0x88000000)
        cfg_w(q, 4, 7)
        for reg, value in {0x148: 0x01ff0000, 0x14c: 0x17ff1000,
                           0x170: 0, 0xb00: 0}.items():
            reg_w(q, reg, value)
        q.write(source, rows[0])
        q.write(source + 64, rows[1])
        q.write(table, struct.pack('<I', source))
        for reg, value in {0x1d8: table, 0x1dc: 0x02000000,
                           0x1e0: 0x02001fff, 0x1d0: 1}.items():
            reg_w(q, reg, value)
        q.write(host_table + 4, struct.pack('<I', source | 1))
        bridge_write(q, 0x8c, host_table | 32)
        bridge_write(q, 0x90, 0)
        bridge_write(q, 0x94, 0x100)
        for mc, name in ((0x02000000, 'AIC'), (0x10001000, 'AGP')):
            for reverse in (False, True):
                data = upload(mc, reverse=reverse)
                assert data[:8] == rows[0] and data[256:264] == rows[1], (name, reverse, data[:16].hex())
                assert data[8:256] == sentinel[8:256]
            data = upload(mc, clip=True)
            assert data[:4] == sentinel[:4] and data[4:8] == rows[0][4:8]
            assert data[256:260] == sentinel[:4] and data[260:264] == rows[1][4:8]
            print('PASS', name, 'pitched 2D upload, reverse traversal and clipping')

        upload(0x02000000)
        # Independently sample all four uploaded texels through host GL.
        registers = {
            0x1c40: result, 0x1c48: 16 | (2 << 18), 0x1c44: 15 | (15 << 16),
            0x26c0: 0, 0x1c3c: 6 << 10, 0x1c4c: (2 << 8) | (3 << 1) | (3 << 3),
            0x2140: 1 << 8, 0x1c50: 0, 0x1d84: 0xffffffff,
            0x1c58: 6 | (1 << 7) | (2 << 26), 0x1d04: 1 | (1 << 16),
            0x1d08: 224, 0x1c5c: destination,
            0x1c54: (2 << 23) | (2 << 27), 0x1c60: 10 << 10,
            0x1c64: 5 << 8, 0x1c38: (1 << 4) | (1 << 12),
        }
        for reg, value in registers.items():
            reg_w(q, reg, value)
        vertices = []
        for x, y, s, t in ((0., 0., 0., 0.), (16., 0., 1., 0.), (16., 16., 1., 1.)):
            vertices += [f2u(v) for v in (x, y, .5, s, t)]
        packet = [0xc0002900 | ((len(vertices) + 1) << 16),
                  (1 << 31) | (1 << 7), 8 | (3 << 4) | (3 << 16)] + vertices
        for i, value in enumerate(packet):
            reg_w(q, 0x1000 + 4 * i, value)
        reg_r(q, 0xe40)
        for x, y, expected in ((4, 4, rows[0][:4]), (12, 4, rows[0][4:]),
                                (4, 12, rows[1][:4]), (12, 12, rows[1][4:])):
            observed = q.read(FB_BUS + result + (y * 16 + x) * 4, 4)
            assert observed == expected, (x, y, observed.hex(), expected.hex())
        print('PASS uploaded texture has four correct GPU sample pixels')

        reg_w(q, 0x1c38, 0)
        q.write(source, b'\xaa')
        q.write(source + 64, b'\x55')
        data = upload(0x02000000, mono=True, x=3)
        # The PPC framebuffer CPU view stores register colors big-endian.
        fg, bg = bytes.fromhex('11223344'), sentinel[:4]
        assert data[:16] == bg + fg + bg + fg, data[:16].hex()
        assert data[256:272] == fg + bg + fg + bg, data[256:272].hex()
        print('PASS MC mono source preserves bit offset, pitch and background')

        for mc in (0x02000000, 0x10001000):
            cfg_w(q, 4, 3)
            assert upload(mc) == sentinel
            cfg_w(q, 4, 7)
        print('PASS disabled bus mastering preserves destination')
        q.write(host_table + 4, bytes(4))
        assert upload(0x10001000) == sentinel
        q.write(table, struct.pack('<I', 0xf0000000))
        assert upload(0x02000000) == sentinel
        print('PASS invalid AGP/AIC mapping preserves destination')

        # The first staged row succeeds; the second unmapped page must cause
        # the entire operation to preserve its destination.
        q.write(table, struct.pack('<II', source, 0xf0000000))
        q.write(FB_BUS + destination, sentinel)
        upload(0x02000000)
        q.write(FB_BUS + destination, sentinel)
        reg_w(q, 0x1428, (64 << 22) | (0x02000000 >> 10))
        reg_w(q, 0x1598, (2 << 16) | 2)
        assert q.read(FB_BUS + destination, 512) == sentinel
        assert upload(0x02000000, x=20) == sentinel
        print('PASS late DMA failure and invalid row span preserve destination')
        print('RESULT ok')
    finally:
        print(q.close()[-1500:])


if __name__ == '__main__':
    main()
