#!/usr/bin/env python3
"""Original directional R100 lighting primitives; no native app assets.

Register/vector layouts follow Mesa's primary R100 emitter. Expected colors
are specified independently per case, including material multiplication,
normal transforms and separate specular output.
"""
import argparse,json,struct,sys
from qtest_r100 import QTest,cfg_w,reg_w,reg_r
from qtest_coherent_vram import setup,pixel


def f(x):return struct.unpack('<I',struct.pack('<f',x))[0]


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qemu',required=True);p.add_argument('--support',required=True);p.add_argument('--coherent',action='store_true');a=p.parse_args()
 q=QTest(a.qemu,['-L',a.support],dev_extra=',x-coherent-vram=on' if a.coherent else '');results={}
 def vector(index,v):
  reg_w(q,0x2200,(1<<16)|index)
  for value in v:reg_w(q,0x2204,f(value))
 def material(reg,v):
  for i,value in enumerate(v):reg_w(q,reg+4*i,f(value))
 def default():
  for reg in (0x2270,0x2274,0x2278,0x227c):reg_w(q,reg,0)
  reg_w(q,0x2270,1);reg_w(q,0x2258,7);reg_w(q,0x226c,1);reg_w(q,0x225c,0);reg_w(q,0x2250,f(8.));reg_w(q,0x1c38,1<<21)
  identity=((1.,0.,0.,0.),(0.,1.,0.,0.),(0.,0.,1.,0.),(0.,0.,0.,1.))
  for i,row in enumerate(identity):vector(i,row)
  for index,v in ((64,(0.,0.,0.,0.)),(72,(0.,1.,0.,1.)),(80,(0.,0.,0.,0.)),(88,(0.,0.,1.,0.)),(96,(0.,0.,1.,0.)),(122,(0.,0.,0.,1.)),(124,(0.,0.,-1.,.5))):vector(index,v)
  for reg in (0x2210,0x2220,0x2230,0x2240):material(reg,(1.,1.,1.,1.))
 def emit(name,expected,normal=(0.,0.,1.),color=(1.,0.,0.,1.),positions=None):
  q.write(0x84000000,bytes(4096));data=[]
  for x,y,z in positions or [(0.,0.,.25),(16.,0.,.25),(0.,16.,.25)]:data += [f(x),f(y),f(z),f(1.)]+[f(v)for v in normal]+[f(v)for v in color]
  packet=[0xc0002900|((len(data)+1)<<16),(1<<31)|(1<<18)|1|2|4,4|(3<<4)|(1<<6)|(1<<9)|(3<<16)]+data
  for i,v in enumerate(packet):reg_w(q,0x1000+4*i,v)
  reg_r(q,0xe40);word=struct.unpack('<I',pixel(q,4,4))[0];actual=((word>>16)&255,(word>>8)&255,word&255,(word>>24)&255);results[name]={'expected':expected,'actual':actual,'pass':all(abs(x-y)<=2 for x,y in zip(expected,actual))}
 try:
  cfg_w(q,0x10,0x84000000);cfg_w(q,0x18,0x88000000);cfg_w(q,0x04,7);reg_w(q,0x148,0x01ff0000);setup(q)
  reg_w(q,0x2140,0);reg_w(q,0x1c50,3)
  default();emit('directional_front_green',(0,255,0,255))
  default();emit('directional_back_dark',(0,0,0,255),(0.,0.,-1.))
  default();vector(72,(0.,.4,0.,1.));emit('normal_length_without_normalize',(0,204,0,255),(0.,0.,2.))
  default();vector(72,(0.,.4,0.,1.));reg_w(q,0x226c,1|8);emit('normal_normalized',(0,102,0,255),(0.,0.,2.))
  default();vector(72,(0.,.4,0.,1.));reg_w(q,0x226c,1|16);emit('normal_rescaled',(0,102,0,255),(0.,0.,2.))
  default();vector(2,(0.,0.,.5,0.));vector(72,(0.,.8,0.,1.));emit('inverse_transpose_matrix',(0,102,0,255))
  default();vector(72,(0.,.5,0.,1.));material(0x2230,(.1,.1,.1,1.));emit('premult_material_not_multiplied_twice',(0,128,0,255))
  default();vector(72,(1.,1.,1.,1.));reg_w(q,0x226c,1|(1<<20));material(0x2230,(.25,.5,.75,1.));emit('constant_material_multiply',(64,128,191,255))
  default();vector(72,(1.,1.,1.,1.));reg_w(q,0x226c,1|(2<<20));emit('vertex_diffuse_material',(64,128,191,255),color=(.25,.5,.75,1.))
  default();reg_w(q,0x2270,3);vector(122,(.1,.2,.3,0.));vector(64,(.2,.1,.2,0.));vector(72,(0.,0.,0.,0.));emit('global_and_light_ambient',(77,77,128,255))
  default();reg_w(q,0x2270,5);reg_w(q,0x226c,1|32);vector(72,(0.,0.,0.,1.));vector(80,(.25,.5,.75,1.));emit('separate_specular',(64,128,191,255))
  default();reg_w(q,0x2270,5);reg_w(q,0x226c,1|32|64);vector(72,(0.,0.,0.,1.));vector(80,(.25,.5,.75,1.));reg_w(q,0x1c38,0);emit('combined_specular_without_pixel_add',(64,128,191,255))
  default();reg_w(q,0x2270,5);reg_w(q,0x226c,1|4|32);vector(72,(0.,0.,0.,1.));vector(80,(1.,1.,1.,1.));vector(88,(0.,0.,-1.,0.));emit('back_light_cannot_specular',(0,0,0,255))
  default();reg_w(q,0x2270,5);reg_w(q,0x226c,1|4|32);reg_w(q,0x2250,f(4.));reg_w(q,0x225c,1);vector(72,(0.,0.,0.,1.));vector(80,(1.,1.,1.,1.));vector(88,(.7071067812,0.,.7071067812,0.));vector(96,(0.,0.,0.,0.))
  for i,row in enumerate(((0.,0.,0.,0.),(0.,0.,0.,0.),(0.,0.,0.,-1.),(0.,0.,0.,1.))):vector(4+i,row)
  emit('local_viewer_uses_transformed_position',(186,186,186,255))
  default();vector(2,(0.,0.,0.,0.));reg_w(q,0x226c,1|2);emit('model_space_preserves_input_normal',(0,255,0,255))
  default();reg_w(q,0x2270,0);emit('disabled_light_contributes_nothing',(0,0,0,255))
  default();vector(72,(0.,.25,0.,1.));reg_w(q,0x2270,1|(1<<16));vector(73,(0.,.5,0.,1.));vector(89,(0.,0.,1.,0.));emit('two_directional_lights',(0,191,0,255))
  default();vector(122,(-.2,-.1,-.3,0.));vector(72,(0.,0.,0.,0.));emit('negative_ambient_clamp',(0,0,0,255))
  default();reg_w(q,0x226c,1|8);vector(122,(.1,.2,.3,0.));emit('zero_normal_normalize_is_finite',(26,51,77,255),(0.,0.,0.))
  default();vector(122,(.75,.75,.75,0.));vector(72,(1.,1.,1.,1.));emit('diffuse_clamp',(255,255,255,255))
  default();vector(122,(.1,.2,.3,0.));emit('zero_normal_has_no_directional_light',(26,51,77,255),(0.,0.,0.))
  default();reg_w(q,0x226c,1|2|4|32);vector(124,(7.,11.,13.,.5));emit('unsupported_model_space_local_viewer_preserves_input',(64,128,191,255),color=(.25,.5,.75,1.))
  default();reg_w(q,0x2270,1|8);emit('unsupported_local_light_preserves_input',(64,128,191,255),color=(.25,.5,.75,1.))
  default();reg_w(q,0x2270,1|16);emit('unsupported_spot_light_preserves_input',(64,128,191,255),color=(.25,.5,.75,1.))
  default();reg_w(q,0x226c,0);emit('lighting_off_preserves_color',(64,128,191,255),color=(.25,.5,.75,1.))
  default();reg_w(q,0x2258,1);emit('compute_off_preserves_color',(64,128,191,255),color=(.25,.5,.75,1.))
  default();reg_w(q,0x2140,1<<8);emit('tcl_bypass_preserves_color',(64,128,191,255),color=(.25,.5,.75,1.))
 finally:q.close()
 print(json.dumps({'coherent':a.coherent,'checks':results,'failures':sum(not x['pass']for x in results.values())},indent=2));return any(not x['pass']for x in results.values())

if __name__=='__main__':sys.exit(main())
