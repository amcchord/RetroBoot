#!/usr/bin/env python3
"""Original R100 normal-bearing vertex layout controls, without guest assets.

The primary R100 emitter places normal XYZ after position and before colors
and texture coordinates. Native Chess uses the same normal/STQ format.
"""
import argparse,json,struct,sys
from qtest_r100 import QTest,cfg_w,reg_w,reg_r
from qtest_coherent_vram import setup,pixel


def f(value):return struct.unpack('<I',struct.pack('<f',value))[0]


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--coherent',action='store_true');a=p.parse_args()
 q=QTest(a.qemu,['-L',a.support],dev_extra=',x-coherent-vram=on' if a.coherent else '');results={}
 def emit(normals,kind):
  q.write(0x84000000,bytes(4096));reg_w(q,0x1c38,0)
  fmt=(1<<31)|1|((1<<18)if normals else 0)
  if kind=='packed':fmt|=1<<3
  if kind=='float':fmt|=2|4
  if kind=='texture':
   fmt|=(1<<7)|(1<<14)
   tex=bytearray(64);tex[0:8]=bytes.fromhex('ffff0000ff00ff00');tex[32:40]=bytes.fromhex('ff0000ffffffffff');q.write(0x84200000,tex)
   for reg,v in {0x1c58:6|(1<<8)|(1<<12)|(2<<26),0x1c54:0,0x1c5c:0x200000,0x1c60:10<<10,0x1c64:5<<8,0x1c38:(1<<4)|(1<<12)}.items():reg_w(q,reg,v)
  data=[]
  for x,y in [(0.,0.),(16.,0.),(0.,16.)]:
   data += [f(x),f(y),f(.25),f(1.)]
   if normals:data += [f(0.),f(0.),f(1.)]
   if kind=='packed':data += [0xff00ff00]
   if kind=='float':data += [f(0.),f(1.),f(0.),f(1.)]
   if kind=='texture':data += [f(.75),f(.25),f(1.)]
  packet=[0xc0002900|((len(data)+1)<<16),fmt,4|(3<<4)|(1<<9)|(3<<16)]+data
  for i,v in enumerate(packet):reg_w(q,0x1000+4*i,v)
  reg_r(q,0xe40);actual=struct.unpack('<I',pixel(q,4,4))[0];name=kind+('_normal'if normals else '_legacy');results[name]={'pass':actual==0xff00ff00,'expected':'0xff00ff00','actual':hex(actual),'vfmt':hex(fmt)}
 try:
  cfg_w(q,0x10,0x84000000);cfg_w(q,0x18,0x88000000);cfg_w(q,0x04,7);reg_w(q,0x148,0x01ff0000);setup(q)
  matrix=((1./8,0.,0.,-1.),(0.,1./8,0.,-1.),(0.,0.,1.,0.),(0.,0.,0.,1.));reg_w(q,0x2200,(1<<16)|16)
  for row in matrix:
   for value in row:reg_w(q,0x2204,f(value))
  reg_w(q,0x2258,1);reg_w(q,0x2260,4);reg_w(q,0x226c,0);reg_w(q,0x2140,0);reg_w(q,0x1c50,1<<16);reg_w(q,0x1c4c,(2<<8)|(3<<1)|(3<<3)|(3<<24))
  for reg,value in [(0x1d98,8.),(0x1d9c,8.),(0x1da0,8.),(0x1da4,8.),(0x1da8,1.),(0x1dac,0.)]:reg_w(q,reg,f(value))
  for normal,kind in [(False,'packed'),(True,'packed'),(True,'float'),(False,'texture'),(True,'texture')]:emit(normal,kind)
 finally:q.close()
 print(json.dumps({'coherent':a.coherent,'checks':results,'failures':sum(not x['pass']for x in results.values())},indent=2))
 if any(not x['pass']for x in results.values()):sys.exit(1)

if __name__=='__main__':main()
