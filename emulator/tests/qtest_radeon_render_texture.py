#!/usr/bin/env python3
"""Check R100 render-to-texture ordering on a real QEMU EGL renderer.

No guest or ROM is needed. Run with --qemu PATH --support QEMU_DATA_DIR.
"""
import argparse
import struct

from test_radeon_textures import (
    MMIO_BASE, PP_TXFILTER_0, PP_TXFORMAT_0, PP_TXOFFSET_0, RB3D_COLOROFFSET, RT_OFFSET,
    TEX_BASE, TXFORMAT_ALPHA_IN_MAP, VF_ST0, VRAM_BASE, RadeonCard,
    argb32, f2u, make_tex_4x4, pkt0, pkt3_draw_quad,
)

WAIT_UNTIL = 0x1720
IDLE_CLEAN = 3 << 16
VF_W0 = 1
SOURCE = 0x40000
FMT4 = 6 | TXFORMAT_ALPHA_IN_MAP | (2 << 8) | (2 << 12)
FMT64 = 6 | TXFORMAT_ALPHA_IN_MAP | (6 << 8) | (6 << 12)
RED = (224, 48, 32, 255)
GREEN = (32, 208, 96, 255)
BLUE = (48, 64, 224, 255)


def paint(index, dst=SOURCE):
    return (pkt0(RB3D_COLOROFFSET, dst) +
            pkt0(PP_TXFORMAT_0, FMT4, TEX_BASE + 4096 * index) +
            pkt3_draw_quad(0, 0, 64, 64))


def sample(x0, x1, fmt=FMT64, addr=SOURCE, dst=RT_OFFSET, s=.5, t=.5):
    quad = pkt3_draw_quad(x0, 0, x1, 64)
    # Three command dwords then 6 (x, y, s, t) vertices.
    quad[5::4] = [f2u(s)] * 6
    quad[6::4] = [f2u(t)] * 6
    return pkt0(RB3D_COLOROFFSET, dst) + pkt0(PP_TXFORMAT_0, fmt, addr) + quad


def check_perspective(card):
    # At x=32.5, s = (32.5/4) / (31.5 + 32.5/4) = .205 (red).
    # Affine interpolation would sample column 2 (blue).
    row = b''.join(struct.pack('<I', argb32(*c))
                   for c in (RED, GREEN, BLUE, GREEN)) + bytes(16)
    card.write(VRAM_BASE + TEX_BASE + 8192, row * 4)
    body = [VF_ST0 | VF_W0, (3 << 16) | 4]
    for x, y, inv_w, s in ((0, 0, 1, 0), (64, 0, .25, 1), (0, 64, 1, 0)):
        body.extend(map(f2u, (x, y, inv_w, s, .5)))
    command = (3 << 30) | ((len(body) - 1) << 16) | (0x29 << 8)
    card.exec_ib(pkt0(PP_TXOFFSET_0, TEX_BASE + 8192) + [command, *body])
    card.sync()
    assert card.pixel(32, 8) == RED
    assert card.pixel(50, 8) == GREEN
    print('PASS projected XY with varying reciprocal W')


def check(card):
    card.init_3d()
    card.clear_rt()
    check_perspective(card)
    card.write(VRAM_BASE + TEX_BASE, make_tex_4x4(*RED))
    card.write(VRAM_BASE + TEX_BASE + 4096, make_tex_4x4(*GREEN))
    card.write(VRAM_BASE + SOURCE, bytes(64 * 64 * 4))

    # No intervening status or CPU read between render, sample and redraw.
    # A stale memory read returns transparent black. A stale GPU copy returns
    # red for the last strip. The middle strip can reuse the first snapshot.
    _, before = card.stats()
    card.exec_ib(paint(0) + sample(0, 16) + sample(16, 32) +
                 paint(1) + sample(32, 64))
    status = struct.unpack('<I', card.read(MMIO_BASE + WAIT_UNTIL, 4))[0]
    assert status & IDLE_CLEAN == IDLE_CLEAN, hex(status)
    _, after = card.stats()
    pixels = [card.pixel(x, 16) for x in (8, 24, 48)]
    assert pixels == [RED, RED, GREEN], pixels
    assert after['readbacks'] == before['readbacks'], after
    assert int(after['tex_copies']) - int(before['tex_copies']) == 2, after
    print('PASS two GPU snapshots, one reuse, zero intermediate readbacks', pixels)

    # Writing the entire source after the status read has to supersede the
    # snapshot, even when the descriptor and texture slot have not changed.
    card.write(VRAM_BASE + SOURCE, struct.pack('<I', argb32(*BLUE)) * 4096)
    card.exec_ib(sample(0, 64))
    card.sync()
    assert card.pixel(8, 16) == BLUE
    print('PASS CPU overwrite after WAIT_UNTIL')

    # A narrower texture changes the pitch. A different byte order changes
    # the interpretation. Each needs the original pixel bytes in VRAM.
    for name, fmt, addr, expected in (
        ('partial overlap', FMT4, SOURCE + 64, RED),
        ('swap', FMT64 | (1 << 26), SOURCE, (RED[3], RED[2], RED[1], RED[0])),
    ):
        _, before = card.stats()
        card.exec_ib(paint(0) + sample(0, 64, fmt, addr))
        card.sync()
        _, after = card.stats()
        got = card.pixel(8, 16)
        assert got == expected, (name, got, expected)
        assert after['tex_copies'] == before['tex_copies'], after
        assert int(after['readbacks']) - int(before['readbacks']) == 1, after
        print('PASS', name, 'readback', got)

    # Read the green half of a target into its red half. Use a snapshot so
    # there is no framebuffer/sampler feedback loop even inside one IB.
    _, before = card.stats()
    card.exec_ib(paint(0) + pkt0(PP_TXOFFSET_0, TEX_BASE + 4096) +
                 pkt3_draw_quad(32, 0, 64, 64) +
                 sample(0, 32, dst=SOURCE, s=.75) + sample(0, 64, s=.25))
    card.sync()
    _, after = card.stats()
    assert card.pixel(8, 16) == GREEN
    assert int(after['tex_copies']) - int(before['tex_copies']) == 2
    assert after['readbacks'] == before['readbacks']
    print('PASS render and sample the same target')

    # Padded views must preserve the rows that GL never owned.
    card.write(VRAM_BASE + SOURCE + 64 * 64 * 4,
               struct.pack('<I', argb32(*BLUE)) * 4096)
    fmt_tall = FMT64 + (1 << 12)
    card.exec_ib(paint(0) + sample(0, 32, fmt_tall, t=.25) +
                 sample(32, 64, fmt_tall, t=.75))
    card.sync()
    assert card.pixel(8, 16) == RED and card.pixel(40, 16) == BLUE
    print('PASS larger texture preserves VRAM rows beyond source')

    # Never silently drop the other levels of a mip chain.
    _, before = card.stats()
    card.exec_ib(paint(1) + pkt0(PP_TXFILTER_0, 1 << 16) +
                 sample(0, 64) + pkt0(PP_TXFILTER_0, 0))
    card.sync()
    _, after = card.stats()
    assert card.pixel(8, 16) == GREEN
    assert int(after['readbacks']) - int(before['readbacks']) == 1
    assert after['tex_copies'] == before['tex_copies']
    print('PASS mip chain falls back to resolved guest bytes')

    # Exercise a GPU -> CPU -> GPU transition in one texture slot repeatedly.
    # Keep the CPU value identical across cycles to catch stale hash reuse.
    for index in range(12):
        card.exec_ib(paint(index % 2) + sample(0, 64))
        card.sync()
        assert card.pixel(8, 16) == (RED, GREEN)[index % 2]
        card.word(VRAM_BASE + SOURCE + 4 * (32 * 64 + 32), argb32(*BLUE))
        card.exec_ib(sample(0, 32) + sample(32, 64, s=.25))
        card.sync()
        assert card.pixel(8, 16) == BLUE
        assert card.pixel(40, 16) == (RED, GREEN)[index % 2]
    print('PASS repeated GPU draws with intervening single-pixel CPU edits')

    # The device still owns this surface after the GL target LRU turns
    # over. A read of either the texture or its memory must return green.
    commands = paint(1)
    for index in range(42):
        commands += paint(0, dst=0x200000 + 0x4000 * index)
    card.exec_ib(commands + sample(0, 64))
    card.sync()
    got = card.pixel(8, 16)
    assert got == GREEN, ('target residency', got, GREEN)
    assert card.read(VRAM_BASE + SOURCE, 4) == struct.pack('<I', argb32(*GREEN))
    print('PASS dormant target retained across 42 unrelated surfaces')

    # Reuse an address after discarding its track and churning the GL LRU.
    # An old per-track generation can appear to match a stale texture.
    for index in range(40):
        temp = 0x200000 + index * 0x10000
        card.exec_ib(paint(index % 2) + sample(0, 64, dst=temp) +
                     sample(0, 64, addr=temp))
        card.sync()
        assert card.pixel(8, 16) == (RED, GREEN)[index % 2]
    print('PASS 40 target switches', card.stats()[0])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', required=True)
    parser.add_argument('--support', required=True)
    args = parser.parse_args()
    card = RadeonCard(args.qemu, args.support)
    try:
        assert card.stats()[1]['gl'] == 'on'
        check(card)
    finally:
        print(card.close().strip())
