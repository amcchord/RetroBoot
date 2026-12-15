#!/usr/bin/env python3
"""Actual GPU/coherence boundaries for opt-in selective 2D synchronization.

Uses no guest software. --enabled selects the default-off device property;
pixel expectations are the same with either barrier implementation.
"""
import argparse,json,re,socket,struct,tempfile
from pathlib import Path
from qtest_r100 import QTest,cfg_w,reg_w,reg_r,f2u
from qtest_coherent_vram import setup,qmp

FB=0x84000000

class Device:
 def __init__(self,a):
  self.tmp=tempfile.TemporaryDirectory(prefix='rb-2d-boundary-');self.dir=Path(self.tmp.name)
  self.q=QTest(a.qemu,['-L',a.support,'-qmp','unix:'+str(self.dir/'qmp.sock')+',server=on,wait=off'],',x-coherent-vram=on,x-depth-memory=on'+(',x-selective-2d-sync=on'if a.enabled else''))
  cfg_w(self.q,0x10,FB);cfg_w(self.q,0x18,0x88000000);cfg_w(self.q,4,7);reg_w(self.q,0x148,0x01ff0000)
  self.s=socket.socket(socket.AF_UNIX);self.s.settimeout(15);self.s.connect(str(self.dir/'qmp.sock'));self.f=self.s.makefile('rw');self.f.readline();qmp(self.f,'qmp_capabilities')
  children=qmp(self.f,'qom-list',{'path':'/machine/peripheral-anon'});self.path='/machine/peripheral-anon/'+next(x['name']for x in children if x['type']=='child<ati-vga>')
 def stats(self):
  s=qmp(self.f,'qom-get',{'path':self.path,'property':'x-accel-stats'});return{k:int(v)for k,v in re.findall(r'(\w+)=(\d+)',s)}
 def close(self):
  self.f.close();self.s.close();log=self.q.close();self.tmp.cleanup();return log
 def color(self,mc=0,w=16,h=16):
  setup(self.q,mc=mc);reg_w(self.q,0x1c48,w);reg_w(self.q,0x1c44,(w-1)|((h-1)<<16))
 def depth(self,mc=0x10000):
  reg_w(self.q,0x1c3c,(6<<10)|(1<<8));reg_w(self.q,0x1c24,mc);reg_w(self.q,0x1c28,16);reg_w(self.q,0x1c2c,2|(1<<4)|(1<<30))
 def rect(self,color,z=.25,x=0,y=0,w=16,h=16):
  v=[]
  for px,py in[(x,y),(x+w,y),(x,y+h),(x+w,y),(x+w,y+h),(x,y+h)]:v +=[f2u(float(px)),f2u(float(py)),f2u(z),f2u(1.),color]
  packet=[0xc0002900|((len(v)+1)<<16),(1<<31)|1|(1<<3),4|(3<<4)|(6<<16)]+v
  for i,value in enumerate(packet):reg_w(self.q,0x1000+4*i,value)
 def pixel(self,mc=0,x=4,y=4,pitch=16):return struct.unpack('<I',self.q.read(FB+mc+(y*pitch+x)*4,4))[0]
 def blit(self,src,dst,w=1,h=1,sx=0,sy=0,dx=0,dy=0,sp=64,dp=64,direction=3,clip=(0,0,16,16),trigger=True):
  left,top,right,bottom=clip;gmc=(6<<8)|(15<<4)|(3<<12)|(0xcc<<16)|(2<<24)|(1<<28)|3
  values=[(0x146c,gmc),(0x1428,((sp//64)<<22)|(src>>10)),(0x142c,((dp//64)<<22)|(dst>>10)),(0x16ec,(top<<16)|left),(0x16f0,(bottom<<16)|right),(0x16cc,0xffffffff),(0x16c0,direction),(0x1590,(sx<<16)|sy),(0x1594,(dx<<16)|dy)]
  for reg,value in values:reg_w(self.q,reg,value)
  if trigger:reg_w(self.q,0x1598,(w<<16)|h)
 def aic(self):
  table,ram,mc=0x1200000,0x1300000,0x02000000
  self.q.write(table,struct.pack('<I',ram))
  for reg,value in[(0x1d8,table),(0x1dc,mc),(0x1e0,mc+4095),(0x1d0,1)]:reg_w(self.q,reg,value)
  return ram,mc


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--enabled',action='store_true');p.add_argument('--json');a=p.parse_args()
 records=[]
 def record(name,condition,**detail):
  row={'name':name,'pass':bool(condition),**detail};records.append(row);print(json.dumps(row),flush=True);assert condition,row
 def execute(fn):
  d=Device(a)
  try:fn(d)
  finally:d.close()
 def basic(d):
  d.color();d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);reg_r(d.q,0xe40);before=d.stats();d.blit(0,0x8000,16,16);after=d.stats();want=1 if a.enabled else 2
  record('only_overlapping_color_is_materialized',after['readbacks']-before['readbacks']==want,before=before,after=after,expected_delta=want)
  actual=[d.pixel(mc)for mc in(0,0x4000,0x8000)];record('copied_and_deferred_color_pixels',actual==[0xffff0000,0xff00ff00,0xffff0000],actual=[hex(x)for x in actual])
 execute(basic)
 def retained(d):
  d.q.write(FB+0x10000,struct.pack('<I',0x5affffff)*256);d.q.write(FB+0x50000,struct.pack('<I',0xff112233)*256);d.color();d.depth();d.rect(0xffff0000);reg_r(d.q,0xe40);before=d.stats();d.blit(0x50000,0x60000);after=d.stats();want=0 if a.enabled else 1
  record('unrelated_2d_retains_depth_until_actual_cpu_fetch',after['depth_readbacks']-before['depth_readbacks']==want,before=before,after=after,expected_delta=want)
  z=d.pixel(0x10000);record('retained_depth_cpu_fetch_is_real_gpu_value',abs((z&0xffffff)-0x400000)<=1 and z>>24==0x5a,actual=hex(z))
  d.rect(0xff0000ff,z=.2);reg_r(d.q,0xe40);at=FB+0x10000+(4*16+4)*4;d.q.write(at+3,b'\x6b');z=d.pixel(0x10000)
  record('one_byte_cpu_store_preserves_new_gpu_depth',abs((z&0xffffff)-round(.2*0xffffff))<=1 and z>>24==0x6b,actual=hex(z))
  d.rect(0xff00ff00,z=.1);reg_r(d.q,0xe40);z=d.pixel(0x10000);record('gpu_reimports_cpu_stencil_byte',abs((z&0xffffff)-round(.1*0xffffff))<=1 and z>>24==0x6b,actual=hex(z))
 execute(retained)
 def aliases(d):
  d.q.write(FB+0x10000,struct.pack('<I',0x5affffff)*256);d.q.write(FB+0x50000,struct.pack('<I',0x7cffffff));d.color();d.depth();d.rect(0xffff0000);d.blit(0x50000,0x10000,dx=4,dy=4);d.rect(0xff00ff00,z=.75);reg_r(d.q,0xe40)
  point,neighbor=d.pixel(),d.pixel(x=5);z=d.pixel(0x10000);record('2d_partial_depth_write_preserves_neighbor_and_stencil',point==0xff00ff00 and neighbor==0xffff0000 and z>>24==0x7c,point=hex(point),neighbor=hex(neighbor),depth=hex(z))
  d.color(0x10000);d.rect(0x39ffffff,z=.5);d.color();d.depth();d.rect(0xff0000ff,z=.9);reg_r(d.q,0xe40);point=d.pixel();z=d.pixel(0x10000)
  record('physical_depth_color_depth_alias_orders_both_owners',point==0xff0000ff and z>>24==0x39,point=hex(point),depth=hex(z))
 execute(aliases)
 def reverse(d):
  original=[0xff000000|((x*13)<<16)|((y*11)<<8)|((x+y)*7)for y in range(16)for x in range(16)];d.q.write(FB,b''.join(struct.pack('<I',v)for v in original));d.color();d.rect(0xff0000ff,x=0,y=0,w=2,h=2);reg_r(d.q,0xe40)
  expected=original[:]
  for y in range(2):
   for x in range(2):expected[y*16+x]=0xff0000ff
  snapshot=expected[:]
  for y in range(8,12):
   for x in range(8,12):expected[y*16+x]=snapshot[(y-1)*16+x-2]
  d.blit(0,0,w=8,h=6,sx=11,sy=11,dx=13,dy=12,direction=0,clip=(8,8,12,12));raw=d.q.read(FB,1024);got=list(struct.unpack('<256I',raw));record('clipped_reverse_overlapping_copy_is_exact_snapshot',got==expected,first_mismatch=next((i for i,(x,y)in enumerate(zip(got,expected))if x!=y),None))
 execute(reverse)
 def aic_color(d):
  ram,mc=d.aic();d.q.write(ram,bytes(4096));d.q.write(FB+0x50000,struct.pack('<I',0xff102030));d.color(mc);d.rect(0xffff0000);before=d.stats();d.blit(0x50000,0x60000);after=d.stats();point=struct.unpack('<I',d.q.read(ram+(4*16+4)*4,4))[0]
  record('owned_external_color_forces_full_barrier',after['readbacks']-before['readbacks']==1 and point==0xffff0000,before=before,after=after,external_pixel=hex(point))
 execute(aic_color)
 def aic_depth(d):
  ram,mc=d.aic();d.q.write(ram,struct.pack('<I',0x5affffff)*256);d.q.write(FB+0x50000,struct.pack('<I',0xff102030));d.color();d.depth(mc);d.rect(0xffff0000);before=d.stats();d.blit(0x50000,0x60000);after=d.stats();z=struct.unpack('<I',d.q.read(ram+(4*16+4)*4,4))[0]
  record('owned_external_depth_forces_full_barrier',after['depth_readbacks']-before['depth_readbacks']==1 and abs((z&0xffffff)-0x400000)<=1 and z>>24==0x5a,before=before,after=after,external_depth=hex(z))
 execute(aic_depth)
 def pending(d):
  w,h,b,c=1920,2048,0x1000000,0x1ff0000;d.q.write(FB+c,struct.pack('<I',0xff00ff00));d.color(0,w,h);d.rect(0xff0000ff,w=w,h=h);assert d.pixel(0,pitch=w)==0xff0000ff
  for reg,value in[(0xe0,0),(0x200,((w//8-1)<<16)|(w//8+19)),(0x208,((h-1)<<16)|(h+29)),(0x224,0),(0x228,0),(0x22c,w//8),(0x54,0x8000),(0x50,0x03000000|(6<<8)),(0x40,1)]:reg_w(d.q,reg,value)
  d.q.cmd('clock_step 20000000');d.color(0,w,h);d.rect(0xff0000ff,w=w,h=h);d.color(b,w,h);d.rect(0xffff0000,w=w,h=h)
  d.blit(c,0,sp=64,dp=w*4,clip=(0,0,w,h),trigger=False);before=d.stats();reg_w(d.q,0x224,b);reg_w(d.q,0x1598,(1<<16)|1);after=d.stats()
  record('pending_flip_snapshot_join_was_actually_exercised',after['joined']>before['joined'],before=before,after=after)
  old,other,new=d.pixel(0,x=0,y=0,pitch=w),d.pixel(0,pitch=w),d.pixel(b,pitch=w);record('pending_flip_then_old_front_write_preserves_both_frames',[old,other,new]==[0xff00ff00,0xff0000ff,0xffff0000],pixels=[hex(v)for v in(old,other,new)])
  out=d.dir/'scanout.ppm';qmp(d.f,'screendump',{'filename':str(out)});magic,size,maximum,pixels=out.read_bytes().split(b'\n',3);actual=list(pixels[(4*w+4)*3:(4*w+4)*3+3]);record('actual_scanout_uses_landed_new_front',magic==b'P6'and size==b'1920 2048'and maximum==b'255'and actual==[255,0,0],geometry=size.decode(),pixel=actual)
 execute(pending)
 result={'enabled':a.enabled,'checks':records,'pass':True}
 if a.json:Path(a.json).write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps({'enabled':a.enabled,'cases':len(records),'pass':True}))

if __name__=='__main__':main()
