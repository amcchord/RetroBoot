#!/usr/bin/env python3
"""Enabled depth-memory paths reject unsupported storage/layout without drawing."""
import argparse
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'emulator/tests'))
from qtest_osx_sleep import RSP
from qtest_r100 import QTest, cfg_w, reg_w
from qtest_coherent_vram import setup, triangle, qmp


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--qemu', required=True)
    ap.add_argument('--support', required=True)
    args = ap.parse_args()
    results = {}
    # Every case uses a fresh process: a fatal enabled-path error must stay
    # sticky, rather than resetting into an apparently valid stale snapshot.
    cases = {
        'float_depth_format': (0x10000, 16, 3 | (1 << 4) | (1 << 30), 1 << 8),
        'tiled_depth_storage': (0x10000, 16 | (1 << 16), 2 | (1 << 4) | (1 << 30), 1 << 8),
        'd16_stencil_layout': (0x10000, 16, (1 << 4) | (1 << 30), (1 << 8) | (1 << 7)),
        'simultaneous_color_depth_alias': (0, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'recursive_mmio_backing': (0x88000000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'readonly_rom_backing': (0xfff00000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'partial_cache_address': (0x10000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'partial_cache_mask': (0x10000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'missing_cache_mask': (0x10000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'partial_cache_count': (0x10000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'partial_cache_row': (0x10000, 24, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'cache_extent_too_large': (0x10000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
        'cache_crosses_ram_end': (0x07fff000, 16, 2 | (1 << 4) | (1 << 30), 1 << 8),
    }
    for flag in (0x4000,0x8000,0x40000000,0x80000000):
        cases['cache_flag_%08x'%flag]=(0x10000,16,2|(1<<4)|(1<<30),1<<8)
    for name, (offset, pitch, zs, enable) in cases.items():
        with tempfile.TemporaryDirectory(prefix='rb-depth-error-') as tmp:
            monitor = str(Path(tmp) / 'qmp.sock')
            q = QTest(args.qemu, ['-L', args.support, '-qmp',
                      'unix:' + monitor + ',server=on,wait=off', '-gdb',
                      'unix:'+tmp+'/gdb.sock,server=on,wait=off'],
                      dev_extra=',x-coherent-vram=on,x-depth-memory=on')
            try:
                cfg_w(q, 0x10, 0x84000000)
                cfg_w(q, 0x18, 0x88000000)
                cfg_w(q, 0x04, 7)
                reg_w(q, 0x148, 0x01ff0000)
                setup(q)
                q.write(0x84000000, struct.pack('<I', 0xff102030)*256)
                reg_w(q, 0x1c3c, (6 << 10) | enable)
                reg_w(q, 0x1c24, offset)
                reg_w(q, 0x1c28, pitch)
                reg_w(q, 0x1c2c, zs)
                if name=='cache_crosses_ram_end':reg_w(q,0x1c44,15|(127<<16))
                # Start an original bare-PPC branch-to-self loop,
                # with interrupts disabled. A real running VM must transition
                # to internal-error; prelaunch has no running CPU to stop.
                r = RSP(Path(tmp)/'gdb.sock')
                r.send('qSupported:multiprocess+;xmlRegisters=ppc')
                q.write(0x1000, struct.pack('>I',0x48000000))
                assert r.send('P40=00001000') == 'OK'
                assert r.send('P41=00001000') == 'OK'
                r.send('c',response=False)
                time.sleep(.01)
                if 'cache_' in name:
                    q.write(0x84010000, struct.pack('<I',0x00400000)*24*16)
                    reg_w(q,0x1c34,0x2da0)
                    reg_w(q,0x1c30,0x00ffffff)
                    first=0x2da1 if name=='partial_cache_address' else 0x2da0
                    mask=(int(name.split('_')[-1],16) if name.startswith('cache_flag_') else 0x55555555 if name=='partial_cache_mask' else 0)
                    count=(0x40000000 if name=='cache_extent_too_large' else 16 if name=='cache_crosses_ram_end' else 1 if name=='partial_cache_count' else 2)
                    packet=([0xc0013200,first,count] if name=='missing_cache_mask'
                            else [0xc0023200,first,count,mask])
                    for i,val in enumerate(packet):reg_w(q,0x1000+i*4,val)
                else:
                    triangle(q, [(0.,0.,.25),(16.,0.,.25),(0.,16.,.25)], 0xffff0000)
                s = socket.socket(socket.AF_UNIX)
                s.settimeout(5)
                s.connect(monitor)
                f = s.makefile('rw')
                f.readline()
                qmp(f, 'qmp_capabilities')
                deadline = time.monotonic()+3
                while True:
                    state = qmp(f, 'query-status')
                    if state['status'] == 'internal-error' or time.monotonic() >= deadline:
                        break
                    time.sleep(.01)
                actual = struct.unpack('<I', q.read(0x84000000+(4*16+4)*4,4))[0]
                depth_unchanged = (struct.unpack('<I',q.read(0x84010000,4))[0] == 0x00400000 if 'cache_' in name else True)
                results[name] = {'state': state['status'], 'pixel': hex(actual), 'depth_unchanged': depth_unchanged,
                    'pass': state['status'] == 'internal-error' and actual == 0xff102030 and depth_unchanged}
                f.close()
                s.close()
                r.s.close()
            finally:
                log = q.close()
                results[name]['log_tail'] = log[-800:]
    print(json.dumps({'checks': results,
        'failures': sum(not x['pass'] for x in results.values())}, indent=2))
    return any(not x['pass'] for x in results.values())


if __name__ == '__main__':
    raise SystemExit(main())
