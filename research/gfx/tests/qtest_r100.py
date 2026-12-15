#!/usr/bin/env python3
"""qtest checks for the emulated R100 (no guest software involved).

Starts qemu-system-ppc -M mac99 -S -qtest with the ATI card, assigns its BARs
through the UniNorth config ports, then drives the chip directly: register
read-back, PLL access, the command processor in PIO and ring modes, scratch
write-back, and 3D draws through the host GL renderer, checking pixels read
back from VRAM.  The monitor's EDID is read over the card's DDC (bit-banged
I2C on GPIO_DVI_DDC, as Mac OS's ATI driver does): its detailed timing must be
ati-vga's xres x yres (QEMU's 1280 x 800 without them).

    qtest_r100.py --qemu BUILD/qemu-system-ppc [--keep] [--edid-only]
"""
import argparse
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time

CFG_ADDR, CFG_DATA = 0xF2800000, 0xF2C00000
DEVFN = 0x11 << 3
FB_BUS, MMIO_BUS = 0x84000000, 0x88000000


class QTest:
    def __init__(self, qemu, extra, dev_extra=""):
        self.tmp = tempfile.mkdtemp(prefix="qt-r100-")
        sock = os.path.join(self.tmp, "qtest.sock")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(sock)
        srv.listen(1)
        argv = [qemu, "-M", "mac99,audiodev=snd0", "-audiodev", "none,id=snd0", "-S", "-display", "none", "-vga", "none",
                "-device", f"ati-vga,model=r100,vgamem_mb=32,romfile=,addr=0x11{dev_extra}",
                "-qtest", f"unix:{sock}", "-nodefaults", "-serial", "none",
                "-monitor", "none"] + extra
        self.log = open(os.path.join(self.tmp, "qemu.log"), "w+")
        self.proc = subprocess.Popen(argv, stdout=self.log, stderr=subprocess.STDOUT)
        srv.settimeout(20)
        self.s, _ = srv.accept()
        self.f = self.s.makefile("rw")

    def cmd(self, line):
        self.f.write(line + "\n")
        self.f.flush()
        while True:
            line = self.f.readline()
            if not line:
                raise RuntimeError("qtest connection closed unexpectedly (exit %s)" %
                                   self.proc.poll())
            r = line.strip()
            if r.startswith("OK") or r.startswith("FAIL") or r.startswith("ERR"):
                return r

    # little-endian device registers: write bytes explicitly
    def wr32le(self, addr, val):
        self.cmd(f"write 0x{addr:x} 4 0x{struct.pack('<I', val).hex()}")

    def rd32le(self, addr):
        r = self.cmd(f"read 0x{addr:x} 4")
        return struct.unpack("<I", bytes.fromhex(r.split()[1][2:]))[0]

    def read(self, addr, n):
        r = self.cmd(f"read 0x{addr:x} {n}")
        return bytes.fromhex(r.split()[1][2:])

    def write(self, addr, data):
        self.cmd(f"write 0x{addr:x} {len(data)} 0x{data.hex()}")

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.log.seek(0)
        return "\n".join(l for l in self.log.read().splitlines()
                         if not l.startswith("["))


def cfg_w(q, reg, val):
    q.wr32le(CFG_ADDR, 0x80000000 | (DEVFN << 8) | reg)
    q.wr32le(CFG_DATA, val)


def cfg_r(q, reg):
    q.wr32le(CFG_ADDR, 0x80000000 | (DEVFN << 8) | reg)
    return q.rd32le(CFG_DATA)


def reg_w(q, r, v):
    q.wr32le(MMIO_BUS + r, v)


def reg_r(q, r):
    return q.rd32le(MMIO_BUS + r)


GPIO_DVI_DDC = 0x64


def ddc(q, scl, sda):
    """Drive the DDC lines (1 = released, 0 = pulled low); returns SDA as read back."""
    reg_w(q, GPIO_DVI_DDC, (0 if scl else 1 << 17) | (0 if sda else 1 << 16))
    return (reg_r(q, GPIO_DVI_DDC) >> 8) & 1


def i2c_start(q):
    ddc(q, 1, 1)
    ddc(q, 1, 0)
    ddc(q, 0, 0)


def i2c_stop(q):
    ddc(q, 0, 0)
    ddc(q, 1, 0)
    ddc(q, 1, 1)


def i2c_write(q, byte):
    for i in range(7, -1, -1):
        bit = (byte >> i) & 1
        ddc(q, 0, bit)
        ddc(q, 1, bit)
        ddc(q, 0, bit)
    ddc(q, 0, 1)
    ack = ddc(q, 1, 1) == 0
    ddc(q, 0, 1)
    return ack


def i2c_read(q, last):
    v = 0
    for _ in range(8):
        ddc(q, 0, 1)
        v = (v << 1) | ddc(q, 1, 1)
    ddc(q, 0, 1)
    ddc(q, 0, 1 if last else 0)
    ddc(q, 1, 1 if last else 0)
    ddc(q, 0, 1 if last else 0)
    return v


def read_edid(q):
    """The 128-byte EDID at I2C address 0x50, as a DDC host reads it."""
    i2c_start(q)
    if not (i2c_write(q, 0xA0) and i2c_write(q, 0x00)):
        return b""
    i2c_start(q)
    if not i2c_write(q, 0xA1):
        return b""
    data = bytes(i2c_read(q, k == 127) for k in range(128))
    i2c_stop(q)
    return data


def edid_dtd_size(edid):
    """(hactive, vactive) of the first detailed timing descriptor."""
    d = edid[54:72]
    return d[2] | ((d[4] >> 4) << 8), d[5] | ((d[7] >> 4) << 8)


def edid_checks(qemu, extra, check):
    """The monitor's EDID with and without xres/yres (no guest software)."""
    for props, want in (("", (1280, 800)), (",xres=1080,yres=720", (1080, 720)),
                        (",xres=960,yres=540", (960, 540)), (",xres=1360,yres=768", (1360, 768))):
        q = QTest(qemu, extra, props)
        cfg_w(q, 0x18, MMIO_BUS)
        cfg_w(q, 0x04, 0x7)
        edid = read_edid(q)
        q.close()
        ok = len(edid) == 128 and edid[:8] == bytes.fromhex("00ffffffffffff00") and sum(edid) % 256 == 0
        check(f"edid{props or ' default'} valid", ok, edid[:8].hex())
        if ok:
            got = edid_dtd_size(edid)
            check(f"edid{props or ' default'} detailed timing", got == want, "%dx%d" % got)


def f2u(f):
    return struct.unpack("<I", struct.pack("<f", f))[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qemu", required=True)
    ap.add_argument("--extra", action="append", default=[])
    ap.add_argument("--edid-only", action="store_true")
    ap.add_argument("--device-extra", default="")
    a = ap.parse_args()
    fails = []

    def check(name, cond, detail=""):
        print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""))
        if not cond:
            fails.append(name)

    edid_checks(a.qemu, a.extra, check)
    if a.edid_only:
        print("RESULT", "ok" if not fails else "failed: " + ", ".join(fails))
        return 1 if fails else 0
    q = QTest(a.qemu, a.extra, a.device_extra)

    vid = cfg_r(q, 0)
    check("pci id", vid == 0x51441002, hex(vid))
    cfg_w(q, 0x10, FB_BUS)
    cfg_w(q, 0x18, MMIO_BUS)
    cfg_w(q, 0x04, 0x7)
    reg_w(q, 0x15e0, 0x12345678)
    check("scratch read-back", reg_r(q, 0x15e0) == 0x12345678)
    reg_w(q, 0x8, 0x80 | 0x0a)          # PLL index 0xa, write enable
    reg_w(q, 0xc, 0xabcd)
    reg_w(q, 0x8, 0x0a)
    check("pll read-back", reg_r(q, 0xc) == 0xabcd)
    check("aper size", reg_r(q, 0x108) == 32 << 20, hex(reg_r(q, 0x108)))
    # memory controller: VRAM at MC 0 .. 32 MB
    reg_w(q, 0x148, 0x01ff0000)

    # --- 3D: clear a 64x64 ARGB8888 target to blue, draw a red triangle
    W, H, OFF = 64, 64, 0x100000
    q.write(FB_BUS + OFF, bytes.fromhex("ff0000ff") * (W * H))  # ARGB BE blue
    regs = {
        0x0b00: 0x00000000,             # SURFACE_CNTL: no aperture swap
        0x1c40: OFF,                    # RB3D_COLOROFFSET
        0x1c48: W | (2 << 18),          # RB3D_COLORPITCH, 32-bit swap
        0x1c3c: 6 << 10,                # RB3D_CNTL: ARGB8888
        0x26c0: 0,                      # RE_TOP_LEFT
        0x1c44: (W - 1) | ((H - 1) << 16),
        0x1c38: 0,                      # PP_CNTL: no textures
        0x1c4c: (2 << 8) | (3 << 1) | (3 << 3),   # gouraud, no culling
        0x2140: 1 << 8,                 # SE_CNTL_STATUS: TCL bypass
        0x1c50: 0,                      # SE_COORD_FMT
    }
    for r, v in regs.items():
        reg_w(q, r, v)
    # PIO mode, packet3 3D_DRAW_IMMD: XY Z PKCOLOR, tri list, 3 vertices
    reg_w(q, 0x740, 15 << 28)
    vfmt = (1 << 31) | (1 << 3)
    verts = []
    for x, y in ((0.0, 0.0), (64.0, 0.0), (0.0, 64.0)):
        verts += [f2u(x), f2u(y), f2u(0.5), 0xffff0000]
    pkt = [0xC0002900 | ((2 + len(verts) - 1) << 16), vfmt, 4 | (3 << 4) | (3 << 16)] + verts
    for k, d in enumerate(pkt):
        reg_w(q, 0x1000 + 4 * k, d)
    time.sleep(0.2)
    reg_r(q, 0x0e40)                    # RBBM_STATUS: sync point
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("3D triangle pixel (4,4) red", px == bytes.fromhex("ffff0000"), px.hex())
    px = q.read(FB_BUS + OFF + (60 * W + 60) * 4, 4)
    check("3D background pixel (60,60) blue", px == bytes.fromhex("ff0000ff"), px.hex())
    # packet3 0x25 (Mac OS RAVE engine's immediate draw): XY Z FPCOLOR FPALPHA,
    # colour order BGRA, so the floats are B, G, R: (0, 1, 1) is yellow
    vfmt = (1 << 31) | 2 | 4
    verts = []
    for x, y in ((64.0, 64.0), (64.0, 0.0), (0.0, 64.0)):
        verts += [f2u(x), f2u(y), f2u(0.5), f2u(0.0), f2u(1.0), f2u(1.0), f2u(1.0)]
    pkt = [0xC0002500 | ((2 + len(verts) - 1) << 16), vfmt, 4 | (3 << 4) | (3 << 16)] + verts
    for k, d in enumerate(pkt):
        reg_w(q, 0x1000 + 4 * k, d)
    time.sleep(0.2)
    reg_r(q, 0x0e40)
    px = q.read(FB_BUS + OFF + (60 * W + 60) * 4, 4)
    check("3D packet 0x25 BGR float colour (60,60) yellow", px == bytes.fromhex("ffffff00"), px.hex())

    # 3D_RNDR_GEN_INDX_PRIM (0x23, ATI's OpenGL renderer): vertices in a buffer
    # (here VRAM at MC 0x300000; XY Z PKCOLOR, little-endian), drawn through
    # 16-bit indices that point into the middle of it.  Unused vertices are
    # far away and red.
    VB = 0x300000
    vb = [(-1000.0, -1000.0, 0xffff0000)] * 40
    green, cyan, yellow = 0xff00ff00, 0xff00ffff, 0xffffff00
    vb[30:33] = [(64.0, 64.0, green), (64.0, 0.0, green), (0.0, 64.0, green)]
    vb[36:40] = [(0.0, 0.0, cyan), (64.0, 0.0, cyan), (64.0, 64.0, cyan), (0.0, 64.0, cyan)]
    vb[5], vb[25], vb[12] = (0.0, 0.0, yellow), (64.0, 0.0, yellow), (0.0, 64.0, yellow)
    q.write(FB_BUS + VB, b"".join(struct.pack("<IIII", f2u(x), f2u(y), f2u(0.5), c) for x, y, c in vb))

    def indexed(ix):
        words = [(ix[i] | ((ix[i + 1] if i + 1 < len(ix) else 0) << 16)) for i in range(0, len(ix), 2)]
        body = [VB, len(vb), (1 << 31) | (1 << 3), 4 | (1 << 4) | (len(ix) << 16)] + words
        for k, dw in enumerate([0xC0002300 | ((len(body) - 1) << 16)] + body):
            reg_w(q, 0x1000 + 4 * k, dw)
        time.sleep(0.2)
        reg_r(q, 0x0e40)

    indexed([30, 31, 32])                       # one triangle from the middle of the buffer
    px = q.read(FB_BUS + OFF + (60 * W + 60) * 4, 4)
    check("3D indexed buffer, indices 30-32 (60,60) green", px == bytes.fromhex("ff00ff00"), px.hex())
    indexed([36, 37, 38, 36, 38, 39])           # a quad: 4 vertices, 6 indices (decoded once)
    a_, b_ = (q.read(FB_BUS + OFF + (y * W + x) * 4, 4) for x, y in ((4, 4), (60, 60)))
    check("3D indexed quad with shared vertices", a_ == b_ == bytes.fromhex("ff00ffff"), a_.hex() + " " + b_.hex())
    indexed([5, 25, 12])                        # sparse indices: a range wider than the draw
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("3D indexed buffer, sparse indices (4,4) yellow", px == bytes.fromhex("ffffff00"), px.hex())
    px = q.read(FB_BUS + OFF + (60 * W + 60) * 4, 4)
    check("3D indexed buffer, sparse indices leave (60,60)", px == bytes.fromhex("ff00ffff"), px.hex())
    # back to what the next checks expect: red upper left, yellow lower right
    red = 0xffff0000
    vb[0:7] = [(0.0, 0.0, red), (64.0, 0.0, red), (64.0, 64.0, red), (0.0, 64.0, red),
               (64.0, 64.0, yellow), (64.0, 0.0, yellow), (0.0, 64.0, yellow)]
    q.write(FB_BUS + VB, b"".join(struct.pack("<IIII", f2u(x), f2u(y), f2u(0.5), c) for x, y, c in vb))
    indexed([0, 1, 2, 0, 2, 3])
    indexed([4, 5, 6])

    # colour write masks: RB3D_PLANEMASK (with RB3D_CNTL PLANE_MASK_ENABLE)
    # and the NOOP raster op.  ATI's OpenGL clears depth alone by drawing a
    # rectangle with plane mask 0.
    def tri(corners, argb, sync=True):
        v = []
        for x, y in corners:
            v += [f2u(x), f2u(y), f2u(0.5), argb]
        p = [0xC0002900 | ((2 + len(v) - 1) << 16), (1 << 31) | (1 << 3),
             4 | (3 << 4) | (3 << 16)] + v
        for k, d in enumerate(p):
            reg_w(q, 0x1000 + 4 * k, d)
        if sync:
            time.sleep(0.2)
            reg_r(q, 0x0e40)
    lower = ((64.0, 64.0), (64.0, 0.0), (0.0, 64.0))
    upper = ((0.0, 0.0), (64.0, 0.0), (0.0, 64.0))
    reg_w(q, 0x1d84, 0)                         # RB3D_PLANEMASK: nothing
    reg_w(q, 0x1c3c, (6 << 10) | 2)             # PLANE_MASK_ENABLE
    tri(lower, 0xff00ff00)
    px = q.read(FB_BUS + OFF + (60 * W + 60) * 4, 4)
    check("3D plane mask 0 keeps the colour", px == bytes.fromhex("ffffff00"), px.hex())
    reg_w(q, 0x1d84, 0x0000ff00)                # green only
    tri(upper, 0xffffffff)
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("3D plane mask green only", px == bytes.fromhex("ffffff00"), px.hex())
    reg_w(q, 0x1d84, 0xffffffff)
    reg_w(q, 0x1d80, 10 << 8)                   # RB3D_ROPCNTL: NOOP
    reg_w(q, 0x1c3c, (6 << 10) | (1 << 6))      # ROP_ENABLE
    tri(lower, 0xff0000ff)
    px = q.read(FB_BUS + OFF + (60 * W + 60) * 4, 4)
    check("3D NOOP raster op keeps the colour", px == bytes.fromhex("ffffff00"), px.hex())
    reg_w(q, 0x1d80, 12 << 8)                   # COPY
    reg_w(q, 0x1c3c, 6 << 10)

    # TCL object coordinates go through the uploaded model-projection matrix
    # before viewport mapping. Matrix 4 is selected independently of upload.
    q.write(FB_BUS + OFF, bytes.fromhex("ff0000ff") * (W * H))
    matrix = ((2./W, 0., 0., -1.), (0., 2./H, 0., -1.),
              (0., 0., 1., 0.), (0., 0., 0., 1.))
    reg_w(q, 0x2200, (1 << 16) | 16)
    for row in matrix:
        for value in row:
            reg_w(q, 0x2204, f2u(value))
    reg_w(q, 0x2258, 1)
    reg_w(q, 0x2260, 4)
    reg_w(q, 0x2140, 0)
    reg_w(q, 0x1c50, 1 << 16)
    reg_w(q, 0x1c4c, (2 << 8) | (3 << 1) | (3 << 3) | (3 << 24))
    for reg, value in ((0x1d98, W/2), (0x1d9c, W/2), (0x1da0, H/2),
                       (0x1da4, H/2), (0x1da8, 1.), (0x1dac, 0.)):
        reg_w(q, reg, f2u(value))
    verts = []
    for x, y in upper:
        verts += [f2u(x), f2u(y), f2u(.5), f2u(1.), 0xffff0000]
    pkt = [0xc0002900 | ((2 + len(verts) - 1) << 16),
           (1 << 31) | (1 << 3) | 1,
           4 | (3 << 4) | (1 << 9) | (3 << 16)] + verts
    for k, dw in enumerate(pkt):
        reg_w(q, 0x1000 + 4*k, dw)
    reg_r(q, 0x0e40)
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("TCL model-projection and viewport", px == bytes.fromhex("ffff0000"), px.hex())
    reg_w(q, 0x2140, 1 << 8)
    reg_w(q, 0x1c50, 0)
    reg_w(q, 0x1c4c, (2 << 8) | (3 << 1) | (3 << 3))

    # textured rect (8x8 ARGB8888 texture, 32-bit swap), then the CPU
    # rewrites the texture in VRAM: the next draw must see the new texels
    TEX = 0x200000
    q.write(FB_BUS + TEX, bytes.fromhex("ffff0000") * 64)       # red
    for r, v in {
        0x1c58: 6 | (3 << 8) | (3 << 12) | (2 << 26),   # PP_TXFORMAT_0
        0x1c54: 0,                                      # PP_TXFILTER_0
        0x1c5c: TEX,                                    # PP_TXOFFSET_0
        0x1c60: 10 << 10,                               # PP_TXCBLEND_0: C = T0
        0x1c64: 5 << 8,                                 # PP_TXABLEND_0: C = T0a
        0x1c38: (1 << 4) | (1 << 12),                   # PP_CNTL: tex 0, stage 0
    }.items():
        reg_w(q, r, v)

    def tex_rect(coord_scale=1.):
        vf = (1 << 31) | (1 << 7)                       # XY Z ST0
        vv = []
        for x, y, s_, t_ in ((0.0, 0.0, 0.0, 0.0), (16.0, 0.0, 1.0, 0.0), (16.0, 16.0, 1.0, 1.0)):
            vv += [f2u(x), f2u(y), f2u(0.25), f2u(s_ * coord_scale), f2u(t_ * coord_scale)]
        pk = [0xC0002900 | ((2 + len(vv) - 1) << 16), vf, 8 | (3 << 4) | (3 << 16)] + vv
        for k, d in enumerate(pk):
            reg_w(q, 0x1000 + 4 * k, d)
        time.sleep(0.2)
        reg_r(q, 0x0e40)
        return q.read(FB_BUS + OFF + (8 * W + 8) * 4, 4)

    q.write(FB_BUS + OFF, bytes(W * H * 4))
    px = tex_rect()
    check("3D textured rect (8,8) red", px == bytes.fromhex("ffff0000"), px.hex())
    px = q.read(FB_BUS + OFF + (14 * W + 2) * 4, 4)
    check("RECT_LIST implied fourth corner is covered", px == bytes.fromhex("ffff0000"), px.hex())
    px = tex_rect()
    check("3D textured rect again, texture unchanged", px == bytes.fromhex("ffff0000"), px.hex())
    q.write(FB_BUS + TEX, bytes.fromhex("ff00ff00") * 64)       # green
    px = tex_rect()
    check("3D textured rect after CPU rewrote the texture: green", px == bytes.fromhex("ff00ff00"), px.hex())
    # A narrow 32bpp X2 microtile stores its two rows 16 bytes apart.
    # Padding deliberately differs so a fixed 32-byte row pitch fails.
    q.write(FB_BUS + TEX, bytes.fromhex('ab') * 64)
    q.write(FB_BUS + TEX, bytes.fromhex('ffff0000ff00ff00'))
    q.write(FB_BUS + TEX + 16, bytes.fromhex('ff0000ffffffffff'))
    reg_w(q, 0x1c58, 6 | (1 << 8) | (1 << 12) | (2 << 26))
    reg_w(q, 0x1c5c, TEX | (1 << 3))
    tex_rect()
    observed = [q.read(FB_BUS + OFF + (y * W + x) * 4, 4)
                for x, y in ((4, 4), (12, 4), (4, 12), (12, 12))]
    expected = [bytes.fromhex(v) for v in ('ffff0000', 'ff00ff00', 'ff0000ff', 'ffffffff')]
    check('32bpp narrow X2 microtile rows', observed == expected,
          ' '.join(v.hex() for v in observed))
    reg_w(q, 0x1c5c, TEX)
    # NPOT nonparametric coordinates use texel units; clamping makes ignoring
    # that mode return the green edge instead of the expected red interior.
    q.write(FB_BUS + TEX, (bytes.fromhex("ffff0000") * 6 +
                         bytes.fromhex("ff00ff00") * 2) * 8)
    reg_w(q, 0x1c58, 6 | (1 << 7) | (2 << 26))
    reg_w(q, 0x1d04, 7 | (7 << 16))
    reg_w(q, 0x1d08, 0)
    reg_w(q, 0x1c54, (2 << 23) | (2 << 27))
    reg_w(q, 0x1c50, 1 << 8)
    px = tex_rect(coord_scale=8.)
    check("NPOT nonparametric texture coordinates", px == bytes.fromhex("ffff0000"), px.hex())
    reg_w(q, 0x1c50, 0)
    reg_w(q, 0x1c54, 0)
    reg_w(q, 0x1c38, 0)

    # GPU-produced textures must be visible to the next draw without a CPU
    # status read. The source pixels deliberately start with a different color.
    q.write(FB_BUS + TEX, bytes.fromhex("ff00ff00") * (W * H))
    reg_w(q, 0x1c40, TEX)
    tri(upper, 0xff0000ff, sync=False)
    tri(lower, 0xff0000ff, sync=False)
    reg_w(q, 0x1c40, OFF)
    reg_w(q, 0x1c58, 6 | (6 << 8) | (6 << 12) | (2 << 26))
    reg_w(q, 0x1c38, (1 << 4) | (1 << 12))
    px = tex_rect()
    check("GPU render-to-texture coherence", px == bytes.fromhex("ff0000ff"), px.hex())
    reg_w(q, 0x1c38, 0)

    # A new target layout overlapping a GPU-owned target must import the
    # producer's pixels before a masked draw preserves their red component.
    q.write(FB_BUS + OFF, bytes(W * H * 4))
    tri(upper, 0xffff0000, sync=False)
    tri(lower, 0xffff0000, sync=False)
    overlap = OFF + 0x1000
    reg_w(q, 0x1c40, overlap)
    reg_w(q, 0x1c48, 32 | (2 << 18))
    reg_w(q, 0x1c44, 31 | (31 << 16))
    reg_w(q, 0x1d84, 0x0000ff00)
    reg_w(q, 0x1c3c, (6 << 10) | 2)
    tri(((0., 0.), (32., 0.), (0., 32.)), 0xff00ff00)
    px = q.read(FB_BUS + overlap + (4 * 32 + 4) * 4, 4)
    check("GPU overlapping target coherence", px == bytes.fromhex("ffffff00"), px.hex())

    # A completion packet/marker must not retire while CPU-visible VRAM is
    # stale. No RBBM/GUI status read is allowed before observing the pixels.
    def unfinished_triangle(color):
        q.write(FB_BUS + OFF, bytes.fromhex("ff00ff00") * (W * H))
        reg_w(q, 0x1c40, OFF)
        reg_w(q, 0x1c48, W | (2 << 18))
        reg_w(q, 0x1c44, (W - 1) | ((H - 1) << 16))
        reg_w(q, 0x1d84, 0xffffffff)
        reg_w(q, 0x1c3c, 6 << 10)
        tri(upper, color, sync=False)

    unfinished_triangle(0xffff0000)
    reg_w(q, 0x1000, 0xc0002600)
    reg_w(q, 0x1004, 0)
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("WAIT_FOR_IDLE exposes completed render pixels", px == bytes.fromhex("ffff0000"), px.hex())
    unfinished_triangle(0xffffff00)
    reg_w(q, 0x1720, 1 << 17)  # WAIT_UNTIL: WAIT_3D_IDLECLEAN
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("WAIT_UNTIL idle-clean exposes render pixels", px == bytes.fromhex("ffffff00"), px.hex())
    unfinished_triangle(0xff0000ff)
    reg_w(q, 0x770, 1)
    reg_w(q, 0x774, 0x210000)
    reg_w(q, 0x15e0, 0xfeedface)
    marker = q.read(FB_BUS + 0x210000, 4)
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check("scratch completion follows render pixels", marker == struct.pack('<I', 0xfeedface) and
          px == bytes.fromhex("ff0000ff"), marker.hex() + " " + px.hex())

    # CPU aperture controls cannot cancel the render target's endian field.
    # A non-symmetric color catches byte/channel rotations hidden by green.
    reg_w(q, 0xb00, 2 << 22)
    unfinished_triangle(0xff112233)
    reg_r(q, 0xe40)
    px = q.read(FB_BUS + OFF + (4 * W + 4) * 4, 4)
    check('render target endian survives aperture settings',
          px == bytes.fromhex('ff112233'), px.hex())
    reg_w(q, 0xb00, 0)

    # Native GPU readback uses this one-pixel rectangle. v1 is the shared
    # corner; assuming v0 is shared leaves the center sample uncovered.
    q.write(FB_BUS + OFF, bytes(W * H * 4))
    vertices = []
    for x, y in ((1., 0.), (0., 0.), (0., 1.)):
        vertices += [f2u(x), f2u(y), f2u(.5), 0xffff0000]
    packet = [0xc0002900 | ((len(vertices) + 1) << 16),
              (1 << 31) | (1 << 3), 8 | (3 << 4) | (3 << 16)] + vertices
    for i, value in enumerate(packet):
        reg_w(q, 0x1000 + i * 4, value)
    reg_r(q, 0x0e40)
    px = q.read(FB_BUS + OFF, 4)
    check("RECT_LIST one-pixel center coverage", px == bytes.fromhex("ffff0000"), px.hex())

    # --- 2D engine, 16 bpp surface at 0x300000, pitch 256 bytes (128 px)
    D2, P2 = 0x300000, 256
    q.write(FB_BUS + D2, bytes(P2 * 64))
    po = (P2 // 64) << 22 | (D2 >> 10)          # Radeon pitch/offset
    reg_w(q, 0x16e0, po)                        # DEFAULT_PITCH_OFFSET
    reg_w(q, 0x16e8, 0x1fff1fff)                # DEFAULT_SC_BOTTOM_RIGHT
    reg_w(q, 0x16cc, 0xffffffff)                # DP_WRITE_MASK
    reg_w(q, 0x16c0, 0)                         # stale reverse directions
    gmc_fill = (4 << 8) | (13 << 4) | (3 << 12) | (0xf0 << 16) | (1 << 28)
    reg_w(q, 0x146c, gmc_fill | 2)              # dst pitch/offset from reg
    check("GUI master restores forward directions", reg_r(q, 0x16c0) & 3 == 3)
    reg_w(q, 0x142c, po)
    reg_w(q, 0x147c, 0x7c00)                    # brush fg: red (1555)
    reg_w(q, 0x1594, (4 << 16) | 2)             # DST_X_Y x=4 y=2
    reg_w(q, 0x1598, (8 << 16) | 3)             # DST_WIDTH_HEIGHT 8x3
    reg_r(q, 0x0e40)
    px = q.read(FB_BUS + D2 + 2 * P2 + 4 * 2, 2)
    check("2D solid fill", px == bytes.fromhex("7c00"), px.hex())
    px = q.read(FB_BUS + D2 + 5 * P2 + 4 * 2, 2)
    check("2D fill bounds", px == bytes.fromhex("0000"), px.hex())
    # An explicit reverse traversal after GUI setup must still work.
    reg_w(q, 0x16c0, 0)
    reg_w(q, 0x1594, (23 << 16) | 23)
    reg_w(q, 0x1598, (4 << 16) | 4)
    px = q.read(FB_BUS + D2 + 20 * P2 + 20 * 2, 8)
    outside = q.read(FB_BUS + D2 + 19 * P2 + 20 * 2, 2)
    check("2D explicit reverse traversal", px == bytes.fromhex("7c00") * 4 and
          outside == bytes(2), px.hex() + " " + outside.hex())
    # 8x8 colour brush (type 10): BRUSH_DATA holds pixel j = 0x0100 + j
    reg_w(q, 0x146c, (4 << 8) | (10 << 4) | (3 << 12) | (0xf0 << 16) | (1 << 28) | 2)
    reg_w(q, 0x142c, po)
    for k in range(32):
        reg_w(q, 0x1480 + 4 * k, (0x0100 + 2 * k) | ((0x0100 + 2 * k + 1) << 16))
    reg_w(q, 0x1594, (0 << 16) | 40)            # DST_X_Y x=0 y=40
    reg_w(q, 0x1598, (16 << 16) | 8)            # 16x8
    reg_r(q, 0x0e40)
    px = q.read(FB_BUS + D2 + 42 * P2 + 3 * 2, 2) + q.read(FB_BUS + D2 + 47 * P2 + 11 * 2, 2)
    check("2D 8x8 colour brush", px == bytes.fromhex("0113013b"), px.hex())
    # XOR with pattern (rop 0x5a) over part of the red area
    reg_w(q, 0x146c, (4 << 8) | (13 << 4) | (3 << 12) | (0x5a << 16) | (1 << 28) | 2)
    reg_w(q, 0x142c, po)
    reg_w(q, 0x147c, 0xffff)
    reg_w(q, 0x1594, (4 << 16) | 2)
    reg_w(q, 0x1598, (1 << 16) | 1)
    px = q.read(FB_BUS + D2 + 2 * P2 + 4 * 2, 2)
    check("2D pattern XOR", px == bytes.fromhex("83ff"), px.hex())
    # screen-to-screen copy (overlapping, downwards by 1 row)
    reg_w(q, 0x146c, (4 << 8) | (15 << 4) | (3 << 12) | (0xcc << 16) | (2 << 24) | (1 << 28) | 3)
    reg_w(q, 0x1428, po)
    reg_w(q, 0x142c, po)
    reg_w(q, 0x1590, (4 << 16) | 2)             # SRC_X_Y
    reg_w(q, 0x1594, (4 << 16) | 3)
    reg_w(q, 0x1598, (8 << 16) | 3)
    row3 = q.read(FB_BUS + D2 + 3 * P2 + 8, 16)
    row5 = q.read(FB_BUS + D2 + 5 * P2 + 10, 2)
    check("2D overlapping copy", row3[0:2] == bytes.fromhex("83ff") and
          row5 == bytes.fromhex("7c00"), row3.hex() + " " + row5.hex())
    # mono host data, fg/leave-alone (text): 8x2 pixels, bits 10101010 / 01010101
    reg_w(q, 0x146c, (4 << 8) | (15 << 4) | (1 << 12) | (0xcc << 16) | (3 << 24) | (1 << 28) | 2)
    reg_w(q, 0x142c, po)
    reg_w(q, 0x15d8, 0x001f)                    # src fg: blue
    reg_w(q, 0x1594, (40 << 16) | 10)
    reg_w(q, 0x1598, (8 << 16) | 2)
    reg_w(q, 0x17e0, 0x000055aa)                # packed: row 0 = aa, row 1 = 55
    r0 = q.read(FB_BUS + D2 + 10 * P2 + 80, 4)
    r1 = q.read(FB_BUS + D2 + 11 * P2 + 80, 4)
    check("2D mono host data", r0 == bytes.fromhex("001f0000") and
          r1 == bytes.fromhex("0000001f"), r0.hex() + " " + r1.hex())
    # CP packet: PAINT_MULTI two rects in green
    reg_w(q, 0x740, 15 << 28)
    gmc = (4 << 8) | (13 << 4) | (3 << 12) | (0xf0 << 16) | (1 << 28) | 2
    pk = [0xC0009A00 | (6 << 16), gmc, po, 0x03e0, (20 << 16) | 20, (2 << 16) | 2,
          (30 << 16) | 20, (2 << 16) | 2]
    for k, dw in enumerate(pk):
        reg_w(q, 0x1000 + 4 * k, dw)
    a = q.read(FB_BUS + D2 + 20 * P2 + 40, 2)
    b = q.read(FB_BUS + D2 + 21 * P2 + 62, 2)
    check("CP PAINT_MULTI", a == b == bytes.fromhex("03e0"), a.hex() + " " + b.hex())

    # --- ring mode: ring in VRAM, NOP + register write + scratch write-back
    RING, RPTRA = 0x200000, 0x210000
    ring = [0xC0001000, 0,                         # NOP (1 dword payload)
            0x00000000 | (0x15e4 >> 2), 0xcafebabe]  # packet0 SCRATCH_REG1
    q.write(FB_BUS + RING, b"".join(struct.pack(">I", d) for d in ring))
    reg_w(q, 0x740, 4 << 28)                 # PRIBM_INDBM
    reg_w(q, 0x700, RING)                    # CP_RB_BASE
    reg_w(q, 0x704, 8 | (2 << 16))           # 512 dwords, 32-bit swap
    reg_w(q, 0x70c, RPTRA)
    reg_w(q, 0x770, 0x2)                     # write back scratch 1
    reg_w(q, 0x774, RPTRA + 0x100)
    reg_w(q, 0x714, len(ring))               # WPTR
    check("ring rptr", reg_r(q, 0x710) == len(ring), str(reg_r(q, 0x710)))
    check("ring scratch reg", reg_r(q, 0x15e4) == 0xcafebabe)
    wb = struct.unpack("<I", q.read(FB_BUS + RPTRA + 0x104, 4))[0]
    check("scratch write-back", wb == 0xcafebabe, hex(wb))
    out = q.close()
    print(out.strip()[-2000:])
    print("RESULT", "ok" if not fails else "failed: " + ", ".join(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
