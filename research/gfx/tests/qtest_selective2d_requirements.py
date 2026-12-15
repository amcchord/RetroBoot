#!/usr/bin/env python3
"""The selective barrier is default off and rejects unsupported device views."""
import argparse,json,re,subprocess

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);a=p.parse_args()
 help=subprocess.check_output([a.qemu,'-device','ati-vga,help'],text=True,stderr=subprocess.STDOUT);assert re.search(r'x-selective-2d-sync=<bool>.*default: off',help)
 base=[a.qemu,'-M','mac99,audiodev=snd0','-audiodev','none,id=snd0','-L',a.support,'-S','-nodefaults','-display','none','-vga','none','-serial','none','-monitor','none'];records=[]
 for model,coherent in [('r100',False),('rage128p',True),('rage128p',False)]:
  dev='ati-vga,model='+model+',romfile=,x-selective-2d-sync=on'+(',x-coherent-vram=on'if coherent else'');q=subprocess.run(base+['-device',dev],capture_output=True,text=True,timeout=10);expected='ATI selective 2D sync requires Radeon coherent VRAM';assert q.returncode!=0 and expected in q.stderr,(dev,q.returncode,q.stderr);records.append({'device':dev,'rejected':True})
 print(json.dumps({'default_off':True,'unsupported_views':records}))
if __name__=='__main__':main()
