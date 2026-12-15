#!/usr/bin/env python3
"""Default-OFF property and actual device/renderer startup rejection controls."""
import argparse,json,os,re,subprocess
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False);helptext=subprocess.check_output([a.qemu,'-device','ati-vga,help'],text=True,stderr=subprocess.STDOUT);assert re.search(r'x-yuv-ram-byte-order=<bool>.*default: off',helptext);base=[a.qemu,'-L',a.support,'-M','mac99,audiodev=snd0','-audiodev','none,id=snd0','-S','-display','none','-nodefaults','-serial','none','-monitor','none'];valid=',x-coherent-vram=on,x-yuv16-aperture-view=on,x-yuv-ram-byte-order=on';expected='requires Radeon coherent YUV CPU view';rows=[]
for name,device,envextra,message in [
 ('missing-both','ati-vga,model=r100,romfile=,x-yuv-ram-byte-order=on',{},expected),
 ('missing-coherent','ati-vga,model=r100,romfile=,x-yuv16-aperture-view=on,x-yuv-ram-byte-order=on',{},expected),
 ('missing-yuv-cpu-view','ati-vga,model=r100,romfile=,x-coherent-vram=on,x-yuv-ram-byte-order=on',{},expected),
 ('wrong-device','ati-vga,model=rage128p,romfile='+valid,{},expected),
 ('disabled-3d','ati-vga,model=r100,romfile='+valid,{'RETROBOOT_ATI_3D':'off'},'YUV RAM byte order conflicts with disabled 3D'),
 ('failed-renderer','ati-vga,model=r100,romfile='+valid,{'RETROBOOT_EGL_RENDER_NODE':'/dev/dri/retroboot-test-missing-render-node'},'YUV RAM renderer initialization failed')]:
 env=dict(os.environ);env.pop('RETROBOOT_ATI_3D',None);env.pop('RETROBOOT_EGL_RENDER_NODE',None);env.update(envextra);c=subprocess.run(base+['-device',device],capture_output=True,text=True,env=env,timeout=10);body=c.stdout+c.stderr;(a.out/(name+'.log')).write_text(body);row={'name':name,'code':c.returncode,'pass':c.returncode!=0 and message in body};rows.append(row);assert row['pass'],(row,body)
result={'pass':True,'default_off':True,'cases':rows};(a.out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
