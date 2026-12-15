#!/usr/bin/env python3
"""Exercise opt-in UniNorth AGP DMA through the R100 command processor.

No guest driver is involved. These checks prove capabilities, page-table
translation, cross-page reads, write-back, live PTE replacement and invalid
page rejection. They do not prove OS X driver attachment or acceleration.
"""
import argparse
import struct
from qtest_r100 import QTest, CFG_ADDR, CFG_DATA, cfg_r, cfg_w, reg_r, reg_w


def bridge_write(q, reg, value):
    q.wr32le(CFG_ADDR, 0x80000000 | (11 << 11) | reg)
    q.wr32le(CFG_DATA, value)


def bridge_read(q, reg):
    q.wr32le(CFG_ADDR, 0x80000000 | (11 << 11) | reg)
    return q.rd32le(CFG_DATA)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True)
    parser.add_argument("--support", required=True)
    args = parser.parse_args()
    q = QTest(args.qemu, ["-L", args.support, "-global",
                          "uni-north-pci-pcihost.x-agp-compat=on"],
              dev_extra=",x-agp=on")
    try:
        assert cfg_r(q, 0x34) & 255 == 0x80
        assert bridge_read(q, 0x34) & 255 == 0x80
        assert cfg_r(q, 0x80) & 0xffffff == 0x200002
        assert bridge_read(q, 0x80) & 0xffffff == 0x200002
        cfg_w(q, 0x88, 0x1f000302)
        bridge_write(q, 0x88, 0x1f000302)
        assert cfg_r(q, 0x88) == bridge_read(q, 0x88) == 0x1f000302
        print("PASS AGP master/target capabilities and writable command")

        cfg_w(q, 0x10, 0x84000000)
        cfg_w(q, 0x18, 0x88000000)
        cfg_w(q, 0x04, 7)
        reg_w(q, 0x148, 0x01ff0000)   # MC VRAM 0..32 MiB
        reg_w(q, 0x14c, 0x41ff4000)   # MC AGP 0x40000000..0x41ffffff
        reg_w(q, 0x170, 0x40000000)   # PCI bus aperture
        table, aperture = 0x01000000, 0x40000000
        pages = [0x01100000, 0x01200000, 0x01300000]
        q.write(table, b"".join(struct.pack("<I", p | 1) for p in pages))
        bridge_write(q, 0x8c, table | 8)  # 8 * 4 MiB, little-endian PTEs
        bridge_write(q, 0x90, aperture)
        bridge_write(q, 0x94, 0x100)
        ring = [0x15e0 >> 2, 0x12345678, 0x15e4 >> 2, 0xcafebabe]
        q.write(pages[0] + 4092, struct.pack(">I", ring[0]))
        q.write(pages[1], b"".join(struct.pack(">I", x) for x in ring[1:]))
        reg_w(q, 0x740, 4 << 28)
        reg_w(q, 0x700, aperture + 4092)
        reg_w(q, 0x704, 8 | (2 << 16))
        reg_w(q, 0x70c, aperture + 8192)
        reg_w(q, 0x770, 3)
        reg_w(q, 0x774, aperture + 8192 + 256)
        reg_w(q, 0x714, len(ring))
        assert reg_r(q, 0x710) == len(ring)
        assert reg_r(q, 0x15e0) == ring[1]
        assert reg_r(q, 0x15e4) == ring[3]
        assert struct.unpack("<I", q.read(pages[2], 4))[0] == len(ring)
        assert q.read(pages[2] + 256, 8) == struct.pack("<II", ring[1], ring[3])
        print("PASS cross-page bus-master ring fetch and translated write-back")

        replacement = 0x01400000
        q.write(table + 8, struct.pack("<I", replacement | 1))
        reg_w(q, 0x15e0, 0x87654321)
        assert q.read(replacement + 256, 4) == struct.pack("<I", 0x87654321)
        assert q.read(pages[2] + 256, 4) == struct.pack("<I", ring[1])
        print("PASS live PTE replacement without stale translation")

        q.write(table + 8, bytes(4))
        reg_w(q, 0x15e0, 0xdeadbeef)
        assert q.read(replacement + 256, 4) == struct.pack("<I", 0x87654321)
        assert q.read(pages[2] + 256, 4) == struct.pack("<I", ring[1])
        print("PASS invalid PTE rejects DMA without writing either prior page")
        bridge_write(q, 0x94, 0)
        reg_w(q, 0x148, 0x81ff8000)  # RAM identity address is outside MC VRAM
        reg_w(q, 0x774, pages[2] + 256)
        reg_w(q, 0x15e0, 0x11223344)
        assert q.read(pages[2] + 256, 4) == struct.pack("<I", 0x11223344)
        print("PASS disabled GART restores identity DMA")
        print("RESULT ok")
    finally:
        log = q.close()
        print(log[-2000:])


if __name__ == "__main__":
    main()
