#!/usr/bin/env python3
"""Actual GPU retention/slot replacement/reset controls; no guest software."""
import argparse,json,struct
from types import SimpleNamespace
from qtest_2d_sync_boundaries import Device,FB
from qtest_r100 import cfg_w,reg_w,reg_r
from qtest_coherent_vram import qmp

p=argparse.ArgumentParser();p.add_argument('--qemu',required=True);p.add_argument('--support',required=True)
p.add_argument('--case',choices=['owned','clean','replacement','reset','growth','pending'],required=True)
a=p.parse_args();d=Device(SimpleNamespace(qemu=a.qemu,support=a.support,enabled=True));rows=[]
def check(name,ok,**details):
 row={'name':name,'pass':bool(ok),**details};rows.append(row);print(json.dumps(row),flush=True)
 assert ok,row
def many(n=64):
 for i in range(n):
  mc=0x10000+i*0x1000;value=0xff000000|((i+1)*0x10203)
  d.color(mc);d.rect(value)
  check('temporary_%02d'%i,d.pixel(mc)==value)
def reconfigure():
 cfg_w(d.q,0x10,FB);cfg_w(d.q,0x18,0x88000000);cfg_w(d.q,4,7);reg_w(d.q,0x148,0x01ff0000)
try:
 if a.case in ('owned','clean'):
  d.color(0);d.rect(0xffff0000)
  if a.case=='clean':check('initial_materialization',d.pixel()==0xffff0000)
  many()
  if a.case=='clean':
   before=d.stats();d.color(0);d.rect(0xff0000ff,x=0,y=0,w=2,h=2);after=d.stats()
   check('cached_copy_reused_without_upload',after['upload_skips']==before['upload_skips']+1,before=before,after=after)
   check('partial_draw_keeps_prior_cached_pixels',d.pixel()==0xffff0000 and d.pixel(x=0,y=0)==0xff0000ff)
  else:check('authoritative_owner_retained_after_64_targets',d.pixel()==0xffff0000,stats=d.stats())
 elif a.case=='replacement':
  for i in range(48):d.color(i*0x1000);d.rect(0xff000000|((i+1)*0x10203))
  for i in range(48):check('replaced_slot_%02d'%i,d.pixel(i*0x1000)==0xff000000|((i+1)*0x10203))
  # Reacquiring a replaced key imports its real VRAM before a partial draw.
  d.color(0);d.rect(0xff00ff00,x=0,y=0,w=2,h=2)
  check('replaced_then_reimported_pixel',d.pixel()==0xff010203 and d.pixel(x=0,y=0)==0xff00ff00)
 elif a.case=='growth':
  d.color(0,w=16,h=8);d.rect(0xffff0000,h=8)
  d.color(0,w=16,h=16);d.rect(0xff00ff00,y=8,h=8)
  many()
  check('retained_key_growth_preserves_overlap_and_new_rows',d.pixel(y=4)==0xffff0000 and d.pixel(y=12)==0xff00ff00)
 elif a.case in ('reset','pending'):
  d.color(0,w=128,h=128);d.rect(0xffff0000,w=128,h=128)
  d.color(0x10000,w=128,h=128);d.rect(0xff00ff00,w=128,h=128)
  if a.case=='pending':
   for reg,value in [(0xe0,0),(0x200,((128//8-1)<<16)|(128//8+19)),(0x208,((128-1)<<16)|(128+29)),(0x224,0),(0x228,0),(0x22c,128//8),(0x54,0x8000),(0x50,0x03000000|(6<<8)),(0x40,1)]:reg_w(d.q,reg,value)
   before=d.stats();reg_w(d.q,0x224,0x10000);after=d.stats()
   check('async_snapshot_was_queued',after['flips']>before['flips'] and after['readbacks']>before['readbacks'],before=before,after=after)
  before=d.stats();qmp(d.f,'system_reset');qmp(d.f,'query-status');reconfigure();after=d.stats()
  check('reset_drains_before_any_cpu_fetch',after['rb_2d']>before['rb_2d'],before=before,after=after)
  if a.case=='pending':check('reset_joined_the_pending_snapshot',after['joined']>before['joined'],before=before,after=after)
  check('reset_materializes_both_owners',d.pixel(0,pitch=128)==0xffff0000 and d.pixel(0x10000,pitch=128)==0xff00ff00,before=before,after=after)
  many()
  d.color(0);d.rect(0xff0000ff,x=0,y=0,w=2,h=2)
  check('post_reset_reimport_preserves_untouched_pixels',d.pixel()==0xffff0000 and d.pixel(x=0,y=0)==0xff0000ff)
 print(json.dumps({'case':a.case,'pass':True,'checks':len(rows),'stats':d.stats()}),flush=True)
finally:print(json.dumps({'qemu_log':d.close()[-2500:]}),flush=True)
