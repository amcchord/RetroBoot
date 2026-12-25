#!/usr/bin/env python3
"""Test the optional x86 Radeon port without firmware, a disk or a guest OS."""
import argparse
import os
import re
import sys
from pathlib import Path
import socket
import struct
import time
from tempfile import TemporaryDirectory

from qtest_radeon_texture_eviction import QMP, RadeonCard


class PCRadeon(RadeonCard):
    BAR0 = 0x80000000
    BAR2 = 0x90000000

    def __init__(self, qemu, support, directory, model, accel="tcg", display="none",
                 extra=(), vram_mb=32, env=None):
        endpoint = str(directory / 'qtest')
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(endpoint)
            listener.listen(1)
            listener.settimeout(10)
            self.qmp = QMP([
                str(qemu), '-M', 'pc', '-accel', accel, '-S', '-nodefaults',
                '-L', str(support), '-display', display, '-vga', 'none',
                '-device', f'ati-vga,model={model},id=ati0,romfile=,vgamem_mb={vram_mb},addr=2',
                '-device', 'voodoo2,addr=3,gl=off', '-qmp', 'stdio',
                '-qtest', 'unix:' + endpoint, '-qtest-log', os.devnull, *extra,
            ], env=env)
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


def check_portrait_scanline(qemu, support):
    """Both vertical fields must retain bit 11 at the start of blanking."""
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100', accel='qtest')
        try:
            card.init_card()
            # At the initial timer phase the current scanline is exactly
            # the visible height. A truncated total would wrap it early.
            for height, total in ((1920, 1976), (2048, 2108), (2560, 2635)):
                timing = ((height - 1) << 16) | (total - 1)
                card.reg(0x208, timing)
                assert card.rreg(0x208) == timing
                line = card.rreg(0x210) >> 16
                assert line == height, (height, total, line)
        finally:
            card.close()


def check_vga_handoff(card, model):
    # A Win9x VDD can switch back to VGA with port writes alone. A clock
    # change outside reset or with the extended DAC active is insufficient.
    assert card.command("inw 0x5310") == 0x5242
    baseline = card.command("inw 0x531c")
    assert baseline == 0
    mode = card.rreg(0x50)
    assert mode & (1 << 24)
    card.command('outb 0x3c4 0')
    card.command('outb 0x3c5 3')
    card.reg(0x58, 0)
    card.command('outb 0x3c2 0x63')
    assert card.rreg(0x50) == mode
    card.reg(0x58, 0x100)
    card.command('outb 0x3c5 1')
    card.command('outb 0x3c2 0x63')
    assert card.rreg(0x50) == mode
    card.reg(0x58, 0)
    card.command('outb 0x3c2 0x63')
    card.command('outb 0x3c5 3')
    expected = mode & ~(1 << 24) if model == 'rv100' else mode
    assert card.rreg(0x50) == expected
    if model == 'rv100':
        # Keep the same chain-4 window across unrelated register writes,
        # then move it between the graphics and text apertures. A change
        # of the plane mask must release the direct mapping.
        def indexed(port, index, value):
            card.command(f'outb {port:#x} {index:#x}')
            card.command(f'outb {port + 1:#x} {value:#x}')

        indexed(0x3c4, 2, 0xf)
        indexed(0x3c4, 4, 0xe)
        indexed(0x3ce, 5, 0x40)
        indexed(0x3ce, 8, 0xff)
        for base, value in ((0xa0000, 5), (0xb8000, 13), (0xb0000, 9), (0xa0000, 1)):
            indexed(0x3ce, 6, value)
            indexed(0x3c4, 0, 3)
            indexed(0x3ce, 6, value)
            card.word(base + 128, 0x22334400 | value)
            assert card.rword(card.BAR0 + 128) == 0x22334400 | value
        indexed(0x3c4, 2, 0)
        card.word(0xa0080, 0x88776655)
        assert card.rword(card.BAR0 + 128) == 0x22334401
        indexed(0x3c4, 2, 0xf)
        indexed(0x3ce, 6, 5)
    assert card.command("inw 0x531c") == baseline
    card.reg(0x50, mode)
    assert card.rreg(0x50) == mode
    expected = 1 if model == 'rv100' else 0
    assert card.command("inw 0x531c") == expected
    card.reg(0x50, mode)
    card.reg(0x224, card.SCANOUT_MC)
    assert card.command("inb 0x531c") == expected
    assert card.command("inb 0x531d") == 0
    assert card.command("inw 0x531c") == expected


def check_vesa_banks(card):
    # Both halves must agree before the A000 window changes. Compare guest
    # CPU accesses with the linear BAR and confirm the preceding bank survives.
    def bank(r, w):
        card.reg(0x3c, r)
        card.reg(0x38, w)

    card.reg(0x50, 0x03000300)
    bank(0x40000, 0x40000)
    card.word(0xa0000, 0x11223344)
    bank(0xc0008, 0xc0008)
    card.word(0xa0000, 0x55667788)
    card.word(0xa8000, 0xaabbccdd)
    assert card.rword(card.BAR0 + 0x10000) == 0x55667788
    assert card.rword(card.BAR0 + 0x18000) == 0xaabbccdd
    bank(0x40000, 0xc0008)
    assert card.rword(0xa0000) == 0x55667788
    bank(0x10041000, 0x10041000)  # outside 32 MiB
    assert card.rword(0xa0000) == 0x55667788
    bank(0x40000, 0x40000)
    assert card.rword(0xa0000) == 0x11223344


def check_blending(card):
    # D3DBLEND and GL use different codes for identical operations.
    card.reg(0x1c58, 6 | (1 << 6))  # sample stored alpha
    for alpha, inverse, multiply, zero in [(5, 6, 9, 1), (38, 39, 36, 32)]:
        card.reg(0x1c3c, 6 << 10)
        card.set_tex_argb(0, 0xffffff00)
        assert card.draw_one(0) == 0xffffff00
        card.reg(0x1c3c, (6 << 10) | 1)
        card.reg(0x1c20, alpha << 16 | inverse << 24)
        card.set_tex_argb(1, 0x000000ff)
        assert card.draw_one(1) == 0xffffff00
        card.reg(0x1c20, multiply << 16 | zero << 24)
        card.set_tex_argb(1, 0xff00ffff)
        assert card.draw_one(1) == 0xff00ff00
    card.reg(0x1c3c, 6 << 10)
    card.set_single_tex_mode()
    card.set_tex_argb(0, 0xff22cc55)


def check_rectangles(card):
    # The Win9x driver emits three consecutive corners. Exercise both
    # pixel-space and normalized texture coordinates, including the inferred
    # corner and the untouched pixels around each rectangle.
    addr = card.tex_mc(16)
    colors = (0xff221144, 0xff993311, 0xffaa6633, 0xff115588, 0xffbb4466, 0xff0088ff)
    card.write(card.BAR0 + addr, struct.pack("<3I20x3I20x", *colors))
    screen = card.BAR0 + card.FB_MC
    guard = 0xffaabbcc
    card.write(screen, struct.pack("<I", guard) * (64 * 64))
    card.reg(0x1c5c, addr)
    card.reg(0x1d04, (1 << 16) | 2)  # 3x2, 32-byte pitch
    card.reg(0x1d08, 0)
    expected = [guard] * (64 * 64)
    card.reg(0x26f0, 1 << 28)  # auxiliary scissor 0
    card.reg(0x1cd8, (16 << 16) | 23)
    card.reg(0x1cdc, (26 << 16) | 36)
    for left, width, fmt, s, t, clip in [(20, 3, 0x86, 3, 2, True),
                                         (43, 2, 0x1106, 1, 1, False)]:
        card.reg(0x1c38, 0x1012 if clip else 0x1010)
        card.reg(0x1c58, fmt)
        corners = [(left + 6 * width, 13, s, 0), (left, 13, 0, 0), (left, 29, 0, t)]
        commands = card.pkt3_draw_immd(1 << 7, 8, corners)
        commands[0] = (commands[0] & ~0xff00) | 0x2500
        card.exec_ib(commands)
        for y in range(16):
            for x in range(6 * width):
                if clip and not (23 <= left + x <= 36 and 16 <= 13 + y <= 26):
                    continue
                expected[(13 + y) * 64 + left + x] = colors[y // 8 * 3 + x // 6]
    card.sync_and_sample()
    actual = struct.unpack("<4096I", card.read(screen, 4096 * 4))
    for i, (a, b) in enumerate(zip(actual, expected)):
        assert a == b, ("RECT_LIST", i % 64, i // 64, hex(a), hex(b))
    card.reg(0x26f0, 0)
    card.set_single_tex_mode()


def check_draw_batches(card):
    # Alternate textures across many small draws, crossing the batch and
    # shader specialization thresholds. Order must survive the transitions.
    card.set_single_tex_mode()
    for slot, color in enumerate((0xff22cc55, 0xffcc4422)):
        card.set_tex_argb(slot, color)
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


def check_batch_reuse(card):
    """Exercise the last state of a batch after its storage can be reused."""
    colors = (0xff13b582, 0xffe53a77)
    card.set_single_tex_mode()
    for index, color in enumerate(colors):
        card.set_tex_argb(index, color)
        assert card.draw_one(index) == color
    card.reg(0x26f0, 1 << 28)
    card.reg(0x1c38, 0x1012)
    before = card.stats()
    # Each pixel needs its own scissor. The oversized draw goes between
    # normal batches. A readback separates passes and invalidates GL state.
    for turn in range(3):
        commands = []
        for i in range(129):
            corner = (i // 32 << 16) | (i % 32)
            commands += card.pkt0(0x1cd8, [corner, corner])
            commands += card.pkt0(0x1c5c, [card.tex_mc((turn + i) & 1)])
            vertices = card.TRI_1TEX * (130 if i == 64 else 1)
            commands += card.pkt3_draw_immd(1 << 7, 4, vertices)
        card.exec_ib(commands)
        card.sync_and_sample()
        pixels = struct.unpack('<320I', card.read(card.BAR0 + card.FB_MC, 1280))
        for i in range(129):
            pixel = pixels[i // 32 * 64 + i % 32]
            assert pixel == colors[(turn + i) & 1], (turn, i, hex(pixel))
    after = card.stats()
    assert after['draws3d'] - before['draws3d'] == 387, after
    assert after['draw_runs'] - before['draw_runs'] == 387, after
    assert after['draw_batches'] - before['draw_batches'] == 15, after
    assert after['reused_batches'] > before['reused_batches'], after
    assert after['draw_ns'] > before['draw_ns'], after
    card.reg(0x26f0, 0)
    card.set_single_tex_mode()


def check_inline_state(card, model):
    """Consecutive Windows draws, both texture units and feedback."""
    card.set_dual_tex_mode()
    for i, value in enumerate((0xff220000, 0xff001100, 0xff000033)):
        card.set_tex_argb(900 + i, value)
    card.reg(0x1c5c, card.tex_mc(900))
    card.reg(0x1c74, card.tex_mc(901))
    draw = card.pkt3_draw_immd(0x180, 4, card.TRI_2TEX)
    win = [(draw[0] & ~0xff00) | 0x2500, *draw[1:]]
    # Reuse must not span an offset change or an in-place CPU write
    # to a sibling texture on the same page between submissions.
    before = card.stats()
    card.exec_ib((win + draw) * 12)
    assert card.sync_and_sample() == 0xff221100
    card.set_tex_argb(901, 0xff004400)
    card.exec_ib((draw + win) * 12)
    assert card.sync_and_sample() == 0xff224400
    card.reg(0x26f0, 1 << 28)
    card.reg(0x1c38, 0x3032)
    card.exec_ib(card.pkt0(0x1cd8, [0, (15 << 16) | 15]) + win * 12 +
                 card.pkt0(0x1c74, [card.tex_mc(902)]) +
                 card.pkt0(0x1cd8, [16, (15 << 16) | 31]) + draw * 12)
    card.sync_and_sample()
    row = card.read(card.BAR0 + card.FB_MC + 8 * 256, 128)
    assert struct.unpack('<32I', row) == (0xff224400,) * 16 + (0xff220033,) * 16
    after = card.stats()
    assert after['draws3d'] - before['draws3d'] == 72
    reused = after['state_reuses'] - before['state_reuses']
    if model == 'rv100' and os.environ.get('RB_RADEON_REUSE_DRAWS') == '1':
        assert 60 <= reused <= 68, reused
    else:
        assert reused == 0
    # Sample the current render target. Every draw must snapshot the
    # previous result, even when all the registers stay unchanged.
    card.reg(0x26f0, 0)
    card.set_single_tex_mode()
    card.reg(0x1c58, 0x6646)
    card.reg(0x1c5c, card.FB_MC)
    tri = [(x, y, .375, .125) for x, y, *_ in card.TRI_1TEX]
    card.exec_ib(card.pkt3_draw_immd(0x80, 4, tri) * 8)
    assert card.sync_and_sample() == 0xff220033
    end = card.stats()
    assert end['state_reuses'] == after['state_reuses']
    assert end['tex_copies'] - after['tex_copies'] >= 7
    card.set_single_tex_mode()


def check_batch_state(card):
    # Prime both textures so no upload separates the following draws.
    # Change scissor, alpha threshold and texture independently.
    base, mark = 0xff22cc55, 0x8034789a
    card.reg(0x1c58, 6 | (1 << 6))
    for slot, color in enumerate((base, mark)):
        card.set_tex_argb(slot, color)
        assert card.draw_one(slot) == color
    assert card.draw_one(0) == base
    card.reg(0x26f0, 1 << 28)
    card.reg(0x1c38, 0x801012)
    commands = []
    for left, ref, tex in ((0, 64, 1), (8, 64, 1), (16, 192, 1),
                           (24, 64, 1), (24, 64, 0), (32, 64, 1)):
        commands += card.pkt0(0x1cd8, [left, (15 << 16) | (left + 7)])
        commands += card.pkt0(0x1c14, [0x400 | ref])
        commands += card.pkt0(0x1c5c, [card.tex_mc(tex)])
        commands += card.pkt3_draw_immd(1 << 7, 4, card.TRI_1TEX)
    card.exec_ib(commands)
    card.sync_and_sample()
    row = struct.unpack("<48I", card.read(card.BAR0 + card.FB_MC + 8 * 256, 192))
    for x, pixel in enumerate(row):
        assert pixel == (mark if x < 16 or 32 <= x < 40 else base), (x, hex(pixel))
    card.reg(0x26f0, 0)
    card.reg(0x1c14, 0)
    card.set_single_tex_mode()


def check_batch_bindings(card):
    """One upload, repeated bindings, sampler changes and two render targets."""
    red, blue = 0xffe01218, 0xff1432be
    tex = card.tex_mc(119)
    other = card.FB_MC + 0x8000
    card.set_single_tex_mode()
    card.write(card.BAR0 + tex, struct.pack("<II", red, blue) + bytes(24))
    # S = 1.25 samples the first texel with repeat and the last with clamp.
    # Both units can reference the same texture. Use only stage zero.
    tri = [(x, y, 1.25, .5, 1.25, .5) for x, y, *_ in card.TRI_2TEX]
    for stride in (0, 0x18):
        card.reg(0x1c58 + stride, 0x146)
        card.reg(0x1c5c + stride, tex)
    card.reg(0x26f0, 1 << 28)
    commands = []
    clamp = 2 << 23
    # Consecutive draws hit the same specialized program after warmup.
    # Using adjacent rectangles prevents the triangle runs from merging.
    for i in range(272):
        left = i % 2
        commands += card.pkt0(0x1cd8, [left, (15 << 16) | left])
        commands += card.pkt0(0x1c38, [0x1012])
        commands += card.pkt3_draw_immd(0x180, 4, tri)
    # The second unit can change sampler state on a texture that remains
    # bound on the first unit. The next single-unit draw must restore it.
    for target, x, dual, wrap0, wrap1 in (
        (card.FB_MC, 0, False, 0, 0), (card.FB_MC, 8, False, clamp, 0),
        (card.FB_MC, 16, True, 0, clamp), (card.FB_MC, 24, False, 0, 0),
        (other, 0, False, 0, 0), (other, 8, False, 0, 0),
        (card.FB_MC, 32, False, clamp, 0), (card.FB_MC, 40, False, 0, 0),
    ):
        commands += card.pkt0(0x1c40, [target])
        commands += card.pkt0(0x1cd8, [x, (15 << 16) | (x + 7)])
        commands += card.pkt0(0x1c38, [0x1032 if dual else 0x1012])
        commands += card.pkt0(0x1c54, [wrap0])
        commands += card.pkt0(0x1c6c, [wrap1])
        commands += card.pkt3_draw_immd(0x180, 4, tri)
    card.exec_ib(commands)
    card.sync_and_sample()
    for address, colors in ((card.FB_MC, (red, blue, blue, red, blue, red)),
                            (other, (red, red))):
        row = card.read(card.BAR0 + address + 8 * 256, len(colors) * 32)
        for i, expected in enumerate(colors):
            actual = struct.unpack_from("<8I", row, 32 * i)
            assert actual == (expected,) * 8, (hex(address), i, hex(actual[0]))
    card.reg(0x26f0, 0)
    card.set_single_tex_mode()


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


def check_command_queues(card):
    # Preserve partially submitted packets across queue changes. Each
    # completed command writes a marker to a separate scratch register.
    scratch = 0x15e0
    ring = 0x70000
    card.reg(0x704, (1 << 27) | 3)  # 16 dwords, no pointer writeback
    card.reg(0x700, ring)
    card.reg(0x71c, 15)
    command = card.pkt0(scratch, [0x1234])
    card.word(card.BAR0 + ring + 60, command[0])
    card.word(card.BAR0 + ring, command[1])
    card.reg(0x714, 0)
    assert card.rreg(0x710) == 15
    primary = card.pkt0(scratch + 4, [0x5678])
    card.reg(0x1000, primary[0])
    for dw in card.pkt0(scratch + 8, [0x9abc]):
        card.reg(0x1300, dw)
    card.reg(0x714, 1)
    assert card.rreg(0x710) == 1
    card.reg(0x1000, primary[1])
    assert [card.rreg(scratch + i * 4) for i in range(3)] == [0x1234, 0x5678, 0x9abc]
    # The Windows display driver restores WPTR and then the ring base on
    # a mode switch. Only the next two new words should be consumed.
    before_ns = card.stats()['ring_ns']
    before = card.stats()['ring_dw']
    card.reg(0x714, 1)
    card.reg(0x700, ring)
    assert card.rreg(0x710) == 1
    card.write(card.BAR0 + ring + 4, struct.pack('<2I', *card.pkt0(scratch, [0xabcd])))
    card.reg(0x714, 3)
    assert card.rreg(0x710) == 3 and card.rreg(scratch) == 0xabcd
    assert card.stats()['ring_dw'] == before + 2
    assert card.stats()['ring_ns'] > before_ns
    card.reg(0x71c, 0)
    card.reg(0x700, 0)
    card.reg(0x704, 0)


def check_command_fetch(card):
    """Commands see one complete snapshot, even across non-linear mappings."""
    scratch, addr = 0x15e0, 0x62000
    before = card.rreg(scratch), card.rreg(scratch + 4)
    command = card.pkt0(scratch, [0x10203040])
    # Map only the first 64 KiB of VRAM into MC space, followed by PCI RAM.
    # The second word must come from RAM even though more VRAM is installed.
    card.word(card.BAR0 + 0xfffc, command[0])
    card.word(card.BAR0 + 0x10000, 0)
    card.word(0x810000, command[1])
    card.reg(0x148, 0x00800080)
    card.reg(0x738, 0x80fffc)
    card.reg(0x73c, 2)
    card.reg(0x148, 0x01ff0000)
    assert card.rreg(scratch) == command[1]
    # A valid prefix followed by a temporarily inaccessible GART page
    # must not run or advance the ring. Supply the mapping and retry WPTR.
    table, aperture, page = 0x240000, 0x40000000, 0x310000
    card.reg(0x1d8, table)
    card.reg(0x1dc, aperture)
    card.reg(0x1e0, aperture + 8191)
    card.reg(0x1d0, 3)
    card.write(table, struct.pack('<II', page, 0x60000000))
    words = card.pkt0(scratch, [0x55554444]) + card.pkt0(scratch + 4, [0x33332222])
    card.write(page + 4088, struct.pack('<4I', *words))
    card.word(card.BAR0 + addr, 0xa5a5)
    card.reg(0x70c, addr)
    card.reg(0x704, 3)
    card.reg(0x71c, 0)
    card.reg(0x700, aperture + 4088)
    stats = card.stats()
    card.reg(0x714, 4)
    assert card.rreg(0x710) == 0 and card.rword(card.BAR0 + addr) == 0xa5a5
    assert card.rreg(scratch) == command[1] and card.stats()['ring_dw'] == stats['ring_dw']
    card.reg(0x738, aperture + 4088)
    card.reg(0x73c, 4)
    assert card.rreg(scratch) == command[1] and card.stats()['ib_dw'] == stats['ib_dw']
    card.reg(0x1d8, 0x60000000)
    card.reg(0x714, 4)
    assert card.rreg(0x710) == 0 and card.rword(card.BAR0 + addr) == 0xa5a5
    card.reg(0x1d8, table)
    card.word(table + 4, page + 4096)
    card.reg(0x714, 4)
    assert card.rreg(0x710) == 4 and card.rword(card.BAR0 + addr) == 4
    assert card.rreg(scratch) == words[1] and card.rreg(scratch + 4) == words[3]
    assert card.stats()['ring_dw'] == stats['ring_dw'] + 4
    for reg in (0x1d0, 0x71c, 0x700, 0x704, 0x70c):
        card.reg(reg, 0)

    # Nested submissions must not overwrite the caller's trailing packet.
    card.reg(scratch, 0)
    card.write(card.BAR0 + addr, struct.pack('>4I', *words))
    card.reg(0x704, 2 << 16)
    card.reg(0x738, addr)
    card.reg(0x73c, 4)
    assert card.rreg(scratch) == words[1]
    card.reg(0x704, 0)
    child = card.pkt0(scratch, [0x11112222]) + [0x80000000] * 4
    card.write(card.BAR0 + addr, struct.pack('<6I', *child))
    card.exec_ib(card.pkt0(0x738, [addr, len(child)]) + card.pkt0(scratch + 4, [0x76543210]))
    assert card.rreg(scratch) == child[1] and card.rreg(scratch + 4) == 0x76543210
    card.reg(scratch, before[0])
    card.reg(scratch + 4, before[1])
    # Adjacent and repeated 3D state words have different addressing.
    for start in (0x1c54, 0x1d04):
        initial = [card.rreg(start + i * 4) for i in range(3)]
        values = [0x226611, 0x123409, 0x821443]
        card.exec_ib(card.pkt0(start, values))
        assert [card.rreg(start + i * 4) for i in range(3)] == values
        one = card.pkt0(start, values)
        one[0] |= 1 << 15
        card.exec_ib(one)
        assert [card.rreg(start + i * 4) for i in range(3)] == [values[-1], *values[1:]]
        card.exec_ib(card.pkt0(start, initial))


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


def check_mip_layouts(card):
    """Sample the last mip and switch row alignment at the same address."""
    address = card.tex_mc(96)
    colors = (0xff443322, 0xffaa1111, 0xff1267bb, 0xffab34cd)
    # At 8x8 both layouts have a 32-byte base pitch. The last mip
    # starts at 352 or 448 depending on the pitch of the smaller rows.
    blob = bytearray(480)
    for offset, color in zip((0, 256, 352, 448), colors):
        struct.pack_into('<I', blob, offset, color)
    tri = [(x, y, 2 * x + .1, 2 * y + .1) for x, y, *_ in card.TRI_1TEX]
    card.write(card.BAR0 + address, blob)
    card.set_single_tex_mode()
    card.reg(0x1c58, 0x3346)
    for micro, levels, expected in ((0, 3, 3), (8, 3, 2), (0, 1, 1), (0, 3, 3), (8, 3, 2)):
        card.reg(0x1c54, levels << 16 | 4)
        card.reg(0x1c5c, address | micro)
        card.exec_ib(card.pkt3_draw_immd(1 << 7, 4, tri))
        actual = card.sync_and_sample()
        assert actual == colors[expected], (micro, levels, hex(actual), hex(colors[expected]))

    # An explicit pitch bypasses the cache. Center of a 5x3 image is
    # texel (2,1). Rewriting one texel must invalidate the content.
    card.set_single_tex_mode()
    card.reg(0x1c58, 0xc6)
    card.reg(0x1d04, 2 << 16 | 4)
    for pitch, color in zip((64, 32, 64, 64), colors):
        card.reg(0x1d08, pitch - 32)
        card.write(card.BAR0 + address + pitch + 8, struct.pack('<I', color))
        actual = card.draw_one(96)
        assert actual == color, (pitch, hex(actual), hex(color))
    card.set_single_tex_mode()


def check_projected_vertices(card):
    """Compare projected float vertices with a generic third, unused unit."""
    def run(fmt, verts, order):
        card.exec_ib(card.pkt3_draw_immd(fmt, 4 | order, verts))
        return card.sync_and_sample()

    for unit, color in enumerate((0xff110022, 0xff004400)):
        # Opposite texels on each 2x2 map catch a missing Q or a
        # misaligned second texture coordinate in the immediate packet.
        data = bytearray(64)
        struct.pack_into('<I', data, (4, 32)[unit], color)
        card.write(card.BAR0 + card.tex_mc(100 + unit), data)
    for layers in (1, 2):
        if layers == 1:
            card.set_single_tex_mode()
        else:
            card.set_dual_tex_mode()
        fmt = 0x80004087 if layers == 1 else 0x80004387
        for unit in range(layers):
            card.reg(0x1c58 + unit * 24, 0x1146)
            card.reg(0x1c5c + unit * 24, card.tex_mc(100 + unit))
        card.reg(0x1c50, 3 | 1 << 17 | 1 << 19)
        coords = (.1875, .0625, .25, .0625, .1875, .25)
        verts = [(x, y, .5, .25, 1., 0., 0., 1.) + coords[:3 * layers]
                 for x, y, *_ in card.TRI_1TEX]
        expected = 0xff110022 if layers == 1 else 0xff114422
        assert run(fmt, verts, 0) == expected
        # Diffuse colour in float BGR and RGB order. Use the generic
        # decoder with an extra ST2 pair as an independent control.
        card.reg(0x1c38, 1 << 12)
        card.reg(0x1c60, 4 << 10)
        card.reg(0x1c64, 2 << 8)
        for order, color in ((0, 0xff0000ff), (64, 0xffff0000)):
            baseline = run(fmt | 1 << 10, [v + (.2, .3) for v in verts], order)
            actual = run(fmt, verts, order)
            assert actual == baseline == color, (layers, order, hex(actual), hex(baseline))
    card.reg(0x1c50, 1)
    card.set_single_tex_mode()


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


def check_rop3(card):
    # Each bit position encodes one combination of pattern, source and
    # destination. Evaluating the raster op should reproduce its own byte.
    start = 0x80000
    addr = card.BAR0 + start
    card.write(addr, b"\xaa" * (64 * 16))
    for rop in range(256):
        packet(card, 0x94, [0x740006da | (rop << 16), (1 << 22) | (start >> 10),
                            0, 0x100010, 0xf0f0f0f0, 0xcccccccc, 0,
                            ((rop >> 4) << 16) | (rop & 15), 0x10001, 1, 0x80])
    actual = card.read(addr, 64 * 16)
    for rop in range(256):
        assert actual[4 * rop:4 * rop + 4] == bytes([rop]) * 4, hex(rop)


def check_mono_brush(card):
    start = 0x7c000
    addr = card.BAR0 + start
    rows = bytes([1, 0x42, 0x14, 8, 0xfe, 0x71, 0xba, 0x30])
    fg, bg = 0xff235599, 0xff913517
    expected = bytearray([0x35]) * (64 * 16)
    card.write(addr, expected)
    packet(card, 0x9a, [0x72f0360a, (1 << 22) | (start >> 10), 0, 0x100010,
                        bg, fg, *struct.unpack("<II", rows), 0x30002, 0xb000d])
    for y in range(2, 15):
        for x in range(3, 14):
            pixel = fg if rows[y % 8] & (1 << (x % 8)) else bg
            struct.pack_into("<I", expected, 64 * y + x * 4, pixel)
    assert card.read(addr, len(expected)) == expected


def check_solid_lines(card):
    start = 0x78000
    addr = card.BAR0 + start
    expected = bytearray([0x39]) * (64 * 16)
    card.write(addr, expected)
    params = [0x72f036da, (1 << 22) | (start >> 10), 0x20001, 0xc000d]
    # Test each endpoint before a subsequent edge can cover it. The last
    # two segments cross a clip edge and start outside the surface.
    lines = [(3, 4, 9, 4), (9, 4, 9, 10), (9, 10, 3, 10), (3, 10, 3, 4),
             (-4, 5, 20, 5), (7, 16, 7, -1)]
    for i, (x, y, end_x, end_y) in enumerate(lines):
        color = 0xff556600 + i
        packet(card, 0x95, [*params, color, (y << 16) | (x & 0xffff),
                            ((end_y & 0xffff) << 16) | (end_x & 0xffff)])
        while (x, y) != (end_x, end_y):
            if 1 <= x < 13 and 2 <= y < 12:
                struct.pack_into("<I", expected, 64 * y + x * 4, color)
            x += (x < end_x) - (x > end_x)
            y += (y < end_y) - (y > end_y)
        assert card.read(addr, len(expected)) == expected, i
    # Each segment shares a vertex with the next one.
    color = 0xffab3210
    packet(card, 0x95, [*params, color, 0x60002, 0x60005, 0x80005, 0x80002])
    for x, y in [(2, 6), (3, 6), (4, 6), (5, 6), (5, 7), (5, 8), (4, 8), (3, 8)]:
        struct.pack_into("<I", expected, 64 * y + x * 4, color)
    assert card.read(addr, len(expected)) == expected
    # A white border uses ROP 0xff regardless of the brush color. Four
    # clipped diagonals share vertices and end in a horizontal segment.
    packet(card, 0x95, [0x72ff36da, *params[1:], 0, 0x50000, 0x10004,
                        0x60009, 0xb0004, 0x70000, 0x70004])
    for x, y in [(1, 4), (2, 3), (3, 2), (5, 2), (6, 3), (7, 4), (8, 5),
                 (9, 6), (8, 7), (7, 8), (6, 9), (5, 10), (4, 11), (3, 10),
                 (2, 9), (1, 8), (1, 7), (2, 7), (3, 7)]:
        struct.pack_into("<I", expected, 64 * y + x * 4, 0xffffffff)
    assert card.read(addr, len(expected)) == expected
    # GDI tie breaking for steep and shallow lines in both directions.
    for points, pixels in [
        ([0x30002, 0x70004], [(2, 3), (2, 4), (3, 5), (3, 6)]),
        ([0x70007, 0x30009], [(7, 7), (8, 6), (8, 5), (9, 4)]),
        ([0x3000a, 0x50006], [(10, 3), (9, 3), (8, 4), (7, 4)]),
        ([0x90009, 0x70005], [(9, 9), (8, 8), (7, 8), (6, 7)]),
    ]:
        packet(card, 0x95, [*params, 0xffcc5500, *points])
        for x, y in pixels:
            struct.pack_into("<I", expected, 64 * y + x * 4, 0xffcc5500)
        assert card.read(addr, len(expected)) == expected
    for points in ([0x30002], [0x30002, 0x30002]):
        packet(card, 0x95, [*params, 0xff001122, *points])
        assert card.read(addr, len(expected)) == expected
    # Source-dependent operations need separate line semantics.
    packet(card, 0x95, [0x72cc36da, *params[1:], 0xff001122, 0x30002, 0x30009])
    assert card.read(addr, len(expected)) == expected


def check_mono_rows(card):
    # The same clipped bitmap in packed and byte-aligned HOST_DATA. Each
    # row spans two bytes and the last band starts after the first flush.
    start = 0x74000
    addr = card.BAR0 + start
    fg, bg = 0xff65a923, 0xff022347
    for source in (3, 4):
        expected = bytearray([0x71]) * (64 * 42)
        card.write(addr, expected)
        bits = ""
        for y in range(39):
            for x in range(13):
                on = (x + 3 * y) % 7 < 3
                bits += "1" if on else "0"
                if 2 <= y < 38 and 1 <= x < 12:
                    struct.pack_into("<I", expected, y * 64 + x * 4, fg if on else bg)
            if source == 4:
                bits += "101"  # padding must never become visible pixels
        bits += "0" * (-len(bits) % 32)
        data = int(bits, 2).to_bytes(len(bits) // 8, "big")
        count = len(data) // 4
        packet(card, 0x94, [0x70cc06fa | (source << 24), (1 << 22) | (start >> 10),
                            0x20001, 0x26000c, fg, bg, 0, 0x27000d, count,
                            *struct.unpack(f"<{count}I", data)])
        assert card.read(addr, len(expected)) == expected, source


def check_host_rows(card):
    # The driver sets up the target once, then sends scanlines including
    # padding in the final word for an odd count of RGB565 pixels.
    start = 0x6c000
    address = card.BAR0 + start
    expected = bytearray([0x65]) * 256
    card.write(address, expected)
    packet(card, 0x94, [0x74cc34fa, (1 << 22) | (start >> 10), 0, 0x40020,
                        0, 0, 0, 0, 0])
    data = [0x07e0f800, 0xdeaf001f]
    packet(card, 0x19, [0x10003, 0x10003, data[0]])
    assert card.read(address, 256) == expected
    for y in (1, 3):
        packet(card, 0x19, [y << 16 | 3, 0x10003, *data])
        struct.pack_into('<HHH', expected, y * 64 + 6, 0xf800, 0x07e0, 0x001f)
    assert card.read(address, 256) == expected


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


def check_panel_width(qemu, support):
    """Partial CRTC characters on a Win9x panel with 1408-pixel rows."""
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100')
        shot = Path(path) / 'panel.ppm'
        try:
            card.init_card()
            card.reg(0x224, card.FB_MC)
            card.reg(0x22c, 1408 // 8)
            card.reg(0x54, 0)
            card.reg(0x204, 0x840558)
            card.reg(0x20c, 0x50302)
            card.reg(0x208, 0x02ff0324)
            base = card.BAR0 + card.FB_MC
            for i in range(8):
                card.word(base + (767 * 1408 + 1359 + i) * 4, 0xff123480 + i)

            def verify(width, *, edge=True):
                card.qmp.cmd('screendump', filename=str(shot))
                magic, size, depth, rgb = shot.read_bytes().split(b'\n', 3)
                assert (magic, size, depth) == (b'P6', f'{width} 768'.encode(), b'255'), size
                # QEMU writes pixman's padded RGB stride in this PPM.
                stride = (width * 3 + 3) & ~3
                assert len(rgb) == stride * 768
                if edge:
                    end = stride * 767 + width * 3
                    last = rgb[end - 3:end]
                    assert last == bytes((0x12, 0x34, 0x80 + width - 1360)), last

            # Change only blanking. Preserve all seven possible remainders.
            for extra in range(8):
                card.reg(0x200, 0x00a900bb + extra)
                verify(1360 + extra)
            card.reg(0x22c, 1360 // 8)
            verify(1360, edge=False)
            card.reg(0x22c, 1408 // 8)
            card.reg(0x208, 0x02ff0317)
            verify(1360)
            card.reg(0x208, 0x02ff0324)
            card.reg(0x204, 0x840560)
            verify(1360)
            card.reg(0x204, 0x840558)
            verify(1367)
            card.reg(0x200, 0x00a900dd)
            verify(1360)
        finally:
            card.close()


def check_double_scan(qemu, support):
    """Win98 programs 400x300 as 600 scan lines and a padded pitch."""
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100')
        shot = Path(path) / 'double.ppm'
        try:
            card.init_card()
            card.reg(0x200, (49 << 16) | 65)
            card.reg(0x208, (599 << 16) | 624)
            card.reg(0x22c, 448 // 8)
            card.reg(0x224, card.FB_MC)
            card.reg(0x54, 0)
            base = card.BAR0 + card.FB_MC
            card.word(base + 299 * 448 * 4, 0xff883311)
            card.word(base + 599 * 448 * 4, 0xffaabbcc)
            mode = card.rreg(0x50) & ~1
            for flags, height, last in ((0, 600, 0xaabbcc), (1, 300, 0x883311),
                                        (0, 600, 0xaabbcc)):
                card.reg(0x50, mode | flags)
                card.qmp.cmd('screendump', filename=str(shot))
                magic, size, depth, rgb = shot.read_bytes().split(b'\n', 3)
                assert (magic, size, depth) == (b'P6', f'400 {height}'.encode(), b'255'), size
                row = 3 * 400 * (height - 1)
                assert int.from_bytes(rgb[row:row + 3], 'big') == last
        finally:
            card.close()


def check_color_cursor(qemu, support, *, guest):
    """Decode a clipped Win9x mode 1 sprite on the wire and in guest scanout."""
    with TemporaryDirectory() as path, socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        endpoint = str(Path(path) / 'display')
        listener.bind(endpoint)
        listener.listen()
        listener.settimeout(5)
        card = PCRadeon(qemu, support, Path(path), 'rv100',
                        display='retroboot,socket=' + endpoint,
                        extra=('-global', 'ati-vga.guest_hwcursor=on') if guest else ())
        shot = Path(path) / 'cursor.ppm'
        bg = 0x193659
        offset = 0xe000
        lock = 1 << 31
        try:
            with listener.accept()[0] as conn:
                conn.settimeout(5)

                def verify(pixels):
                    if guest:
                        card.qmp.cmd('screendump', filename=str(shot))
                        magic, size, depth, rgb = shot.read_bytes().split(b'\n', 3)
                        assert (magic, size, depth) == (b'P6', b'64 64', b'255'), size
                        expected = bytearray(bg.to_bytes(3, 'big') * 4096)
                        for (x, y), color in pixels.items():
                            pos = ((y + 3) * 64 + x + 4) * 3
                            expected[pos:pos + 3] = color.to_bytes(3, 'big')
                        assert rgb == expected, 'guest color cursor'
                        return
                    expected = [0] * 4096
                    for (x, y), color in pixels.items():
                        expected[y * 64 + x] = color | 0xff000000
                    for _ in range(40):
                        packet = conn.recv(65536)
                        kind, length = struct.unpack_from('=II', packet)
                        assert len(packet) == 8 + length
                        if kind == 5 and length > 20:
                            assert struct.unpack_from('=4I', packet, 8) == (64, 64, 0, 0)
                            assert packet[28:] == struct.pack('<4096I', *expected), 'host color cursor'
                            return
                    raise AssertionError('missing cursor packet')

                card.init_card()
                card.reg(0x54, 0)
                card.write(card.BAR0, struct.pack('<I', bg) * 4096)
                # The driver advances CUR_OFFSET for the skipped rows but
                # leaves 32 unused columns at the start of each 256-byte row.
                sprite = [0x80000000] * (33 * 64)
                pixels = {(0, 0): 0, (2, 0): 0x305070, (0, 1): 0xffffff, (31, 31): 0x123456}
                for (x, y), color in pixels.items():
                    sprite[y * 64 + x + 32] = color
                sprite[31] = sprite[32 * 64 + 32] = 0xffaa11  # outside the image
                card.write(card.BAR0 + offset, struct.pack('<2112I', *sprite))
                card.reg(0x260, lock | offset)
                card.reg(0x268, lock | 0x00200020)
                card.reg(0x264, lock | 0x00040003)
                card.reg(0x50, 0x03110600)
                card.reg(0x260, offset)
                verify(pixels)
                # A change in left clipping does not change the VRAM offset.
                card.reg(0x268, 0x00210020)
                verify({(1, 0): 0x305070, (30, 31): 0x123456})
                # Win95's I-beam uses XOR pixels. Reuse the locked address,
                # straddle a mask-byte boundary and clip two corner outlines.
                card.reg(0x260, lock | offset)
                card.reg(0x268, lock | 0x00200020)
                sprite = [0x80000000] * (32 * 64)
                invert = {(0, 0), (7, 6), (8, 6), (8, 7), (31, 31)}
                for x, y in invert:
                    sprite[y * 64 + x + 32] = 0x80ffffff
                sprite[33] = 0x00abc123
                card.write(card.BAR0 + offset, struct.pack('<2048I', *sprite))
                card.reg(0x260, offset)
                expected = {(1, 0): 0xabc123}
                if guest:
                    expected.update(dict.fromkeys(invert, bg ^ 0xffffff))
                else:
                    expected.update(dict.fromkeys(invert, 0xffffff))
                    for x, y in invert:
                        for col, row in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                            if 0 <= col < 32 and 0 <= row < 32:
                                expected.setdefault((col, row), 0)
                verify(expected)
                # An incomplete row at the end of the aperture is invisible.
                card.reg(0x260, (32 << 20) - 16)
                verify({})
        finally:
            card.close()


def check_game_mouse(qemu, support):
    """Request relative game input, renew it and let the guest stop sending."""
    import json

    with TemporaryDirectory() as path, socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        endpoint = str(Path(path) / 'display')
        listener.bind(endpoint)
        listener.listen()
        listener.settimeout(5)
        card = PCRadeon(qemu, support, Path(path), 'rv100', accel='qtest',
                        display='retroboot,socket=' + endpoint,
                        extra=('-usb', '-device', 'usb-tablet', '-device', 'rb-display,id=disp'))

        def mice():
            return card.qmp.cmd('query-mice')

        def active():
            return next(m['index'] for m in mice() if m['current'])

        # qemu_mouse_set and qemu_input_handler_activate can both notify
        # the display. Compare transitions, skipping only exact duplicates.
        previous = None

        def event(conn):
            nonlocal previous
            for _ in range(40):
                packet = conn.recv(4096)
                kind, length = struct.unpack_from('=II', packet)
                assert len(packet) == 8 + length
                if kind == 4:
                    msg = json.loads(packet[8:])
                    if msg.get('event') == 'pointer-mode' and msg != previous:
                        previous = msg
                        return msg
            raise AssertionError('Missing pointer mode')

        def select(index):
            card.qmp.cmd('human-monitor-command', **{'command-line': f'mouse_set {index}'})

        try:
            # The card harness starts paused. Enable virtual timer callbacks
            # on the qtest accelerator before advancing its clock.
            card.qmp.cmd('cont')
            tablet, = [m['index'] for m in mice() if m['name'] == 'QEMU HID Tablet']
            ps2, = [m['index'] for m in mice() if m['name'] == 'QEMU PS/2 Mouse']
            with listener.accept()[0] as conn:
                conn.settimeout(4)
                initial = event(conn)
                if initial['relative']:
                    select(tablet)
                    assert not event(conn)['relative']
                assert active() == tablet
                assert card.command('inw 0x531e') == 0x4d52
                card.command('outb 0x531e 0x52')
                card.command('outw 0x531e 0xffff')
                assert active() == tablet
                card.command('outw 0x531e 0x4d52')
                assert active() == ps2
                assert event(conn) == {'event': 'pointer-mode', 'relative': True, 'game': True}
                card.command('clock_step 1000000000')
                card.command('outw 0x531e 0x4d52')
                card.command('clock_step 1000000000')
                assert active() == ps2
                card.command('clock_step 501000000')
                assert active() == tablet
                assert not event(conn)['relative']
                # A prior PS/2 selection belongs to another application.
                select(ps2)
                assert event(conn) == {'event': 'pointer-mode', 'relative': True}
                card.command('outw 0x531e 0x4d52')
                card.command('clock_step 2000000000')
                assert active() == ps2
        finally:
            card.close()
    print('Win98 game mouse selection, timeout and desktop restore passed')


def check_frame_slots(qemu, support, *, width=320, height=240, padding=0, direct=False,
                      expect_compute=None):
    """Delay releases and check that each submitted scanout stays immutable."""
    import mmap
    import time

    with TemporaryDirectory() as path, socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        endpoint = str(Path(path) / "display")
        listener.bind(endpoint)
        listener.listen()
        listener.settimeout(5)
        size = width * height * 4
        pitch = (width + padding) * 4
        assert pitch % 32 == 0
        front = 0x400000
        needed = front + 2 * pitch * height
        vram_mb = next(mb for mb in (32, 64, 128) if needed <= mb << 20)
        card = PCRadeon(qemu, support, Path(path), "rv100", display="retroboot,socket=" + endpoint,
                        vram_mb=vram_mb, accel="kvm" if direct else "tcg",
                        env=dict(os.environ, RB_RADEON_TRACE="1") if direct else None)
        offset = (8 * width + 8) * 4
        conn = mapping = None

        def send(kind, *args):
            conn.sendall(struct.pack(f"={2 + len(args)}I", kind, len(args) * 4, *args))

        def receive():
            nonlocal mapping
            data, fds, flags, _ = socket.recv_fds(conn, 4096, 1)
            try:
                assert not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC)
                kind, length = struct.unpack_from("=II", data)
                assert length == len(data) - 8
                if kind == 2:
                    assert len(fds) == 1
                    if mapping:
                        mapping.close()
                    length = struct.unpack_from("=Q", data, 24)[0]
                    mapping = mmap.mmap(fds[0], length, access=mmap.ACCESS_READ)
                return kind, data[8:]
            finally:
                for fd in fds:
                    os.close(fd)

        def wait(kind):
            for _ in range(100):
                code, payload = receive()
                if code == kind:
                    return payload
            raise AssertionError("missing display message")

        def flip(n):
            target = card.BAR0 + front + (n % 2) * pitch * height
            card.word(target + 8 * pitch + 32, 0xff332200 + n)
            if padding:
                card.word(target + 8 * pitch + width * 4, 0xffbadbad)
                card.word(target + (height - 2) * pitch + width * 4, 0xffc0ffee)
                card.word(target + 9 * pitch, 0xff554400 + n)
                card.word(target + (height - 1) * pitch + width * 4 - 4, 0xff776600 + n)
            card.reg(0x224, target - card.BAR0)

        def pixel(slot):
            def rgb(pos):
                return struct.unpack_from("<I", mapping, size * slot + pos)[0] & 0xffffff
            sample = rgb(offset)
            if padding and sample:
                assert rgb(9 * width * 4) == sample + 0x222200
                assert rgb(size - 4) == sample + 0x444400
            return sample

        def direct_copies():
            # Return to the first page, then use 9165's compact back buffer.
            # The display must receive tightly packed rows even when the
            # guest keeps padding. Keep two frames outstanding as we copy.
            back = front + pitch * height
            right = card.BAR0 + front + pitch + width * 4 - 4
            guard = 0xffbadbad
            card.reg(0x224, front)
            seq, slot = struct.unpack("=II", wait(7))
            send(26, seq, slot)
            card.reg(0x1c48, (1 << 16) | 2048)
            card.reg(0x1c44, ((height - 1) & 2047) << 16)
            card.reg(0xb04, back)
            card.reg(0xb08, back + 8192 * height - 1)
            card.reg(0xb0c, 8192 // 16)
            card.reg(0x1c40, back)
            card.reg(0x16e8, (height << 16) | width)
            card.reg(0x16c0, 3)
            card.reg(0x16cc, 0xffffffff)
            card.reg(0x142c, (pitch // 64 << 22) | (front >> 10))
            card.reg(0x1428, (8192 // 64 << 22) | (back >> 10))
            common = 0x70000003 | (6 << 8) | 0x3000
            srccopy = common | 0x02000000 | 0xcc0000
            card.reg(0x146c, srccopy)
            y = height - 2047.625
            tri = [(1024., y, .5, .5), (2048., y, .5, .5), (2048., y + 64., .5, .5)]
            split = height * 3 // 4
            # Check both sides of every GPU fence and of the CPU store
            # split. The final group also contains any leftover rows.
            step = height // 32 * 4
            seam = []
            sample_rows = [1]
            cuts = {split, split // 2, split + (height - split) // 2, height // 2}
            for boundary in sorted(cuts | {step * i for i in range(1, 8)}):
                mid = y + 2047.625 * boundary / height
                seam.extend([(1024., mid - 8, .5, .5), (2048., mid - 8, .5, .5),
                             (2048., mid + 8, .5, .5)])
                sample_rows.extend((boundary - 1, boundary))
            colors = (0xff33cc77, 0xff667799, 0xff339922, 0xff99dd66)
            for index, color in enumerate(colors):
                card.set_tex_argb(index, color)

            def copy(index):
                # One large batch should submit draws before readback.
                vertices = (tri * 256 if index == 1 else tri) + seam
                return (card.pkt0(0x1c5c, [card.tex_mc(index)]) +
                        card.pkt3_draw_immd(1 << 7, 4, vertices) +
                        card.pkt0(0x1434, [0, 0, (height << 16) | width]))

            def check(slot, index):
                for row in sample_rows:
                    pos = slot * size + (row + 1) * width * 4 - 4
                    assert struct.unpack_from("<I", mapping, pos)[0] == colors[index]

            held = {}
            mark = 0xff123456
            for index in range(3):
                stream = copy(index)
                if index == 2:
                    # Back-to-back reads with the last slot free allow
                    # a split store before the second read completes.
                    stream = copy(3) + stream
                    # PATCOPY in the same command buffer forces the GPU
                    # read to land before the display poll. Its one new
                    # pixel must invalidate the already packed slot.
                    before = card.stats()['paired_stores']
                    stream += (card.pkt0(0x146c, [common | 0xf00000 | 0xd0]) +
                               card.pkt0(0x147c, [mark]) +
                               card.pkt0(0x1438, [(2 << 16) | 5, 0x10001]) +
                               card.pkt0(0x146c, [srccopy]))
                card.exec_ib(stream)
                seq, slot = struct.unpack("=II", wait(7))
                assert 1 <= slot <= 3 and slot not in held
                held[slot] = (seq, index)
                for i, (_, old) in held.items():
                    check(i, old)
            pos = slot * size + (2 * width + 5) * 4
            assert struct.unpack_from("<I", mapping, pos)[0] == mark
            assert card.stats()['paired_stores'] == before + 2, card.stats_raw()
            # A CPU access removes the aperture trap and forces a fresh
            # snapshot. Check VRAM once the clean sequence has finished.
            assert card.rword(card.BAR0 + front + 2 * pitch + 5 * 4) == mark
            for row in sample_rows:
                assert card.rword(right + (row - 1) * pitch) == colors[2]
            if padding:
                assert card.rword(card.BAR0 + front + 8 * pitch + 4 * width) == guard
                assert card.rword(card.BAR0 + front + (height - 2) * pitch + 4 * width) == 0xffc0ffee
            # Queue the second read while storing the first one. All the
            # slots are busy. Only VRAM can change until we release one.
            card.exec_ib(copy(0) + copy(1) + copy(3))
            packet(card, 0x26, [0x11111111])
            assert card.rword(right) == colors[3]
            for i, (_, old) in held.items():
                check(i, old)
            free = next(iter(held))
            send(26, held[free][0], free)
            seq, slot = struct.unpack("=II", wait(7))
            assert slot == free
            check(slot, 3)
            stats = card.stats()
            assert stats['paired_stores'] >= 1, card.stats_raw()
            if stats['persistent_reads'] == 7:
                assert stats['early_reads'] >= 2, card.stats_raw()
            print('RV100 compact slots', width, height, 'paired', stats['paired_stores'],
                  'early', stats['early_reads'])

            if expect_compute in ('display', 'private'):
                # Rotate the same imported buffers. A stale RELEASE must
                # not free the visible slot. Keep it across the next draw.
                for i, (old_seq, _) in held.items():
                    if i != free:
                        send(26, old_seq, i)
                last = (seq, slot, 3)
                for n in range(12):
                    old_seq, old_slot, index = last
                    send(26, old_seq - 1, old_slot)
                    card.exec_ib(copy(n % 4))
                    seq, slot = struct.unpack("=II", wait(7))
                    assert slot != old_slot and 1 <= slot <= 3
                    check(old_slot, index)
                    check(slot, n % 4)
                    send(26, old_seq, old_slot)
                    last = seq, slot, n % 4
                # Retire the shared pool while a completed read still
                # supplies the merge snapshot. Recreate the original size.
                card.reg(0x208, ((height - 17) << 16) | (height + 16))
                wait(2)
                assert len(mapping) == width * (height - 16) * 4 * 4
                card.reg(0x208, ((height - 1) << 16) | (height + 32))
                wait(2)
                assert len(mapping) == 4 * size
                send(26, seq, slot)
                for n in (1, 2, 3):
                    card.exec_ib(copy(n))
                    seq, slot = struct.unpack("=II", wait(7))
                    check(slot, n)
                    send(26, seq, slot)
                assert card.rword(right) == colors[3]
                if padding:
                    assert card.rword(card.BAR0 + front + 8 * pitch + 4 * width) == guard

        try:
            conn, _ = listener.accept()
            conn.settimeout(3)
            wait(1)
            card.init_card()
            if direct:
                card.reg(0x0148, 0x07ff0000)
            card.reg(0x200, ((width // 8 - 1) << 16) | (width // 8 + 12))
            card.reg(0x208, ((height - 1) << 16) | (height + 32))
            card.reg(0x22c, pitch // 32)
            card.reg(0x54, 0)
            flip(0)
            offered = False
            for _ in range(100):
                code, msg = receive()
                if code == 4 and msg == b'{"event":"frame-slots-v1"}':
                    offered = True
                if (code in (2, 3) and mapping and len(mapping) == size and
                        pixel(0) == 0x332200 and offered):
                    break
            else:
                raise AssertionError("no legacy surface")
            flip(1)
            wait(3)
            assert pixel(0) == 0x332201 and len(mapping) == size
            send(25)
            wait(2)
            assert len(mapping) == 4 * size and pixel(0) == 0x332201
            if direct:
                direct_copies()
                return
            held = {}
            for n in range(2, 5):
                flip(n)
                seq, slot = struct.unpack("=II", wait(7))
                assert 1 <= slot <= 3 and slot not in held
                held[slot] = (seq, 0x332200 + n)
                assert all(pixel(i) == c for i, (_, c) in held.items())
            oldest = next(iter(held))
            seq, _ = held[oldest]
            send(26, seq + 1, oldest)
            flip(5)
            time.sleep(0.1)
            assert all(pixel(i) == c for i, (_, c) in held.items())
            send(26, seq, oldest)
            new_seq, slot = struct.unpack("=II", wait(7))
            assert new_seq != seq and slot == oldest and pixel(slot) == 0x332205
            # A CPU write to one row must reconstruct the regular base.
            card.word(card.BAR0 + front + pitch * height + 4, 0xffaa5577)
            wait(3)
            assert pixel(0) == 0x332205
            assert struct.unpack_from("<I", mapping, 4)[0] & 0xffffff == 0xaa5577
            # Resize with all three slots outstanding. A queued RELEASE from
            # the original surface must not free its successor's first slot.
            card.reg(0x208, ((height - 17) << 16) | (height + 16))
            wait(2)
            assert len(mapping) == width * (height - 16) * 4 * 4
            card.reg(0x208, ((height - 1) << 16) | (height + 32))
            wait(2)
            assert len(mapping) == 4 * size and pixel(0) == 0x332205
            flip(6)
            new_seq, slot = struct.unpack("=II", wait(7))
            assert pixel(slot) == 0x332206
            send(26, held[slot][0], slot)
            flip(7)
            _, other = struct.unpack("=II", wait(7))
            assert slot != other and pixel(other) == 0x332207 and pixel(slot) == 0x332206
            conn.close()
            conn, _ = listener.accept()
            conn.settimeout(3)
            wait(1)
            wait(2)
            assert len(mapping) == size and pixel(0) == 0x332207
            print("RV100 display slots, partial update, resize and reconnect passed",
                  width, height, pitch)
        finally:
            if mapping:
                mapping.close()
            if conn:
                conn.close()
            trace = card.close()
            if direct and sys.exc_info()[0] is None:
                jobs = [dict(re.findall(r"(\w+)=(\d+)", line))
                        for line in trace.splitlines() if line.startswith("RBRADEON read ")]
                worker = [int(j['worker_rows']) for j in jobs]
                if os.environ.get('RB_RADEON_SPLIT_STORE') == '1':
                    assert max(worker) >= height // 2, worker
                    assert all(n <= height // 2 + 4 for n in worker), worker
                    if expect_compute in ('display', 'private'):
                        assert worker[1:3] == [height // 2] * 2, worker
                        assert worker[-1] == height // 2, worker
                else:
                    assert not any(worker), worker
                if expect_compute in ('display', 'private'):
                    assert len(jobs) == 22, jobs
                    shared = [int(job['shared']) for job in jobs]
                    if expect_compute == 'display':
                        assert shared[:7] == [0, 1, 0, 0, 0, 0, 0], shared
                        assert sum(shared[7:19]) >= 8 and any(shared[-3:]), shared
                    else:
                        assert not any(shared), shared
                    assert all(j['compute'] == '1' and j['mapped'] == '1' for j in jobs)
                    jobs = jobs[:7]
                assert len(jobs) == 7, trace
                if expect_compute is not None:
                    expected = int(expect_compute in ('active', 'rows', 'display', 'private'))
                    assert all(int(j["compute"]) == expected for j in jobs), jobs
                    group = height // 32 * 4 if expect_compute == 'rows' else 0
                    assert all(int(j["group_rows"]) == group for j in jobs), jobs
                    for j in jobs:
                        rows = int(j["first_rows"])
                        if rows not in (0, height):
                            assert group and rows in range(group, 8 * group, group), j
                            assert j["next"] == "1" and j["mapped"] == "1", j
                        assert int(j["ready"]) <= int(j["end"]), j
                assert all(j["compute"] == "0" or j["mapped"] == "1" for j in jobs)
                assert 0 < int(jobs[1]["first_draw"]) <= int(jobs[1]["flush"]) <= int(jobs[1]["worker"])
                assert int(jobs[2]["flush"]) == 0
                # Only the second and later direct copies in a single
                # command stream find a preceding read still pending.
                ahead = os.environ.get("RB_RADEON_DRAW_AHEAD") == "1"
                for i, job in enumerate(jobs):
                    submitted = int(job["submit"])
                    if ahead and i in (3, 5, 6):
                        assert 0 < int(job["first_draw"]) <= submitted <= int(job["worker"]), job
                    else:
                        assert submitted == 0, job
                if int(jobs[1]["mapped"]) and int(jobs[2]["mapped"]):
                    assert int(jobs[2]["lead_rows"]) == height * 3 // 4, jobs
                    assert int(jobs[2]["land"]) < int(jobs[3]["queued"]) < int(jobs[2]["end"])
                else:
                    assert int(jobs[2]["lead_rows"]) == 0
                assert all(int(job["lead_rows"]) == 0 for job in jobs[3:])
                # With every slot held, wait outside the copy and check
                # availability again before touching VRAM.
                for job in jobs[4:]:
                    assert int(job["first_rows"]) in (0, height), job
                    assert int(job["fence_us"]) == 0, job


def store_program(directory, address, value):
    """Run one i386 PCI memory store followed by a completion marker."""
    code = bytearray(65536)

    def put(offset, data):
        code[offset:offset + len(data)] = data

    # Enter protected mode with flat 32-bit segments to reach BAR0.
    put(0xfff0, bytes.fromhex('fa e9 0c fe'))  # cli, jmp fe00
    put(0xfe00, bytes.fromhex(
        '66 2e 0f 01 16 00 fc '       # lgdtl cs:[fc00]
        '0f 20 c0 0c 01 0f 22 c0 '   # set CR0.PE
        '66 ea 00 fd ff ff 08 00'))   # far jump to 08:fffffd00
    put(0xfc00, struct.pack('<HI', 23, 0xfffffc10))
    put(0xfc10, struct.pack('<QQQ', 0, 0x00cf9b000000ffff, 0x00cf93000000ffff))
    put(0xfd00, bytes.fromhex('66 b8 10 00 8e d8') +   # DS = 0x10
        struct.pack('<2sII', b'\xc7\x05', address, value) +
        struct.pack('<2sII', b'\xc7\x05', 0x6000, 0xa5a5a5a5) +
        bytes.fromhex('f4 eb fd'))   # halt
    path = directory / 'store.bin'
    path.write_bytes(code)
    return str(path)


def check_portrait_pages(qemu, support, height):
    """Recover the wrapped bottom edge only on a matched portrait page."""
    width, pitch = 720, 768
    size = pitch * 4 * height
    front = 0x400000
    back = front + size
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100')
        try:
            card.init_card()
            card.reg(0x208, ((height - 1) << 16) | (height + 64))
            card.reg(0x200, ((width // 8 - 1) << 16) | (width // 8 + 12))
            card.reg(0x22c, pitch // 8)
            card.reg(0x54, 0)
            card.reg(0x1c48, (1 << 16) | pitch)
            color = 0xff339922
            card.set_tex_argb(0, color)
            # A quad covers the upper half. The driver anchors its clipped
            # viewport to the bottom edge, including on the reverse flip.
            top, mid = height - 2047.625, height - 2047.625 * .5
            quad = [(0., top, .5, .5), (64., top, .5, .5), (64., mid, .5, .5),
                    (0., top, .5, .5), (64., mid, .5, .5), (0., mid, .5, .5)]
            edge = (height - 1) & 0x7ff
            # First allocate the same address with a smaller clip. It must
            # grow on a later full draw. A third, unrelated page stays short.
            for scanout, addr, clip, full in ((front, back + size, edge, False),
                                               (front, back, edge - 1, False),
                                               (front, back, edge, True),
                                               (back, front, edge, True)):
                card.reg(0x224, scanout)
                card.reg(0x1c44, (clip << 16) | (width - 1))
                card.reg(0xb04, addr)
                card.reg(0xb08, addr + size - 1)
                card.reg(0xb0c, pitch // 4)
                card.reg(0x1c40, addr)
                card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(0)]) +
                             card.pkt3_draw_immd(1 << 7, 4, quad))
                card.rreg(0x0e40)
                for y in (0, height // 2 - 1, height // 2, height - 1):
                    want = color if full and y < height // 2 else 0
                    got = card.rword(card.BAR0 + addr + (y * pitch + 1) * 4)
                    assert got == want, (height, hex(addr), clip, y, hex(got), hex(want))
        finally:
            card.close()


def check_tall_game_clip(qemu, support):
    """Win98 OpenGL uses a wrapped primary edge and an intact auxiliary clip."""
    height, pitch = 2560, 1472
    size = pitch * 4 * height
    front = 0x200000
    back = front + size
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100')
        try:
            card.init_card()
            card.reg(0x208, 0x09ff0a4a)
            card.reg(0x200, 0x00b300bd)
            card.reg(0x22c, pitch // 8)
            card.reg(0x54, 0)
            card.reg(0x1c48, (1 << 16) | pitch)
            card.reg(0x1c38, 0x1012)
            card.reg(0x26f0, 1 << 28)
            for scanout, addr in ((front, back), (back, front)):
                card.reg(0x224, scanout)
                card.reg(0xb04, addr)
                card.reg(0xb08, addr + size - 1)
                card.reg(0xb0c, pitch // 4)
                card.reg(0x1c40, addr)

                def draw(index, color, clip, first, last):
                    card.set_tex_argb(index, color)
                    card.reg(0x1c44, (clip << 16) | 1439)
                    card.reg(0x1cd8, first << 16)
                    card.reg(0x1cdc, (last << 16) | 1439)
                    y = height - 2047.625 if clip == 511 else 0
                    end = height if clip == 511 else clip + 1
                    quad = [(0, y, .5, .5), (64, y, .5, .5), (64, end, .5, .5),
                            (0, y, .5, .5), (64, end, .5, .5), (0, end, .5, .5)]
                    card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(index)]) +
                                 card.pkt3_draw_immd(1 << 7, 4, quad))
                    card.rreg(0x0e40)

                def pixel(row):
                    return card.rword(card.BAR0 + addr + (row * pitch + 1) * 4)

                # The smaller menu viewport still intersects the full clip.
                draw(0, 0xff115599, 639, 0, 2559)
                assert pixel(639) == 0xff115599 and pixel(640) == 0
                draw(1, 0xff776600, 511, 0, 2559)
                for y in (0, 511, 512, 2047, 2048, 2559):
                    assert pixel(y) == 0xff776600, (hex(addr), y, hex(pixel(y)))
                # Both edges of a partial rectangle can exceed 2047.
                draw(2, 0xffbb4411, 511, 2240, 2399)
                for y in (192, 2239, 2240, 2399, 2400):
                    expected = 0xffbb4411 if 2240 <= y <= 2399 else 0xff776600
                    assert pixel(y) == expected, (hex(addr), y, hex(pixel(y)))
        finally:
            card.close()


def check_tall_depth(qemu, support, *, compact=False, portrait=False):
    """Rendered depth and a wrapped inset must follow the bottom of a tall page."""
    width, stride, height = 720, 768, 2560
    if compact:
        width, stride, height = (2160, 2176, 3840) if portrait else (3840, 3840, 2160)
    pitch = 2048 if compact else stride
    front = 0x400000
    back = front + stride * 4 * height
    edge = ((height - 1) & 2047) << 16
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100', vram_mb=128 if compact else 32)
        try:
            card.init_card()
            if compact:
                card.reg(0x0148, 0x07ff0000)
            card.reg(0x208, (height - 1) << 16 | (height + 74))
            card.reg(0x200, (width // 8 - 1) << 16 | (width // 8 + 12))
            card.reg(0x22c, stride // 8)
            card.reg(0x54, 0)
            card.reg(0x224, front)
            card.reg(0xb04, back)
            card.reg(0xb08, back + pitch * 4 * height - 1)
            card.reg(0xb0c, pitch // 4)
            card.reg(0x1c40, back)
            card.reg(0x1c48, (1 << 16) | pitch)
            card.reg(0x1c44, edge | (0 if compact else width - 1))
            card.reg(0x1c24, 0x4000000 if compact else 0x1400000)
            card.reg(0x1c28, pitch)
            card.reg(0x1da0, card._f2u(1))
            card.reg(0x1da4, 0)
            card.reg(0x1d84, 0)
            near, far, inset = 0xff11aa22, 0xff883344, 0xff3388cc
            for index, color in enumerate((near, far, inset)):
                card.set_tex_argb(index, color)

            def strip(left, right, top, bottom, z, texture=None):
                corners = [(left, bottom), (left, top), (right, bottom), (right, top)]
                vertices = [(x, y, z, 1.) if texture is None else (x, y, z, .5, .5)
                            for x, y in corners]
                flags = 0x80000001 if texture is None else 0x80000080
                card.reg(0x1c38, 2 if texture is None else 0x1010)
                card.reg(0x1c5c, card.tex_mc(texture or 0))
                card.exec_ib(card.pkt3_draw_immd(flags, 6, vertices))

            def pixel(x, y):
                card.rreg(0x0e40)
                return card.rword(card.BAR0 + back + (y * pitch + x) * 4)

            def cover(index):
                card.reg(0x1c3c, 0x1900)
                card.reg(0x1c2c, 0x40000020 if index else 0x40000070)
                x = 2047.625 if compact else width
                if compact:
                    card.reg(0x1d98, card._f2u(x / 2))
                    card.reg(0x1d9c, card._f2u(x / 2))
                strip(0, x, height - 2047.625, height, .8 if index else .2, index)
                card.reg(0x1d98, card._f2u(1))
                card.reg(0x1d9c, 0)

            if portrait and compact:
                # Same 2176-pixel scanout stride and 2048-pixel back
                # pitch. Growing the GL attachment must retain the real
                # guest columns through the depth-only draw.
                card.reg(0x200, ((2120 // 8 - 1) << 16) | (2120 // 8 + 12))
                cover(0)
                prior = card.stats()['target_uploads']
                card.reg(0x200, ((width // 8 - 1) << 16) | (width // 8 + 12))
                card.reg(0x1c3c, 0x1902)
                strip(0, 2047.625, 0, 2047.625, 1.)
                for x in (1, 2047):
                    for y in (1, height - 1):
                        assert pixel(x, y) == near, ('grow', x, y)
                assert card.stats()['target_uploads'] == prior + 1, card.stats_raw()
            cover(0)
            assert pixel(1, height - 60) == near
            # A partial strip must not discard depth elsewhere.
            card.reg(0x1c3c, 0x1902)
            strip(0, 32, 0, 2047.625, 1.)
            cover(1)
            assert pixel(50, height - 60) == near
            edge_x = 2047.625 if compact else width
            initial = card.stats()['zclears']
            # Check a scissored full strip on both sides of its boundary.
            card.reg(0x1c3c, 0x1902)
            card.reg(0x1c2c, 0x40000070)
            card.reg(0x26f0, 1 << 28)
            card.reg(0x1cd8, 72)
            card.reg(0x1cdc, ((height - 1) << 16) | 119)
            strip(0, edge_x, 0, 2047.625, 1.)
            card.reg(0x26f0, 0)
            cover(1)
            for x in (71, 72, 119, 120):
                assert pixel(x, height - 60) == (far if 72 <= x <= 119 else near)
            # With all four corners but an outside edge shared by
            # the two triangles, the strip leaves part of the page alone.
            card.reg(0x1c3c, 0x1902)
            card.reg(0x1c2c, 0x40000070)
            card.reg(0x1c38, 2)
            points = [(0, 0), (0, 2047.625), (edge_x, 2047.625), (edge_x, 0)]
            card.exec_ib(card.pkt3_draw_immd(0x80000001, 6,
                                             [(x, y, 1., 1.) for x, y in points]))
            assert card.stats()['zclears'] == initial, card.stats_raw()
            cover(0)
            # The ICD clears depth with a separate full-width identity strip.
            card.reg(0x1c3c, 0x1902)
            card.reg(0x1c2c, 0x40000070)
            strip(0, edge_x, 0, 2047.625, 1.)
            assert card.stats()['zclears'] == initial + 1, card.stats_raw()
            assert pixel(50, height - 1) == near
            cover(1)
            for y in (0, 1919, 1920, 2048, height - 1):
                value = pixel(50, y)
                assert value == far, ("depth", y, hex(value))

            if compact:
                # Both axes can clamp. The second icon's right clip reads zero.
                for left, top, right in ((600, 1944, 888), (1710, 1890, 2070)):
                    card.reg(0x26c0, top << 16 | left)
                    card.reg(0x1c44, edge | (right - 1 if right <= 2048 else 0))
                    card.reg(0x1da0, card._f2u(1))
                    card.reg(0x1da4, 0)
                    card.reg(0x1c3c, 0x1902)
                    card.reg(0x1c2c, 0x40000070)
                    strip(left, min(right, 2047.625), top, 2047.625, 1.)
                    card.reg(0x1c3c, 0x1900)
                    card.reg(0x1c2c, 0x40000020)
                    card.reg(0x1d98, card._f2u((right - left) / 2))
                    card.reg(0x1d9c, card._f2u((right + left) / 2))
                    card.reg(0x1da0, card._f2u((top - height) / 2))
                    card.reg(0x1da4, card._f2u((height + top) / 2))
                    strip(left, right, top, height, .94, 2)
                    for x in (left - 1, left, min(right, 2048) - 1):
                        for y in (top - 1, top, height - 1):
                            expected = inset if x >= left and y >= top else far
                            value = pixel(x, y)
                            assert value == expected, ("compact inset", x, y, hex(value))
                return

            # The primary clip wraps to 256..511. The actual subview is
            # 2304..2559, already in window coordinates after projection.
            card.reg(0x26c0, 0x10000e1)
            card.reg(0x1c44, 0x1ff014c)
            # Both ends of the depth strip can clamp to the same Y.
            # A farther HUD model then has to pass against the cleared Z.
            card.reg(0x1c3c, 0x1902)
            card.reg(0x1c2c, 0x40000070)
            strip(225, 333, 2047.625, 2047.625, 1.)
            card.reg(0x1c3c, 0x1900)
            card.reg(0x1c2c, 0x40000020)
            card.reg(0x1da0, card._f2u(-128))
            card.reg(0x1da4, card._f2u(2432))
            strip(225, 333, 2304, 2560, .94, 2)
            for y in (256, 511, 2303, 2304, 2559):
                value = pixel(250, y)
                assert value == (inset if y >= 2304 else far), ("inset", y, hex(value))

            # The Windows OpenGL driver retains the actual top row on a
            # depth clear and clamps only its bottom. A subview straddling
            # 2048 wraps the lower clip edge alone. The 3D icon must pass
            # against cleared depth, without affecting adjacent pixels.
            for left, top in ((340, 2304), (432, 2240), (528, 1976),
                              (116, 2048), (624, 2047)):
                right = left + 80
                card.reg(0x26c0, ((top & 2047) << 16) | left)
                card.reg(0x1c44, (511 << 16) | (right - 1))
                card.reg(0x1da0, card._f2u(1))
                card.reg(0x1da4, 0)
                card.reg(0x1c3c, 0x1902)
                card.reg(0x1c2c, 0x40000070)
                card.reg(0x1c38, 2)
                flags = 0x80000001
                vertices = [(x, y, 1., 1.) for y in (2047.625, top) for x in (left, right)]
                card.exec_ib(card.pkt3_draw_immd(flags, 6, vertices))
                card.reg(0x1c3c, 0x1900)
                card.reg(0x1c2c, 0x40000020)
                card.reg(0x1da0, card._f2u((top - height) / 2))
                card.reg(0x1da4, card._f2u((height + top) / 2))
                strip(left, right, top, height, .94, 2)
                for x in (left - 1, left, right - 1, right):
                    for y in (top & 2047, 511, top - 1, top, height - 1):
                        expected = inset if left <= x < right and y >= top else far
                        value = pixel(x, y)
                        assert value == expected, ("inset edge", top, x, y, hex(value))
        finally:
            card.close()


def check_wide_pages(qemu, support, width):
    """9031 swaps two full-stride surfaces and wraps its right clip edge."""
    pitch = (width + 63) & ~63
    height = 62
    size = pitch * 4 * height
    front = 0x400000
    back = front + pitch * 4 * 64
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), 'rv100', accel='tcg')
        try:
            card.init_card()
            card.reg(0x208, ((height - 1) << 16) | (height + 32))
            card.reg(0x200, ((width // 8 - 1) << 16) | (width // 8 + 12))
            card.reg(0x22c, pitch // 8)
            card.reg(0x54, 0)
            card.reg(0x1c48, (1 << 16) | pitch)
            card.reg(0x1c44, (height - 1) << 16 | ((width - 1) & 0x7ff))
            card.reg(0x1c38, 0x1012)
            card.reg(0x26f0, 1 << 28)
            card.reg(0x1cd8, 0)
            card.reg(0x1cdc, ((height - 1) << 16) | (width - 1))
            color = 0xff339922
            card.set_tex_argb(0, color)
            # Fill the right quarter. An unrelated surface with the same
            # clip retains the narrow scissor, even at the same pitch.
            left, right = 2047.625 * .75, 2047.625
            quad = [(left, 0., .5, .5), (right, 0., .5, .5), (right, 60., .5, .5),
                    (left, 0., .5, .5), (right, 60., .5, .5), (left, 60., .5, .5)]
            for scanout, addr, expected in ((front, back + 0x180000, 0),
                                            (front, back, color), (back, front, color)):
                card.reg(0x224, scanout)
                card.reg(0xb04, addr)
                card.reg(0xb08, addr + size - 1)
                card.reg(0xb0c, pitch // 4)
                card.reg(0x1c40, addr)
                card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(0)]) +
                             card.pkt3_draw_immd(1 << 7, 4, quad))
                card.rreg(0x0e40)
                row = card.BAR0 + addr + pitch * 4
                for x in (3 * width // 4 - 1, 3 * width // 4, width - 1, width):
                    want = expected if 3 * width // 4 <= x < width else 0
                    got = card.rword(row + x * 4)
                    assert got == want, (width, hex(addr), x, hex(got), hex(want))
        finally:
            card.close()


def check_wide_target(qemu, support, width, *, kvm=False, unused_rows=0, small_rows=64,
                      expect_readback=None, full_height=None):
    """Win9x can submit a 2048-column viewport for a wider front buffer."""
    with TemporaryDirectory() as path:
        front = 0x400000
        pitch = (width + 63) & ~63
        # Exercise the large pixel buffer with software GL as well as KVM.
        large = kvm or (width, unused_rows) in ((2560, 7), (2160, 2))
        allocated = full_height or (512 if large else small_rows)
        assert allocated % 8 == 0
        assert 0 <= unused_rows < 8
        height = allocated - unused_rows
        back = front + ((pitch * allocated * 4 + 4095) & ~4095)
        # Win98 rounds eight-row groups to whole 4 KiB pages. Neither
        # the visible copy nor its readback should touch the space between.
        gap = PCRadeon.BAR0 + front + pitch * height * 4
        row = PCRadeon.BAR0 + front + 4 * pitch
        right = row + 4 * (width - 1)
        edit = 0xff3399ee
        extra = ('-bios', store_program(Path(path), right, edit)) if kvm else ()
        card = PCRadeon(qemu, support, Path(path), 'rv100',
                        accel='kvm' if kvm else 'tcg', extra=extra,
                        vram_mb=128 if full_height else 32)
        try:
            card.init_card()
            if full_height:
                # The compact 4K back buffer starts above the default
                # 32 MiB memory controller window.
                card.reg(0x0148, 0x07ff0000)
            if width % 8:
                # The panel timing encodes the last 1..7 columns in blanking.
                base = width & ~7
                lines = height + max(24, (height * 29 + 999) // 1000) + 13
                card.reg(0x208, ((height - 1) << 16) | (lines - 1))
                card.reg(0x200, ((base // 8 - 1) << 16) | (base // 8 + 17 + width % 8))
                card.reg(0x204, (4 << 16) | (base + 8))
                card.reg(0x20c, (5 << 16) | (height + 2))
            else:
                card.reg(0x208, ((height - 1) << 16) | (height + 32))
                card.reg(0x200, ((width // 8 - 1) << 16) | (width // 8 + 12))
            card.reg(0x22c, pitch // 8)
            card.reg(0x224, front)
            card.reg(0x54, 0)
            card.reg(0x1c48, (1 << 16) | 2048)
            card.reg(0x1c44, ((height - 1) & 2047) << 16)
            color = 0xff339922
            card.set_tex_argb(0, color)
            # Cover the right half of the first row. The same commands to
            # an unrelated offscreen surface must retain the original clip.
            # Tall Windows viewports measure Y from the bottom of the
            # page with a maximum span of 2047.625. Submit the top edge
            # in driver coordinates so the triangle hits the first row.
            y = height - 2047.625 if height > 2048 else 0.
            tri = [(1024., y, .5, .5), (2048., y, .5, .5), (2048., y + 64., .5, .5)]
            for addr, expected in ((back + 0x200000, 0), (back, color)):
                # A surface descriptor exposes linear rows through BAR0.
                card.reg(0xb04, addr)
                card.reg(0xb08, addr + 8192 * height - 1)
                card.reg(0xb0c, 8192 // 16)
                card.reg(0x1c40, addr)
                card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(0)]) +
                             card.pkt3_draw_immd(1 << 7, 4, tri))
                card.rreg(0x0e40)
                # Only the first 2048 columns are backed by guest memory.
                # The live OpenGL probe also checks the extended scanout.
                src = card.BAR0 + addr + 8192
                pixel = card.rword(src + 4 * 2047)
                assert pixel == expected, (width, hex(addr), hex(pixel), hex(expected))
                assert card.rword(src + 4 * (width // 2 - 1)) == 0
                assert card.rword(src + 8192) == 0
                assert card.rword(card.BAR0 + addr + 8192 * height) == 0
            # SRCCOPY from the compact surface should present all columns
            # without overwriting row padding or the following texture.
            card.reg(0x16e8, (height << 16) | width)
            card.reg(0x16c0, 3)
            card.reg(0x16cc, 0xffffffff)
            card.reg(0x142c, (pitch // 16 << 22) | (front >> 10))
            card.reg(0x1428, (8192 // 64 << 22) | (back >> 10))
            card.reg(0x146c, 0x70000003 | (6 << 8) | 0x3000 | 0x02000000 | 0xcc0000)
            guard = 0xffdd7711
            card.word(card.BAR0 + back + 8192 * height, guard)
            if unused_rows:
                card.word(gap, guard)
                card.word(card.BAR0 + back - 4, guard)
            padding = ()
            if width < pitch:
                # First and last bytes of padding in separate rows. A
                # contiguous copy from a packed read would overwrite them.
                padding = (row + 4 * width, gap - 4)
                for address in padding:
                    card.word(address, guard)
            for index, value in enumerate((0xff33cc77, 0xff667799, color), 1):
                card.set_tex_argb(index, value)
                card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(index)]) +
                             card.pkt3_draw_immd(1 << 7, 4, tri))
                if index == 3:
                    # The same submission copies the third frame, then
                    # repaints its source. A batch over 384 vertices
                    # forces a draw before the synchronization below.
                    card.exec_ib(card.pkt0(0x1434, [0, 0, (height << 16) | width]) +
                                 card.pkt0(0x1c5c, [card.tex_mc(1)]) +
                                 card.pkt3_draw_immd(1 << 7, 4, tri * 129))
                else:
                    card.reg(0x1434, 0)
                    card.reg(0x1438, 0)
                    card.reg(0x143c, (height << 16) | width)
                if index == 1:
                    # Paused guest. No next swap or virtual vblank will
                    # publish this frame. Only the display poll can.
                    shot = Path(path) / 'wide.ppm'
                    deadline = time.monotonic() + 3
                    while True:
                        card.qmp.cmd('screendump', filename=str(shot))
                        magic, size, depth, rgb = shot.read_bytes().split(b'\n', 3)
                        expected = (b'P6', f'{width} {height}'.encode(), b'255')
                        assert (magic, size, depth) == expected, size
                        # Some screendumps include pixman's row padding.
                        stride, extra = divmod(len(rgb), height)
                        assert not extra and stride in (3 * width, (3 * width + 3) & ~3)
                        pos = stride + 3 * (width - 1)
                        pixel = int.from_bytes(rgb[pos:pos + 3], 'big')
                        if pixel == value & 0xffffff:
                            break
                        if time.monotonic() >= deadline:
                            raise AssertionError((hex(pixel), hex(value), card.stats_raw()))
                        time.sleep(.01)
                    assert card.stats()['refresh_presents'] == 1, card.stats_raw()
                if kvm and index == 2:
                    # The store follows the copy. It must survive readback
                    # and then be replaced by the third presentation.
                    card.qmp.cmd('cont')
                    deadline = time.monotonic() + 5
                    while card.rword(0x6000) != 0xa5a5a5a5:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("KVM store did not complete")
                        time.sleep(.01)
                    card.qmp.cmd('stop')
                    value = edit
                packet(card, 0x26, [0x11111111])
                stats = card.stats()
                assert stats['gl_presents'] == index, card.stats_raw()
                assert stats['direct_presents'] == index, card.stats_raw()
                actual = card.rword(right)
                assert actual == value, (kvm, width, index, hex(actual), hex(value))
                if index == 3:
                    card.rreg(0x0e40)
                    assert card.rword(card.BAR0 + back + 8192 + 4 * 2047) == 0xff33cc77
                assert card.rword(row + 4 * (width // 2 - 1)) == 0
                for address in padding:
                    assert card.rword(address) == guard
                if unused_rows:
                    assert card.rword(gap) == guard
                    assert card.rword(card.BAR0 + back - 4) == guard
                assert card.rword(card.BAR0 + back + 8192 * height) == guard
            copies = 4
            if kvm and width < pitch:
                # Consecutive clean copies must reuse a compact snapshot.
                # Exercise both a page-aligned end and a partial last page.
                for _ in range(4):
                    card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(1)]) +
                                 card.pkt3_draw_immd(1 << 7, 4, tri))
                    card.reg(0x1434, 0)
                    card.reg(0x1438, 0)
                    card.reg(0x143c, (height << 16) | width)
                packet(card, 0x26, [0x11111111])
                assert card.stats()['padded_reuses'] >= 2, card.stats_raw()
                assert card.rword(right) == 0xff33cc77
                # Change the last visible pixel before a new copy. It must
                # be replaced even if this page lies outside the dirty log.
                tail = gap - 4 * (pitch - width + 1)
                card.word(tail, guard)
                assert card.rword(tail) == guard
                card.reg(0x1434, 0)
                card.reg(0x1438, 0)
                card.reg(0x143c, (height << 16) | width)
                packet(card, 0x26, [0x11111111])
                assert card.rword(tail) == 0
                for address in padding:
                    assert card.rword(address) == guard
                if unused_rows:
                    assert card.rword(gap) == guard
                copies += 5
            # Present once more, then switch away and fill part of the
            # former front buffer. There may be no GL copy of these rows.
            card.set_tex_argb(4, edit)
            card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(4)]) +
                         card.pkt3_draw_immd(1 << 7, 4, tri))
            card.reg(0x1434, 0)
            card.reg(0x1438, 0)
            card.reg(0x143c, (height << 16) | width)
            card.reg(0x224, 0x1000000)
            card.reg(0x146c, 0x70000003 | (6 << 8) | 0x3000 | 0xf00000 | 0xd0)
            card.reg(0x147c, guard)
            card.reg(0x1438, (1 << 16) | 1)
            card.reg(0x143c, (1 << 16) | 2)
            packet(card, 0x26, [0x11111111])
            stats = card.stats()
            assert stats['gl_presents'] == copies, card.stats_raw()
            assert stats['direct_presents'] == copies, card.stats_raw()
            assert card.rword(row + 4) == guard and card.rword(row + 8) == guard
            assert card.rword(row + 12) == 0
            assert card.rword(right) == edit
            persistent = stats['persistent_reads']
            overlap = stats['overlapped_reads']
            assert 0 <= overlap <= persistent <= stats['direct_presents'], card.stats_raw()
            if pitch * height * 4 < 1024 * 1024 or expect_readback == 'fallback':
                assert persistent == 0, card.stats_raw()
            elif expect_readback == 'persistent':
                # Repeated copies to the same scanout must reuse the two slots.
                assert persistent == copies, card.stats_raw()
            if expect_readback:
                print(f'RV100 {width}x{height} persistent reads {persistent}, '
                      f'overlapped draws on {overlap}')
        finally:
            card.close()


def check_pc_flips(qemu, support, width=64, height=64, *, kvm=False, refresh=False,
                   expect_readback=None, hidden=False):
    """Alternate targets, then check display damage and render target reuse."""
    with TemporaryDirectory() as path:
        shot = Path(path) / 'front.ppm'
        sample = 8 * width + 8
        front = 0x400000
        pitch = (width + 63) & ~63
        stride = pitch * height * 4
        vram_mb = 64 if front + 2 * stride > (32 << 20) else 32
        address = PCRadeon.BAR0 + front + 4 * (8 * pitch + 8)
        tail = PCRadeon.BAR0 + front + stride - 4
        edit = 0xff55aacc
        extra = ('-bios', store_program(Path(path), tail, edit)) if kvm else ()
        card = PCRadeon(qemu, support, Path(path), 'rv100',
                        accel='kvm' if kvm else 'tcg', extra=extra,
                        vram_mb=vram_mb)

        def guest_store():
            assert card.rword(tail) != edit
            card.qmp.cmd('cont')
            deadline = time.monotonic() + 5
            while card.rword(0x6000) != 0xa5a5a5a5:
                if time.monotonic() >= deadline:
                    raise TimeoutError('KVM store did not complete')
                time.sleep(.01)
            card.qmp.cmd('stop')
            assert card.rword(tail) == edit

        def pixel():
            card.qmp.cmd('screendump', filename=str(shot))
            magic, size, depth, rgb = shot.read_bytes().split(b'\n', 3)
            assert (magic, size, depth) == (b'P6', f'{width} {height}'.encode(), b'255'), (magic, size, depth)
            return int.from_bytes(rgb[3 * sample:3 * sample + 3], 'big')

        try:
            card.init_card()
            if vram_mb == 64:
                card.reg(0x148, 0x03ff0000)
            card.reg(0x200, ((width // 8 - 1) << 16) | (width // 8 + 12))
            card.reg(0x208, ((height - 1) << 16) | (height + 32))
            card.reg(0x22c, pitch // 8)
            card.reg(0x1c48, pitch | (1 << 16 if height > 2048 else 0))
            card.reg(0x1c44, (((height - 1) & 0x7ff) << 16) | (width - 1))
            # The first tall target also needs its paired scanout to
            # recover the driver's wrapped bottom edge.
            card.reg(0x224, front + stride)
            card.reg(0x54, 0)  # CRTC_EXT_CNTL enables the VGA output after reset.
            if height > 2048:
                # The Windows viewport ends at the bottom of the page.
                top = height - 2047.625
                card.TRI_1TEX = [(x, top + y, u, v) for x, y, u, v in card.TRI_1TEX]
            colors = (0xff33bb44, 0xff8822cc, 0xff1982cf)
            for i, color in enumerate(colors):
                card.set_tex_argb(i, color)
            before = card.stats()
            for i in range(48):
                target = front + (i % 2) * stride
                card.reg(0x1c40, target)
                card.draw_one(i % 3, sync=False)
                card.reg(0x224, target)
                if hidden and i >= 42:
                    # Exercise completed flips as well as in-flight ones.
                    # Let the worker finish, then verify the actual pixels.
                    time.sleep(.02)
                    deadline = time.monotonic() + 4
                    while pixel() != colors[i % 3] & 0xffffff:
                        if time.monotonic() >= deadline:
                            raise TimeoutError('Previous page remained visible')
                        time.sleep(.002)
                    # A second display poll snapshots the dirty log. Its
                    # final word can include padding and the other page.
                    assert pixel() == colors[i % 3] & 0xffffff
                    if i == 42:
                        settled = card.stats()
            if hidden:
                assert kvm
                current = card.stats()
                assert current['previous_hits'] > settled['previous_hits'], current
                # The two 1440 x 2560 pages meet halfway through one
                # bitmap word. The next poll must retain a guest write
                # to the hidden page even if it consumes that word.
                guest_store()
                if refresh:
                    assert pixel() == colors[2] & 0xffffff
            # Flip back once more before the final synchronization. Check
            # the front, a CPU edit to it and the preceding page in turn.
            if pitch != width and not hidden:
                # A CPU store in the last hidden column must invalidate
                # the previous comparison and survive the next redraw.
                card.write(tail, struct.pack('<I', edit))
            card.reg(0x1c40, front)
            card.draw_one(0, sync=False)
            card.reg(0x224, front)
            card.rreg(0x0e40)
            color = card.rword(address)
            assert color == colors[0], (hex(color), card.stats_raw())
            assert pixel() == colors[0] & 0xffffff
            if hidden or pitch != width:
                assert card.rword(tail) == edit, 'lost CPU write on hidden page'
            if kvm:
                if not hidden:
                    guest_store()
                    if refresh:
                        assert pixel() == colors[0] & 0xffffff
                # Redraw the visible page. The tall page must keep its
                # recovered height and the guest edit outside the triangle.
                card.draw_one(1, sync=False)
                card.reg(0x224, front)
                card.rreg(0x0e40)
                assert card.rword(address) == colors[1]
                assert pixel() == colors[1] & 0xffffff
                assert card.rword(tail) == edit, 'lost KVM CPU write'
                print(f'KVM store survived redraw, hidden={hidden}, refresh={refresh}')
            card.write(address, struct.pack('<I', 0xffee1133))
            assert pixel() == 0xee1133
            card.reg(0x224, front + stride)
            assert pixel() == colors[2] & 0xffffff
            after = card.stats()
            assert after['rb_scanout'] >= before['rb_scanout'] + 49, after
            assert after['flips'] >= before['flips'] + 49, after
            packed = after['packed_reads'] - before['packed_reads']
            assert 0 <= packed <= after['rb_scanout'] - before['rb_scanout'], after
            if stride < 1024 * 1024:
                assert packed == 0
            mapped = after['persistent_reads'] - before['persistent_reads']
            assert 0 <= mapped <= packed, after
            if stride < 1024 * 1024 or expect_readback == 'fallback':
                assert mapped == 0, after
            elif expect_readback == 'persistent':
                assert mapped == (50 if kvm else 49), after
            # Of the first 48 draws, only the first on each page
            # needs an upload. The CPU edits can invalidate later draws.
            assert after['upload_skips'] >= before['upload_skips'] + 46, after
            print(f'RV100 {width}x{height} flips, {packed} packed, {mapped} persistent')
        finally:
            card.close()


def exercise(qemu, support, model):
    with TemporaryDirectory() as path:
        card = PCRadeon(qemu, support, Path(path), model, extra=("-device", "rb-display"))
        try:
            assert card.pci_id(2) == {'rv100': 0x51591002, 'r100': 0x51441002}[model]
            assert card.pci_id(3) == 0x0002121a
            card.init_card()
            check_vga_handoff(card, model)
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
            check_mip_layouts(card)
            check_projected_vertices(card)
            check_command_queues(card)
            check_command_fetch(card)
            check_glyphs_and_spans(card)
            check_gart(card)
            check_mono_rows(card)
            check_solid_lines(card)
            check_mono_brush(card)
            check_rop3(card)
            check_host_rows(card)
            check_indexed(card)
            # The ICD uses 0x25 for immediate draws. Verify that a preceding
            # palette load cannot affect dispatch or alter the texture.
            commands = card.pkt3_draw_immd(1 << 7, 4, card.TRI_1TEX)
            commands[0] = (commands[0] & ~0xff00) | 0x2500
            card.exec_ib(card.pkt0(0x1c5c, [card.tex_mc(1)]) + commands)
            assert card.sync_and_sample() == 0xffcc4422
            check_draw_batches(card)
            check_batch_reuse(card)
            check_batch_state(card)
            check_batch_bindings(card)
            check_inline_state(card, model)
            check_blending(card)
            check_rectangles(card)
            if model == 'rv100':
                check_raw_tiles(card)
                check_vesa_banks(card)
            print(model, card.stats_raw())
        finally:
            card.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True, type=Path)
    parser.add_argument('--support', required=True, type=Path)
    parser.add_argument('--kvm-flips', action='store_true',
                        help='also check real CPU writes during packed flips on a KVM host')
    parser.add_argument('--expect-compute-pack', choices=('active', 'rows', 'display', 'private', 'fallback'),
                        help='require the selected packing path on direct 4K copies')
    parser.add_argument('--expect-wide-readback', choices=('persistent', 'fallback'),
                        help='require the selected readback path for large wide surfaces')
    parser.add_argument('--expect-flip-readback', choices=('persistent', 'fallback'),
                        help='require the selected readback path for large page flips')
    parser.add_argument('--group', action='append',
                        choices=('modes', 'portrait', 'slots', 'wide', 'flips', 'card', 'mouse'),
                        help='run selected device checks only, repeat to combine (default: all)')
    args = parser.parse_args()
    if args.expect_compute_pack and not args.kvm_flips:
        parser.error('--expect-compute-pack requires --kvm-flips')
    if args.expect_flip_readback and args.group and 'flips' not in args.group and not args.kvm_flips:
        parser.error('--expect-flip-readback requires flips checks or --kvm-flips')
    if args.expect_wide_readback and args.group and 'wide' not in args.group and not args.kvm_flips:
        parser.error('--expect-wide-readback requires wide checks or --kvm-flips')
    if not args.group or 'mouse' in args.group:
        check_game_mouse(args.qemu, args.support)
        for guest in (False, True):
            check_color_cursor(args.qemu, args.support, guest=guest)
        print('Radeon host and guest color and XOR cursor checks passed')
    if not args.group or 'modes' in args.group:
        check_pll(args.qemu, args.support)
        check_double_scan(args.qemu, args.support)
        check_panel_width(args.qemu, args.support)
    if not args.group or 'portrait' in args.group:
        check_portrait_scanline(args.qemu, args.support)
        for height in (2160, 2560, 3440, 3840):
            check_portrait_pages(args.qemu, args.support, height)
        check_tall_game_clip(args.qemu, args.support)
        check_tall_depth(args.qemu, args.support)
    if not args.group or 'slots' in args.group:
        check_frame_slots(args.qemu, args.support)
        check_frame_slots(args.qemu, args.support, width=2160, height=1350, padding=16)
        # Large padded portrait rows fill cache lines. At 1368 the last
        # half line is still visible and must use the general row copy.
        check_frame_slots(args.qemu, args.support, width=1440, height=2560, padding=32)
        check_frame_slots(args.qemu, args.support, width=1368, height=768, padding=40)
        check_frame_slots(args.qemu, args.support, width=3840, height=2160)
        check_frame_slots(args.qemu, args.support, width=2160, height=3840, padding=16)
    if not args.group or 'wide' in args.group:
        check_tall_depth(args.qemu, args.support, compact=True)
        check_tall_depth(args.qemu, args.support, compact=True, portrait=True)
        for width in (2160, 2256, 2560, 3440, 3840):
            check_wide_pages(args.qemu, args.support, width)
        for width in (2160, 2304, 2560, 3440, 3840):
            check_wide_target(args.qemu, args.support, width)
        # Check the first and last extra columns above 2048 and every
        # possible partial character at a larger desktop width.
        for width in (2049, 2055, *range(2729, 2736)):
            check_wide_target(args.qemu, args.support, width, small_rows=480,
                              expect_readback=args.expect_wide_readback)
        # 2880 x 71 needs an extra row and another 2048 bytes of alignment.
        check_wide_target(args.qemu, args.support, 2880, unused_rows=1, small_rows=72)
        check_wide_target(args.qemu, args.support, 2160, unused_rows=2,
                          expect_readback=args.expect_wide_readback)
        check_wide_target(args.qemu, args.support, 2560, unused_rows=7,
                          expect_readback=args.expect_wide_readback)
    if not args.group or 'flips' in args.group:
        check_pc_flips(args.qemu, args.support)
        for width, height in ((1600, 1200), (1440, 2560)):
            check_pc_flips(args.qemu, args.support, width, height,
                           expect_readback=args.expect_flip_readback)
    if args.kvm_flips:
        for width, height in ((2160, 3840), (3840, 2160)):
            check_frame_slots(args.qemu, args.support, width=width, height=height,
                              padding=(-width) % 64, direct=True,
                              expect_compute=args.expect_compute_pack)
        # Both cross the old 16 MiB cutoff. The portrait case also
        # checks the merge reference and the last 16 padding pixels.
        for width, height in ((3840, 2160), (2160, 3840)):
            check_wide_target(args.qemu, args.support, width, kvm=True,
                              full_height=height, expect_readback=args.expect_wide_readback)
        for width, unused in ((2560, 0), (2560, 2), (2160, 2), (2160, 0)):
            check_wide_target(args.qemu, args.support, width, kvm=True, unused_rows=unused,
                              expect_readback=args.expect_wide_readback)
        for refresh in (False, True):
            check_pc_flips(args.qemu, args.support, 1600, 1200, kvm=True, refresh=refresh,
                           expect_readback=args.expect_flip_readback)
            check_pc_flips(args.qemu, args.support, 1440, 2560, kvm=True, refresh=refresh,
                           expect_readback=args.expect_flip_readback, hidden=True)
    if not args.group or 'card' in args.group:
        for variant in ('rv100', 'r100'):
            exercise(args.qemu, args.support, variant)
