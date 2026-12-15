#!/usr/bin/env python3
"""Original R100 primitive controls for stencil with depth disabled.

The native Chess trace enables STENCIL_ENABLE while clearing Z_ENABLE. These
register-level tests use original synthetic geometry; no guest app code/assets.
"""
import argparse,json,struct,sys
from qtest_r100 import QTest,cfg_w,reg_w,reg_r
from qtest_coherent_vram import setup,triangle,pixel

BG=0xff102030
RED=0xffff0000
GREEN=0xff00ff00
BLUE=0xff0000ff
COLOR=6<<10
Z=1<<8
STENCIL=1<<7


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--coherent',action='store_true');p.add_argument('--depth-memory',action='store_true');a=p.parse_args()
 q=QTest(a.qemu,['-L',a.support],dev_extra=(',x-coherent-vram=on' if a.coherent else '')+(',x-depth-memory=on' if a.depth_memory else ''))
 results={}
 def background():q.write(0x84000000,struct.pack('<I',BG)*1024)
 def draw(z,color):
  triangle(q,[(0.,0.,z),(16.,0.,z),(0.,16.,z)],color)
  reg_r(q,0xe40)
 def check(name,expected):
  actual=struct.unpack('<I',pixel(q,4,4))[0];results[name]={'pass':actual==expected,'expected':hex(expected),'actual':hex(actual)}
 def stencil(ref,cmp=3,op=0,write=False):
  reg_w(q,0x1c3c,COLOR|STENCIL)
  reg_w(q,0x1d7c,ref|(0xff<<16)|(0xff<<24))
  reg_w(q,0x1c2c,2|(cmp<<12)|(op<<20)|((1<<30)if write else 0))
 def clear(st=0,z=.5):
  reg_w(q,0x1c2c,2);reg_w(q,0x1c30,(st<<24)|int(z*0xffffff))
  for i,v in enumerate([0xc0023200,0,2,0]):reg_w(q,0x1000+4*i,v)
  reg_r(q,0xe40)
 try:
  cfg_w(q,0x10,0x84000000);cfg_w(q,0x18,0x88000000);cfg_w(q,0x04,7);reg_w(q,0x148,0x01ff0000)
  setup(q);reg_w(q,0x1c24,0x10000);reg_w(q,0x1c28,16)
  background();reg_w(q,0x1c3c,COLOR);reg_w(q,0x1c2c,0);draw(.25,BLUE);check('both_off_ignore_never_tests',BLUE)
  clear();background();stencil(1);draw(.25,RED);check('stencil_only_equal_rejects',BG)
  background();stencil(0);draw(.25,GREEN);check('stencil_only_equal_passes_depth_never',GREEN)
  clear();background();reg_w(q,0x1c3c,COLOR|Z);reg_w(q,0x1c2c,2|(1<<4)|(1<<30));draw(.25,BLUE)
  # Native disabled-depth stencil passes must not inherit the prior depth
  # enable/write state, even when the depth-write register bit remains set.
  reg_w(q,0x1d84,0);stencil(0,write=True);draw(.1,RED);reg_w(q,0x1d84,0xffffffff)
  background();reg_w(q,0x1c3c,COLOR|Z);reg_w(q,0x1c2c,2|(1<<4)|(1<<30));draw(.2,GREEN);check('stencil_only_does_not_write_depth',GREEN)
  clear();background();stencil(5,cmp=7,op=2);reg_w(q,0x1c3c,COLOR|STENCIL|2);reg_w(q,0x1d84,0);draw(.25,RED);reg_w(q,0x1d84,0xffffffff)
  stencil(4);draw(.25,RED);check('stencil_only_write_persists_reject',BG)
  stencil(5);draw(.25,GREEN);check('stencil_only_write_persists_pass',GREEN)
  clear(st=2);background();stencil(5);draw(.25,RED);check('stencil_clear_replaces_prior_value',BG)
  stencil(2);draw(.25,GREEN);check('stencil_clear_value_compares',GREEN)
  background();reg_w(q,0x1c3c,COLOR|Z);reg_w(q,0x1c2c,2|(1<<4));draw(.75,RED);check('z_only_rejects_behind_clear',BG)
  draw(.25,BLUE);check('z_only_passes_without_stencil',BLUE)
  background();reg_w(q,0x1c3c,COLOR);reg_w(q,0x1c2c,2);draw(.75,BLUE);check('both_off_disable_prior_state',BLUE)
 finally:
  log=q.close()
 print(json.dumps({'coherent':a.coherent,'checks':results,'failures':sum(not x['pass']for x in results.values())},indent=2))
 if any(not x['pass']for x in results.values()):sys.exit(1)

if __name__=='__main__':main()
