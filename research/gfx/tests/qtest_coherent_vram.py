#!/usr/bin/env python3
"""Synthetic R100 clipping and lazy CPU-aperture coherence checks; no guest assets."""
import argparse
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile

from qtest_r100 import QTest, cfg_w, reg_r, reg_w

FB = 0x84000000
ALIAS = FB + 32 * 1024 * 1024


def setup(q, mc=0, swap=0):
    for reg, value in {
        0x1c40: mc, 0x1c48: 16 | (swap << 18),
        0x1c44: 15 | (15 << 16), 0x26c0: 0,
        0x1c3c: 6 << 10, 0x1d84: 0xffffffff,
        0x1c4c: (2 << 8) | (3 << 1) | (3 << 3),
        0x1c50: 3, 0x1c38: 0, 0x2140: 1 << 8,
    }.items():
        reg_w(q, reg, value)


def triangle(q, positions, color=0xffff0000, rhw=1.):
    vertices = []
    for x, y, z in positions:
        vertices += [struct.unpack('<I', struct.pack('<f', v))[0]
                     for v in (x, y, z, rhw)] + [color]
    packet = [0xc0002900 | ((len(vertices) + 1) << 16),
              (1 << 31) | (1 << 3) | 1,
              4 | (3 << 4) | (3 << 16)] + vertices
    for i, value in enumerate(packet):
        reg_w(q, 0x1000 + 4 * i, value)


def pixel(q, x, y, alias=False):
    return q.read((ALIAS if alias else FB) + (y * 16 + x) * 4, 4)


def qmp(f, execute, arguments=None):
    f.write(json.dumps({"execute": execute, **({"arguments": arguments} if arguments else {})}) + '\n')
    f.flush()
    while True:
        out = json.loads(f.readline())
        if 'error' in out:
            raise AssertionError(out)
        if 'return' in out:
            return out['return']


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    ap.add_argument('--coherent', action='store_true')
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix='rb-coherent-') as tmp:
        monitor = str(Path(tmp) / 'qmp.sock')
        q = QTest(a.qemu, ['-L', a.support, '-qmp',
                          'unix:' + monitor + ',server=on,wait=off'],
                  dev_extra=',x-coherent-vram=on' if a.coherent else '')
        try:
            cfg_w(q, 0x10, FB)
            cfg_w(q, 0x18, 0x88000000)
            cfg_w(q, 0x04, 7)
            reg_w(q, 0x148, 0x01ff0000)
            setup(q)
            q.write(FB, bytes(4096))
            triangle(q, [(0., 0., .5), (16., 0., .5), (0., 16., .5)])
            # A GPU completion is distinct from CPU pixel visibility. The
            # enabled path must avoid the full readback until an aperture read.
            reg_r(q, 0xe40)
            s = socket.socket(socket.AF_UNIX)
            s.connect(monitor)
            f = s.makefile('rw')
            f.readline()
            qmp(f, 'qmp_capabilities')
            # QTest's device has no explicit id; find its canonical QOM path.
            devices = qmp(f, 'qom-list', {'path': '/machine/peripheral-anon'})
            path = next(x['name'] for x in devices if x['type'] == 'child<ati-vga>')
            stats = qmp(f, 'qom-get', {'path': '/machine/peripheral-anon/' + path,
                                      'property': 'x-accel-stats'})
            if a.coherent:
                assert ' readbacks=0 ' in ' ' + stats + ' ', stats
                print('PASS idle completion defers VRAM readback until CPU access')
            assert pixel(q, 4, 4) == struct.pack('<I', 0xffff0000)
            assert pixel(q, 4, 4, True) == struct.pack('<I', 0xffff0000)
            print('PASS GPU render is coherent through both CPU apertures')

            triangle(q, [(0., 0., .5), (16., 0., .5), (0., 16., .5)])
            reg_w(q, 0x1720, 1 << 17)
            if not a.coherent:
                reg_r(q, 0xe40)
            q.write(ALIAS + (1 * 16 + 10) * 4, struct.pack('<I', 0xff00ff00))
            q.write(ALIAS + (1 * 16 + 10) * 4, bytes.fromhex('7b'))
            triangle(q, [(0., 0., .5), (2., 0., .5), (0., 2., .5)], 0xff0000ff)
            if not a.coherent:
                reg_r(q, 0xe40)
            assert pixel(q, 10, 1) == bytes.fromhex('7bff00ff')
            assert pixel(q, 4, 4) == struct.pack('<I', 0xffff0000)
            assert pixel(q, 0, 0) == struct.pack('<I', 0xff0000ff)
            print('PASS partial CPU store preserves GPU surface and is reused by next draw')

            q.write(FB, bytes(4096))
            triangle(q, [(0., 0., .5), (16., 0., .5), (0., 16., .5)], rhw=-1.)
            reg_r(q, 0xe40)
            assert pixel(q, 4, 4) == bytes(4), pixel(q, 4, 4).hex()
            print('PASS geometry entirely behind the eye is clipped')

            q.write(FB, bytes(4096))
            triangle(q, [(0., 0., -1.), (16., 0., .5), (0., 16., .5)])
            reg_r(q, 0xe40)
            assert pixel(q, 1, 1) == bytes(4), pixel(q, 1, 1).hex()
            assert pixel(q, 6, 6) == struct.pack('<I', 0xffff0000)
            print('PASS near-plane crossing clips only the hidden part')

            q.write(FB, bytes(4096))
            triangle(q, [(0., 0., .5), (16., 0., .5), (0., 16., .5)])
            reg_w(q, 0x1720, 1 << 17)
            reg_w(q, 0x148, 0x05ff0400)
            assert pixel(q, 4, 4) == struct.pack('<I', 0xffff0000)
            reg_w(q, 0x148, 0x01ff0000)
            print('PASS deferred target lands under its original MC mapping before remap')

            # AIC targets live in ordinary guest RAM: aperture trapping cannot
            # protect their CPU reads. They must land before scratch completion.
            table, ram, mc = 0x1200000, 0x1300000, 0x02000000
            q.write(table, struct.pack('<I', ram))
            q.write(ram, bytes.fromhex('a5') * 4096)
            reg_w(q, 0x1d8, table)
            reg_w(q, 0x1dc, mc)
            reg_w(q, 0x1e0, mc + 4095)
            reg_w(q, 0x1d0, 1)
            setup(q, mc, 2)
            triangle(q, [(0., 0., .5), (16., 0., .5), (0., 16., .5)])
            reg_w(q, 0x770, 1)
            reg_w(q, 0x774, mc + 0xf00)
            reg_w(q, 0x15e0, 0xfeedface)
            assert q.read(ram + 0xf00, 4) == struct.pack('<I', 0xfeedface)
            assert q.read(ram + (4 * 16 + 4) * 4, 4) == bytes.fromhex('ffff0000')
            print('PASS GPU AIC target lands in ordinary RAM before completion marker')
            print('RESULT ok')
        finally:
            print(q.close()[-1200:])


if __name__ == '__main__':
    main()
