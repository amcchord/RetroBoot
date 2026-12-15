#!/usr/bin/env python3
"""Independent R100 texture addressing/filter reference; no guest assets.

R100 modes follow ATI's register definitions (Linux radeon_reg.h). The
reference applies coordinate transforms, then explicit texel lookup/filtering
from OpenGL 1.3 sections 3.8.5/3.8.7 and ATI_texture_mirror_once. It does not
reuse the renderer's GL enum mapping or shader implementation.
"""
import argparse
import json
import math
import struct

from qtest_r100 import QTest, cfg_w, reg_r, reg_w, f2u, FB_BUS, MMIO_BUS

N, W, TARGET, TEX = 8, 16, 0x100000, 0x200000
BORDER = (32, 64, 96, 128)
IMAGE = [[(16 + x * 24, 12 + y * 25, 224 - x * 17, 255)
          for x in range(N)] for y in range(N)]
MODES = ('repeat', 'mirror-repeat', 'edge', 'mirror-edge',
         'border', 'mirror-border', 'clamp-gl', 'mirror-clamp-gl')


def reference(s, t, modes, linear, border=BORDER):
    def coord(v, mode):
        if mode in (3, 5, 7):
            v = abs(v)
        if mode in (6, 7):
            v = min(1., max(0., v))
        return v

    s, t = (coord(v, m) for v, m in zip((s, t), modes))

    def index(i, mode):
        if mode == 0:
            return i % N
        if mode == 1:
            j = i % (2 * N)
            return j if j < N else 2 * N - 1 - j
        if mode in (2, 3) or (not linear and mode in (6, 7)):
            return min(N - 1, max(0, i))
        return i if 0 <= i < N else None

    def texel(x, y):
        x, y = index(x, modes[0]), index(y, modes[1])
        return border if x is None or y is None else IMAGE[y][x]

    if not linear:
        return texel(math.floor(s * N), math.floor(t * N))
    x, y = s * N - .5, t * N - .5
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    colors = [texel(ix + dx, iy + dy) for dy in range(2) for dx in range(2)]
    weights = [(1-fx)*(1-fy), fx*(1-fy), (1-fx)*fy, fx*fy]
    return tuple(round(sum(c[k] * a for c, a in zip(colors, weights)))
                 for k in range(4))


def sample(q, s, t, modes, linear, border=BORDER):
    r, g, b, a = border
    reg_w(q, 0x1d40, (a << 24) | (r << 16) | (g << 8) | b)
    reg_w(q, 0x1c54, (3 if linear else 0) |
          (modes[0] << 23) | (modes[1] << 27))
    vv = []
    for x, y in ((0., 0.), (16., 0.), (16., 16.)):
        vv += [f2u(x), f2u(y), f2u(.25), f2u(s), f2u(t)]
    packet = [0xc0002900 | ((1 + len(vv)) << 16),
              (1 << 31) | (1 << 7), 8 | (3 << 4) | (3 << 16)] + vv
    for i, v in enumerate(packet):
        reg_w(q, 0x1000 + i * 4, v)
    reg_r(q, 0xe40)
    a, r, g, b = q.read(FB_BUS + TARGET + (8 * W + 8) * 4, 4)
    return r, g, b, a


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    ap.add_argument('--device-extra', default='')
    ap.add_argument('--json')
    args = ap.parse_args()
    q = QTest(args.qemu, ['-L', args.support], args.device_extra)
    records = []
    try:
        cfg_w(q, 0x10, FB_BUS)
        cfg_w(q, 0x18, MMIO_BUS)
        cfg_w(q, 0x04, 7)
        for r, v in {0x148: 0x01ff0000, 0xb00: 0,
                     0x1c40: TARGET, 0x1c48: W | (2 << 18),
                     0x1c3c: 6 << 10, 0x26c0: 0,
                     0x1c44: (W-1) | ((W-1) << 16),
                     0x1d84: 0xffffffff, 0x1c4c: (2 << 8) | 30,
                     0x2140: 1 << 8, 0x1c50: 0, 0x740: 15 << 28,
                     0x1c58: 6 | (3 << 8) | (3 << 12) | (2 << 26),
                     0x1c5c: TEX, 0x1c60: 10 << 10, 0x1c64: 5 << 8,
                     0x1c38: (1 << 4) | (1 << 12)}.items():
            reg_w(q, r, v)
        q.write(FB_BUS + TARGET, bytes(W * W * 4))
        q.write(FB_BUS + TEX, bytes(v for row in IMAGE for r,g,b,a in row
                                  for v in (a,r,g,b)))
        # Exact texel centers, outside both ends, and half-border linear
        # mixtures. Independent axes and corner cover are deliberate.
        coords = [-1.1875, -.1875, -.03125, 0., .0625, .375,
                  .9375, 1., 1.03125, 1.1875, 2.375]
        for linear in (False, True):
            for mode in range(8):
                cases = [((mode, 2), s, .4375) for s in coords]
                cases += [((2, mode), .4375, t) for t in coords]
                cases += [((mode, mode), s, t) for s,t in
                          ((-.03125, -.03125), (1.03125, 1.03125), (0., 0.))]
                failed = 0
                for modes, s, t in cases:
                    want = reference(s, t, modes, linear)
                    got = sample(q, s, t, modes, linear)
                    ok = all(abs(a-b) <= (2 if linear else 0)
                             for a,b in zip(want, got))
                    failed += not ok
                    records.append(dict(modes=modes, st=(s,t), linear=linear,
                                        expected=want, actual=got, ok=ok))
                print('%s %s %s %d/%d' % ('FAIL' if failed else 'PASS',
                      MODES[mode], 'linear' if linear else 'nearest',
                      len(cases)-failed, len(cases)))
        # Changing border without changing texture contents must affect
        # the next draw, including alpha and a second host sampler bind.
        for border in ((255, 0, 0, 0), (0, 255, 0, 255), BORDER):
            got = sample(q, -.25, 1.25, (4, 4), False, border)
            records.append(dict(border=border, actual=got, expected=border,
                                ok=got == border))
        # Both units deliberately share one cached image. Their sampler
        # state must stay independent: stage0 red border + stage1 green.
        for r,v in {0x1c6c: (4 << 23) | (4 << 27),
                    0x1c70: 6 | (3 << 8) | (3 << 12) | (2 << 26),
                    0x1c74: TEX,
                    0x1c78: 2 | (8 << 5) | (12 << 10),
                    0x1c7c: 6 << 8, 0x1c80: 0xffffffff,
                    0x1d44: 0xff00ff00,
                    0x1c38: (3 << 4) | (3 << 12)}.items():
            reg_w(q,r,v)
        # Supply both units' coordinates explicitly in the immediate packet.
        vv=[]
        for x,y in ((0.,0.),(16.,0.),(16.,16.)):
            vv += [f2u(x),f2u(y),f2u(.25),f2u(-.25),f2u(1.25),
                   f2u(-.25),f2u(1.25)]
        reg_w(q,0x1d40,0xffff0000)
        pk=[0xc0002900|((1+len(vv))<<16),(1<<31)|(1<<7)|(1<<8),
            8|(3<<4)|(3<<16)]+vv
        for i,v in enumerate(pk):reg_w(q,0x1000+4*i,v)
        reg_r(q,0xe40)
        got=tuple(q.read(FB_BUS+TARGET+(8*W+8)*4,4))
        want=(255,255,255,0)  # ARGB: yellow, unit1 alpha255
        records.append(dict(multiunit=True,expected=want,actual=got,ok=got==want))
        print('%s independent samplers on shared image' %
              ('PASS' if got==want else 'FAIL'))
        reg_w(q,0x1c38,(1<<4)|(1<<12))
        if args.json:
            with open(args.json, 'w') as f:
                json.dump(records, f, indent=2)
        failures = sum(not r['ok'] for r in records)
        print('RESULT %d/%d pass' % (len(records)-failures, len(records)))
        return bool(failures)
    finally:
        print(q.close()[-500:])


if __name__ == '__main__':
    raise SystemExit(main())
