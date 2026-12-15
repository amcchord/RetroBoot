#!/usr/bin/env python3
"""R100 microtile mip row minimum, independent layout/color fixtures.

Legacy Radeon texture upload code defines a 16-BYTE minimum microtile row.
Tables below encode original per-level offsets independently for 32x32 chains;
linear texture controls keep their separate 32-byte row layout. No guest assets.
"""
import argparse
import json
import struct
from qtest_r100 import QTest, cfg_w, reg_w, reg_r, f2u, FB_BUS, MMIO_BUS

# (level offset, row bytes), with each following level aligned to32 bytes.
MICRO = {
    1: [(0,32),(1024,16),(1280,16),(1408,16),(1472,16),(1504,16)],
    2: [(0,64),(2048,32),(2560,16),(2688,16),(2752,16),(2784,16)],
    4: [(0,128),(4096,64),(5120,32),(5376,16),(5440,16),(5472,16)],
}
LINEAR = {
    1: [(0,32),(1024,32),(1536,32),(1792,32),(1920,32),(1984,32)],
    2: [(0,64),(2048,32),(2560,32),(2816,32),(2944,32),(3008,32)],
    4: [(0,128),(4096,64),(5120,32),(5376,32),(5504,32),(5568,32)],
}
COLORS = [(255,0,0,255),(0,255,0,255),(0,0,255,255),
          (255,255,255,255),(255,0,255,255),(0,255,255,255)]
TARGET,TEX,W = 0x100000,0x200000,16


def encode(fmt, rgba):
    r,g,b,a=rgba
    if fmt==0:return bytes([r])
    if fmt==3:return struct.pack('<H',((a>>7)<<15)|((r>>3)<<10)|((g>>3)<<5)|(b>>3))
    if fmt==4:return struct.pack('<H',((r>>3)<<11)|((g>>2)<<5)|(b>>3))
    if fmt==5:return struct.pack('<H',((a>>4)<<12)|((r>>4)<<8)|((g>>4)<<4)|(b>>4))
    return struct.pack('<I',(a<<24)|(r<<16)|(g<<8)|b)


def sample(q, level):
    # Base width32/output width16: UV span2**(level-1) selects exact LOD.
    span=2.**(level-1)
    vertices=[]
    for x,y,u,v in [(0.,0.,0.,0.),(16.,0.,span,0.),(0.,16.,0.,span)]:
        vertices += [f2u(x),f2u(y),f2u(.25),0xffffffff,f2u(u),f2u(v)]
    packet=[0xc0002900|((len(vertices)+1)<<16),(1<<31)|(1<<3)|(1<<7),
            4|(3<<4)|(3<<16)]+vertices
    for i,value in enumerate(packet):reg_w(q,0x1000+i*4,value)
    reg_r(q,0xe40)
    a,r,g,b=q.read(FB_BUS+TARGET+(4*W+4)*4,4)
    return (r,g,b,a)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu',required=True);p.add_argument('--support',required=True)
    p.add_argument('--json');p.add_argument('--non-coherent',action='store_true')
    a=p.parse_args();records=[]
    device=',x-i8-byte-order=on'+(''if a.non_coherent else',x-coherent-vram=on')
    q=QTest(a.qemu,['-L',a.support],device)
    try:
        cfg_w(q,0x10,FB_BUS);cfg_w(q,0x18,MMIO_BUS);cfg_w(q,4,7)
        for reg,val in {0x148:0x01ff0000,0xb00:0,0x1c40:TARGET,
                0x1c48:W|(2<<18),0x1c3c:6<<10,0x26c0:0,
                0x1c44:15|(15<<16),0x1d84:0xffffffff,0x1c4c:(2<<8)|30,
                0x2140:1<<8,0x1c50:0,0x740:15<<28,
                0x1c60:10<<10,0x1c64:5<<8,0x1c38:(1<<4)|(1<<12)}.items():reg_w(q,reg,val)
        for fmt,bpp in [(0,1),(3,2),(4,2),(5,2),(6,4)]:
            colors=COLORS if fmt else [(v,v,v,v)for v in(32,64,96,128,192,240)]
            for tiled in(False,True):
                layout=(MICRO if tiled else LINEAR)[bpp]
                for endian,xor in enumerate((0,1,3,2)):
                    raw=bytearray([0x6d])*8192
                    for level,(offset,pitch)in enumerate(layout):
                        n=max(32>>level,1);row=encode(fmt,colors[level])*n
                        for y in range(n):raw[offset+y*pitch:offset+y*pitch+len(row)]=row
                    stored=bytes(raw[i^xor]for i in range(len(raw)))
                    q.write(FB_BUS+TEX,stored)
                    reg_w(q,0x1c58,fmt|(5<<8)|(5<<12)|(endian<<26))
                    reg_w(q,0x1c5c,TEX|(8 if tiled else 0))
                    reg_w(q,0x1c54,(2<<1)|(5<<16))
                    for level in range(6):
                        actual=sample(q,level);want=colors[level]
                        records.append({'format':fmt,'bpp':bpp,'microtile':tiled,
                            'endian':endian,'level':level,'expected':want,
                            'actual':actual,'pass':actual==want})
                    assert q.read(FB_BUS+TEX,len(stored))==stored,'Texture read changed source/padding'
            # A selected row differs from the other rows in its mip. This
            # distinguishes row pitch from merely finding the mip base.
            level=1 if bpp==1 else 2
            for endian,xor in enumerate((0,1,3,2)):
                raw=bytearray([0x6d])*8192
                for l,(offset,pitch)in enumerate(MICRO[bpp]):
                    n=max(32>>l,1)
                    for y in range(n):
                        color=colors[l]
                        if l==level:
                            color=((y+1)*12,)*4 if fmt==0 else COLORS[y%6]
                        row=encode(fmt,color)*n
                        raw[offset+y*pitch:offset+y*pitch+len(row)]=row
                q.write(FB_BUS+TEX,bytes(raw[i^xor]for i in range(len(raw))))
                reg_w(q,0x1c58,fmt|(5<<8)|(5<<12)|(endian<<26))
                reg_w(q,0x1c5c,TEX|8);reg_w(q,0x1c54,(2<<1)|(5<<16))
                actual=sample(q,level);want=(60,)*4 if fmt==0 else COLORS[4]
                records.append({'format':fmt,'microtile_row_pattern':True,
                    'endian':endian,'level':level,'expected':want,
                    'actual':actual,'pass':actual==want})
            # NPOT has an explicit32-byte row, even with the microtile bit.
            # Its pitch path must remain independent of the mip minimum.
            for endian,xor in enumerate((0,1,3,2)):
                raw=bytearray([0x6d])*1024;want=colors[1]
                row=encode(fmt,want)*8
                for y in range(8):raw[y*32:y*32+len(row)]=row
                stored=bytes(raw[i^xor]for i in range(len(raw)))
                q.write(FB_BUS+TEX,stored)
                reg_w(q,0x1c58,fmt|(1<<7)|(endian<<26))
                reg_w(q,0x1d04,7|(7<<16));reg_w(q,0x1d08,0)
                reg_w(q,0x1c5c,TEX|8);reg_w(q,0x1c54,0)
                actual=sample(q,0)
                records.append({'format':fmt,'npot_explicit_pitch':32,
                    'endian':endian,'expected':want,'actual':actual,
                    'pass':actual==want})
                assert q.read(FB_BUS+TEX,len(stored))==stored,'NPOT read changed source/padding'
    finally:log=q.close()
    out={'coherent':not a.non_coherent,'checks':records,
         'failures':sum(not r['pass']for r in records),'log_tail':log[-800:]}
    if a.json:open(a.json,'w').write(json.dumps(out,indent=2)+'\n')
    print(json.dumps({'cases':len(records),'failures':out['failures'],
        'failed_cases':[r for r in records if not r['pass']][:12],'log_tail':out['log_tail']},indent=2))
    return bool(out['failures'])


if __name__=='__main__':raise SystemExit(main())
