#!/usr/bin/env python3
"""Execute the actual scanout envelope helper with independent boundary cases."""
import argparse,json,subprocess,tempfile
from pathlib import Path
from test_selective2d_order import function
PREFIX=r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define VBE_DISPI_INDEX_ENABLE 0
#define VBE_DISPI_INDEX_BPP 1
#define VBE_DISPI_INDEX_XRES 2
#define VBE_DISPI_INDEX_YRES 3
#define VBE_DISPI_ENABLED 1
#define VBE_DISPI_LFB_ENABLED 64
#define DIV_ROUND_UP(n,d) (((n)+(d)-1)/(d))
typedef struct { uint32_t vbe_regs[4],vbe_start_addr,vbe_line_offset; uint64_t vram_size,vbe_size; } VGACommonState;
typedef struct { VGACommonState vga; bool extended; } ATIVGAState;
static bool ati_ext_mode(ATIVGAState *s) { return s->extended; }
'''
SUFFIX=r'''
static unsigned checks;
static void check(ATIVGAState *s,bool want,uint64_t start,uint64_t len) {
 uint64_t off=UINT64_MAX,span=UINT64_MAX; bool got=ati_texture_scanout_span(s,&off,&span);
 if(got!=want || (got && (off!=start || span!=len)) || (!got && (off!=UINT64_MAX || span!=UINT64_MAX))) { fprintf(stderr,"case%u got%d off%llu len%llu\n",checks,got,(unsigned long long)off,(unsigned long long)span); __builtin_trap(); } checks++;
}
static ATIVGAState normal(void) { ATIVGAState s={0}; s.extended=true;s.vga.vbe_regs[0]=65;s.vga.vbe_regs[1]=32;s.vga.vbe_regs[2]=1920;s.vga.vbe_regs[3]=1080;s.vga.vbe_line_offset=7680;s.vga.vram_size=s.vga.vbe_size=32*1024*1024;return s; }
int main(void) {
 ATIVGAState s=normal();check(&s,true,0,8294400);
 s.vga.vbe_start_addr=33;check(&s,true,132,8294400);
 s=normal();s.vga.vbe_regs[2]=16;s.vga.vbe_regs[3]=16;s.vga.vbe_line_offset=64;s.vga.vbe_start_addr=(0x201000-1024)/4;check(&s,true,0x200c00,1024);
 s.vga.vbe_line_offset=32;s.vga.vbe_start_addr=(0x201000-512)/4;check(&s,false,0,0); /* final row extends beyond estimated stride*height */
 s=normal();s.vga.vbe_regs[1]=15;s.vga.vbe_regs[2]=1;s.vga.vbe_regs[3]=1;s.vga.vbe_line_offset=1;check(&s,false,0,0); /*15-bit pixels still occupy2bytes*/
 s.vga.vbe_line_offset=2;check(&s,true,0,2);
 s=normal();s.vga.vbe_size=1024;check(&s,false,0,0); /* VGA wraps before end of VRAM */
 s=normal();s.vga.vbe_regs[0]=1;check(&s,false,0,0);
 s=normal();s.extended=false;check(&s,false,0,0);
 s=normal();s.vga.vbe_regs[3]=0;check(&s,false,0,0);
 s=normal();s.vga.vbe_regs[1]=4;check(&s,false,0,0);
 s=normal();s.vga.vbe_start_addr=s.vga.vram_size/4;check(&s,false,0,0);
 printf("actual scanout envelope PASS:%u\n",checks);return 0;
}
'''
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);a=p.parse_args();src=a.source/'hw/display/ati.c'if a.source.is_dir()else a.source;actual=function(src.read_text(),'ati_texture_scanout_span')
 with tempfile.TemporaryDirectory(prefix='rb-scanout-span-')as tmp:
  c=Path(tmp)/'case.c';exe=Path(tmp)/'case';c.write_text(PREFIX+actual+SUFFIX);subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',str(c),'-o',str(exe)],check=True,capture_output=True,text=True);r=subprocess.run([str(exe)],check=True,capture_output=True,text=True,timeout=10);print(json.dumps({'result':r.stdout.strip(),'scope':'actual source helper; independent synthetic VGA state; no GPU or accepted malformed native-mode claim'}))
if __name__=='__main__':main()
