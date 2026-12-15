#!/usr/bin/env python3
"""Independent textures sharing a VGA dirty-log page must all see CPU writes."""
import argparse,json,struct,socket,tempfile,re
from pathlib import Path
from qtest_r100 import QTest,cfg_w,reg_w,reg_r,f2u,FB_BUS,MMIO_BUS
from qtest_coherent_vram import qmp
TARGET=0x100000
TEX=(0x200000,0x200400,0x202000,0x204000,0x205400,0x208000,0x208020,0x02000000,0x201000)

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--coherent',action='store_true');p.add_argument('--json');a=p.parse_args();records=[]
 with tempfile.TemporaryDirectory(prefix='rb-tex-pages-')as tmp:
  path=Path(tmp)/'qmp.sock';q=QTest(a.qemu,['-L',a.support,'-qmp','unix:'+str(path)+',server=on,wait=off'],',x-coherent-vram=on'if a.coherent else'')
  s=socket.socket(socket.AF_UNIX);s.settimeout(15);s.connect(str(path));f=s.makefile('rw');f.readline();qmp(f,'qmp_capabilities');children=qmp(f,'qom-list',{'path':'/machine/peripheral-anon'});device='/machine/peripheral-anon/'+next(x['name']for x in children if x['type']=='child<ati-vga>')
  def stats():return {k:int(v)for k,v in re.findall(r'(\w+)=(\d+)',qmp(f,'qom-get',{'path':device,'property':'x-accel-stats'}))}
  def mode(offset,pitch=2):
   for reg,val in [(0x200,(1<<16)|21),(0x208,(15<<16)|45),(0x228,0),(0x22c,pitch),(0x54,0x8000),(0x50,0x03000000|(6<<8)),(0x224,offset)]:reg_w(q,reg,val)
   q.cmd('clock_step 20000000')
  def write(n,color):q.write(FB_BUS+TEX[n],struct.pack('<I',color)*64)
  def sample(n):
   reg_w(q,0x1c5c,TEX[n]);v=[]
   for x,y,u,t in[(0.,0.,0.,0.),(16.,0.,1.,0.),(0.,16.,0.,1.)]:v+=[f2u(x),f2u(y),f2u(.25),0xffffffff,f2u(u),f2u(t)]
   packet=[0xc0002900|((len(v)+1)<<16),(1<<31)|(1<<3)|(1<<7),4|(3<<4)|(3<<16)]+v
   for i,value in enumerate(packet):reg_w(q,0x1000+4*i,value)
   reg_r(q,0xe40);raw=q.read(FB_BUS+TARGET+(4*16+4)*4,4);return int.from_bytes(raw,'big')
  def check(name,n,want):
   got=sample(n);row=dict(name=name,texture=n,expected=hex(want),actual=hex(got),pass_=got==want);records.append(row);print(json.dumps(row),flush=True)
  try:
   cfg_w(q,0x10,FB_BUS);cfg_w(q,0x18,MMIO_BUS);cfg_w(q,4,7)
   for reg,val in{0x148:0x01ff0000,0xb00:0,0x1c40:TARGET,0x1c48:16|(2<<18),0x1c3c:6<<10,0x26c0:0,0x1c44:15|(15<<16),0x1d84:0xffffffff,0x1c4c:(2<<8)|30,0x2140:1<<8,0x1c50:0,0x740:15<<28,0x1c60:10<<10,0x1c64:5<<8,0x1c38:(1<<4)|(1<<12),0x1c58:6|(3<<8)|(3<<12),0x1c54:0}.items():reg_w(q,reg,val)
   mode(TARGET)
   for n,color in enumerate([0xffff0000,0xff00ff00,0xff00ffff]):write(n,color);check('initial cache',n,color)
   before=stats();write(0,0xff0000ff);write(1,0xffff00ff);check('first shared page write',0,0xff0000ff);check('second shared page write',1,0xffff00ff);c0=stats();check('unrelated page retained',2,0xff00ffff);after=stats();records.append(dict(name='unrelated texture actually takes clean cache hit',pass_=after['tex_clean_hits']==c0['tex_clean_hits']+1 and after['tex_uploads']==c0['tex_uploads'],before=c0,after=after))
   write(0,0xffffffff);write(1,0xff000000);check('reverse first shared page write',1,0xff000000);check('reverse second shared page write',0,0xffffffff);check('unrelated page retained reverse',2,0xff00ffff)
   write(0,0xffff0000);check('display-consumption warm cache',0,0xffff0000);write(0,0xff0000ff)
   # Only B's bytes are scanned, but VGA clears the whole dirty page shared
   # with A. A cache entry just outside the viewport must be invalidated too.
   mode(TEX[1])
   for i in range(2):
    q.cmd('clock_step 20000000');qmp(f,'screendump',{'filename':str(Path(tmp)/('display%d.ppm'%i))})
   raw=(Path(tmp)/'display1.ppm').read_bytes();magic,size,maximum,data=raw.split(b'\n',3);records.append(dict(name='actual VGA consumer scanned B',pass_=magic==b'P6'and size==b'16 16'and data[:3]==bytes(3),geometry=size.decode(),pixel=list(data[:3])))
   mode(TARGET);check('same-page texture outside prior viewport survives VGA consumption',0,0xff0000ff)
   # The cache length includes every mip, not just the level sampled now.
   q.write(FB_BUS+TEX[3],struct.pack('<I',0xffff0000)*1400);write(4,0xff00ff00)
   reg_w(q,0x1c58,6|(5<<8)|(5<<12));reg_w(q,0x1c54,5<<16);check('full mip span warm top level',3,0xffff0000)
   reg_w(q,0x1c58,6|(3<<8)|(3<<12));reg_w(q,0x1c54,0);check('texture alias in a later mip warm',4,0xff00ff00);write(4,0xff0000ff)
   reg_w(q,0x1c58,6|(5<<8)|(5<<12));reg_w(q,0x1c54,5<<16);check('unchanged top level after later mip write',3,0xffff0000)
   reg_w(q,0x1c58,6|(3<<8)|(3<<12));reg_w(q,0x1c54,0);check('later mip alias sees updated bytes',4,0xff0000ff)
   # A 1x1 texture lies wholly in an NPOT texture's row padding.
   raw=bytearray([0x6d])*512
   for y in range(8):raw[y*64:y*64+32]=struct.pack('<I',0xffff0000)*8
   q.write(FB_BUS+TEX[5],raw);q.write(FB_BUS+TEX[6],struct.pack('<I',0xff00ff00)*8)
   def npot():
    reg_w(q,0x1c58,6|(1<<7));reg_w(q,0x1d04,7|(7<<16));reg_w(q,0x1d08,32)
   npot();check('NPOT padded texture warm',5,0xffff0000);reg_w(q,0x1c58,6);check('texture in row padding warm',6,0xff00ff00);q.write(FB_BUS+TEX[6],struct.pack('<I',0xff0000ff)*8)
   npot();check('NPOT pixels unchanged after padding write',5,0xffff0000);reg_w(q,0x1c58,6);check('padding alias sees updated bytes',6,0xff0000ff)
   # AIC page-table writes do not change the ATI register identity. External
   # texture bytes must always be compared through the current translation.
   ram0,ram1,table=0x1300000,0x1310000,0x1200000
   q.write(ram0,struct.pack('<I',0xff00ff00)*64);q.write(ram1,struct.pack('<I',0xff0000ff)*64);q.write(table,struct.pack('<I',ram0))
   for reg,val in [(0x1d8,table),(0x1dc,TEX[7]),(0x1e0,TEX[7]+4095),(0x1d0,1),(0x1c58,6|(3<<8)|(3<<12))]:reg_w(q,reg,val)
   check('AIC texture before page-table remap',7,0xff00ff00);q.write(table,struct.pack('<I',ram1));check('AIC texture after table-only remap',7,0xff0000ff)
   reg_w(q,0x1d0,0);write(0,0xffff0000);check('indexed write warm texture',0,0xffff0000)
   for i in range(64):reg_w(q,0,(1<<31)|TEX[0]|(i*4));reg_w(q,4,0xff0000ff)
   backing=q.read(FB_BUS+TEX[0],4);records.append(dict(name='indexed aperture actually wrote VRAM',pass_=backing==struct.pack('<I',0xff0000ff),actual=backing.hex()))
   check('indexed CPU write invalidates cached texture',0,0xff0000ff)
   write(8,0xffff0000);check('last-row page warm texture',8,0xffff0000);write(8,0xff0000ff)
   # Request a pitch narrower than visible pixels. Common VGA may reject it
   # and retain a safe pitch; either way the final row's page must not hide
   # the CPU update when scanout returns to the original target.
   mode(0x200e00,pitch=1)
   for i in range(2):
    q.cmd('clock_step 20000000');qmp(f,'screendump',{'filename':str(Path(tmp)/('narrow%d.ppm'%i))})
   raw=(Path(tmp)/'narrow1.ppm').read_bytes();magic,size,maximum,data=raw.split(b'\n',3);records.append(dict(name='narrow-pitch request retains actual visible dimensions',pass_=magic==b'P6'and size==b'16 16',geometry=size.decode()))
   mode(TARGET);check('last-row dirty-page texture remains current',8,0xff0000ff)




  finally:f.close();s.close();log=q.close()
 result={'coherent':a.coherent,'cases':records,'failures':sum(not r['pass_']for r in records),'stats_before_shared':before,'stats_after_shared':after,'log_tail':log[-1000:]}
 if a.json:Path(a.json).write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps({'checks':len(records),'failures':result['failures']}));return bool(result['failures'])
if __name__=='__main__':raise SystemExit(main())
