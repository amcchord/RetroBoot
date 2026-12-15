#!/usr/bin/env python3
"""Independent packed-byte/domain controls through the actual GPU model."""
import argparse,json,struct,sys,hashlib
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--tests',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--legacy',action='store_true');a=p.parse_args();sys.path.insert(0,str(a.tests))
from qtest_r100 import QTest,cfg_w,reg_w,FB_BUS,MMIO_BUS
from qtest_texture_edges import sample
from qtest_yuv422 import reference
from qtest_agp import bridge_write
PAIRS=[(216,216,128,128),(28,28,128,128),(81,145,90,240),(100,150,220,17)]
ENDIAN=[0,1,3,2]
SELECTORS=[(0,0),(1,0),(2,0),(3,0),(0,1),(0,2),(0,3),(1,2),(2,1),(3,3)]
RAM0,RAM1,TABLE,GART=0x1300000,0x1310000,0x1200000,0x1210000

def wire(fmt,reverse=False):
 pairs=PAIRS[::-1]if reverse else PAIRS
 return bytes(z for y0,y1,u,v in pairs for z in ((y0,u,y1,v)if fmt==10 else(u,y0,v,y1)))+bytes([0x6b])*16

def want(raw,fmt,x,swap):
 at=(x//2)*4;b=[raw[at+(i^swap)]for i in range(4)]
 y,u,v=(b[2 if x&1 else 0],b[1],b[3])if fmt==10 else(b[3 if x&1 else 1],b[0],b[2])
 return reference(y,u,v)

a.out.mkdir(parents=True,exist_ok=False);all_results=[]
for mode in (['default-off']if a.legacy else['default-off','explicit-off','on']):
 prop=''if mode=='default-off'else',x-yuv-ram-byte-order='+('on'if mode=='on'else'off')
 q=QTest(a.qemu,['-L',a.support,'-global','uni-north-pci-pcihost.x-agp-compat=on'],',x-agp=on,x-coherent-vram=on,x-yuv16-aperture-view=on,x-i8-byte-order=on'+prop);q.s.settimeout(20);records=[]
 try:
  cfg_w(q,0x10,FB_BUS);cfg_w(q,0x18,MMIO_BUS);cfg_w(q,4,7)
  for reg,val in {0x148:0x01ff0000,0xb00:0,0x1c40:0x100000,0x1c48:16|(2<<18),0x1c3c:6<<10,0x26c0:0,0x1c44:15|(15<<16),0x1d84:0xffffffff,0x1c4c:(2<<8)|30,0x2140:1<<8,0x1c50:0,0x740:15<<28,0x1c60:10<<10,0x1c64:5<<8,0x1c38:(1<<4)|(1<<12),0x1d04:7,0x1d08:0}.items():reg_w(q,reg,val)
  q.write(FB_BUS+0x100000,bytes(16*16*4));q.write(GART,struct.pack('<I',RAM0|1))
  for reg,val in [(0x8c,GART|1),(0x90,0),(0x94,0x100)]:bridge_write(q,reg,val)
  def mapping(domain):
   reg_w(q,0x1d0,0);reg_w(q,0x14c,0x103f1000);reg_w(q,0x170,0)
   if domain=='vram':return 0x200000,FB_BUS+0x200000
   if domain=='aic':
    q.write(TABLE,struct.pack('<I',RAM0))
    for r,v in [(0x1d8,TABLE),(0x1dc,0x02000000),(0x1e0,0x02000fff),(0x1d0,1)]:reg_w(q,r,v)
    return 0x02000000,RAM0
   return 0x10000000,RAM0
  def check(name,domain,mc,raw,fmt,fe,oe,ap1,ap0,qualified=True,pixels=range(8)):
   bits=ap1 or ap0;aperture=1 if bits else 0;swap=ENDIAN[fe]^ENDIAN[oe]^(0 if mode=='on'and domain!='vram'and qualified else aperture)
   reg_w(q,0xb00,(ap1<<22)|(ap0<<20));reg_w(q,0x1c58,fmt|(1<<7)|(fe<<26));reg_w(q,0x1c5c,mc|oe)
   got=[]
   for x in pixels:
    actual=sample(q,(x+.5)/8,.5,(2,2),False);expected=want(raw,fmt,x,swap);assert all(abs(u-v)<=2 for u,v in zip(actual,expected)),(mode,name,domain,fmt,fe,oe,ap1,ap0,x,actual,expected)
    got.append(list(actual))
   records.append({'name':name,'domain':domain,'format':fmt,'format_endian':fe,'offset_endian':oe,'aperture1':ap1,'aperture0':ap0,'qualified':qualified,'actual':got})
  for domain in ['vram','aic','agp']:
   mc,physical=mapping(domain)
   for fmt in [10,11]:
    raw=wire(fmt);q.write(physical,raw)
    for fe in range(4):
     for oe in range(4):
      for ap1,ap0 in SELECTORS:check('matrix',domain,mc,raw,fmt,fe,oe,ap1,ap0)
  # Same MC/format/bytes while AIC page tables change. The cache must select
  # the current storage-dependent swap and current physical source contents.
  mc,physical=mapping('aic');raw=wire(11);other=wire(11,True);q.write(RAM0,raw);q.write(RAM1,other)
  check('aic-before-remap','aic',mc,raw,11,0,0,2,0)
  q.write(TABLE,struct.pack('<I',RAM1));check('aic-table-only-remap','aic',mc,other,11,0,0,2,0)
  q.write(TABLE,struct.pack('<I',RAM0));check('aic-valid-return','aic',mc,raw,11,0,0,2,0)
  # AIC source MMIO points at explicit scratch registers, avoiding a recursive
  # status register. This is an existing fetch, not an eligibility callback.
  for i in range(8):reg_w(q,0x15e0+i*4,int.from_bytes(raw[i*4:i*4+4],'little'))
  q.write(TABLE,struct.pack('<I',MMIO_BUS+0x1000))
  reg_w(q,0xb00,2<<22);reg_w(q,0x1c58,11|(1<<7));reg_w(q,0x1c5c,mc+0x5e0)
  # Original DMA may reject MMIO. Preserve its observed output as an OFF/ON
  # equality control, without inventing a decoded scratch-byte oracle.
  records.append({'name':'aic-mmio-rejection-preserves-original','actual':[list(sample(q,(x+.5)/8,.5,(2,2),False))for x in range(8)]})
  q.write(TABLE,struct.pack('<I',RAM0));check('aic-mmio-to-ram-return','aic',mc,raw,11,0,0,2,0)
  # Same MC and raw bytes transition RAM -> local VRAM -> RAM. Changing the
  # framebuffer mapping also moves the current render target's MC address;
  # its actual CPU BAR and bytes stay fixed. This exercises swap/key buckets.
  q.write(FB_BUS,raw);reg_w(q,0x148,0x03ff0200);reg_w(q,0x1c40,0x02100000)
  check('same-mc-ram-to-vram','vram',mc,raw,11,0,0,2,0)
  reg_w(q,0x148,0x01ff0000);reg_w(q,0x1c40,0x100000)
  check('same-mc-vram-to-ram','aic',mc,raw,11,0,0,2,0)
  # The full envelope includes padding outside the final physical RAM page.
  # First-row bytes remain defined even though the original later DMA fails.
  reg_w(q,0x1d0,0);last=0x07fff000;q.write(last,raw);reg_w(q,0x1d04,7|(1<<16));reg_w(q,0x1d08,4096-32)
  # Sample row0 rather than the undefined second row after original DMA failure.
  reg_w(q,0xb00,2<<22);reg_w(q,0x1c58,11|(1<<7));reg_w(q,0x1c5c,last)
  pixels=[]
  for x in range(8):
   actual=sample(q,(x+.5)/8,.25,(2,2),False);expected=want(raw,11,x,1);assert all(abs(u-v)<=2 for u,v in zip(actual,expected)),(mode,'mixed-padding',x,actual,expected);pixels.append(list(actual))
  records.append({'name':'mixed-padding-reject','actual':pixels});reg_w(q,0x1d04,7);reg_w(q,0x1d08,0)
 finally:(a.out/(mode+'.log')).write_text(q.close())
 (a.out/(mode+'.json')).write_text(json.dumps(records,indent=2));all_results.append(records);print(mode,len(records),'PASS',flush=True)
if a.legacy:
 print(json.dumps({'pass':True,'legacy_reference':True,'cases':len(all_results[0])}));raise SystemExit(0)
assert all_results[0]==all_results[1]
# VRAM is identical even while RAM differs by the deliberately active aperture.
vr=lambda xs:[x for x in xs if x.get('domain')=='vram']
assert vr(all_results[0])==vr(all_results[2]);
neg=lambda xs:[x for x in xs if x['name']in ['aic-mmio-rejection-preserves-original','mixed-padding-reject']]
assert neg(all_results[0])==neg(all_results[2]);result={'pass':True,'exe_sha256':hashlib.sha256(Path(a.qemu).read_bytes()).hexdigest(),'cases':sum(map(len,all_results)),'pixel_checks':sum(len(x['actual'])for xs in all_results for x in xs),'default_off_explicit_off_identical':True,'vram_off_on_identical':True,'scope':'Synthetic actual GPU model; no guest media or native performance claim'};(a.out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
