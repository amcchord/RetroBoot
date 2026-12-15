#!/usr/bin/env python3
"""Run the actual selective2D helper against an independent ordering model.

No GPU/VM is simulated here: only the helper's callback order and conservative
fallback predicates. Actual GPU pixels/joins are covered by the companion qtest.
"""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path


def track_limit(source, header):
 """Resolve only object-like decimal constants/aliases from actual source."""
 def definition(text,name):
  rows=re.findall(r'^\s*#define[ \t]+'+re.escape(name)+r'(?:[ \t]+([^\r\n]*))?$',text,re.M)
  if len(rows)!=1:raise ValueError('Require one definition of '+name)
  value=re.sub(r'/\*[^*]*\*/\s*$|//[^\n]*$','',rows[0]).strip()
  if not re.fullmatch(r'[0-9]+|[A-Za-z_]\w*',value):
   raise ValueError('Unsupported object constant '+name)
  return value
 value=definition(source,'MAX_TRACK');seen={'MAX_TRACK'}
 while not value.isdecimal():
  if value in seen:raise ValueError('Cyclic object constant '+value)
  seen.add(value);value=definition(header,value)
 maximum=int(value)
 if not 4<=maximum<=64:raise ValueError('Tracking constant outside model bounds')
 return maximum


def function(text,name):
 m=re.search(r'(?:static\s+)?(?:void|bool|size_t)\s+'+name+r'\s*\([^)]*\)\s*\{',text)
 if not m:raise ValueError('Missing source function '+name)
 start=m.start();depth=0
 for i in range(text.index('{',m.start()),len(text)):
  depth+=(text[i]=='{')-(text[i]=='}')
  if depth==0:return text[start:i+1]
 raise ValueError('Unclosed function '+name)


PREFIX=r'''
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MAX_TRACK @MAX@
#define ATI_DEPTH_SLOTS 8
#define ATI_SYNC_2D 0
#define ATI_MC_VRAM 1
#define ATI_MC_RAM 2
#define MCBASE UINT64_C(0x10000000)
typedef struct { uint64_t mc; uint32_t pitch,h; } ATIImage;
typedef ATIImage ATIDepthImage;
typedef struct { ATIImage img; bool gl_owned,pending; } ATITrack;
typedef struct { ATIDepthImage img; bool used,owned; } ATIDepthTrack;
typedef struct { void *r; ATITrack track[MAX_TRACK]; ATIDepthTrack depth[8]; unsigned rb_why[4]; } ATI3DState;
typedef struct { ATI3DState *r3d; bool coherent_vram_enabled,depth_memory_enabled; struct { uint64_t vram_size; } vga; } ATIVGAState;
static ATIVGAState s;
static ATI3DState t;
static int renderer;
static unsigned want_pending,finished,colors,depths,globals,scenarios;
static bool landed,settled,short_depth,bad_offset;
static void require(bool ok,const char *message) { if(!ok) { fprintf(stderr,"%s\n",message); exit(42); } }
static int ati_mc_translate(ATIVGAState *dev,uint64_t mc,uint64_t *off,uint64_t *contiguous) {
    *off=mc&0xfffff; *contiguous=dev->vga.vram_size-*off;
    if(short_depth && mc==MCBASE+0x4000) *contiguous=8;
    if(bad_offset && mc==MCBASE+0x7000) *off=dev->vga.vram_size-8;
    return mc&UINT64_C(0x80000000) ? ATI_MC_RAM : ATI_MC_VRAM;
}
static void ati_3d_sync(ATIVGAState *dev,int why) { (void)dev; require(why==ATI_SYNC_2D,"wrong fallback reason"); globals++; }
static void track_readback(ATIVGAState *dev,ATITrack *track) {
    (void)dev;
    if(track->pending) finished++;
    else {
        require(settled && finished==want_pending,"nonpending color read before all pending flips settled");
        colors++;
    }
    track->pending=false; track->gl_owned=false;
}
static void depth_readback(ATIVGAState *dev,ATIDepthTrack *track) {
    (void)dev;
    require(settled && finished==want_pending,"depth read before pending flips settled");
    depths++; track->owned=false;
}
static void ati_3d_land(ATIVGAState *dev) { (void)dev; require(finished==want_pending,"land before every pending snapshot completed"); landed=true; }
static void ati_flip_settle(ATIVGAState *dev) { (void)dev; require(landed && finished==want_pending,"flip settled before new data landed"); settled=true; }
'''
SUFFIX=r'''
static void reset_model(bool pending) {
    memset(&s,0,sizeof(s)); memset(&t,0,sizeof(t));
    s.r3d=&t; s.coherent_vram_enabled=true; s.depth_memory_enabled=true; s.vga.vram_size=0x100000; t.r=&renderer;
    for(unsigned i=0;i<4;i++) { t.track[i].gl_owned=true; t.track[i].img=(ATIImage){MCBASE+(i==2?0x7000:(i+1)*0x1000),16,1}; }
    t.depth[0].used=t.depth[0].owned=true; t.depth[0].img=(ATIImage){MCBASE+0x4000,16,1};
    if(pending) t.track[1].pending=t.track[3].pending=true;
    else t.track[0].gl_owned=t.track[1].gl_owned=t.track[3].gl_owned=false;
    want_pending=pending?2:0; finished=colors=depths=globals=0; landed=settled=short_depth=bad_offset=false;
}
static void fallback_expected(void) {
    ati_3d_sync_2d_vram(&s,0x1000,16,0x6000,16);
    require(globals==1 && finished==0 && colors==0 && depths==0,"fallback partially mutated ownership before full barrier"); scenarios++;
}
int main(void) {
    reset_model(true); ati_3d_sync_2d_vram(&s,0x1000,16,0x6000,16);
    require(finished==2 && colors==1 && depths==0 && globals==0 && settled,"pending/old front sequence incomplete");
    require(t.track[2].gl_owned && t.depth[0].owned,"unrelated owner was materialized"); scenarios++;
    reset_model(false); ati_3d_sync_2d_vram(&s,0x6000,16,0x4000,8);
    require(depths==1 && colors==0 && globals==0 && t.track[2].gl_owned,"source-overlapping depth was not isolated"); scenarios++;
    reset_model(true); t.track[2].img.mc=0x80007000; fallback_expected();
    reset_model(true); t.depth[0].img.mc=0x80004000; fallback_expected();
    reset_model(true); short_depth=true; fallback_expected();
    reset_model(true); bad_offset=true; fallback_expected();
    reset_model(true); s.coherent_vram_enabled=false; fallback_expected();
    reset_model(true); t.r=NULL; ati_3d_sync_2d_vram(&s,0x1000,16,0x6000,16);
    require(!globals && !colors && !depths && !finished,"disabled renderer was touched"); scenarios++;
    printf("actual helper ordering model PASS: %u scenarios\n",scenarios); return 0;
}
'''


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--cc',default='cc');a=p.parse_args();src=a.source if a.source.is_file()else a.source/'hw/display/ati_3d.c';text=src.read_text();header=src.with_suffix('.h');maximum=track_limit(text,header.read_text() if header.exists()else '');helper=function(text,'ati_3d_sync_2d_vram');deps=function(text,'depth_length')+'\n'+function(text,'depth_overlap');assert not a.work.exists();a.work.mkdir(parents=True);env={**os.environ,'ASAN_OPTIONS':'detect_leaks=0'}
 def build(name,body):
  c=a.work/(name+'.c');c.write_text(PREFIX.replace('@MAX@',str(maximum))+deps+'\n'+body+SUFFIX);exe=a.work/name;subprocess.run([a.cc,'-std=c11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',str(c),'-o',str(exe)],check=True,capture_output=True,text=True);return subprocess.run([str(exe)],capture_output=True,text=True,env=env,timeout=10)
 actual=build('actual',helper);assert actual.returncode==0,(actual.stdout,actual.stderr)
 needle='if (k->gl_owned && k->pending)';assert helper.count(needle)==1;mutant=build('incorrect-single-pass',helper.replace(needle,'if (k->gl_owned)'))
 assert mutant.returncode==42 and'nonpending color read before all pending flips settled'in mutant.stderr,(mutant.returncode,mutant.stderr)
 result={'source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'helper_sha256':hashlib.sha256(helper.encode()).hexdigest(),'actual':actual.stdout.strip(),'mutant_exit':mutant.returncode,'mutant_error':mutant.stderr.strip(),'pass':True,'scope':'actual helper; independent mocked mapping/readback/land/flip callbacks; no GPU/VM/BQL lifetime claim'};(a.work/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))

if __name__=='__main__':main()
