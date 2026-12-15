#!/usr/bin/env python3
"""RAM-source mapping, pixel, depth, and pending-front device controls.

No guest software is used. Both modes run the existing selective2D path;
--enabled adds only the new default-off ordinary-RAM source property.
"""
import argparse,struct,json
from pathlib import Path
from types import SimpleNamespace
import qtest_2d_sync_boundaries as boundaries
from qtest_2d_sync_boundaries import Device,FB
from qtest_r100 import QTest
from qtest_r100 import reg_w,reg_r,cfg_w
from qtest_coherent_vram import qmp
p=argparse.ArgumentParser();p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--enabled',action='store_true');p.add_argument('--agp',action='store_true');a=p.parse_args();rows=[]
class FeatureQTest(QTest):
 def __init__(self,qemu,extra,dev_extra=''):
  options=list(extra)
  if a.agp:options+=['-global','uni-north-pci-pcihost.x-agp-compat=on']
  if a.enabled:options+=['-global','ati-vga.x-selective-2d-ram=on']
  super().__init__(qemu,options,dev_extra+(',x-agp=on'if a.agp else''))
boundaries.QTest=FeatureQTest
def record(n,ok,**details):
 row={'name':n,'pass':bool(ok),**details};rows.append(row);print(json.dumps(row),flush=True);assert ok,row

def execute(name,fn):
 d=Device(SimpleNamespace(qemu=a.qemu,support=a.support,enabled=True))
 try:fn(d)
 finally:Path(name+'.qemu.log').write_text(d.close())
def prep(d,pages=1):
 ram,mc=d.aic();table=0x1200000
 d.q.write(table,b''.join(struct.pack('<I',ram+i*4096)for i in range(pages)));reg_w(d.q,0x1e0,mc+pages*4096-1)
 source=[0x6a000000|((x*13)<<16)|((y*11)<<8)|((x+y)*7)for y in range(16)for x in range(16)];d.q.write(ram,struct.pack('<256I',*source));d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);d.q.write(FB+0x8000,struct.pack('<I',0x59112233)*1024)
 return ram,mc,source

def basic(d):
 ram,mc,source=prep(d);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();expected=0 if a.enabled else 2
 record('ordinary_aic_ram_avoids_unrelated_readbacks',after['readbacks']-before['readbacks']==expected and (not a.enabled or after['mc_ram_hits']==before['mc_ram_hits']+1),before=before,after=after)
 got=list(struct.unpack('<256I',d.q.read(FB+0x8000,1024)));record('all_copied_rgba_and_destination_sentinels',got==source and d.q.read(FB+0x8400,16)==struct.pack('<I',0x59112233)*4)
 record('deferred_gpu_colors_materialize_on_actual_cpu_fetch',d.pixel(0)==0xffff0000 and d.pixel(0x4000)==0xff00ff00)
execute('basic',basic)

def direct(d):
 ram,mc,source=prep(d);reg_w(d.q,0x1d0,0);ram=0x3000000;d.q.write(ram,struct.pack('<256I',*source));d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);before=d.stats();d.blit(ram,0x8000,16,16);after=d.stats();record('direct_bus_ram_path_keeps_pixels',list(struct.unpack('<256I',d.q.read(FB+0x8000,1024)))==source)
 if a.enabled:
  record('direct_bus_ram_qualification_preserves_unrelated_owners',after['mc_ram_hits']==before['mc_ram_hits']+1 and after['readbacks']==before['readbacks'],before=before,after=after,agp=a.agp)
execute('direct',direct)

def vram_alias(d):
 ram,mc,source=prep(d);d.q.write(0x1200000,struct.pack('<I',FB));before=d.stats();d.blit(mc,0x8000,1,1,sx=4,sy=4);after=d.stats();record('aic_ram_to_vram_alias_forces_original_barrier',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after);record('alias_copy_matches_original_agp_or_atomic_dma_rejection',d.pixel(0x8000,x=0,y=0)==0x59112233,agp=a.agp)
execute('vram-alias',vram_alias)

def pte_vram(d):
 ram,mc,source=prep(d);d.q.write(FB+0x90000,struct.pack('<I',ram));reg_w(d.q,0x1d8,FB+0x90000);d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();record('vram_backed_pte_table_is_not_eligibility_ram',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after);record('original_pte_vram_copy_bytes_unchanged',list(struct.unpack('<256I',d.q.read(FB+0x8000,1024)))==[0x59112233]*256)
execute('pte-vram',pte_vram)

def pte_mmio(d):
 ram,mc,source=prep(d);reg_w(d.q,0x1d8,0x88000e40);d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);before=d.stats();d.blit(mc,0x8000,1,1);after=d.stats();record('pte_mmio_has_no_extra_eligibility_status_read',after['readbacks']-before['readbacks']==2 and after['rb_status']==before['rb_status'] and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after)
execute('pte-mmio',pte_mmio)

def source_mmio(d):
 ram,mc,source=prep(d);d.q.write(0x1200000,struct.pack('<I',0x88000000));before=d.stats();d.blit(mc,0x8000,1,1,sx=0xe40//4,sp=4096);after=d.stats();record('mmio_source_keeps_original_global_barrier',after['readbacks']-before['readbacks']==2 and after['rb_status']==before['rb_status'] and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after)
execute('source-mmio',source_mmio)

def padding(d):
 ram,mc,source=prep(d,3);d.q.write(0x1200004,struct.pack('<I',0x70000000));first=[0x4aff0011]*4;last=[0x5b112233]*4;d.q.write(ram,struct.pack('<4I',*first));d.q.write(ram+8192,struct.pack('<4I',*last));before=d.stats();d.blit(mc,0x8000,4,2,sp=8192);after=d.stats();record('unmapped_stride_padding_rejects_whole_envelope',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after);record('original_row_only_copy_preserved_after_rejection',list(struct.unpack('<4I',d.q.read(FB+0x8000,16)))==first and list(struct.unpack('<4I',d.q.read(FB+0x8040,16)))==last)
execute('padding',padding)

def external(d,depth=False):
 ram,mc,source=prep(d,2);d.q.write(ram+4096,struct.pack('<I',0x5affffff)*256)
 if depth:d.color(0);d.depth(mc+4096);d.rect(0xffff0000)
 else:d.color(mc+4096);d.rect(0xff007733)
 before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();record('owned_external_'+('depth'if depth else'color')+'_keeps_global_barrier',after['readbacks']>before['readbacks'] and (not a.enabled or after['mc_ram_owner_reject']==before['mc_ram_owner_reject']+1),before=before,after=after);record('external_owner_fallback_copy_exact',list(struct.unpack('<256I',d.q.read(FB+0x8000,1024)))==source)
execute('external-color',external);execute('external-depth',lambda d:external(d,True))

def depth_alias(d):
 ram,mc,source=prep(d);d.q.write(FB+0x10000,struct.pack('<I',0x5affffff)*256);d.color(0);d.depth();d.rect(0xffff0000);d.q.write(ram,struct.pack('<I',0x7cffffff));before=d.stats();d.blit(mc,0x10000,1,1,dx=4,dy=4);after=d.stats();record('destination_depth_overlap_materialized',after['depth_readbacks']==before['depth_readbacks']+1,before=before,after=after);d.rect(0xff00ff00,z=.75);point,neighbor=d.pixel(),d.pixel(x=5);z=d.pixel(0x10000);record('cpu_depth_store_and_stencil_reimport',point==0xff00ff00 and neighbor==0xffff0000 and z>>24==0x7c,point=hex(point),neighbor=hex(neighbor),z=hex(z))
execute('depth-alias',depth_alias)

def pending(d):
 ram,mc,source=prep(d);d.q.write(ram,struct.pack('<I',0xff00ff00));w,h,b=1920,2048,0x1000000;d.color(0,w,h);d.rect(0xff0000ff,w=w,h=h);assert d.pixel(0,pitch=w)==0xff0000ff
 for reg,val in[(0xe0,0),(0x200,((w//8-1)<<16)|(w//8+19)),(0x208,((h-1)<<16)|(h+29)),(0x224,0),(0x228,0),(0x22c,w//8),(0x54,0x8000),(0x50,0x03000000|(6<<8)),(0x40,1)]:reg_w(d.q,reg,val)
 d.q.cmd('clock_step 20000000');d.color(0,w,h);d.rect(0xff0000ff,w=w,h=h);d.color(b,w,h);d.rect(0xffff0000,w=w,h=h);d.blit(mc,0,sp=64,dp=w*4,clip=(0,0,w,h),trigger=False);before=d.stats();reg_w(d.q,0x224,b);reg_w(d.q,0x1598,(1<<16)|1);after=d.stats();record('actual_pending_front_join_preserved',after['joined']>before['joined'],before=before,after=after);record('old_front_cpu_write_new_front_pixels_ordered',[d.pixel(0,x=0,y=0,pitch=w),d.pixel(0,pitch=w),d.pixel(b,pitch=w)]==[0xff00ff00,0xff0000ff,0xffff0000]);out=d.dir/'front.ppm';qmp(d.f,'screendump',{'filename':str(out)});magic,size,maxval,rgb=out.read_bytes().split(b'\n',3);record('actual_scanout_has_landed_new_front',magic==b'P6'and size==b'1920 2048'and rgb[(4*w+4)*3:(4*w+4)*3+3]==b'\xff\x00\x00')
execute('pending',pending)

def bridge(d,reg,value):
 d.q.wr32le(0xf2800000,0x80000000|((11<<3)<<8)|reg);d.q.wr32le(0xf2c00000,value)
def gart_setup(d,valid=True,leaf=None,table=None):
 ram,mc,source=prep(d);leaf=ram if leaf is None else leaf;table=0x1210000 if table is None else table
 d.q.write(table,struct.pack('<I',leaf|int(valid)))
 for reg,val in [(0x8c,table|1),(0x90,0),(0x94,0x100)]:bridge(d,reg,val)
 reg_w(d.q,0x14c,0x103f1000);reg_w(d.q,0x170,0);d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00)
 return 0x10000000,source
if a.agp:
 def gart_positive(d):
  mc,source=gart_setup(d);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats()
  record('known_uninorth_gart_ordinary_ram',after['readbacks']-before['readbacks']==(0 if a.enabled else 2) and (not a.enabled or after['mc_ram_hits']==before['mc_ram_hits']+1),before=before,after=after)
  record('known_gart_all_rgba_bytes_and_sentinels',list(struct.unpack('<256I',d.q.read(FB+0x8000,1024)))==source and d.q.read(FB+0x8400,16)==struct.pack('<I',0x59112233)*4)
 execute('gart-positive',gart_positive)
 def gart_invalid(d):
  mc,source=gart_setup(d,False);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();record('known_gart_invalid_pte_keeps_atomic_fallback',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after);record('invalid_pte_does_not_partially_write_destination',d.q.read(FB+0x8000,1024)==struct.pack('<I',0x59112233)*256)
 execute('gart-invalid',gart_invalid)
 def gart_alias(d):
  mc,source=gart_setup(d,leaf=FB);before=d.stats();d.blit(mc,0x8000,1,1,sx=4,sy=4);after=d.stats();record('known_gart_vram_alias_rejected_before_global_fallback',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after);record('known_gart_original_alias_dma_rejects_atomically',d.pixel(0x8000,x=0,y=0)==0x59112233)
 execute('gart-alias',gart_alias)
 def gart_pte_vram(d):
  mc,source=gart_setup(d,table=FB+0x90000);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();record('known_gart_pte_vram_rejected_without_extra_readback',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after);record('known_gart_pte_vram_original_dma_rejects_atomically',d.q.read(FB+0x8000,1024)==struct.pack('<I',0x59112233)*256)
 execute('gart-pte-vram',gart_pte_vram)
 def gart_pte_mmio(d):
  mc,source=gart_setup(d);bridge(d,0x8c,0x88000001);d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);before=d.stats();d.blit(0x10390000,0x8000,1,1);after=d.stats();record('known_gart_pte_mmio_has_no_eligibility_status_read',after['readbacks']-before['readbacks']==2 and after['rb_status']==before['rb_status'] and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1),before=before,after=after)
 execute('gart-pte-mmio',gart_pte_mmio)
 def aic_bypass(d):
  ram,mc,source=prep(d);table=0x1210000;d.q.write(table,bytes(0x10000))
  for reg,val in [(0x8c,table|32),(0x90,0),(0x94,0x100)]:bridge(d,reg,val)
  d.color(0);d.rect(0xffff0000);d.color(0x4000);d.rect(0xff00ff00);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();record('aic_physical_bypass_not_double_gart_translated',after['readbacks']-before['readbacks']==(0 if a.enabled else 2) and (not a.enabled or after['mc_ram_hits']==before['mc_ram_hits']+1) and list(struct.unpack('<256I',d.q.read(FB+0x8000,1024)))==source,before=before,after=after)
 execute('aic-bypass',aic_bypass)
 def master_off(d):
  mc,source=gart_setup(d);cfg_w(d.q,4,3);before=d.stats();d.blit(mc,0x8000,16,16);after=d.stats();record('disabled_card_bus_master_keeps_atomic_fallback',after['readbacks']-before['readbacks']==2 and (not a.enabled or after['mc_ram_map_reject']==before['mc_ram_map_reject']+1) and d.q.read(FB+0x8000,1024)==struct.pack('<I',0x59112233)*256,before=before,after=after)
 execute('master-off',master_off)


def format_copy(d,datatype,bypp):
 ram,mc,_=prep(d);source=bytes((i*17+3)&255 for i in range(1024));d.q.write(ram,source);dest=bytes([0x6b])*2048;d.q.write(FB+0x8000,dest);before=d.stats();w,h,sx,sy,dx,dy=7,5,2,1,4,2;gmc=(datatype<<8)|(15<<4)|(3<<12)|(0xcc<<16)|(2<<24)|(1<<28)|3
 for reg,val in [(0x146c,gmc),(0x1428,(1<<22)|(mc>>10)),(0x142c,(1<<22)|(0x8000>>10)),(0x16ec,0),(0x16f0,(16<<16)|16),(0x16cc,0xffffffff),(0x16c0,3),(0x1590,(sx<<16)|sy),(0x1594,(dx<<16)|dy),(0x1598,(w<<16)|h)]:reg_w(d.q,reg,val)
 after=d.stats();expected=bytearray(dest)
 for y in range(h):expected[(dy+y)*64+dx*bypp:(dy+y)*64+(dx+w)*bypp]=source[(sy+y)*64+sx*bypp:(sy+y)*64+(sx+w)*bypp]
 record('raw_'+str(bypp*8)+'bit_RAM_copy_full_bytes_sentinels',d.q.read(FB+0x8000,len(dest))==expected)
 record('raw_'+str(bypp*8)+'bit_only_unrelated_barrier_omitted',after['readbacks']-before['readbacks']==(0 if a.enabled else 2)and(not a.enabled or after['mc_ram_hits']==before['mc_ram_hits']+1),before=before,after=after)
for datatype,bypp in [(2,1),(3,2),(5,3)]:execute('format-'+str(bypp),lambda d,t=datatype,b=bypp:format_copy(d,t,b))

print(json.dumps({'pass':True,'enabled':a.enabled,'checks':len(rows)}))
