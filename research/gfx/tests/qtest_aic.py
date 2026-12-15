#!/usr/bin/env python3
"""AIC PCI page tables must not be translated again by the UniNorth AGP GART."""
import argparse
import struct
from qtest_r100 import QTest, cfg_w, reg_r, reg_w
from qtest_agp import bridge_write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', required=True)
    args = parser.parse_args()
    q = QTest(args.qemu, ['-L', args.support, '-global',
                          'uni-north-pci-pcihost.x-agp-compat=on'],
              dev_extra=',x-agp=on')
    try:
        cfg_w(q, 0x10, 0x84000000)
        cfg_w(q, 0x18, 0x88000000)
        cfg_w(q, 0x04, 7)
        reg_w(q, 0x148, 0x01ff0000)
        reg_w(q, 0x14c, 0x17ff1000)
        reg_w(q, 0x170, 0)
        host_table, aic_table, data = 0x01000000, 0x01200000, 0x01300000
        ring, decoy_table, decoy_data = 0x01400000, 0x01500000, 0x01600000
        for virtual, physical in ((0x1000, ring), (aic_table, decoy_table),
                                  (data, decoy_data)):
            q.write(host_table + (virtual >> 12) * 4,
                    struct.pack('<I', physical | 1))
        bridge_write(q, 0x8c, host_table | 32)
        bridge_write(q, 0x90, 0)
        bridge_write(q, 0x94, 0x100)
        q.write(aic_table, struct.pack('<I', data))
        q.write(decoy_table, struct.pack('<I', decoy_data))
        q.write(data + 256, bytes(4))
        q.write(decoy_data + 256, bytes.fromhex('a5a5a5a5'))
        reg_w(q, 0x1d8, aic_table)
        reg_w(q, 0x1dc, 0x02000000)
        reg_w(q, 0x1e0, 0x02000fff)
        reg_w(q, 0x1d0, 1)
        reg_w(q, 0x770, 1)
        reg_w(q, 0x774, 0x02000100)
        q.write(ring, struct.pack('>II', 0x15e0 >> 2, 0x12345678))
        reg_w(q, 0x740, 4 << 28)
        reg_w(q, 0x700, 0x10001000)
        reg_w(q, 0x704, 8 | (2 << 16) | (1 << 27))
        reg_w(q, 0x714, 2)
        assert reg_r(q, 0x15e0) == 0x12345678
        assert q.read(data + 256, 4) == struct.pack('<I', 0x12345678)
        assert q.read(decoy_data + 256, 4) == bytes.fromhex('a5a5a5a5')
        print('PASS AGP command fetch plus AIC physical completion, no second GART')

        q.write(data + 512, struct.pack('>II', 0x15e4 >> 2, 0xcafebabe))
        reg_w(q, 0x738, 0x02000200)
        reg_w(q, 0x73c, 2)
        assert reg_r(q, 0x15e4) == 0xcafebabe
        print('PASS AIC physical read with a conflicting host GART mapping')

        cfg_w(q, 0x04, 3)
        reg_w(q, 0x15e0, 0xdeadbeef)
        assert q.read(data + 256, 4) == struct.pack('<I', 0x12345678)
        cfg_w(q, 0x04, 7)
        reg_w(q, 0x15e0, 0x11223344)
        assert q.read(data + 256, 4) == struct.pack('<I', 0x11223344)
        print('PASS disabled PCI bus mastering blocks AIC DMA')

        # A real 3D target in AIC memory must land before its completion
        # marker. This covers the native driver's GPU-to-CPU readback route,
        # rather than only register writeback through the same page table.
        q.write(data, bytes.fromhex('a5') * 4096)
        reg_w(q, 0xb00, 2 << 22)  # CPU VRAM aperture flags cannot affect PCI RAM.
        for reg, value in {
            0x1c40: 0x02000000, 0x1c48: 16 | (2 << 18),
            0x1c44: 15 | (15 << 16), 0x26c0: 0,
            0x1c3c: 6 << 10, 0x1d84: 0xffffffff,
            0x1c4c: (2 << 8) | (3 << 1) | (3 << 3),
            0x1c50: 0, 0x1c38: 0, 0x2140: 1 << 8,
        }.items():
            reg_w(q, reg, value)
        vertices = []
        for x, y in ((0., 0.), (16., 0.), (0., 16.)):
            vertices += [struct.unpack('<I', struct.pack('<f', v))[0]
                         for v in (x, y, .5)] + [0xffff0000]
        packet = [0xc0002900 | ((len(vertices) + 1) << 16),
                  (1 << 31) | (1 << 3), 4 | (3 << 4) | (3 << 16)] + vertices
        for i, value in enumerate(packet):
            reg_w(q, 0x1000 + 4 * i, value)
        reg_w(q, 0x774, 0x02000f00)
        reg_w(q, 0x15e0, 0xfeedface)
        assert q.read(data + 0xf00, 4) == struct.pack('<I', 0xfeedface)
        assert q.read(data + (4 * 16 + 4) * 4, 4) == bytes.fromhex('ffff0000')
        print('PASS GPU AIC render target is CPU-visible before completion')

        reg_w(q, 0x774, 0x02000100)
        q.write(data + 256, struct.pack('<I', 0x11223344))
        reg_w(q, 0x1d8, 0xf0000000)
        reg_w(q, 0x15e0, 0xabcdef01)
        assert q.read(data + 256, 4) == struct.pack('<I', 0x11223344)
        assert reg_r(q, 0x15e0) == 0xabcdef01
        print('PASS inaccessible AIC table fails without altering prior memory')
        print('RESULT ok')
    finally:
        print(q.close()[-1200:])


if __name__ == '__main__':
    main()
