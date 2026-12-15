#!/usr/bin/env python3
"""A CRTC view of physical depth bytes must observe real GPU depth contents."""
import argparse
import json
from pathlib import Path
import socket
import struct
import tempfile

from qtest_r100 import QTest, cfg_w, reg_w
from qtest_coherent_vram import setup, triangle, qmp


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu', required=True)
    p.add_argument('--support', required=True)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix='rb-depth-scanout-') as tmp:
        monitor = str(Path(tmp)/'qmp.sock')
        q = QTest(a.qemu, ['-L',a.support,'-qmp',
                  'unix:'+monitor+',server=on,wait=off'],
                  dev_extra=',x-coherent-vram=on,x-depth-memory=on')
        try:
            cfg_w(q,0x10,0x84000000)
            cfg_w(q,0x18,0x88000000)
            cfg_w(q,0x04,7)
            reg_w(q,0x148,0x01ff0000)
            setup(q)
            for reg,val in {0x1c48:64,0x1c44:63|(63<<16),
                    0x1c3c:(6<<10)|(1<<8),0x1c24:0x10000,
                    0x1c28:64,0x1c2c:2|(1<<4)|(1<<30)}.items():
                reg_w(q,reg,val)
            q.write(0x84010000,struct.pack('<I',0x00ffffff)*4096)
            triangle(q,[(0.,0.,.25),(64.,0.,.25),(0.,64.,.25)],0xffff0000)
            for reg,val in {0xe0:0,0x200:(7<<16)|39,0x208:(63<<16)|108,
                    0x224:0x10000,0x228:0,0x22c:8,0x54:0x8000,
                    0x50:0x03000000|(6<<8)}.items():
                reg_w(q,reg,val)
            # A virtual vblank invokes the actual scanout sync callback.
            # No CPU aperture read is allowed to materialize depth for it.
            reg_w(q,0x40,1)  # Explicitly arm/run the real vblank callback.
            q.cmd('clock_step 20000000')
            s=socket.socket(socket.AF_UNIX)
            s.settimeout(10)
            s.connect(monitor)
            f=s.makefile('rw')
            f.readline()
            qmp(f,'qmp_capabilities')
            out=Path(tmp)/'scanout.ppm'
            qmp(f,'screendump',{'filename':str(out)})
            magic,geometry,maximum,pixels=out.read_bytes().split(b'\n',3)
            assert (magic,geometry,maximum)==(b'P6',b'64 64',b'255')
            actual=list(pixels[(4*64+4)*3:(4*64+4)*3+3])
            # D24 quantization differs by one scalar unit across real host
            # drivers. Compare the packed depth scalar, never RGB channels.
            # Fetch only AFTER capture so the CPU cannot materialize depth for
            # a broken scanout callback; RGB must exactly match those bytes.
            depth=struct.unpack('<I',q.read(0x84010000+(4*64+4)*4,4))[0]
            packed=(actual[0]<<16)|(actual[1]<<8)|actual[2]
            far=list(pixels[(60*64+60)*3:(60*64+60)*3+3])
            passed=(abs(packed-0x400000)<=1 and depth==packed and
                    far==[255,255,255])
            f.close()
            s.close()
        finally:
            log=q.close()
    print(json.dumps({'expected_packed_d24':0x400000,'max_scalar_error':1,
                      'actual_packed_d24':packed,'physical_depth_word':depth,
                      'actual':actual,'far_exact':far,'pass':passed,
                      'log_tail':log[-1000:]},indent=2))
    return not passed


if __name__=='__main__':
    raise SystemExit(main())
