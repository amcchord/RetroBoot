#!/usr/bin/env python3
"""Default-off RAM-source property and unsupported-device startup guards."""
import argparse,subprocess,os,json,re
p=argparse.ArgumentParser();p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);a=p.parse_args();rows=[]
helptext=subprocess.check_output([a.qemu,'-device','ati-vga,help'],text=True,stderr=subprocess.STDOUT);assert re.search(r'x-selective-2d-ram=<bool>.*default: off',helptext)
base=[a.qemu,'-L',a.support,'-M','mac99,audiodev=snd0','-audiodev','none,id=snd0','-S','-display','none','-nodefaults','-serial','none','-monitor','none'];valid=',x-coherent-vram=on,x-selective-2d-sync=on,x-selective-2d-ram=on'
for name,device,extraenv,expected in [
 ('missing-coherent-selective','ati-vga,model=r100,romfile=,x-selective-2d-ram=on',{},'requires Radeon coherent selective 2D'),
 ('missing-selective','ati-vga,model=r100,romfile=,x-coherent-vram=on,x-selective-2d-ram=on',{},'requires Radeon coherent selective 2D'),
 ('missing-coherent','ati-vga,model=r100,romfile=,x-selective-2d-sync=on,x-selective-2d-ram=on',{},'selective 2D sync requires Radeon coherent VRAM'),
 ('wrong-device','ati-vga,model=rage128p,romfile='+valid,{},'selective 2D sync requires Radeon coherent VRAM'),
 ('3d-off','ati-vga,model=r100,romfile='+valid,{'RETROBOOT_ATI_3D':'off'},'RAM-source 2D sync conflicts with disabled 3D'),
 ('missing-node','ati-vga,model=r100,romfile='+valid,{'RETROBOOT_EGL_RENDER_NODE':'/dev/dri/retroboot-test-missing-render-node'},'RAM-source renderer initialization failed')]:
 env=dict(os.environ);env.pop('RETROBOOT_ATI_3D',None);env.update(extraenv);q=subprocess.run(base+['-device',device],env=env,capture_output=True,text=True,timeout=8);out=q.stdout+q.stderr;row={'name':name,'code':q.returncode,'pass':q.returncode!=0 and expected in out,'output':out[-1500:]};rows.append(row);print(json.dumps(row),flush=True);assert row['pass'],row
print(json.dumps({'default_off':True,'cases':len(rows),'pass':True}))
