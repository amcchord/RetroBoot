#!/usr/bin/env python3
"""Test the optional x86 Radeon port without firmware, a disk or a guest OS."""
import argparse
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory

from qtest_radeon_texture_eviction import QMP, RadeonCard


class PCRadeon(RadeonCard):
    BAR0 = 0x80000000
    BAR2 = 0x90000000

    def __init__(self, qemu, support, directory, model, accel="tcg"):
        endpoint = str(directory / 'qtest')
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(endpoint)
            listener.listen(1)
            listener.settimeout(10)
            self.qmp = QMP([
                str(qemu), '-M', 'pc', '-accel', accel, '-S', '-nodefaults',
                '-L', str(support), '-display', 'none', '-vga', 'none',
                '-device', f'ati-vga,model={model},id=ati0,romfile=,vgamem_mb=32,addr=2',
                '-device', 'voodoo2,addr=3,gl=off', '-qmp', 'stdio',
                '-qtest', 'unix:' + endpoint, '-qtest-log', os.devnull,
            ])
            try:
                self.sock, _ = listener.accept()
                self.sock.settimeout(10)
                self.stream = self.sock.makefile('rwb', buffering=0)
            except Exception:
                self.qmp.close()
                raise

    def command(self, cmd):
        self.stream.write((cmd + '\n').encode())
        reply = self.stream.readline().strip().split()
        if not reply or reply[0] != b'OK':
            raise RuntimeError((cmd, reply))
        return int(reply[1], 0) if len(reply) > 1 else None

    def config(self, reg, val):
        self.command(f'outl 0xcf8 {0x80001000 | reg:#x}')
        self.command(f'outl 0xcfc {val:#x}')

    def pci_id(self, slot):
        self.command(f'outl 0xcf8 {0x80000000 | (slot << 11):#x}')
        return self.command('inl 0xcfc')

    def close(self):
        self.stream.close()
        self.sock.close()
        return self.qmp.close()


def check_pll(qemu, support):
    """Advance virtual time explicitly through a PC BIOS-style delay."""
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100', accel='qtest')
        try:
            card.init_card()
            card.reg(8, 0x93)  # PLL_TEST_CNTL with writes enabled
            card.reg(12, 0x123456)
            assert card.rreg(12) == 0x123456
            card.command('clock_step 1000')
            assert card.rreg(12) == (27 << 24) | 0x123456
            card.command(f'writeb {card.BAR2 + 15:#x} 0')
            assert card.rreg(12) == 0x123456
            card.command('clock_step 5000')
            assert card.command(f'readb {card.BAR2 + 15:#x}') == 135
            card.command('clock_step 1000000')
            assert card.rreg(12) == 0xff123456
            card.reg(8, 0x13)
            card.reg(12, 0)
            assert card.rreg(12) == 0xff123456
        finally:
            card.close()


def check_draw_batches(card):
    # Alternate textures across many small draws, crossing the batch and
    # shader specialization thresholds. Order must survive the transitions.
    before = card.stats()['draws3d']
    for n in range(10):
        commands = []
        for i in range(33):
            index = (n + i) & 1
            commands += card.pkt0(0x1c5c, [card.tex_mc(index)])
            commands += card.pkt3_draw_immd(1 << 7, 4 + i % 3, card.TRI_1TEX)
        card.exec_ib(commands)
        assert card.sync_and_sample() == (0xff22cc55, 0xffcc4422)[n & 1]
    assert card.stats()['draws3d'] == before + 330
    card.draw_one(1, sync=False)
    card.set_tex_argb(1, 0xff34789a)
    assert card.draw_one(1) == 0xff34789a


def check_2d(card):
    # Use a nonzero surface offset and inspect the untouched guard pixels too.
    address = 0x40000
    pitch = 256
    pitch_offset = (pitch // 64 << 22) | (address >> 10)
    card.write(card.BAR0 + address, bytes(pitch * 16))
    card.reg(0x16e8, (16 << 16) | 64)       # DEFAULT_SC_BOTTOM_RIGHT
    card.reg(0x16c0, 3)                     # DP_CNTL, left to right, top to bottom
    card.reg(0x16cc, 0xffffffff)            # DP_WRITE_MASK
    card.reg(0x142c, pitch_offset)
    card.reg(0x1428, pitch_offset)
    common = 0x70000003 | (6 << 8) | 0x3000  # explicit pitches, ARGB8888, color
    card.reg(0x146c, common | 0xf00000 | 0xd0)  # PATCOPY, solid brush
    card.reg(0x147c, 0xff123456)
    card.reg(0x1438, (2 << 16) | 5)
    card.reg(0x143c, (4 << 16) | 11)
    card.reg(0x146c, common | 0x02000000 | 0xcc0000)  # SRCCOPY from memory
    card.reg(0x1434, (2 << 16) | 5)
    card.reg(0x1438, (9 << 16) | 30)
    card.reg(0x143c, (4 << 16) | 11)
    expected = bytearray(pitch * 16)
    for x, y in [(5, 2), (30, 9)]:
        for row in range(y, y + 4):
            start = row * pitch + x * 4
            expected[start:start + 44] = struct.pack('<I', 0xff123456) * 11
    assert card.read(card.BAR0 + address, len(expected)) == expected, card.stats_raw()


def packet(card, op, words):
    card.exec_ib([0xc0000000 | ((len(words) - 1) << 16) | (op << 8), *words])


def check_glyphs_and_spans(card):
    # Independent, synthetic 5x7 bitmaps, non-byte-aligned rows, signed
    # pen motion, transparent background and a crop through the last glyph.
    offset = 0x40000
    surface = (4 << 22) | (offset >> 10)
    expected = bytearray(b'\x23' * (256 * 16))
    card.write(card.BAR0 + offset, expected)
    color = 0xff5555ee
    glyph = ['10001', '01010', '11011', '11111', '10001', '01110', '10000']
    bits = int(''.join(glyph) + '0' * 29, 2).to_bytes(8, 'big')
    bitmap = struct.unpack('<II', bits)
    words = [0x73cc16fa, surface, (2 << 16) | 5, (10 << 16) | 22,
             color, (10 << 16) | 2]
    for x, dx in [(3, 1), (19, 16), (12, -7)]:
        words.extend([0x07050700 | (dx & 0xff), *bitmap])
        for y, row in enumerate(glyph, 3):
            for px, bit in enumerate(row, x):
                if bit == '1' and 5 <= px < 22:
                    struct.pack_into('<I', expected, y * 256 + px * 4, color)
    packet(card, 0x93, words)
    assert card.read(card.BAR0 + offset, len(expected)) == expected
    # One incomplete glyph, lacking the second dword, must not draw.
    packet(card, 0x93, words[:5] + [0x07050706, 0xffffffff])
    assert card.read(card.BAR0 + offset, len(expected)) == expected

    paint = 0xff40ac01
    packet(card, 0x98, [0x72f036da, surface, 0, 0x00100040, paint,
                       1, 3, 0x0001000c, 0x000b0004, 0x00210016, 0x00400038])
    for left, right in [(4, 11), (22, 33), (56, 64)]:
        for x in range(left, right):
            struct.pack_into('<I', expected, 12 * 256 + x * 4, paint)
    assert card.read(card.BAR0 + offset, len(expected)) == expected


def check_gart(card):
    # Split a visible row across two non-contiguous physical pages.
    aperture = 0x40000000
    pte = 0x200000
    pages = (0x302000, 0x300000)
    card.write(pte, struct.pack('<II', *pages))
    card.reg(0x1d8, pte)
    card.reg(0x1dc, aperture)
    card.reg(0x1e0, aperture + 8191)
    card.reg(0x1d0, 3)
    source = 0x40000
    dest = 0x50000
    packed = lambda addr: (5 << 22) | (addr >> 10)
    pattern = bytes((x * 17 + x // 320) & 255 for x in range(320 * 16))
    blank = bytes([0x33]) * 8192
    card.write(card.BAR0 + source, pattern)
    card.write(card.BAR0 + dest, blank)
    for p in pages:
        card.write(p, blank[:4096])

    def copy(src, dst):
        packet(card, 0x92, [0x72cc36ff, packed(src), packed(dst), 0x00100050,
                            0x00010003, 0x0010004f, 0, 0, 0x00500010])

    expected = bytearray(blank)
    for y in range(1, 16):
        start = y * 320 + 12
        expected[start:start + 304] = pattern[start:start + 304]
    copy(source, aperture)
    assert b''.join(card.read(p, 4096) for p in pages) == expected
    copy(aperture, dest)
    assert card.read(card.BAR0 + dest, 8192) == expected
    # A transfer extending past the aperture must not write even its
    # in-bounds prefix. Reading with translation disabled also does nothing.
    card.reg(0x1e0, aperture + 4095)
    card.write(card.BAR0 + dest, blank)
    copy(aperture, dest)
    assert card.read(card.BAR0 + dest, 8192) == blank
    card.reg(0x1e0, aperture + 8191)
    card.reg(0x1d0, 0)
    copy(aperture, dest)
    assert card.read(card.BAR0 + dest, 8192) == blank


def check_compressed(card):
    # Sample texel (2,2), index 10 in a single 4x4 block. Keep the other
    # selectors at zero to distinguish bit order and a stale cache entry.
    def sample(fmt, data, expected, size=2):
        card.reg(0x1c58, 0x40 | fmt | size << 8 | size << 12)
        card.write(card.BAR0 + card.tex_mc(8), data.ljust(32, b'\0'))
        pixel = card.draw_one(8)
        assert pixel == expected, (fmt, hex(pixel), hex(expected))

    def colors(a, b, index):
        return struct.pack('<HHI', a, b, index << 20)

    red, blue = 0xf800, 0x001f
    sample(12, colors(red, blue, 1), 0xff0000ff)
    sample(12, colors(red, blue, 2), 0xffaa0055)
    sample(12, colors(red, blue, 3), 0xff5500aa)
    sample(12, colors(blue, red, 2), 0xff7f007f)
    sample(12, colors(blue, red, 3), 0x00000000)
    # The two smallest mip dimensions still require one encoded block.
    for size in (0, 1):
        sample(12, colors(red, blue, 0), 0xffff0000, size)
    sample(14, (11 << 40).to_bytes(8, 'little') + colors(blue, red, 3), 0xbbaa0055)
    for a, b, index, value in [(210, 0, 2, 180), (0, 200, 2, 40),
                               (0, 200, 6, 0), (0, 200, 7, 255)]:
        alpha = bytes((a, b)) + (index << 30).to_bytes(6, 'little')
        sample(15, alpha + colors(red, blue, 0), (value << 24) | 0xff0000)
    card.set_single_tex_mode()


def check_raw_tiles(card):
    # Two 256-byte by 8-row tiles. Draw into the left one only.
    start = 0x60000
    addr = card.BAR0 + start
    card.write(addr, bytes(4096))
    card.reg(0x1c40, start)
    card.reg(0x1c48, 128 | 1 << 16)
    card.reg(0x1c44, 7 << 16 | 127)
    card.draw_one(0, sync=False)
    packet(card, 0x26, [0x11111111])
    assert card.rword(addr + 256) == 0xff22cc55
    assert card.rword(addr + 2048) == 0
    # An unaligned access through the raw aperture spans two tiles.
    card.write(addr + 2046, b'abcd')
    assert card.read(addr + 2046, 4) == b'abcd'
    # A surface descriptor covering the buffer exposes linear rows.
    card.reg(0xb04, start)
    card.reg(0xb08, start + 4095)
    card.reg(0xb0c, 32)
    assert card.read(addr + 256, 2) == b'cd'
    assert card.read(addr + 7 * 512 + 254, 2) == b'ab'
    assert card.rword(addr + 2048) == 0xff22cc55


def check_indexed(card):
    # Two five-pixel rows, little-endian indices, padding and clipping.
    start = 0x68000
    addr = card.BAR0 + start
    colors = [(v << 16) | ((v ^ 0xaa) << 8) | (255 - v) for v in range(256)]
    card.write(addr, bytes([0x77]) * 128)
    packet(card, 0x2c, [2, *colors])
    packet(card, 0x2c, [2, 0])  # short upload leaves the table intact
    params = [0x7ccc16fa, (1 << 22) | (start >> 10), 1, 0x20005, 0, 0, 0, 0x20005]
    data = [0x04030201, 0xffffff05, 0x00ff4080, 0x76543204]
    packet(card, 0x94, [*params, 3, *data[:3]])
    assert card.read(addr, 128) == bytes([0x77]) * 128
    packet(card, 0x94, [*params, 4, *data])
    expected = bytearray([0x77]) * 128
    for off, indices in [(4, [2, 3, 4, 5]), (68, [64, 255, 0, 4])]:
        struct.pack_into('<4I', expected, off, *(colors[i] for i in indices))
    assert card.read(addr, 128) == expected


def exercise(qemu, support, model):
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), model)
        try:
            assert card.pci_id(2) == {'rv100': 0x51591002, 'r100': 0x51441002}[model]
            assert card.pci_id(3) == 0x0002121a
            card.init_card()
            check_2d(card)
            stats = card.stats()
            assert stats['ops2d'] == 2 and stats['pixels2d'] == 88, stats
            assert stats['gl'] == 'on', stats
            for i, color in enumerate((0xff22cc55, 0xffcc4422)):
                card.set_tex_argb(i, color)
                pixel = card.draw_one(i)
                assert pixel == color, (hex(pixel), hex(color), card.stats_raw())
            stats = card.stats()
            assert stats['draws3d'] == 2 and stats['ib_dw'] > 0, stats
            for status, depth in ((0x790, 2), (0x7b0, 8)):
                assert card.rreg(status) & 31 == depth
            # Read through BAR0 immediately after WAIT_FOR_IDLE, without
            # the RBBM_STATUS read normally done by sync_and_sample().
            card.draw_one(0, sync=False)
            packet(card, 0x26, [0x11111111])
            screen = card.BAR0 + card.FB_MC
            assert card.rword(screen + (8 * 64 + 8) * 4) == 0xff22cc55
            check_compressed(card)
            check_glyphs_and_spans(card)
            check_gart(card)
            check_indexed(card)
            # The ICD uses 0x25 for immediate draws. Verify that a preceding
            # palette load cannot affect dispatch or alter the texture.
            commands = card.pkt3_draw_immd(1 << 7, 4, card.TRI_1TEX)
            commands[0] = (commands[0] & ~0xff00) | 0x2500
            card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(1)]) + commands)
            assert card.sync_and_sample() == 0xffcc4422
            check_draw_batches(card)
            if model == 'rv100':
                check_raw_tiles(card)
            print(model, card.stats_raw())
        finally:
            card.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True, type=Path)
    parser.add_argument('--support', required=True, type=Path)
    args = parser.parse_args()
    check_pll(args.qemu, args.support)
    for variant in ('rv100', 'r100'):
        exercise(args.qemu, args.support, variant)
