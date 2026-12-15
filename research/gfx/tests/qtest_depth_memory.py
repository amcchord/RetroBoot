#!/usr/bin/env python3
"""Original depth-memory coherency and shared attachment controls.

A CPU depth clear must replace prior device depth contents, and changing only
color attachments must retain the same depth surface. No guest assets.
"""
import argparse,json,struct,sys
from qtest_r100 import QTest,cfg_w,reg_w,reg_r
from qtest_coherent_vram import setup,triangle,pixel


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--coherent',action='store_true');p.add_argument('--depth-memory',action='store_true');p.add_argument('--expect-legacy',action='store_true');a=p.parse_args();assert not(a.depth_memory and a.expect_legacy);extra=(',x-coherent-vram=on' if a.coherent else '')+(',x-depth-memory=on' if a.depth_memory else '');q=QTest(a.qemu,['-L',a.support],dev_extra=extra);checks={}
 def depth():reg_w(q,0x1c3c,(6<<10)|(1<<8));reg_w(q,0x1c24,0x10000);reg_w(q,0x1c28,16);reg_w(q,0x1c2c,2|(1<<4)|(1<<30))
 def draw(z,c):triangle(q,[(0.,0.,z),(16.,0.,z),(0.,16.,z)],c);reg_r(q,0xe40)
 def check(name,expected,mc=0):
  actual=struct.unpack('<I',q.read(0x84000000+mc+(4*16+4)*4,4))[0];checks[name]={'expected':hex(expected),'actual':hex(actual),'pass':actual==expected}
 def fastclear():
  reg_w(q,0x1c30,0x00ffffff)
  for i,v in enumerate([0xc0023200,0,2,0]):reg_w(q,0x1000+4*i,v)
  reg_r(q,0xe40)
 try:
  cfg_w(q,0x10,0x84000000);cfg_w(q,0x18,0x88000000);cfg_w(q,0x04,7);reg_w(q,0x148,0x01ff0000);setup(q);depth();fastclear();draw(.25,0xffff0000);check('initial_near_draw',0xffff0000)
  q.write(0x84010000,struct.pack('<I',0x00ffffff)*256);draw(.75,0xff00ff00);check('cpu_depth_clear_replaces_prior_depth',0xff00ff00)
  setup(q,mc=0);depth();fastclear();draw(.25,0xffff0000)
  setup(q,mc=0x20000);depth();q.write(0x84020000,struct.pack('<I',0xff102030)*256);draw(.75,0xff00ff00);check('same_depth_survives_color_target_switch_far',0xff102030,0x20000)
  draw(.1,0xff0000ff);check('same_depth_survives_color_target_switch_near',0xff0000ff,0x20000)

  def expect(name, passed, **detail):
   checks[name]={'pass':bool(passed),**detail}
  def configure(fmt=24, dm=0x10000, cm=0, pitch=16, endian=0):
   setup(q,mc=cm);reg_w(q,0x1c3c,(6<<10)|(1<<8));reg_w(q,0x1c24,dm);reg_w(q,0x1c28,pitch|(endian<<18));reg_w(q,0x1c2c,(2 if fmt==24 else 0)|(1<<4)|(1<<30))
  def permute(raw, xor):
   return bytes(raw[i^xor]for i in range(len(raw)))
  # A real depth read must export GPU bytes, and a one-byte CPU stencil
  # store must preserve the other 24 bits before a later GPU depth write.
  configure();q.write(0x84010000,struct.pack('<I',0x00ffffff)*256);draw(.25,0xffff0000)
  pos=0x84010000+(4*16+4)*4;v=struct.unpack('<I',q.read(pos,4))[0]
  expect('gpu_depth_readback_is_actual_near_value',abs((v&0xffffff)-0x400000)<=1,actual=hex(v))
  q.write(pos+3,b'\x6b');v2=struct.unpack('<I',q.read(pos,4))[0]
  expect('partial_cpu_stencil_store_preserves_gpu_depth',v2==(v&0xffffff)|0x6b000000,actual=hex(v2))
  draw(.1,0xff0000ff);v3=struct.unpack('<I',q.read(pos,4))[0]
  expect('gpu_depth_write_preserves_cpu_stencil',v3>>24==0x6b and abs((v3&0xffffff)-round(.1*0xffffff))<=1,actual=hex(v3))
  # All physical pitch bytes outside the color viewport remain data.
  configure(pitch=24);raw=struct.pack('<I',0x5affffff)*24*16;q.write(0x84010000,raw);draw(.25,0xffff0000)
  tail=q.read(0x84010000+(4*24+20)*4,4)
  expect('pitched_row_tail_survives_depth_export',tail==struct.pack('<I',0x5affffff),actual=tail.hex())
  for fmt in (16,24):
   for endian,xor in enumerate((0,1,3,2)):
    configure(fmt=fmt,endian=endian);bpp=fmt//8 if fmt==16 else 4
    raw=(struct.pack('<H',0xffff)if fmt==16 else struct.pack('<I',0x39ffffff))*256
    q.write(0x84010000,permute(raw,xor));draw(.25,0xffff0000)
    stored=permute(q.read(0x84010000+(4*16+4)*bpp,4),xor)
    z=struct.unpack('<H'if fmt==16 else'<I',stored[:bpp])[0]
    maxz=0xffff if fmt==16 else 0xffffff
    expect('depth_endian_%d_%d'%(fmt,endian),abs((z&maxz)-round(.25*maxz))<=1 and(fmt==16 or z>>24==0x39),actual=hex(z))
  configure(fmt=16);q.write(0x84010000,struct.pack('<H',0x4000)*256);q.write(0x84000000,struct.pack('<I',0xff102030)*256);draw(.25,0xff00ff00)
  check('d16_equal_quantization_rejects_less',0xff102030)
  # MC zero is a valid depth location when color storage lives elsewhere.
  configure(dm=0,cm=0x20000);q.write(0x84000000,struct.pack('<I',0x00ffffff)*256);draw(.25,0xffff0000)
  z=struct.unpack('<I',q.read(0x84000000+(4*16+4)*4,4))[0]
  expect('depth_mc_zero_is_not_missing_attachment',abs((z&0xffffff)-0x400000)<=1,actual=hex(z))

  # Reinterpreting the same physical bytes as color and then depth must
  # export the preceding owner, rather than resurrecting a private copy.
  configure();q.write(0x84010000,struct.pack('<I',0x00ffffff)*256);draw(.25,0xffff0000)
  setup(q,mc=0x10000);draw(.5,0x00ffffff)
  configure();q.write(0x84000000,struct.pack('<I',0xff102030)*256);draw(.75,0xff00ff00)
  check('depth_color_depth_alias_exports_both_owners',0xff00ff00)
  # More identities than fixed worker slots force an actual export/reuse.
  for i in range(10):
   dm=0x10000+i*0x1000;configure(dm=dm);q.write(0x84000000+dm,struct.pack('<I',0x00ffffff)*256);draw(.25,0xffff0000)
  configure(dm=0x10000);q.write(0x84000000,struct.pack('<I',0xff102030)*256);draw(.75,0xff00ff00)
  check('evicted_depth_identity_preserves_near_value',0xff102030)
  # AIC memory is ordinary RAM, so status/scratch completion is the fence
  # before an otherwise untrapped CPU write. Changing its page table must
  # materialize old GPU ownership under the old mapping first.
  table,table2,ram,ram2,mc=0x1200000,0x1201000,0x1300000,0x1301000,0x02000000
  q.write(table,struct.pack('<I',ram));q.write(table2,struct.pack('<I',ram2));q.write(ram,struct.pack('<I',0x00ffffff)*256);q.write(ram2,struct.pack('<I',0x00ffffff)*256)
  reg_w(q,0x1d8,table);reg_w(q,0x1dc,mc);reg_w(q,0x1e0,mc+4095);reg_w(q,0x1d0,1)
  configure(dm=mc);draw(.25,0xffff0000)
  z=struct.unpack('<I',q.read(ram+(4*16+4)*4,4))[0]
  expect('aic_status_fence_materializes_real_depth',abs((z&0xffffff)-0x400000)<=1,actual=hex(z))
  q.write(ram+(4*16+4)*4,struct.pack('<I',0x00ffffff));draw(.75,0xff00ff00);check('aic_cpu_store_after_fence_reimports_depth',0xff00ff00)
  reg_w(q,0x1d8,table2);q.write(0x84000000,struct.pack('<I',0xff102030)*256);draw(.75,0xff0000ff);check('aic_mapping_change_uses_new_backing',0xff0000ff)
  z=struct.unpack('<I',q.read(ram+(4*16+4)*4,4))[0]
  expect('aic_old_mapping_preserved_after_retarget',abs((z&0xffffff)-round(.75*0xffffff))<=1,actual=hex(z))

  ram3=0x1302000;q.write(ram3,struct.pack('<I',0x00ffffff)*256)
  # The preceding status read is the required DMA fence. A CPU PTE store
  # alone then changes the physical depth backing without an AIC MMIO write.
  q.write(table2,struct.pack('<I',ram3));q.write(0x84000000,struct.pack('<I',0xff102030)*256);draw(.75,0xff00ff00)
  check('aic_cpu_pte_change_after_fence_reimports_new_page',0xff00ff00)
  configure();q.write(0x84010000,struct.pack('<I',0x00ffffff)*256);draw(.25,0xffff0000)
  indexed=0x10000+(4*16+4)*4;reg_w(q,0,0x80000000|indexed)
  v=reg_r(q,4);expect('indexed_vram_read_observes_gpu_depth',abs((v&0xffffff)-0x400000)<=1,actual=hex(v))
  reg_w(q,4,0x00ffffff);draw(.75,0xff00ff00);check('indexed_vram_write_replaces_gpu_depth',0xff00ff00)
  # Z-mask packets address a cache allocation, independent of physical Z.
  # A nonzero cache base must not turn a real clear into an out-of-range no-op.
  configure();q.write(0x84010000,bytes(1024));q.write(0x84000000,struct.pack('<I',0xff102030)*256)
  reg_w(q,0x1c34,0x2da0);reg_w(q,0x1c30,0x00ffffff)
  for i,v in enumerate([0xc0023200,0x2da0,2,0]):reg_w(q,0x1000+4*i,v)
  draw(.75,0xff00ff00);check('nonzero_zmask_cache_base_clears_surface_origin',0xff00ff00)
  for mask in (0,0x3fff3fff,0x3f803f80,0x3e803e80):
   configure();q.write(0x84010000,bytes(1024));q.write(0x84000000,struct.pack('<I',0xff102030)*256)
   for i,v in enumerate([0xc0023200,0x2da0,2,mask]):reg_w(q,0x1000+4*i,v)
   draw(.75,0xff00ff00);check('full_clear_with_coarse_z_payload_%08x'%mask,0xff00ff00)
  # Independently encoded cache counts and dimensions for D16 and D24.
  # D24's last tested row also catches an erroneous 256-BYTE/entry decode.
  for fmt,height,count in ((16,8,1),(24,16,2)):
   configure(fmt=fmt);reg_w(q,0x1c44,15|((height-1)<<16));bpp=2 if fmt==16 else 4
   sentinel=struct.pack('<H',0x5a6b)if fmt==16 else struct.pack('<I',0x6b123456)
   q.write(0x84010000,bytes(16*height*bpp)+sentinel*16)
   reg_w(q,0x1c30,0xffff if fmt==16 else 0xa5ffffff)
   for i,v in enumerate([0xc0023200,0x2da0,count,0x3f803f80]):reg_w(q,0x1000+4*i,v)
   raw=q.read(0x84010000+((height-2)*16+1)*bpp,bpp)
   after=q.read(0x84010000+16*height*bpp,16*bpp)
   expected=struct.pack('<H',0xffff)if fmt==16 else struct.pack('<I',0xa5ffffff)
   expect('format_%d_clear_stops_at_known_extent'%fmt,raw==expected and after==sentinel*16,inside=raw.hex(),sentinel=after[:bpp].hex())
 finally:q.close()
 negative={'cpu_depth_clear_replaces_prior_depth','same_depth_survives_color_target_switch_near','gpu_depth_readback_is_actual_near_value'}
 preserve={'initial_near_draw','same_depth_survives_color_target_switch_far'}
 legacy_expected=all(not checks[n]['pass']for n in negative)and all(checks[n]['pass']for n in preserve)
 print(json.dumps({'coherent':a.coherent,'checks':checks,'failures':sum(not c['pass']for c in checks.values()),'expected_legacy_signature':legacy_expected if a.expect_legacy else None},indent=2))
 return not legacy_expected if a.expect_legacy else any(not c['pass']for c in checks.values())

if __name__=='__main__':sys.exit(main())
