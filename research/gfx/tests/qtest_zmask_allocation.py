#!/usr/bin/env python3
"""Original full-origin ZMASK allocation/padding controls; no guest assets."""
import argparse,json,struct
from qtest_r100 import QTest,cfg_w,reg_w,reg_r
from qtest_coherent_vram import setup,triangle

def main():
 p=argparse.ArgumentParser();p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);a=p.parse_args();checks={}
 for fmt,endian,w,visible,allocated in [(f,e,w,v,h) for f in(16,24) for e in range(4) for w,v,h in ((640,456,464),(800,600,608),(32,17,24))]:
  q=QTest(a.qemu,['-L',a.support],dev_extra=',x-coherent-vram=on,x-depth-memory=on');key='%d-%d-%dx%d-%d'%(fmt,endian,w,visible,allocated)
  try:
   cfg_w(q,0x10,0x84000000);cfg_w(q,0x18,0x88000000);cfg_w(q,4,7);reg_w(q,0x148,0x01ff0000);setup(q)
   reg_w(q,0x1c3c,(6<<10)|(1<<8));reg_w(q,0x1c48,w);reg_w(q,0x1c44,(w-1)|((visible-1)<<16))
   reg_w(q,0x1c24,0x1000000);reg_w(q,0x1c28,w|(endian<<18));reg_w(q,0x1c2c,(0 if fmt==16 else 2)|(1<<4)|(1<<30))
   bpp=2 if fmt==16 else 4;maxz=0xffff if fmt==16 else 0xa5ffffff;raw=struct.pack('<H'if fmt==16 else'<I',maxz);xor=(0,1,3,2)[endian]
   def permute(b):return bytes(b[i^xor] for i in range(len(b)))
   # Four bytes allow all endian permutations even for D16.
   expected=permute(raw*(4//bpp));end=0x85000000+w*allocated*bpp;sentinel=bytes.fromhex('a1b2c3d4');q.write(end,sentinel)
   reg_w(q,0x1c30,maxz);reg_w(q,0x1c34,0x2da0)
   for i,d in enumerate([0xc0023200,0x2da0,w*allocated//128,0x3f803f80]):reg_w(q,0x1000+i*4,d)
   reg_r(q,0xe40)
   samples=[q.read(0x85000000+pos,4) for pos in (0,(visible-1)*w*bpp,(allocated-1)*w*bpp)]
   after=q.read(end,4);checks[key]={'pass':all(v==expected for v in samples) and after==sentinel,'samples':[x.hex()for x in samples],'expected':expected.hex(),'after':after.hex()}
  finally:checks[key]['log_tail']=q.close()[-600:]
 # Retain a larger attachment while clearing an origin band; a GPU color
 # producer in the retained tail must be exported before that full import.
 q=QTest(a.qemu,['-L',a.support],dev_extra=',x-coherent-vram=on,x-depth-memory=on');key='retained-tail-color-producer'
 try:
  cfg_w(q,0x10,0x84000000);cfg_w(q,0x18,0x88000000);cfg_w(q,4,7);reg_w(q,0x148,0x01ff0000);setup(q)
  def clear(h):
   setup(q);reg_w(q,0x1c44,15|((h-1)<<16));reg_w(q,0x1c3c,(6<<10)|(1<<8));reg_w(q,0x1c24,0x10000);reg_w(q,0x1c28,16);reg_w(q,0x1c2c,2|(1<<4)|(1<<30));reg_w(q,0x1c30,0xa5ffffff);reg_w(q,0x1c34,0x2da0)
   for i,d in enumerate([0xc0023200,0x2da0,h//8,0x3f803f80]):reg_w(q,0x1000+i*4,d)
   reg_r(q,0xe40)
  clear(16);q.read(0x84010000,4)
  setup(q,mc=0x10200);triangle(q,[(0.,0.,.5),(16.,0.,.5),(0.,16.,.5)],0x7b654321)
  clear(8)
  inside=q.read(0x84010000+4*16*4,4);tail=q.read(0x84010000+(12*16+4)*4,4);after=q.read(0x84010400,4)
  checks[key]={'pass':inside==struct.pack('<I',0xa5ffffff) and tail==struct.pack('<I',0x7b654321),'inside':inside.hex(),'tail':tail.hex(),'expected_tail':struct.pack('<I',0x7b654321).hex(),'after_retained':after.hex()}
 finally:checks[key]['log_tail']=q.close()[-600:]
 print(json.dumps({'scope':'Actual QEMU/GL device control; no native OS or FPS claim','checks':checks,'failures':sum(not v['pass']for v in checks.values())},indent=2));return any(not v['pass'] for v in checks.values())
if __name__=='__main__':raise SystemExit(main())
