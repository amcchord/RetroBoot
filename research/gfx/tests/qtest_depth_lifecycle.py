#!/usr/bin/env python3
"""Original depth-memory reset, migration rejection and teardown controls."""
import argparse
import json
from pathlib import Path
import socket
import struct
import tempfile

from qtest_r100 import QTest, cfg_w, reg_r, reg_w
from qtest_coherent_vram import setup, triangle, qmp


def initialize(q):
    cfg_w(q, 0x10, 0x84000000)
    cfg_w(q, 0x18, 0x88000000)
    cfg_w(q, 0x04, 7)
    reg_w(q, 0x148, 0x01ff0000)
    setup(q)
    reg_w(q, 0x1c3c, (6 << 10) | (1 << 8))
    reg_w(q, 0x1c24, 0x10000)
    reg_w(q, 0x1c28, 16)
    reg_w(q, 0x1c2c, 2 | (1 << 4) | (1 << 30))


def raw_qmp(f, command, arguments=None):
    f.write(json.dumps({'execute': command, 'arguments': arguments or {}}) + '\n')
    f.flush()
    while True:
        response = json.loads(f.readline())
        if 'return' in response or 'error' in response:
            return response


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    args = ap.parse_args()
    checks = {}
    with tempfile.TemporaryDirectory(prefix='rb-depth-lifecycle-') as tmp:
        monitor = str(Path(tmp) / 'qmp.sock')
        q = QTest(args.qemu, ['-L', args.support, '-qmp',
                  'unix:' + monitor + ',server=on,wait=off'],
                  dev_extra=',x-coherent-vram=on,x-depth-memory=on')
        try:
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(10)
            s.connect(monitor)
            f = s.makefile('rw')
            f.readline()
            qmp(f, 'qmp_capabilities')
            blocked = raw_qmp(f, 'migrate', {'uri': 'unix:' + tmp + '/absent.sock'})
            checks['migration_rejects_unserialized_gpu_depth'] = (
                'error' in blocked and 'ATI depth memory GPU state cannot migrate'
                in blocked['error']['desc'])
            initialize(q)
            q.write(0x84010000, struct.pack('<I', 0x00ffffff) * 256)
            positions = [(0., 0., .25), (16., 0., .25), (0., 16., .25)]
            for _ in range(40):
                triangle(q, positions, 0xffff0000)
            # No status/CPU read before reset: reset itself must drain/export.
            qmp(f, 'system_reset')
            initialize(q)
            z = struct.unpack('<I', q.read(0x84010000 + (4*16+4)*4, 4))[0]
            checks['reset_preserves_actual_depth_bytes'] = abs((z & 0xffffff)-0x400000) <= 1
            q.write(0x84010000, struct.pack('<I', 0x00ffffff) * 256)
            triangle(q, [(0.,0.,.75),(16.,0.,.75),(0.,16.,.75)], 0xff00ff00)
            reg_r(q, 0xe40)
            color = struct.unpack('<I', q.read(0x84000000+(4*16+4)*4,4))[0]
            checks['new_depth_resource_works_after_reset'] = color == 0xff00ff00
            for _ in range(40):
                triangle(q, positions, 0xffff0000)
            qmp(f, 'quit')
            q.proc.wait(timeout=10)
            checks['queued_depth_teardown_exits_cleanly'] = q.proc.returncode == 0
            f.close()
            s.close()
        finally:
            log = q.close()
    print(json.dumps({'checks': checks, 'failures': sum(not x for x in checks.values()),
                      'log_tail': log[-1200:]}, indent=2))
    return any(not x for x in checks.values())


if __name__ == '__main__':
    raise SystemExit(main())
