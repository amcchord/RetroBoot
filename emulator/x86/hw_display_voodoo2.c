/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot 3dfx Voodoo 2 (SST-2 / CVG) PCI device (121a:0002).
 *
 * Implements SST-2 registers, Triangle Setup Unit (sSetupMode/sDrawTriCMD),
 * legacy vertex/triangle commands, CMDFIFO packets 0..5, dual TMUs (12 MiB
 * total: 4 MiB FBI + 2x4 MiB TMUs), LFB read/write, fastfill/swapbuffer,
 * hardware EGL/GL3.3/GLES3 offload (gl=on), software SST-2 rasterizer
 * fallback (gl=off or no hardware GPU), and seamless VGA passthrough mux.
 *
 * Copyright (c) 2026 RetroBoot contributors
 */

#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/core/boards.h"
#include "hw/core/qdev-properties.h"
#include "hw/display/voodoo2.h"
#include "hw/display/voodoo2_gl.h"
#include "hw/pci/pci.h"
#include "migration/vmstate.h"
#include "qemu/error-report.h"
#include "qemu/module.h"
#include "qemu/main-loop.h"
#include "qemu/timer.h"
#include "system/kvm.h"
#include "ui/console.h"
#include <math.h>

/* SST-2 FBI Register byte offsets (0x000..0x3FC) */
#define R_STATUS          0x000
#define R_INTRCTRL        0x004
#define R_VERTEX_AX       0x008
#define R_VERTEX_AY       0x00c
#define R_VERTEX_BX       0x010
#define R_VERTEX_BY       0x014
#define R_VERTEX_CX       0x018
#define R_VERTEX_CY       0x01c
#define R_START_R         0x020
#define R_START_G         0x024
#define R_START_B         0x028
#define R_START_Z         0x02c
#define R_START_A         0x030
#define R_START_S         0x034
#define R_START_T         0x038
#define R_START_W         0x03c
#define R_DRDX            0x040
#define R_DGDX            0x044
#define R_DBDX            0x048
#define R_DZDX            0x04c
#define R_DADX            0x050
#define R_DSDX            0x054
#define R_DTDX            0x058
#define R_DWDX            0x05c
#define R_DRDY            0x060
#define R_DGDY            0x064
#define R_DBDY            0x068
#define R_DZDY            0x06c
#define R_DADY            0x070
#define R_DSDY            0x074
#define R_DTDY            0x078
#define R_DWDY            0x07c
#define R_TRIANGLE_CMD    0x080
#define R_FVERTEX_AX      0x088
#define R_FVERTEX_AY      0x08c
#define R_FVERTEX_BX      0x090
#define R_FVERTEX_BY      0x094
#define R_FVERTEX_CX      0x098
#define R_FVERTEX_CY      0x09c
#define R_FSTART_R        0x0a0
#define R_FSTART_G        0x0a4
#define R_FSTART_B        0x0a8
#define R_FSTART_Z        0x0ac
#define R_FSTART_A        0x0b0
#define R_FSTART_S        0x0b4
#define R_FSTART_T        0x0b8
#define R_FSTART_W        0x0bc
#define R_FTRIANGLE_CMD   0x100
#define R_FBZ_COLOR_PATH  0x104
#define R_FOG_MODE        0x108
#define R_ALPHA_MODE      0x10c
#define R_FBZ_MODE        0x110
#define R_LFB_MODE        0x114
#define R_CLIP_LR         0x118
#define R_CLIP_TB         0x11c
#define R_NOP_CMD         0x120
#define R_FASTFILL_CMD    0x124
#define R_SWAPBUFFER_CMD  0x128
#define R_FOG_COLOR       0x12c
#define R_ZA_COLOR        0x130
#define R_CHROMA_KEY      0x134
#define R_CHROMA_RANGE    0x138
#define R_USER_INTR_CMD   0x13c
#define R_STIPPLE         0x140
#define R_COLOR0          0x144
#define R_COLOR1          0x148
#define R_FBI_PIXELS_IN   0x14c
#define R_FBI_CHROMA_FAIL 0x150
#define R_FBI_ZFUNC_FAIL  0x154
#define R_FBI_AFUNC_FAIL  0x158
#define R_FBI_PIXELS_OUT  0x15c
#define R_FOG_TABLE_BASE  0x160
#define R_CMDFIFO_BASE    0x1e0
#define R_CMDFIFO_BUMP    0x1e4
#define R_CMDFIFO_RD_L    0x1e8
#define R_CMDFIFO_RD_H    0x1ec
#define R_CMDFIFO_AMIN    0x1f0
#define R_CMDFIFO_AMAX    0x1f4
#define R_CMDFIFO_DEPTH   0x1f8
#define R_CMDFIFO_HOLES   0x1fc
#define R_FBI_INIT4       0x200
#define R_VRETRACE        0x204
#define R_BACK_PORCH      0x208
#define R_VIDEO_DIMS      0x20c
#define R_FBI_INIT0       0x210
#define R_FBI_INIT1       0x214
#define R_FBI_INIT2       0x218
#define R_FBI_INIT3       0x21c
#define R_HSYNC           0x220
#define R_VSYNC           0x224
#define R_CLUT_DATA       0x228
#define R_DAC_DATA        0x22c
#define R_MAX_RGB_DELTA   0x230
#define R_H_BORDER        0x234
#define R_V_BORDER        0x238
#define R_BORDER_COLOR    0x23c
#define R_HV_RETRACE      0x240
#define R_FBI_INIT5       0x244
#define R_FBI_INIT6       0x248
#define R_FBI_INIT7       0x24c
#define R_FBI_SWAP_HIST   0x258
#define R_FBI_TRIS_OUT    0x25c
#define R_S_SETUP_MODE    0x260
#define R_S_VX            0x264
#define R_S_VY            0x268
#define R_S_ARGB          0x26c
#define R_S_RED           0x270
#define R_S_GREEN         0x274
#define R_S_BLUE          0x278
#define R_S_ALPHA         0x27c
#define R_S_VZ            0x280
#define R_S_WB            0x284
#define R_S_WTMU0         0x288
#define R_S_SW0           0x28c
#define R_S_TW0           0x290
#define R_S_WTMU1         0x294
#define R_S_SW1           0x298
#define R_S_TW1           0x29c
#define R_S_BEGIN_TRI_HW  0x2a0
#define R_S_DRAW_TRI_HW   0x2a4
#define R_BLT_SRC_BASE    0x2c0
#define R_BLT_DST_BASE    0x2c4
#define R_BLT_XY_STRIDES  0x2c8
#define R_BLT_CLIP_X      0x2d4
#define R_BLT_CLIP_Y      0x2d8
#define R_BLT_SRC_XY      0x2e0
#define R_BLT_DST_XY      0x2e4
#define R_BLT_SIZE        0x2e8
#define R_BLT_ROP         0x2ec
#define R_BLT_COLOR       0x2f0
#define R_BLT_CMD         0x2f8
#define R_S_BEGIN_TRI     0x2f0
#define R_S_DRAW_TRI      0x2f4

/* TMU registers (0x300..0x3FC) */
#define R_TEX_MODE        0x300
#define R_T_LOD           0x304
#define R_T_DETAIL        0x308
#define R_TEX_BASE_ADDR   0x30c
#define R_TEX_BASE_ADDR1  0x310
#define R_TEX_BASE_ADDR2  0x314
#define R_TEX_BASE_ADDR38 0x318
#define R_NCC_TABLE0      0x320
#define R_NCC_TABLE1      0x350

void voodoo2_tex_dims_for_lod(uint32_t tlod, uint32_t lod,
                                uint16_t *w, uint16_t *h)
{
    uint32_t clod = MIN(lod, 8u);
    uint32_t aspect = (tlod >> 21) & 3u;
    bool s_wider = (tlod & (1u << 20)) != 0;
    uint32_t base = 256u >> clod;
    uint32_t tw = base;
    uint32_t th = base;

    if (aspect) {
        if (s_wider) {
            th = MAX(1u, base >> aspect);
        } else {
            tw = MAX(1u, base >> aspect);
        }
    }
    *w = (uint16_t)MAX(1u, tw);
    *h = (uint16_t)MAX(1u, th);
}

void voodoo2_tex_dims(uint32_t tlod, uint16_t *w, uint16_t *h)
{
    uint32_t lodmin = MIN((tlod >> 2) & 0xfu, 8u);
    voodoo2_tex_dims_for_lod(tlod, lodmin, w, h);
}

void voodoo2_uv_bounds(uint32_t tlod, float *s_max, float *t_max)
{
    uint32_t aspect = (tlod >> 21) & 3u;
    bool s_wider = (tlod & (1u << 20)) != 0;

    if (!aspect) {
        *s_max = 256.0f;
        *t_max = 256.0f;
    } else if (s_wider) {
        *s_max = 256.0f;
        *t_max = (float)MAX(1u, 256u >> aspect);
    } else {
        *s_max = (float)MAX(1u, 256u >> aspect);
        *t_max = 256.0f;
    }
}

uint32_t voodoo2_mip_offset(const Voodoo2TMU *tmu, uint32_t tlod,
                            uint32_t tex_mode, uint32_t target_lod)
{
    uint32_t fmt = (tex_mode >> 8) & 0xfu;
    uint32_t bpp = (fmt >= 8) ? 2u : 1u;
    bool multibase = ((tlod & (1u << 24)) != 0) && ((tlod & 0xf0000000u) == 0);
    bool tsplit = (tlod & (1u << 19)) != 0;
    bool lod_odd = (tlod & (1u << 18)) != 0;
    uint32_t clod = MIN(target_lod, 8u);
    uint32_t base, off = 0;

    if (multibase) {
        if (clod == 0) {
            uint32_t r = (tsplit && lod_odd) ? tmu->regs[4] : tmu->regs[3];
            return ((r & 0x7ffffu) << 3) & (VOODOO2_TMU_RAM_SIZE - 1u);
        }
        if (clod == 1) {
            return ((tmu->regs[4] & 0x7ffffu) << 3) & (VOODOO2_TMU_RAM_SIZE - 1u);
        }
        if (clod == 2) {
            return ((tmu->regs[5] & 0x7ffffu) << 3) & (VOODOO2_TMU_RAM_SIZE - 1u);
        }
        base = (tmu->regs[6] & 0x7ffffu) << 3;
        for (uint32_t l = 3; l < clod; l++) {
            if (!tsplit || ((l & 1u) == (lod_odd ? 1u : 0u))) {
                uint16_t lw = 0, lh = 0;
                voodoo2_tex_dims_for_lod(tlod, l, &lw, &lh);
                off += (uint32_t)lw * lh * bpp;
            }
        }
        return (base + off) & (VOODOO2_TMU_RAM_SIZE - 1u);
    }

    base = (tmu->regs[3] & 0x7ffffu) << 3;
    for (uint32_t l = 0; l < clod; l++) {
        if (!tsplit || ((l & 1u) == (lod_odd ? 1u : 0u))) {
            uint16_t lw = 0, lh = 0;
            voodoo2_tex_dims_for_lod(tlod, l, &lw, &lh);
            off += (uint32_t)lw * lh * bpp;
        }
    }
    return (base + off) & (VOODOO2_TMU_RAM_SIZE - 1u);
}

static inline uint32_t rgb565_to_rgba8888(uint16_t p)
{
    uint32_t r = ((p >> 11) & 0x1f) * 255 / 31;
    uint32_t g = ((p >> 5) & 0x3f) * 255 / 63;
    uint32_t b = (p & 0x1f) * 255 / 31;
    return 0xff000000u | (b << 16) | (g << 8) | r;
}

static inline uint16_t rgba_to_rgb565(uint8_t r, uint8_t g, uint8_t b)
{
    return (uint16_t)(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
}

static inline int32_t v2_sext9(uint32_t v)
{
    return (int32_t)(v << 23) >> 23;
}

static uint32_t decode_ncc_yiq(const Voodoo2TMU *tmu, uint32_t tbl_idx,
                               uint8_t val, uint8_t alpha)
{
    uint32_t y_idx = (val >> 4) & 0xfu;
    uint32_t i_idx = (val >> 2) & 0x3u;
    uint32_t q_idx = val & 0x3u;
    const uint32_t *tbl = tmu->ncc_table[tbl_idx & 1u];
    int32_t y = (int32_t)((tbl[y_idx >> 2] >> ((y_idx & 3u) * 8u)) & 0xffu);
    uint32_t iw = tbl[4u + i_idx];
    uint32_t qw = tbl[8u + q_idx];
    int32_t r = CLAMP(y + v2_sext9(iw >> 18) + v2_sext9(qw >> 18), 0, 255);
    int32_t g = CLAMP(y + v2_sext9(iw >> 9) + v2_sext9(qw >> 9), 0, 255);
    int32_t b = CLAMP(y + v2_sext9(iw) + v2_sext9(qw), 0, 255);
    return ((uint32_t)alpha << 24) | ((uint32_t)b << 16) |
           ((uint32_t)g << 8) | (uint32_t)r;
}

static uint32_t decode_texel(const Voodoo2TMU *tmu, uint32_t tex_mode,
                             uint32_t off)
{
    uint32_t fmt = (tex_mode >> 8) & 0xfu;
    uint32_t tbl_idx = (tex_mode >> 5) & 1u;
    if (fmt < 8) {
        uint8_t v = tmu->ram[off % VOODOO2_TMU_RAM_SIZE];
        switch (fmt) {
        case 0: { /* RGB332 */
            uint8_t r = ((v >> 5) & 7) * 255 / 7;
            uint8_t g = ((v >> 2) & 7) * 255 / 7;
            uint8_t b = (v & 3) * 255 / 3;
            return 0xff000000u | (b << 16) | (g << 8) | r;
        }
        case 1: /* YIQ422 */
            return decode_ncc_yiq(tmu, tbl_idx, v, 255);
        case 2: /* A8 */
            return ((uint32_t)v << 24) | ((uint32_t)v << 16) |
                   ((uint32_t)v << 8) | v;
        case 3: /* I8 */
            return 0xff000000u | (v << 16) | (v << 8) | v;
        case 4: { /* AI44 */
            uint8_t a = ((v >> 4) & 0xf) * 17;
            uint8_t i = (v & 0xf) * 17;
            return ((uint32_t)a << 24) | (i << 16) | (i << 8) | i;
        }
        case 5: /* P8 */
            return tmu->palette[v] | 0xff000000u;
        default:
            return 0xff000000u | (v << 16) | (v << 8) | v;
        }
    } else {
        uint32_t a = off % VOODOO2_TMU_RAM_SIZE;
        uint16_t v = tmu->ram[a] | (tmu->ram[(a + 1) % VOODOO2_TMU_RAM_SIZE] << 8);
        switch (fmt) {
        case 8: { /* ARGB8332 */
            uint8_t al = (v >> 8) & 0xff;
            uint8_t r = ((v >> 5) & 7) * 255 / 7;
            uint8_t g = ((v >> 2) & 7) * 255 / 7;
            uint8_t b = (v & 3) * 255 / 3;
            return ((uint32_t)al << 24) | (b << 16) | (g << 8) | r;
        }
        case 9: /* AYIQ8422 */
            return decode_ncc_yiq(tmu, tbl_idx, (uint8_t)(v & 0xffu),
                                  (uint8_t)(v >> 8));
        case 10: /* RGB565 */
            return rgb565_to_rgba8888(v);
        case 11: { /* ARGB1555 */
            uint8_t al = (v & 0x8000) ? 255 : 0;
            uint8_t r = ((v >> 10) & 0x1f) * 255 / 31;
            uint8_t g = ((v >> 5) & 0x1f) * 255 / 31;
            uint8_t b = (v & 0x1f) * 255 / 31;
            return ((uint32_t)al << 24) | (b << 16) | (g << 8) | r;
        }
        case 12: { /* ARGB4444 */
            uint8_t al = ((v >> 12) & 0xf) * 17;
            uint8_t r = ((v >> 8) & 0xf) * 17;
            uint8_t g = ((v >> 4) & 0xf) * 17;
            uint8_t b = (v & 0xf) * 17;
            return ((uint32_t)al << 24) | (b << 16) | (g << 8) | r;
        }
        case 13: { /* AI88 */
            uint8_t al = v >> 8;
            uint8_t i = v & 0xff;
            return ((uint32_t)al << 24) | (i << 16) | (i << 8) | i;
        }
        case 14: { /* AP88 */
            uint8_t al = v >> 8;
            uint8_t pi = v & 0xff;
            return ((uint32_t)al << 24) | (tmu->palette[pi] & 0x00ffffffu);
        }
        default:
            return rgb565_to_rgba8888(v);
        }
    }
}

uint32_t *voodoo2_decode_tex_rgba(const Voodoo2TMU *tmu, uint32_t tex_mode,
                                  uint32_t tlod, uint32_t base,
                                  uint16_t *out_w, uint16_t *out_h)
{
    uint32_t fmt = (tex_mode >> 8) & 0xfu;
    uint32_t bpp = (fmt >= 8) ? 2 : 1;
    uint32_t lodmin = MIN((tlod >> 2) & 0xfu, 8u);
    uint32_t base_off = voodoo2_mip_offset(tmu, tlod, tex_mode, lodmin);
    uint16_t w = 0, h = 0;
    uint32_t *rgba;

    (void)base;
    voodoo2_tex_dims_for_lod(tlod, lodmin, &w, &h);
    rgba = g_new(uint32_t, (size_t)w * h);
    for (uint16_t y = 0; y < h; y++) {
        for (uint16_t x = 0; x < w; x++) {
            uint32_t off = base_off + ((uint32_t)y * w + x) * bpp;
            rgba[(size_t)y * w + x] = decode_texel(tmu, tex_mode, off);
        }
    }
    *out_w = w;
    *out_h = h;
    return rgba;
}

static inline float v2_f12_4(uint32_t v)
{
    return (float)(int32_t)v / 16.0f;
}

static inline float v2_f16_16(uint32_t v)
{
    return (float)(int32_t)v / 65536.0f;
}

static inline float v2_f12_12(uint32_t v)
{
    return (float)(int32_t)v / 4096.0f;
}

static inline float v2_f14_18(uint32_t v)
{
    return (float)(int32_t)v / 262144.0f;
}

static inline float v2_f2_30(uint32_t v)
{
    return (float)(int32_t)v / 1073741824.0f;
}

static inline float v2_u32_to_f(uint32_t v)
{
    float f;
    memcpy(&f, &v, sizeof(f));
    return f;
}

static inline float v2_coord_f(uint32_t v)
{
    float f = v2_u32_to_f(v);
    /* Unwrap Glide's (3 << 18) = 786432.0f snap bias in [524288, 1048576) */
    if (f >= 524288.0f && f < 1048576.0f) {
        f -= 786432.0f;
    }
    return f;
}

static Voodoo2DrawState v2_capture_state(const Voodoo2State *s)
{
    Voodoo2DrawState st = {
        .fbz_color_path = s->regs[R_FBZ_COLOR_PATH / 4],
        .fog_mode = s->regs[R_FOG_MODE / 4],
        .alpha_mode = s->regs[R_ALPHA_MODE / 4],
        .fbz_mode = s->regs[R_FBZ_MODE / 4],
        .lfb_mode = s->regs[R_LFB_MODE / 4],
        .clip_lr = s->regs[R_CLIP_LR / 4],
        .clip_tb = s->regs[R_CLIP_TB / 4],
        .fog_color = s->regs[R_FOG_COLOR / 4],
        .za_color = s->regs[R_ZA_COLOR / 4],
        .chroma_key = s->regs[R_CHROMA_KEY / 4],
        .chroma_range = s->regs[R_CHROMA_RANGE / 4],
        .stipple = s->regs[R_STIPPLE / 4],
        .color0 = s->regs[R_COLOR0 / 4],
        .color1 = s->regs[R_COLOR1 / 4],
        .width = s->width,
        .height = s->height,
        .stride = s->row_stride,
        .front_offset = s->buf_offsets[s->front_buf],
        .back_offset = s->buf_offsets[s->back_buf],
        .aux_offset = s->buf_offsets[s->aux_buf],
    };

    for (int t = 0; t < VOODOO2_NUM_TMUS; t++) {
        st.tex_mode[t] = s->tmu[t].regs[0];
        st.t_lod[t] = s->tmu[t].regs[1];
        st.t_detail[t] = s->tmu[t].regs[2];
        st.tex_base[t] = s->tmu[t].regs[3];
        st.tex_base1[t] = s->tmu[t].regs[4];
        st.tex_base2[t] = s->tmu[t].regs[5];
        st.tex_base38[t] = s->tmu[t].regs[6];
    }
    memcpy(st.fog_table, s->fog_table, sizeof(st.fog_table));
    memcpy(st.fog_delta, s->fog_delta, sizeof(st.fog_delta));
    return st;
}

static bool v2_cmp_func(uint32_t fn, int a, int b)
{
    switch (fn & 7) {
    case 0: return false;
    case 1: return a < b;
    case 2: return a == b;
    case 3: return a <= b;
    case 4: return a > b;
    case 5: return a != b;
    case 6: return a >= b;
    case 7: return true;
    }
    return true;
}

static void v2_blend_factor(uint32_t fac, bool is_src, uint8_t sr, uint8_t sg,
                            uint8_t sb, uint8_t sa, uint8_t dr, uint8_t dg,
                            uint8_t db, uint8_t da, uint8_t *fr, uint8_t *fg,
                            uint8_t *fb, uint8_t *fa)
{
    switch (fac & 0xf) {
    case 0: *fr = *fg = *fb = *fa = 0; break;
    case 1: *fr = *fg = *fb = *fa = sa; break;
    case 2:
        *fr = is_src ? dr : sr;
        *fg = is_src ? dg : sg;
        *fb = is_src ? db : sb;
        *fa = is_src ? da : sa;
        break;
    case 3: *fr = *fg = *fb = *fa = da; break;
    case 4: *fr = *fg = *fb = *fa = 255; break;
    case 5: *fr = *fg = *fb = *fa = 255 - sa; break;
    case 6:
        *fr = 255 - (is_src ? dr : sr);
        *fg = 255 - (is_src ? dg : sg);
        *fb = 255 - (is_src ? db : sb);
        *fa = 255 - (is_src ? da : sa);
        break;
    case 7: *fr = *fg = *fb = *fa = 255 - da; break;
    case 15: {
        uint8_t m = MIN(sa, 255 - da);
        *fr = *fg = *fb = is_src ? m : 255;
        *fa = 255;
        break;
    }
    default:
        *fr = *fg = *fb = *fa = is_src ? 255 : 0;
        break;
    }
}

static uint32_t v2_sample_tex(const Voodoo2TMU *tmu, uint32_t tex_mode,
                              uint32_t tlod, uint32_t base, float s, float t)
{
    uint16_t tw = 0, th = 0;
    uint32_t fmt = (tex_mode >> 8) & 0xfu;
    uint32_t bpp = (fmt >= 8) ? 2 : 1;
    uint32_t lodmin = MIN((tlod >> 2) & 0xfu, 8u);
    uint32_t base_off = voodoo2_mip_offset(tmu, tlod, tex_mode, lodmin);
    float s_max = 256.0f, t_max = 256.0f;
    int ix, iy;

    (void)base;
    voodoo2_tex_dims_for_lod(tlod, lodmin, &tw, &th);
    voodoo2_uv_bounds(tlod, &s_max, &t_max);
    ix = (int)floorf(s * ((float)tw / MAX(1.0f, s_max)));
    iy = (int)floorf(t * ((float)th / MAX(1.0f, t_max)));
    if (tex_mode & (1u << 6)) {
        ix = CLAMP(ix, 0, (int)tw - 1);
    } else {
        ix = ((ix % tw) + tw) % tw;
    }
    if (tex_mode & (1u << 7)) {
        iy = CLAMP(iy, 0, (int)th - 1);
    } else {
        iy = ((iy % th) + th) % th;
    }
    return decode_texel(tmu, tex_mode,
                        base_off + ((uint32_t)iy * tw + ix) * bpp);
}

static void v2_sw_tmu_combine(uint32_t mode, int lr, int lg, int lb, int la,
                              int or_, int og, int ob, int oa,
                              int *rr, int *rg, int *rb, int *ra)
{
    int cr = (mode & (1u << 12)) ? 0 : or_;
    int cg = (mode & (1u << 12)) ? 0 : og;
    int cb = (mode & (1u << 12)) ? 0 : ob;
    uint32_t ms = (mode >> 14) & 7u;
    int fr = 0, fg = 0, fb = 0;
    int ca, afac = 0;

    if (mode & (1u << 13)) {
        cr -= lr;
        cg -= lg;
        cb -= lb;
    }
    switch (ms) {
    case 1: fr = lr; fg = lg; fb = lb; break;
    case 2: fr = fg = fb = oa; break;
    case 3: fr = fg = fb = la; break;
    default: fr = fg = fb = 0; break;
    }
    if (!(mode & (1u << 17))) {
        fr = 255 - fr;
        fg = 255 - fg;
        fb = 255 - fb;
    }
    cr = (cr * fr) / 255;
    cg = (cg * fg) / 255;
    cb = (cb * fb) / 255;
    if (mode & (1u << 18)) {
        cr += lr;
        cg += lg;
        cb += lb;
    }
    if (mode & (1u << 19)) {
        cr += la;
        cg += la;
        cb += la;
    }
    cr = CLAMP(cr, 0, 255);
    cg = CLAMP(cg, 0, 255);
    cb = CLAMP(cb, 0, 255);
    if (mode & (1u << 20)) {
        cr = 255 - cr;
        cg = 255 - cg;
        cb = 255 - cb;
    }

    ca = (mode & (1u << 21)) ? 0 : oa;
    if (mode & (1u << 22)) {
        ca -= la;
    }
    switch ((mode >> 23) & 7u) {
    case 1:
    case 3: afac = la; break;
    case 2: afac = oa; break;
    default: afac = 0; break;
    }
    if (!(mode & (1u << 26))) {
        afac = 255 - afac;
    }
    ca = (ca * afac) / 255;
    if (mode & ((1u << 27) | (1u << 28))) {
        ca += la;
    }
    ca = CLAMP(ca, 0, 255);
    if (mode & (1u << 29)) {
        ca = 255 - ca;
    }
    *rr = cr;
    *rg = cg;
    *rb = cb;
    *ra = ca;
}

static uint16_t v2_float_to_w16(float oow)
{
    float w_eye = 1.0f / MAX(oow, 1e-6f);
    uint32_t bits;
    uint32_t exp;
    uint32_t exp4, mant12;

    if (w_eye <= 1.0f) {
        return 0;
    }
    if (w_eye >= 65535.99f) {
        return 0xffff;
    }
    memcpy(&bits, &w_eye, sizeof(bits));
    exp = (bits >> 23) & 0xffu;
    if (exp < 127u) {
        return 0;
    }
    exp4 = MIN(exp - 127u, 15u);
    mant12 = (bits >> 11) & 0xfffu;
    return (uint16_t)((exp4 << 12) | mant12);
}

static const uint8_t v2_dither_4x4[4][4] = {
    {  0,  8,  2, 10 },
    { 12,  4, 14,  6 },
    {  3, 11,  1,  9 },
    { 15,  7, 13,  5 },
};

static void v2_sw_draw_tri(Voodoo2State *s, const Voodoo2DrawState *st,
                           const Voodoo2Vertex raw[3], bool count_draw)
{
    Voodoo2Vertex v[3] = { raw[0], raw[1], raw[2] };
    float area;
    int minx, maxx, miny, maxy;
    int clip_x0 = 0, clip_x1 = st->width;
    int clip_y0 = 0, clip_y1 = st->height;
    uint32_t target = (st->fbz_mode >> 14) & 3u;
    uint32_t c_off = (target == 0) ? st->front_offset : st->back_offset;
    uint32_t z_off = st->aux_offset;
    uint16_t *cbuf = (uint16_t *)(s->fbi_ram + c_off);
    uint16_t *zbuf = (uint16_t *)(s->fbi_ram + z_off);
    uint32_t stride_px = st->stride / 2;

    if (!st->width || !st->height) {
        return;
    }
    if (st->fbz_mode & 1) {
        clip_x0 = MAX(clip_x0, (int)((st->clip_lr >> 16) & 0x3ff));
        clip_x1 = MIN(clip_x1, (int)(st->clip_lr & 0x3ff));
        clip_y0 = MAX(clip_y0, (int)((st->clip_tb >> 16) & 0x3ff));
        clip_y1 = MIN(clip_y1, (int)(st->clip_tb & 0x3ff));
    }

    area = (v[1].x - v[0].x) * (v[2].y - v[0].y) -
           (v[2].x - v[0].x) * (v[1].y - v[0].y);
    if (fabsf(area) < 1e-4f) {
        return;
    }
    if (area < 0.0f) {
        Voodoo2Vertex tmp = v[1];
        v[1] = v[2];
        v[2] = tmp;
        area = -area;
    }

    minx = MAX(clip_x0, (int)floorf(MIN(v[0].x, MIN(v[1].x, v[2].x))));
    maxx = MIN(clip_x1 - 1, (int)ceilf(MAX(v[0].x, MAX(v[1].x, v[2].x))));
    miny = MAX(clip_y0, (int)floorf(MIN(v[0].y, MIN(v[1].y, v[2].y))));
    maxy = MIN(clip_y1 - 1, (int)ceilf(MAX(v[0].y, MAX(v[1].y, v[2].y))));

    for (int py = miny; py <= maxy; py++) {
        int fb_y = (st->fbz_mode & (1u << 17)) ? ((int)st->height - 1 - py) : py;
        float cy = (float)py + 0.5f;

        if (fb_y < 0 || fb_y >= st->height) {
            continue;
        }
        for (int px = minx; px <= maxx; px++) {
            float cx = (float)px + 0.5f;
            float w0 = ((v[2].x - v[1].x) * (cy - v[1].y) -
                        (v[2].y - v[1].y) * (cx - v[1].x)) / area;
            float w1 = ((v[0].x - v[2].x) * (cy - v[2].y) -
                        (v[0].y - v[2].y) * (cx - v[2].x)) / area;
            float w2 = 1.0f - w0 - w1;
            float zf, oow, wcorr;
            int zval;
            uint32_t idx;
            uint8_t ir, ig, ib, ia, tr = 255, tg = 255, tb = 255, ta = 255;
            uint8_t out_r, out_g, out_b, out_a;

            if (w0 < 0.0f || w1 < 0.0f || w2 < 0.0f) {
                continue;
            }
            s->pixels_in++;
            idx = (uint32_t)fb_y * stride_px + (uint32_t)px;
            if ((uint64_t)(c_off + idx * 2 + 2) > VOODOO2_FBI_RAM_SIZE) {
                continue;
            }

            zf = w0 * v[0].z + w1 * v[1].z + w2 * v[2].z;
            oow = w0 * v[0].w + w1 * v[1].w + w2 * v[2].w;
            wcorr = (fabsf(oow) > 1e-9f) ? (1.0f / oow) : 1.0f;
            {
                uint16_t w16 = v2_float_to_w16(oow);
                int32_t dval = (st->fbz_mode & (1u << 3)) ? (int32_t)w16
                                                          : CLAMP((int)(zf + 0.5f), 0, 65535);
                if (st->fbz_mode & (1u << 16)) {
                    dval += (int16_t)(st->za_color & 0xffffu);
                }
                zval = CLAMP(dval, 0, 65535);
            }
            if (st->fbz_mode & (1u << 4)) {
                if ((uint64_t)(z_off + idx * 2 + 2) <= VOODOO2_FBI_RAM_SIZE &&
                    !v2_cmp_func((st->fbz_mode >> 5) & 7, zval, zbuf[idx])) {
                    s->zfunc_fail++;
                    continue;
                }
            }

            ir = (uint8_t)CLAMP((int)(w0 * v[0].r + w1 * v[1].r + w2 * v[2].r), 0, 255);
            ig = (uint8_t)CLAMP((int)(w0 * v[0].g + w1 * v[1].g + w2 * v[2].g), 0, 255);
            ib = (uint8_t)CLAMP((int)(w0 * v[0].b + w1 * v[1].b + w2 * v[2].b), 0, 255);
            ia = (uint8_t)CLAMP((int)(w0 * v[0].a + w1 * v[1].a + w2 * v[2].a), 0, 255);

            if (st->fbz_color_path & (1u << 27)) {
                if (s->tmu[0].regs[8] & 0x40000u) {
                    /* SST-2 TREX_INIT0 config strap loopback (bit 18 = SEND_CONFIG):
                     * Rev 4 TMU0, TMU1 present (bit 6), Rev 4 TMU1 -> 0x004042 */
                    uint32_t cfg = 0x004042u;
                    tr = (cfg >> 16) & 0xff;
                    tg = (cfg >> 8) & 0xff;
                    tb = cfg & 0xff;
                    ta = 255;
                } else {
                    bool need_tmu1 = ((st->tex_mode[0] & (1u << 12)) == 0) ||
                                     ((st->tex_mode[0] & (1u << 21)) == 0) ||
                                     ((st->tex_mode[0] & (1u << 30)) != 0);
                    int r1 = 0, g1 = 0, b1 = 0, a1 = 0;
                    if (need_tmu1) {
                        float cw1 = (st->tex_mode[1] & 1u) ? wcorr : 1.0f;
                        float s1 = (w0 * v[0].s1 + w1 * v[1].s1 + w2 * v[2].s1) * cw1;
                        float t1 = (w0 * v[0].t1 + w1 * v[1].t1 + w2 * v[2].t1) * cw1;
                        uint32_t tx1 = v2_sample_tex(&s->tmu[1], st->tex_mode[1],
                                                     st->t_lod[1], st->tex_base[1],
                                                     s1, t1);
                        v2_sw_tmu_combine(st->tex_mode[1],
                                          tx1 & 0xff, (tx1 >> 8) & 0xff,
                                          (tx1 >> 16) & 0xff, (tx1 >> 24) & 0xff,
                                          0, 0, 0, 0, &r1, &g1, &b1, &a1);
                    }
                    {
                        float cw0 = (st->tex_mode[0] & 1u) ? wcorr : 1.0f;
                        float s0 = (w0 * v[0].s0 + w1 * v[1].s0 + w2 * v[2].s0) * cw0;
                        float t0 = (w0 * v[0].t0 + w1 * v[1].t0 + w2 * v[2].t0) * cw0;
                        uint32_t tx0 = v2_sample_tex(&s->tmu[0], st->tex_mode[0],
                                                     st->t_lod[0], st->tex_base[0],
                                                     s0, t0);
                        int r0 = 0, g0 = 0, b0 = 0, a0 = 0;
                        v2_sw_tmu_combine(st->tex_mode[0],
                                          tx0 & 0xff, (tx0 >> 8) & 0xff,
                                          (tx0 >> 16) & 0xff, (tx0 >> 24) & 0xff,
                                          r1, g1, b1, a1, &r0, &g0, &b0, &a0);
                        tr = (uint8_t)r0;
                        tg = (uint8_t)g0;
                        tb = (uint8_t)b0;
                        ta = (uint8_t)a0;
                    }
                }
            }

            {
                uint32_t cp = st->fbz_color_path;
                uint32_t rgb_sel = cp & 3u;
                uint32_t a_sel = (cp >> 2) & 3u;
                uint32_t cc_local = (cp >> 4) & 1u;
                uint32_t cca_local = (cp >> 5) & 3u;
                uint32_t msel = (cp >> 10) & 7u;
                uint32_t amsel = (cp >> 19) & 7u;
                bool cc_override = (cp & (1u << 7)) != 0;
                int cr = (rgb_sel == 0) ? ir : (rgb_sel == 1) ? tr :
                         (int)((st->color1 >> 16) & 0xffu);
                int cg = (rgb_sel == 0) ? ig : (rgb_sel == 1) ? tg :
                         (int)((st->color1 >> 8) & 0xffu);
                int cb = (rgb_sel == 0) ? ib : (rgb_sel == 1) ? tb :
                         (int)(st->color1 & 0xffu);
                int lr = (cc_override && (ta & 0x80))
                    ? (int)((st->color0 >> 16) & 0xffu)
                    : (cc_local == 0 ? ir : (int)((st->color0 >> 16) & 0xffu));
                int lg = (cc_override && (ta & 0x80))
                    ? (int)((st->color0 >> 8) & 0xffu)
                    : (cc_local == 0 ? ig : (int)((st->color0 >> 8) & 0xffu));
                int lb = (cc_override && (ta & 0x80))
                    ? (int)(st->color0 & 0xffu)
                    : (cc_local == 0 ? ib : (int)(st->color0 & 0xffu));
                int ca = (a_sel == 0) ? ia : (a_sel == 1) ? ta :
                         (int)((st->color1 >> 24) & 0xffu);
                int la = (cca_local == 0) ? ia :
                         (cca_local == 1) ? (int)((st->color0 >> 24) & 0xffu) :
                         CLAMP(zval >> 8, 0, 255);
                int fr = 0, fg = 0, fb = 0, afac = 0;

                if (cp & (1u << 8)) {
                    cr = cg = cb = 0;
                }
                if (cp & (1u << 9)) {
                    cr -= lr; cg -= lg; cb -= lb;
                }
                switch (msel) {
                case 0: fr = fg = fb = 0; break;
                case 1: fr = lr; fg = lg; fb = lb; break;
                case 2: fr = fg = fb = ca; break;
                case 3: fr = fg = fb = la; break;
                case 4: fr = fg = fb = ta; break;
                case 5: fr = tr; fg = tg; fb = tb; break;
                default: fr = fg = fb = 0; break;
                }
                if (!(cp & (1u << 13))) {
                    fr = 255 - fr;
                    fg = 255 - fg;
                    fb = 255 - fb;
                }
                cr = (cr * fr) / 255;
                cg = (cg * fg) / 255;
                cb = (cb * fb) / 255;
                if (cp & (1u << 14)) {
                    cr += lr; cg += lg; cb += lb;
                }
                if (cp & (1u << 15)) {
                    cr += la; cg += la; cb += la;
                }
                cr = CLAMP(cr, 0, 255);
                cg = CLAMP(cg, 0, 255);
                cb = CLAMP(cb, 0, 255);
                if (cp & (1u << 16)) {
                    cr = 255 - cr; cg = 255 - cg; cb = 255 - cb;
                }
                if ((st->fbz_mode & 2) &&
                    abs(cr - (int)((st->chroma_key >> 16) & 0xffu)) <= 10 &&
                    abs(cg - (int)((st->chroma_key >> 8) & 0xffu)) <= 10 &&
                    abs(cb - (int)(st->chroma_key & 0xffu)) <= 10) {
                    s->chroma_fail++;
                    continue;
                }
                if (cp & (1u << 17)) {
                    ca = 0;
                }
                if (cp & (1u << 18)) {
                    ca -= la;
                }
                switch (amsel) {
                case 0: afac = 0; break;
                case 1: afac = la; break;
                case 2: afac = ca; break;
                case 3: afac = la; break;
                case 4: afac = ta; break;
                default: afac = 0; break;
                }
                if (!(cp & (1u << 22))) {
                    afac = 255 - afac;
                }
                ca = (ca * afac) / 255;
                if (cp & (1u << 23)) {
                    ca += la;
                }
                if (cp & (1u << 24)) {
                    ca += la;
                }
                if (cp & (1u << 25)) {
                    ca = 255 - ca;
                }
                out_r = (uint8_t)CLAMP(cr, 0, 255);
                out_g = (uint8_t)CLAMP(cg, 0, 255);
                out_b = (uint8_t)CLAMP(cb, 0, 255);
                out_a = (uint8_t)CLAMP(ca, 0, 255);
            }

            if (st->alpha_mode & 1) {
                uint8_t aref = (st->alpha_mode >> 24) & 0xff;
                if (!v2_cmp_func((st->alpha_mode >> 1) & 7, out_a, aref)) {
                    s->afunc_fail++;
                    continue;
                }
            }

            if (st->fog_mode & 1u) {
                int fog_f = 0;
                if (st->fog_mode & 32u) {
                    fog_f = 255;
                } else if (st->fog_mode & 8u) {
                    fog_f = 255 - ia;
                } else if (st->fog_mode & 16u) {
                    fog_f = zval >> 8;
                } else {
                    uint16_t fw16 = v2_float_to_w16(oow);
                    uint32_t fi = (fw16 >> 10) & 63u;
                    uint32_t ff = (fw16 >> 2) & 0xffu;
                    fog_f = CLAMP((int)st->fog_table[fi] +
                                  (((int)st->fog_delta[fi] * (int)ff) >> 8),
                                  0, 255);
                }
                int fr_c = (int)((st->fog_color >> 16) & 0xffu);
                int fg_c = (int)((st->fog_color >> 8) & 0xffu);
                int fb_c = (int)(st->fog_color & 0xffu);
                int sr_m = (st->fog_mode & 4u) ? ((out_r * (255 - fog_f)) / 255) : out_r;
                int sg_m = (st->fog_mode & 4u) ? ((out_g * (255 - fog_f)) / 255) : out_g;
                int sb_m = (st->fog_mode & 4u) ? ((out_b * (255 - fog_f)) / 255) : out_b;
                if (st->fog_mode & 2u) {
                    out_r = (uint8_t)MIN(255, sr_m + fr_c);
                    out_g = (uint8_t)MIN(255, sg_m + fg_c);
                    out_b = (uint8_t)MIN(255, sb_m + fb_c);
                } else {
                    out_r = (uint8_t)CLAMP((sr_m * (255 - fog_f) + fr_c * fog_f) / 255, 0, 255);
                    out_g = (uint8_t)CLAMP((sg_m * (255 - fog_f) + fg_c * fog_f) / 255, 0, 255);
                    out_b = (uint8_t)CLAMP((sb_m * (255 - fog_f) + fb_c * fog_f) / 255, 0, 255);
                }
            }

            if (st->alpha_mode & (1u << 4)) {
                uint32_t d_rgba = rgb565_to_rgba8888(cbuf[idx]);
                uint8_t dr = d_rgba & 0xff;
                uint8_t dg = (d_rgba >> 8) & 0xff;
                uint8_t db = (d_rgba >> 16) & 0xff;
                uint8_t da = 255;
                uint8_t sfr, sfg, sfb, sfa, dfr, dfg, dfb, dfa;

                v2_blend_factor((st->alpha_mode >> 8) & 0xf, true,
                                out_r, out_g, out_b, out_a, dr, dg, db, da,
                                &sfr, &sfg, &sfb, &sfa);
                v2_blend_factor((st->alpha_mode >> 12) & 0xf, false,
                                out_r, out_g, out_b, out_a, dr, dg, db, da,
                                &dfr, &dfg, &dfb, &dfa);
                out_r = (uint8_t)MIN(255, (out_r * sfr + dr * dfr) / 255);
                out_g = (uint8_t)MIN(255, (out_g * sfg + dg * dfg) / 255);
                out_b = (uint8_t)MIN(255, (out_b * sfb + db * dfb) / 255);
            }

            if (st->fbz_mode & (1u << 9)) {
                if (st->fbz_mode & (1u << 8)) {
                    uint8_t d = v2_dither_4x4[fb_y & 3][px & 3];
                    uint8_t r5 = (uint8_t)MIN(31u, (((uint32_t)out_r * 496u) / 255u + d) >> 4);
                    uint8_t g6 = (uint8_t)MIN(63u, (((uint32_t)out_g * 1008u) / 255u + d) >> 4);
                    uint8_t b5 = (uint8_t)MIN(31u, (((uint32_t)out_b * 496u) / 255u + d) >> 4);
                    cbuf[idx] = (uint16_t)((r5 << 11) | (g6 << 5) | b5);
                } else {
                    cbuf[idx] = rgba_to_rgb565(out_r, out_g, out_b);
                }
            }
            if ((st->fbz_mode & (1u << 10)) &&
                (uint64_t)(z_off + idx * 2 + 2) <= VOODOO2_FBI_RAM_SIZE) {
                zbuf[idx] = (uint16_t)zval;
            }
            s->pixels_out++;
        }
    }
    if (count_draw) {
        s->sw_draws++;
    }
}

static void v2_flush_lfb_gl(Voodoo2State *s, uint32_t buf_idx)
{
    uint32_t idx = MIN(buf_idx, 2u);
    size_t npix;
    uint32_t *rgba;
    uint32_t boff;
    uint16_t *src;
    Voodoo2DrawState st;

    if (!s->lfb_dirty[idx] || !voodoo2_gl_active(s->v2gl) ||
        !s->width || !s->height) {
        return;
    }
    s->lfb_dirty[idx] = false;
    npix = (size_t)s->width * s->height;
    rgba = g_new(uint32_t, npix);
    boff = s->buf_offsets[idx];
    src = (uint16_t *)(s->fbi_ram + boff);
    st = v2_capture_state(s);
    for (size_t i = 0; i < npix; i++) {
        uint16_t p = (boff + i * 2 + 2 <= VOODOO2_FBI_RAM_SIZE) ? src[i] : 0;
        rgba[i] = rgb565_to_rgba8888(p);
    }
    voodoo2_gl_lfb_upload(s->v2gl, &st, idx == s->front_buf ? 0 : 1, rgba,
                          s->width, s->height);
    g_free(rgba);
}

static void v2_submit_tri(Voodoo2State *s, const Voodoo2Vertex v[3])
{
    for (int t = 0; t < VOODOO2_NUM_TMUS; t++) {
        if (s->tmu[t].tex_dirty) {
            s->tmu[t].tex_gen++;
            s->tmu[t].tex_dirty = false;
        }
    }
    Voodoo2DrawState st = v2_capture_state(s);
    uint32_t target = (st.fbz_mode >> 14) & 3u;
    uint32_t buf_idx = (target == 0) ? s->front_buf : s->back_buf;
    bool gl_active = voodoo2_gl_active(s->v2gl);
    bool is_init_probe = (s->tmu[0].regs[8] & 0x40000u) ||
                         (target == 0 && s->regs[R_VIDEO_DIMS / 4] == 0);

    v2_flush_lfb_gl(s, buf_idx);
    s->triangles_out++;
    if (unlikely(s->trace_regs) && s->trace_regs_budget > 0 && !is_init_probe &&
        (s->triangles_out <= 15 || (s->triangles_out % 2500) == 0)) {
        s->trace_regs_budget--;
        fprintf(stderr,
                "v2reg tri=#%" PRIu64 " fbz=0x%08x cp=0x%08x alpha=0x%08x fog=0x%08x "
                "lfb=0x%08x tmode=(0x%08x,0x%08x) tlod=(0x%08x,0x%08x) "
                "tbase=(0x%06x,0x%06x) setup=0x%08x\n",
                s->triangles_out, st.fbz_mode, st.fbz_color_path, st.alpha_mode,
                st.fog_mode, st.lfb_mode, st.tex_mode[0], st.tex_mode[1],
                st.t_lod[0], st.t_lod[1], st.tex_base[0], st.tex_base[1],
                s->setup_mode);
    }
    if (unlikely(s->trace) && (s->triangles_out <= 8 || s->swaps >= 100)) {
        fprintf(stderr, "voodoo2: tri #%" PRIu64 " target=%u buf=%u fbz=0x%08x cp=0x%08x clr=(%08x,%08x) xy=(%.1f,%.1f)-(%.1f,%.1f)-(%.1f,%.1f) rgb0=(%.0f,%.0f,%.0f)\n",
                s->triangles_out, target, buf_idx, st.fbz_mode, st.fbz_color_path,
                st.clip_lr, st.clip_tb,
                v[0].x, v[0].y, v[1].x, v[1].y, v[2].x, v[2].y,
                v[0].r, v[0].g, v[0].b);
    }
    if (gl_active && !is_init_probe) {
        if (voodoo2_gl_draw_tri(s->v2gl, &st, v, s->tmu)) {
            /* Back-buffer drawing cannot affect the displayed image
             * until swap. Avoid draining the GL queue on every refresh. */
            s->scanout_dirty |= target == 0;
            return;
        }
    }
    v2_sw_draw_tri(s, &st, v, !(gl_active && is_init_probe));
    s->scanout_dirty = true;
}

static void v2_legacy_triangle(Voodoo2State *s, bool is_float)
{
    Voodoo2Vertex v[3];
    float ax, ay, bx, by, cx, cy;
    float r0, g0, b0, a0, z0, w0, s0, t0;
    float drdx, dgdx, dbdx, dadx, dzdx, dwdx, dsdx, dtdx;
    float drdy, dgdy, dbdy, dady, dzdy, dwdy, dsdy, dtdy;

    if (is_float) {
        ax = v2_coord_f(s->regs[R_FVERTEX_AX / 4]);
        ay = v2_coord_f(s->regs[R_FVERTEX_AY / 4]);
        bx = v2_coord_f(s->regs[R_FVERTEX_BX / 4]);
        by = v2_coord_f(s->regs[R_FVERTEX_BY / 4]);
        cx = v2_coord_f(s->regs[R_FVERTEX_CX / 4]);
        cy = v2_coord_f(s->regs[R_FVERTEX_CY / 4]);
        r0 = v2_u32_to_f(s->regs[R_FSTART_R / 4]);
        g0 = v2_u32_to_f(s->regs[R_FSTART_G / 4]);
        b0 = v2_u32_to_f(s->regs[R_FSTART_B / 4]);
        z0 = v2_u32_to_f(s->regs[R_FSTART_Z / 4]);
        a0 = v2_u32_to_f(s->regs[R_FSTART_A / 4]);
        s0 = v2_u32_to_f(s->regs[R_FSTART_S / 4]);
        t0 = v2_u32_to_f(s->regs[R_FSTART_T / 4]);
        w0 = v2_u32_to_f(s->regs[R_FSTART_W / 4]);
        drdx = v2_u32_to_f(s->regs[0x0c0 / 4]);
        dgdx = v2_u32_to_f(s->regs[0x0c4 / 4]);
        dbdx = v2_u32_to_f(s->regs[0x0c8 / 4]);
        dzdx = v2_u32_to_f(s->regs[0x0cc / 4]);
        dadx = v2_u32_to_f(s->regs[0x0d0 / 4]);
        dsdx = v2_u32_to_f(s->regs[0x0d4 / 4]);
        dtdx = v2_u32_to_f(s->regs[0x0d8 / 4]);
        dwdx = v2_u32_to_f(s->regs[0x0dc / 4]);
        drdy = v2_u32_to_f(s->regs[0x0e0 / 4]);
        dgdy = v2_u32_to_f(s->regs[0x0e4 / 4]);
        dbdy = v2_u32_to_f(s->regs[0x0e8 / 4]);
        dzdy = v2_u32_to_f(s->regs[0x0ec / 4]);
        dady = v2_u32_to_f(s->regs[0x0f0 / 4]);
        dsdy = v2_u32_to_f(s->regs[0x0f4 / 4]);
        dtdy = v2_u32_to_f(s->regs[0x0f8 / 4]);
        dwdy = v2_u32_to_f(s->regs[0x0fc / 4]);
    } else {
        ax = v2_f12_4(s->regs[R_VERTEX_AX / 4]);
        ay = v2_f12_4(s->regs[R_VERTEX_AY / 4]);
        bx = v2_f12_4(s->regs[R_VERTEX_BX / 4]);
        by = v2_f12_4(s->regs[R_VERTEX_BY / 4]);
        cx = v2_f12_4(s->regs[R_VERTEX_CX / 4]);
        cy = v2_f12_4(s->regs[R_VERTEX_CY / 4]);
        r0 = v2_f12_12(s->regs[R_START_R / 4]);
        g0 = v2_f12_12(s->regs[R_START_G / 4]);
        b0 = v2_f12_12(s->regs[R_START_B / 4]);
        z0 = v2_f12_12(s->regs[R_START_Z / 4]);
        a0 = v2_f12_12(s->regs[R_START_A / 4]);
        s0 = v2_f14_18(s->regs[R_START_S / 4]);
        t0 = v2_f14_18(s->regs[R_START_T / 4]);
        w0 = v2_f2_30(s->regs[R_START_W / 4]);
        drdx = v2_f12_12(s->regs[R_DRDX / 4]);
        dgdx = v2_f12_12(s->regs[R_DGDX / 4]);
        dbdx = v2_f12_12(s->regs[R_DBDX / 4]);
        dzdx = v2_f12_12(s->regs[R_DZDX / 4]);
        dadx = v2_f12_12(s->regs[R_DADX / 4]);
        dsdx = v2_f14_18(s->regs[R_DSDX / 4]);
        dtdx = v2_f14_18(s->regs[R_DTDX / 4]);
        dwdx = v2_f2_30(s->regs[R_DWDX / 4]);
        drdy = v2_f12_12(s->regs[R_DRDY / 4]);
        dgdy = v2_f12_12(s->regs[R_DGDY / 4]);
        dbdy = v2_f12_12(s->regs[R_DBDY / 4]);
        dzdy = v2_f12_12(s->regs[R_DZDY / 4]);
        dady = v2_f12_12(s->regs[R_DADY / 4]);
        dsdy = v2_f14_18(s->regs[R_DSDY / 4]);
        dtdy = v2_f14_18(s->regs[R_DTDY / 4]);
        dwdy = v2_f2_30(s->regs[R_DWDY / 4]);
    }
    if (fabsf(w0) < 1e-9f) {
        w0 = 1.0f;
    }

    float coords[3][2] = { { ax, ay }, { bx, by }, { cx, cy } };
    for (int i = 0; i < 3; i++) {
        float dx = coords[i][0] - ax;
        float dy = coords[i][1] - ay;
        v[i].x = coords[i][0];
        v[i].y = coords[i][1];
        v[i].r = r0 + dx * drdx + dy * drdy;
        v[i].g = g0 + dx * dgdx + dy * dgdy;
        v[i].b = b0 + dx * dbdx + dy * dbdy;
        v[i].a = a0 + dx * dadx + dy * dady;
        v[i].z = z0 + dx * dzdx + dy * dzdy;
        v[i].w = w0 + dx * dwdx + dy * dwdy;
        v[i].s0 = s0 + dx * dsdx + dy * dsdy;
        v[i].t0 = t0 + dx * dtdx + dy * dtdy;
        v[i].w0 = v[i].w;
        v[i].s1 = v[i].s0;
        v[i].t1 = v[i].t0;
        v[i].w1 = v[i].w;
    }
    v2_submit_tri(s, v);
}

static void v2_setup_push_vertex(Voodoo2State *s, bool draw)
{
    Voodoo2Vertex cur = s->setup_cur;

    if (fabsf(cur.w) < 1e-9f) {
        cur.w = 1.0f;
    }
    if (fabsf(cur.w0) < 1e-9f) {
        cur.w0 = cur.w;
    }
    if (fabsf(cur.w1) < 1e-9f) {
        cur.w1 = cur.w0;
    }

    if (s->setup_count < 3) {
        s->setup_v[s->setup_count++] = cur;
        if (s->setup_count == 3 && draw) {
            v2_submit_tri(s, s->setup_v);
        }
        return;
    }

    if (s->setup_strip) {
        /* Triangle fan / strip depending on sSetupMode bit 16 */
        if (s->setup_mode & (1u << 16)) {
            s->setup_v[1] = s->setup_v[2];
            s->setup_v[2] = cur;
        } else {
            s->setup_v[0] = s->setup_v[1];
            s->setup_v[1] = s->setup_v[2];
            s->setup_v[2] = cur;
        }
    } else {
        s->setup_v[0] = cur;
        s->setup_count = 1;
        return;
    }
    if (draw) {
        v2_submit_tri(s, s->setup_v);
    }
}

static void v2_fastfill(Voodoo2State *s)
{
    Voodoo2DrawState st = v2_capture_state(s);

    if (voodoo2_gl_active(s->v2gl)) {
        voodoo2_gl_fastfill(s->v2gl, &st);
        s->scanout_dirty |= ((st.fbz_mode >> 14) & 3) == 0 &&
                            (st.fbz_mode & (1u << 9));
        return;
    }
    if (!st.width || !st.height) {
        return;
    }
    uint32_t target = (st.fbz_mode >> 14) & 3u;
    uint32_t c_off = (target == 0) ? st.front_offset : st.back_offset;
    uint32_t z_off = st.aux_offset;
    uint16_t *cbuf = (uint16_t *)(s->fbi_ram + c_off);
    uint16_t *zbuf = (uint16_t *)(s->fbi_ram + z_off);
    uint16_t col = rgba_to_rgb565((st.color1 >> 16) & 0xff,
                                  (st.color1 >> 8) & 0xff,
                                  st.color1 & 0xff);
    uint16_t zval = st.za_color & 0xffff;
    int x0 = 0, x1 = st.width, y0 = 0, y1 = st.height;
    uint32_t stride_px = st.stride / 2;

    if (st.fbz_mode & 1) {
        x0 = MAX(x0, (int)((st.clip_lr >> 16) & 0x3ff));
        x1 = MIN(x1, (int)(st.clip_lr & 0x3ff));
        y0 = MAX(y0, (int)((st.clip_tb >> 16) & 0x3ff));
        y1 = MIN(y1, (int)(st.clip_tb & 0x3ff));
    }
    for (int y = y0; y < y1; y++) {
        for (int x = x0; x < x1; x++) {
            uint32_t idx = (uint32_t)y * stride_px + (uint32_t)x;
            if ((st.fbz_mode & (1u << 9)) &&
                (uint64_t)(c_off + idx * 2 + 2) <= VOODOO2_FBI_RAM_SIZE) {
                cbuf[idx] = col;
            }
            if ((st.fbz_mode & (1u << 10)) &&
                (uint64_t)(z_off + idx * 2 + 2) <= VOODOO2_FBI_RAM_SIZE) {
                zbuf[idx] = zval;
            }
        }
    }
    s->scanout_dirty = true;
}

/* Only the GL thread writes the staging buffer. The main loop publishes
 * it under the BQL. Never hold a DisplaySurface across the transfer. */
static void v2_present(Voodoo2State *s, DisplaySurface *surface)
{
    uint32_t *dst = (uint32_t *)surface_data(surface);
    uint32_t stride = surface_stride(surface) / 4;

    for (uint16_t y = 0; y < s->height; y++) {
        memcpy(dst + (size_t)y * stride,
               s->gl_scanout_buf + (size_t)y * s->width,
               (size_t)s->width * 4);
    }
    dpy_gfx_update(s->con, 0, 0, s->width, s->height);
}

static bool v2_surface_matches(Voodoo2State *s, DisplaySurface *surface)
{
    return surface && surface_width(surface) == s->width &&
           surface_height(surface) == s->height &&
           surface_bits_per_pixel(surface) == 32;
}

/* At most one swap in flight. The worker schedules the callback before
 * signalling completion so a synchronous drain can safely cancel it. */
static void v2_finish_frame(void *opaque)
{
    Voodoo2State *s = opaque;
    DisplaySurface *surface;

    if (!s->frame_pending) {
        return;
    }
    qemu_event_wait(&s->frame_done);
    qemu_bh_cancel(s->frame_bh);
    s->frame_pending = false;
    surface = qemu_console_surface(s->con);
    if (v2_surface_matches(s, surface)) {
        v2_present(s, surface);
    } else {
        s->scanout_dirty = true;
    }
}

static void v2_swapbuffer(Voodoo2State *s)
{
    v2_finish_frame(s);
    v2_flush_lfb_gl(s, s->back_buf);
    uint32_t tmp = s->front_buf;
    s->front_buf = s->back_buf;
    s->back_buf = tmp;
    s->swaps++;
    if (unlikely(s->trace) && (s->swaps <= 3 || (s->swaps % 20) == 0 || s->swaps >= 95)) {
        fprintf(stderr, "voodoo2: swap #%" PRIu64 " front=%u pass=%d w=%u h=%u\n",
                s->swaps, s->front_buf, s->passthrough_active, s->width, s->height);
    }
    if (voodoo2_gl_active(s->v2gl)) {
        voodoo2_gl_swap(s->v2gl, s->width, s->height);
    }
    s->scanout_dirty = true;
    if (s->passthrough_active && s->con) {
        if (s->frame_bh && (size_t)s->width * s->height <= s->gl_scanout_cap &&
            v2_surface_matches(s, qemu_console_surface(s->con))) {
            qemu_event_reset(&s->frame_done);
            s->frame_pending = voodoo2_gl_read_front(s->v2gl, s->gl_scanout_buf,
                                                     s->width, s->height,
                                                     s->frame_bh, &s->frame_done);
            if (s->frame_pending) {
                s->scanout_dirty = false;
                return;
            }
        }
        graphic_hw_update(s->con);
    }
}

/* Display / VGA Passthrough Mux */
static void v2_gfx_update(void *opaque)
{
    Voodoo2State *s = opaque;
    QemuConsole *con = s->con;
    DisplaySurface *surface;
    uint32_t *dst;
    uint16_t w = s->width;
    uint16_t h = s->height;
    size_t npix;

    if (unlikely(s->trace)) {
        fprintf(stderr, "voodoo2: gfx_update pass=%d dirty=%d w=%u h=%u front=%u\n",
                s->passthrough_active, s->scanout_dirty, w, h, s->front_buf);
    }
    if (!con || !s->passthrough_active || !w || !h) {
        return;
    }

    surface = qemu_console_surface(con);
    if (!v2_surface_matches(s, surface)) {
        v2_finish_frame(s);
        surface = qemu_create_displaysurface(w, h);
        dpy_gfx_replace_surface(con, surface);
        s->scanout_dirty = true;
    }
    if (!s->scanout_dirty) {
        return;
    }
    v2_finish_frame(s);
    s->scanout_dirty = false;
    v2_flush_lfb_gl(s, s->front_buf);

    npix = (size_t)w * h;
    if (npix > s->gl_scanout_cap) {
        g_free(s->gl_scanout_buf);
        s->gl_scanout_buf = g_new(uint32_t, npix);
        s->gl_scanout_cap = npix;
    }

    dst = (uint32_t *)surface_data(surface);
    if (voodoo2_gl_active(s->v2gl) &&
        voodoo2_gl_read_front(s->v2gl, s->gl_scanout_buf, w, h, NULL, NULL)) {
        v2_present(s, surface);
        return;
    } else {
        uint32_t f_off = s->buf_offsets[s->front_buf];
        uint16_t *src = (uint16_t *)(s->fbi_ram + f_off);
        uint32_t s_px = s->row_stride / 2;
        uint32_t d_px = surface_stride(surface) / 4;
        for (uint16_t y = 0; y < h; y++) {
            for (uint16_t x = 0; x < w; x++) {
                uint32_t off = f_off + ((uint32_t)y * s_px + x) * 2;
                uint16_t p = (off + 2 <= VOODOO2_FBI_RAM_SIZE) ?
                             src[(uint32_t)y * s_px + x] : 0;
                uint32_t r = ((p >> 11) & 0x1f) * 255 / 31;
                uint32_t g = ((p >> 5) & 0x3f) * 255 / 63;
                uint32_t b = (p & 0x1f) * 255 / 31;
                dst[(size_t)y * d_px + x] = 0xff000000u | (r << 16) | (g << 8) | b;
            }
        }
    }
    dpy_gfx_update(con, 0, 0, w, h);
}

static void v2_gfx_invalidate(void *opaque)
{
    Voodoo2State *s = opaque;
    s->scanout_dirty = true;
}

static const GraphicHwOps voodoo2_hw_ops = {
    .invalidate = v2_gfx_invalidate,
    .gfx_update = v2_gfx_update,
};

static void v2_update_passthrough(Voodoo2State *s)
{
    bool active = (s->fbi_init0 & 1u) != 0 && s->width > 0 && s->height > 0;

    if (unlikely(s->trace)) {
        fprintf(stderr, "voodoo2: update_passthrough active=%d (was %d) fbi0=0x%08x w=%u h=%u con=%p\n",
                active, s->passthrough_active, s->fbi_init0, s->width, s->height, (void *)s->con);
    }
    if (active == s->passthrough_active) {
        return;
    }
    if (!s->con) {
        s->con = qemu_console_lookup_by_index(0);
        if (!s->con) {
            s->own_con = graphic_console_init(DEVICE(s), 0, &voodoo2_hw_ops, s);
            s->con = s->own_con;
        }
    }
    v2_finish_frame(s);
    s->passthrough_active = active;
    if (s->con != s->own_con) {
        qemu_console_set_passthrough(s->con, active ? &voodoo2_hw_ops : NULL,
                                     active ? s : NULL);
    }
    if (active) {
        s->scanout_dirty = true;
        voodoo2_gl_configure(s->v2gl, s->width, s->height);
        graphic_hw_update(s->con);
    } else if (s->con) {
        graphic_hw_invalidate(s->con);
        graphic_hw_update(s->con);
    }
}

static void v2_update_dimensions(Voodoo2State *s)
{
    uint32_t dims = s->regs[R_VIDEO_DIMS / 4];
    uint16_t w = (dims & 0xfffu);
    uint16_t h = (dims >> 16) & 0xfffu;

    /* Real SST-2 hardware programs xScreen = width - 1 (e.g. 639 for 640). */
    if (w & 1u) {
        w++;
    }

    if (w >= 64 && w <= 1600 && h >= 64 && h <= 1200) {
        v2_finish_frame(s);
        s->width = w;
        s->height = h;
        s->row_stride = (uint32_t)w * 2;
        uint32_t frame_bytes = (uint32_t)s->row_stride * h;
        s->buf_offsets[0] = 0;
        s->buf_offsets[1] = MIN(frame_bytes, VOODOO2_FBI_RAM_SIZE / 2);
        s->buf_offsets[2] = MIN(frame_bytes * 2, VOODOO2_FBI_RAM_SIZE - frame_bytes);
        voodoo2_gl_configure(s->v2gl, w, h);
    }
}

static void v2_blt_cmd(Voodoo2State *s, uint32_t val)
{
    uint32_t col16 = s->regs[R_BLT_COLOR / 4] & 0xffffu;
    uint32_t dst_base = s->regs[R_BLT_DST_BASE / 4] & 0x3ffffcu;
    uint32_t dst_xy = s->regs[R_BLT_DST_XY / 4];
    uint32_t blt_sz = s->regs[R_BLT_SIZE / 4];
    uint32_t w_px = (blt_sz & 0xfffu) + 1u;
    uint32_t h_rows = ((blt_sz >> 16) & 0xfffu) + 1u;

    if (unlikely(s->trace)) {
        fprintf(stderr, "voodoo2: blt col=0x%04x base=0x%06x xy=0x%08x w=%u h=%u val=0x%08x\n",
                col16, dst_base, dst_xy, w_px, h_rows, val);
    }
    if (!(val & 0x80000000u) || (val & 7u) != 3u) {
        return;
    }

    if (w_px == 512u) {
        /* Glide 2D BLT buffer clear: 4 KiB tile-span rows in FBI RAM */
        uint32_t start_off = dst_base + ((dst_xy >> 16) & 0xfffu) * 4096u;
        uint32_t len_bytes = h_rows * 4096u;
        for (uint32_t off = start_off;
             off + 2u <= start_off + len_bytes && off + 2u <= VOODOO2_FBI_RAM_SIZE;
             off += 2u) {
            s->fbi_ram[off] = col16 & 0xffu;
            s->fbi_ram[off + 1u] = (col16 >> 8) & 0xffu;
        }
        if (voodoo2_gl_active(s->v2gl)) {
            Voodoo2DrawState st = v2_capture_state(s);
            uint32_t target_fbm = 0;
            uint32_t rgb = rgb565_to_rgba8888((uint16_t)col16);
            st.color1 = ((rgb & 0xffu) << 16) | (rgb & 0xff00u) | ((rgb >> 16) & 0xffu);
            st.za_color = col16;
            if (s->buf_offsets[2] && start_off >= s->buf_offsets[2]) {
                st.fbz_mode = (1u << 10); /* aux / depth buffer */
            } else {
                uint32_t phys = (s->buf_offsets[1] && start_off >= s->buf_offsets[1]) ? 1u : 0u;
                target_fbm = (phys == s->front_buf) ? 0u : 1u;
                st.fbz_mode = (1u << 9) | (target_fbm << 14);
            }
            voodoo2_gl_fastfill(s->v2gl, &st);
            s->scanout_dirty |= !target_fbm && (st.fbz_mode & (1u << 9));
        } else {
            s->scanout_dirty = true;
        }
    } else if (s->width && s->height) {
        uint32_t dx0 = dst_xy & 0xfffu;
        uint32_t dy0 = (dst_xy >> 16) & 0xfffu;
        for (uint32_t row = 0; row < h_rows && (dy0 + row) < s->height; row++) {
            for (uint32_t col = 0; col < w_px && (dx0 + col) < s->width; col++) {
                uint32_t off = dst_base + (dy0 + row) * s->row_stride + (dx0 + col) * 2u;
                if (off + 2u <= VOODOO2_FBI_RAM_SIZE) {
                    s->fbi_ram[off] = col16 & 0xffu;
                    s->fbi_ram[off + 1u] = (col16 >> 8) & 0xffu;
                }
            }
        }
        if (s->buf_offsets[1] && dst_base >= s->buf_offsets[1] &&
            (!s->buf_offsets[2] || dst_base < s->buf_offsets[2])) {
            s->lfb_dirty[1] = true;
        } else if (dst_base < s->buf_offsets[1]) {
            s->lfb_dirty[0] = true;
        }
        s->scanout_dirty = true;
    }
}

/*
 * Experimental transport for KVM. A single ordered producer stores dwords in
 * a write-only BAR aperture, publishes complete packets before STATUS and
 * uses the local JMP packet to wrap. Register and framebuffer accesses
 * drain synchronously. This cannot emulate arbitrary out-of-order PCI
 * writes, subword accesses or reads of the RAM aperture.
 */
#define V2_FIFO_BYTES 0x200000u
#define V2_FIFO_EMPTY 0x7f91fdbfu  /* reserved header type 7 */

static void v2_fifo_drain(Voodoo2State *s, bool publish);

static void v2_fifo_disable(Voodoo2State *s)
{
    if (s->fifo_limit) {
        s->fifo_limit = 0;
        memory_region_set_enabled(&s->fifo_window, false);
    }
}

static void v2_fifo_mode(Voodoo2State *s, uint32_t init)
{
    unsigned first = s->cmdfifo_base & 0x3ff;
    unsigned last = (s->cmdfifo_base >> 16) & 0x3ff;
    unsigned bytes;

    /*
     * Glide's direct LFB lock toggles only bit 9 while leaving the FIFO
     * running. Keep its place across a matching unlock at an idle boundary.
     * Suspend the mapping so any command access during the lock reaches
     * v2_cmd_read/write and cancels the pending resume.
     */
    if (s->fifo_limit && (init ^ s->fbi_init7) == 0x200u &&
        (init & 0x500u) == 0x100u && !s->fifo_draining &&
        s->fifo_cursor < s->fifo_limit &&
        s->cmdfifo_rdptr == s->cmdfifo_start + 4u * s->fifo_cursor &&
        !s->cmdfifo_depth && !s->cmdfifo_holes && !s->cmdfifo_wpos &&
        !s->cmdfifo_pkt5_rem &&
        qatomic_read(&s->fifo_words[s->fifo_cursor]) == V2_FIFO_EMPTY) {
        memory_region_set_enabled(&s->fifo_window, !!(init & 0x200u));
        return;
    }
    if (s->fifo_limit && !(s->fbi_init7 & 0x200u)) {
        v2_fifo_disable(s);
        return;
    }
    /*
     * Only enter on an off-to-on transition with a fresh offscreen FIFO.
     * Bumped depth and nonstandard initial pointers retain MMIO.
     */
    if (!s->fifo_words || (init & 0x700u) != 0x300u) {
        v2_fifo_disable(s);
        return;
    }
    if ((s->fbi_init7 & 0x100u) || s->fifo_draining || last < first ||
        !s->cmdfifo_base || s->cmdfifo_rdptr != s->cmdfifo_start ||
        s->cmdfifo_start != first * 4096u || s->cmdfifo_depth ||
        s->cmdfifo_holes || s->cmdfifo_wpos || s->cmdfifo_pkt5_rem) {
        return;
    }
    bytes = (last - first + 1) * 4096u;
    if (bytes > V2_FIFO_BYTES) {
        return;
    }
    s->fifo_limit = bytes / 4;
    s->fifo_cursor = 0;
    for (unsigned i = 0; i < s->fifo_limit; i++) {
        s->fifo_words[i] = V2_FIFO_EMPTY;
    }
    memory_region_set_size(&s->fifo_window, bytes);
    memory_region_set_enabled(&s->fifo_window, true);
    info_report("voodoo2: ordered FIFO enabled, %u bytes", bytes);
}

static void v2_reg_write(Voodoo2State *s, hwaddr addr, uint32_t val,
                         uint32_t chipmask)
{
    uint32_t reg = addr & 0x3fc;
    bool to_fbi = (chipmask == 0) || (chipmask & 1);
    bool to_tmu0 = (chipmask == 0) || (chipmask & 2);
    bool to_tmu1 = (chipmask == 0) || (chipmask & 4);

    if (s->fifo_limit && reg >= R_CMDFIFO_BASE && reg <= R_CMDFIFO_HOLES) {
        /* The driver is changing FIFO state. Keep MMIO until re-enabled. */
        v2_fifo_disable(s);
    }
    if (reg >= 0x300) {
        uint32_t tidx = (reg - 0x300) / 4;
        if (to_tmu0 && tidx < ARRAY_SIZE(s->tmu[0].regs)) {
            s->tmu[0].regs[tidx] = val;
        }
        if (to_tmu1 && tidx < ARRAY_SIZE(s->tmu[1].regs)) {
            s->tmu[1].regs[tidx] = val;
        }
        if (reg >= R_NCC_TABLE0 && reg < R_NCC_TABLE0 + 0x30) {
            uint32_t idx = (reg - R_NCC_TABLE0) / 4;
            if (idx >= 4u && (val & 0x80000000u)) {
                uint32_t pidx = ((val >> 23) & 0xfeu) | (idx & 1u);
                uint32_t rgba = 0xff000000u | ((val & 0xffu) << 16) |
                                (val & 0xff00u) | ((val >> 16) & 0xffu);
                if (to_tmu0) {
                    s->tmu[0].palette[pidx] = rgba;
                    s->tmu[0].tex_dirty = true;
                }
                if (to_tmu1) {
                    s->tmu[1].palette[pidx] = rgba;
                    s->tmu[1].tex_dirty = true;
                }
            } else {
                if (to_tmu0) {
                    s->tmu[0].ncc_table[0][idx] = val;
                    s->tmu[0].tex_dirty = true;
                }
                if (to_tmu1) {
                    s->tmu[1].ncc_table[0][idx] = val;
                    s->tmu[1].tex_dirty = true;
                }
            }
        } else if (reg >= R_NCC_TABLE1 && reg < R_NCC_TABLE1 + 0x30) {
            uint32_t idx = (reg - R_NCC_TABLE1) / 4;
            if (to_tmu0) {
                s->tmu[0].ncc_table[1][idx] = val;
                s->tmu[0].tex_dirty = true;
            }
            if (to_tmu1) {
                s->tmu[1].ncc_table[1][idx] = val;
                s->tmu[1].tex_dirty = true;
            }
        }
        return;
    }

    if (!to_fbi) {
        return;
    }

    s->regs[reg / 4] = val;

    if (reg >= R_FOG_TABLE_BASE && reg < R_FOG_TABLE_BASE + 0x80) {
        uint32_t i = ((reg - R_FOG_TABLE_BASE) / 4) * 2;
        if (i + 1 < 64) {
            s->fog_delta[i] = val & 0xffu;
            s->fog_table[i] = (val >> 8) & 0xffu;
            s->fog_delta[i + 1] = (val >> 16) & 0xffu;
            s->fog_table[i + 1] = (val >> 24) & 0xffu;
            if (unlikely(s->trace_regs) && s->trace_regs_budget > 0 && i < 8) {
                s->trace_regs_budget--;
                fprintf(stderr, "v2reg fogTable[%u]=0x%08x\n", i, val);
            }
        }
        return;
    }

    switch (reg) {
    case R_TRIANGLE_CMD:
        v2_legacy_triangle(s, false);
        break;
    case R_FTRIANGLE_CMD:
        v2_legacy_triangle(s, true);
        break;
    case R_NOP_CMD:
        if (val & 1) {
            s->pixels_in = s->chroma_fail = s->zfunc_fail = 0;
            s->afunc_fail = s->pixels_out = 0;
        }
        break;
    case R_FASTFILL_CMD:
        v2_fastfill(s);
        break;
    case R_SWAPBUFFER_CMD:
        v2_swapbuffer(s);
        break;
    case R_FBI_INIT4:
        s->fbi_init4 = val;
        break;
    case R_VIDEO_DIMS:
        if (unlikely(s->trace)) {
            fprintf(stderr, "voodoo2: reg VIDEO_DIMS=0x%08x\n", val);
        }
        v2_update_dimensions(s);
        v2_update_passthrough(s);
        break;
    case R_FBI_INIT0:
        if (unlikely(s->trace)) {
            fprintf(stderr, "voodoo2: reg FBI_INIT0=0x%08x (chip=%u)\n",
                    val, chipmask);
        }
        s->fbi_init0 = val;
        if (!(val & 1u)) {
            /* Returning to VGA passthrough marks pre-mode-set calibration ready
             * for a subsequent Glide application in the same VM session. */
            s->regs[R_VIDEO_DIMS / 4] = 0;
        }
        if (val & 2) {
            s->pixels_in = s->pixels_out = s->triangles_out = 0;
        }
        v2_update_passthrough(s);
        break;
    case R_FBI_INIT1:
        if (unlikely(s->trace)) {
            fprintf(stderr, "voodoo2: reg FBI_INIT1=0x%08x\n", val);
        }
        s->fbi_init1 = val;
        break;
    case R_FBI_INIT2:
        if (unlikely(s->trace)) {
            fprintf(stderr, "voodoo2: reg FBI_INIT2=0x%08x\n", val);
        }
        s->fbi_init2 = val;
        break;
    case R_FBI_INIT3:
        s->fbi_init3 = val;
        break;
    case R_DAC_DATA: {
        uint8_t dreg = (val >> 8) & 7u;
        if (val & 0x800u) {
            /* ICS5342 GENDAC readback (latched into dac_read_val for 0x218) */
            if (dreg == 5) {
                switch (s->dac_reg[7]) {
                case 0x0b:
                    s->dac_read_val = 0x79;
                    break;
                case 0x01:
                    s->dac_read_val = 0x55;
                    break;
                case 0x07:
                    s->dac_read_val = 0x71;
                    break;
                default:
                    s->dac_read_val = s->dac_pll[s->dac_reg[7] & 0x1fu];
                    break;
                }
            } else {
                s->dac_read_val = s->dac_reg[dreg];
            }
        } else {
            s->dac_reg[dreg] = (uint8_t)(val & 0xffu);
            if (dreg == 5) {
                s->dac_pll[s->dac_reg[4] & 0x1fu] = (uint8_t)(val & 0xffu);
            }
        }
        break;
    }
    case R_FBI_INIT5:
        s->fbi_init5 = val;
        break;
    case R_FBI_INIT6:
        s->fbi_init6 = val;
        break;
    case R_FBI_INIT7:
        v2_fifo_mode(s, val);
        s->fbi_init7 = val;
        break;
    case R_CMDFIFO_BASE:
        s->cmdfifo_base = val;
        break;
    case R_CMDFIFO_BUMP:
        s->cmdfifo_bump = val;
        break;
    case R_CMDFIFO_RD_L:
        /*
         * Reprogramming a disabled FIFO starts a new stream. An incomplete
         * packet left on the MMIO path must not consume its first words or
         * prevent the ordered aperture from being armed again.
         */
        if (!(s->fbi_init7 & 0x100u)) {
            s->cmdfifo_wpos = 0;
            s->cmdfifo_pkt5_rem = 0;
        }
        s->cmdfifo_rdptr = val;
        s->cmdfifo_start = val;
        break;
    case R_CMDFIFO_AMIN:
        s->cmdfifo_amin = val;
        break;
    case R_CMDFIFO_AMAX:
        s->cmdfifo_amax = val;
        break;
    case R_CMDFIFO_DEPTH:
        s->cmdfifo_depth = val;
        break;
    case R_CMDFIFO_HOLES:
        s->cmdfifo_holes = val;
        break;
    case R_S_SETUP_MODE:
        s->setup_mode = val;
        s->setup_count = 0;
        break;
    case R_S_VX:
        s->setup_cur.x = v2_coord_f(val);
        break;
    case R_S_VY:
        s->setup_cur.y = v2_coord_f(val);
        break;
    case R_S_ARGB:
        s->setup_cur.b = (float)(val & 0xff);
        s->setup_cur.g = (float)((val >> 8) & 0xff);
        s->setup_cur.r = (float)((val >> 16) & 0xff);
        s->setup_cur.a = (float)((val >> 24) & 0xff);
        break;
    case R_S_RED:
        s->setup_cur.r = v2_u32_to_f(val);
        break;
    case R_S_GREEN:
        s->setup_cur.g = v2_u32_to_f(val);
        break;
    case R_S_BLUE:
        s->setup_cur.b = v2_u32_to_f(val);
        break;
    case R_S_ALPHA:
        s->setup_cur.a = v2_u32_to_f(val);
        break;
    case R_S_VZ:
        s->setup_cur.z = v2_u32_to_f(val);
        break;
    case R_S_WB:
        s->setup_cur.w = v2_u32_to_f(val);
        break;
    case R_S_WTMU0:
        s->setup_cur.w0 = v2_u32_to_f(val);
        break;
    case R_S_SW0:
        s->setup_cur.s0 = v2_u32_to_f(val);
        break;
    case R_S_TW0:
        s->setup_cur.t0 = v2_u32_to_f(val);
        break;
    case R_S_WTMU1:
        s->setup_cur.w1 = v2_u32_to_f(val);
        break;
    case R_S_SW1:
        s->setup_cur.s1 = v2_u32_to_f(val);
        break;
    case R_S_TW1:
        s->setup_cur.t1 = v2_u32_to_f(val);
        break;
    case R_S_BEGIN_TRI_HW:
        s->setup_count = 0;
        s->setup_strip = true;
        v2_setup_push_vertex(s, false);
        break;
    case R_S_DRAW_TRI_HW:
        s->setup_strip = (val == 0);
        v2_setup_push_vertex(s, true);
        break;
    case R_S_BEGIN_TRI:
        if (!(s->fbi_init7 & 0x100u)) {
            s->setup_count = 0;
            s->setup_strip = true;
            v2_setup_push_vertex(s, false);
        }
        break;
    case R_S_DRAW_TRI:
        if (!(s->fbi_init7 & 0x100u)) {
            s->setup_strip = (val == 0);
            v2_setup_push_vertex(s, true);
        }
        break;
    case R_BLT_CMD:
        v2_blt_cmd(s, val);
        break;
    default:
        break;
    }
}

static uint32_t v2_reg_read(Voodoo2State *s, hwaddr addr)
{
    uint32_t reg = addr & 0x3fc;

    switch (reg) {
    case R_STATUS: {
        int64_t elapsed_us = (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) -
                              s->start_ns) / 1000;
        int64_t frame_us = elapsed_us % 16667;
        bool vretrace = frame_us < 1500;
        uint32_t st = 0x000ff03f; /* PCI FIFO + mem FIFO free */
        if (vretrace) {
            st |= (1u << 6);
        }
        st |= (s->front_buf & 3u) << 10;
        return st;
    }
    case R_VRETRACE: {
        int64_t elapsed_us = (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) -
                              s->start_ns) / 1000;
        int64_t frame_us = elapsed_us % 16667;
        return (uint32_t)((frame_us * 525) / 16667) & 0xfffu;
    }
    case R_HV_RETRACE: {
        int64_t elapsed_us = (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) -
                              s->start_ns) / 1000;
        int64_t frame_us = elapsed_us % 16667;
        uint32_t vline = (uint32_t)((frame_us * 525) / 16667) & 0xfffu;
        uint32_t hpos = (uint32_t)((elapsed_us * 800 / 31) % 800) & 0x7ffu;
        return (vline << 16) | hpos;
    }
    case R_FBI_PIXELS_IN:
        return (uint32_t)s->pixels_in;
    case R_FBI_CHROMA_FAIL:
        return (uint32_t)s->chroma_fail;
    case R_FBI_ZFUNC_FAIL:
        return (uint32_t)s->zfunc_fail;
    case R_FBI_AFUNC_FAIL:
        return (uint32_t)s->afunc_fail;
    case R_FBI_PIXELS_OUT:
        return (uint32_t)s->pixels_out;
    case R_FBI_INIT0:
        return s->fbi_init0;
    case R_FBI_INIT1:
        return s->fbi_init1;
    case R_FBI_INIT2:
        if (s->pci_init_enable & 0x04u) {
            return s->dac_read_val;
        }
        return s->fbi_init2;
    case R_FBI_INIT3:
        return s->fbi_init3;
    case R_FBI_INIT4:
        return s->fbi_init4;
    case R_FBI_INIT5:
        return s->fbi_init5;
    case R_FBI_INIT6:
        return s->fbi_init6;
    case R_FBI_INIT7:
        return s->fbi_init7;
    case R_FBI_SWAP_HIST:
        return (uint32_t)s->swaps;
    case R_FBI_TRIS_OUT:
        return (uint32_t)s->triangles_out;
    case R_CMDFIFO_BASE:
        return s->cmdfifo_base;
    case R_CMDFIFO_BUMP:
        return s->cmdfifo_bump;
    case R_CMDFIFO_RD_L:
        return s->cmdfifo_rdptr;
    case R_CMDFIFO_AMIN:
        return s->cmdfifo_amin;
    case R_CMDFIFO_AMAX:
        return s->cmdfifo_amax;
    case R_CMDFIFO_DEPTH:
        return s->cmdfifo_depth;
    case R_CMDFIFO_HOLES:
        return s->cmdfifo_holes;
    default:
        return s->regs[reg / 4];
    }
}

static uint64_t v2_mmio_reg_read(void *opaque, hwaddr addr, unsigned size)
{
    Voodoo2State *s = opaque;

    v2_fifo_drain(s, (addr & 0x3fc) == R_STATUS);
    return v2_reg_read(s, addr);
}

static void v2_mmio_reg_write(void *opaque, hwaddr addr, uint64_t val,
                              unsigned size)
{
    Voodoo2State *s = opaque;

    uint32_t reg = addr & 0x3fc;
    uint32_t chipmask = (addr >> 10) & 0xfu;

    v2_fifo_drain(s, false);
    /* When CMDFIFO is enabled (fbiInit7 bit 8), direct BAR0 writes to the legacy
     * 3D/FIFO register window (< 0x1e0) are ignored; Glide2x writes 0x128 both
     * directly and via PKT1 in CMDFIFO, which otherwise double-swaps every frame. */
    if ((s->fbi_init7 & 0x100u) && reg >= 0x008u && reg < 0x1e0u) {
        return;
    }
    v2_reg_write(s, addr, (uint32_t)val, chipmask);
}

static const MemoryRegionOps v2_reg_ops = {
    .read = v2_mmio_reg_read,
    .write = v2_mmio_reg_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

static void v2_lfb_write(void *opaque, hwaddr addr, uint64_t val, unsigned size);
static void v2_tex_write(void *opaque, hwaddr addr, uint64_t val, unsigned size);

/* CMDFIFO aperture (0x200000..0x3FFFFF): mirrors regs when CMDFIFO disabled,
 * or accepts CMDFIFO packets 0..5 when fbiInit7 bit 8 is enabled. */
static uint64_t v2_cmd_read(void *opaque, hwaddr addr, unsigned size)
{
    Voodoo2State *s = opaque;

    /* Only addresses outside the mapped ring reach these callbacks. */
    if (s->fifo_limit) {
        v2_fifo_drain(s, false);
        v2_fifo_disable(s);
    }
    return v2_reg_read(s, addr);
}

static void v2_exec_pkt3(Voodoo2State *s, uint32_t w0, uint32_t nverts,
                         uint32_t vmask)
{
    uint32_t cmd = (w0 >> 3) & 7u;
    bool is_fan = (w0 & (1u << 26)) != 0;
    bool packed_col = (w0 & (1u << 28)) != 0;
    uint32_t idx = 1;

    s->setup_mode = (w0 >> 10) & 0x3ffffu;
    if (unlikely(s->trace_regs) && s->trace_regs_budget > 0 && nverts > 0) {
        s->trace_regs_budget--;
        fprintf(stderr,
                "v2reg pkt3 w0=0x%08x cmd=%u nverts=%u vmask=0x%02x pad=%u fan=%d\n",
                w0, cmd, nverts, vmask, (w0 >> 29) & 7u, is_fan);
    }

    for (uint32_t vi = 0; vi < nverts; vi++) {
        Voodoo2Vertex v = { 0 };
        v.w = 1.0f;
        v.a = 255.0f;
        v.x = v2_coord_f(s->cmdfifo_buf[idx++]);
        v.y = v2_coord_f(s->cmdfifo_buf[idx++]);
        if (packed_col) {
            if (vmask & 0x03u) {
                uint32_t argb = s->cmdfifo_buf[idx++];
                v.b = (float)(argb & 0xffu);
                v.g = (float)((argb >> 8) & 0xffu);
                v.r = (float)((argb >> 16) & 0xffu);
                v.a = (float)((argb >> 24) & 0xffu);
            }
        } else {
            if (vmask & 0x01u) {
                v.r = v2_u32_to_f(s->cmdfifo_buf[idx++]);
                v.g = v2_u32_to_f(s->cmdfifo_buf[idx++]);
                v.b = v2_u32_to_f(s->cmdfifo_buf[idx++]);
            }
            if (vmask & 0x02u) {
                v.a = v2_u32_to_f(s->cmdfifo_buf[idx++]);
            }
        }
        if (vmask & 0x04u) {
            v.z = v2_u32_to_f(s->cmdfifo_buf[idx++]);
        }
        if (vmask & 0x08u) {
            v.w = v2_u32_to_f(s->cmdfifo_buf[idx++]);
        }
        if (fabsf(v.w) < 1e-9f) {
            v.w = 1.0f;
        }
        v.w0 = (vmask & 0x10u) ? v2_u32_to_f(s->cmdfifo_buf[idx++]) : v.w;
        if (fabsf(v.w0) < 1e-9f) {
            v.w0 = v.w;
        }
        if (vmask & 0x20u) {
            v.s0 = v2_u32_to_f(s->cmdfifo_buf[idx++]);
            v.t0 = v2_u32_to_f(s->cmdfifo_buf[idx++]);
        }
        v.w1 = (vmask & 0x40u) ? v2_u32_to_f(s->cmdfifo_buf[idx++]) : v.w0;
        if (fabsf(v.w1) < 1e-9f) {
            v.w1 = v.w0;
        }
        if (vmask & 0x80u) {
            v.s1 = v2_u32_to_f(s->cmdfifo_buf[idx++]);
            v.t1 = v2_u32_to_f(s->cmdfifo_buf[idx++]);
        }

        if ((cmd == 0 && (vi % 3) == 0) || (cmd == 1 && vi == 0)) {
            s->setup_count = 0;
        }
        if (s->setup_count < 3) {
            s->setup_v[s->setup_count++] = v;
            if (s->setup_count == 3) {
                v2_submit_tri(s, s->setup_v);
            }
        } else {
            if (is_fan) {
                s->setup_v[1] = s->setup_v[2];
                s->setup_v[2] = v;
            } else {
                s->setup_v[0] = s->setup_v[1];
                s->setup_v[1] = s->setup_v[2];
                s->setup_v[2] = v;
            }
            v2_submit_tri(s, s->setup_v);
        }
    }
}

static uint32_t v2_pkt3_words(uint32_t w0)
{
    uint32_t nverts = (w0 >> 6) & 0xfu;
    uint32_t vmask = (w0 >> 10) & 0xffu;
    uint32_t num_pad = (w0 >> 29) & 7u;
    bool packed_col = (w0 & (1u << 28)) != 0;
    uint32_t col_words = packed_col
        ? ((vmask & 0x03u) ? 1u : 0u)
        : (((vmask & 0x01u) ? 3u : 0u) + ((vmask & 0x02u) ? 1u : 0u));
    uint32_t vwords = 2u + col_words + ctpop32(vmask & 0x1cu) +
                      ((vmask & 0x20u) ? 2u : 0u) +
                      ((vmask & 0x40u) ? 1u : 0u) +
                      ((vmask & 0x80u) ? 2u : 0u);
    return 1u + nverts * vwords + num_pad;
}

static void v2_cmd_write(void *opaque, hwaddr addr, uint64_t val, unsigned size)
{
    Voodoo2State *s = opaque;

    if (s->fifo_limit && !s->fifo_draining) {
        v2_fifo_drain(s, false);
        v2_fifo_disable(s);
    }

    if (!(s->fbi_init7 & 0x100u)) {
        v2_reg_write(s, addr, (uint32_t)val, (addr >> 10) & 0xfu);
        return;
    }

    if (s->cmdfifo_pkt5_rem > 0) {
        uint32_t paddr = s->cmdfifo_pkt5_addr;
        if (s->cmdfifo_pkt5_space == 2u) {
            /* PKT5 space 2 (0x80000005): LFB writes */
            v2_lfb_write(s, paddr & 0x3ffffcu, val, 4);
        } else if (s->cmdfifo_pkt5_space == 3u) {
            /* PKT5 space 3 (0xc0000005): Texture RAM writes */
            v2_tex_write(s, paddr & 0x7ffffcu, val, 4);
        } else if (s->cmdfifo_pkt5_space == 0u) {
            uint32_t b0 = paddr & 0x1ffffffu;
            if (b0 >= 0x800000u) {
                v2_tex_write(s, b0 & 0x7ffffcu, val, 4);
            } else if (b0 >= 0x400000u) {
                v2_lfb_write(s, b0 & 0x3ffffcu, val, 4);
            } else {
                v2_reg_write(s, b0, (uint32_t)val, (b0 >> 10) & 0xfu);
            }
        }
        s->cmdfifo_pkt5_addr += 4;
        s->cmdfifo_pkt5_rem--;
        s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        return;
    }

    if (s->cmdfifo_wpos < ARRAY_SIZE(s->cmdfifo_buf)) {
        s->cmdfifo_buf[s->cmdfifo_wpos++] = (uint32_t)val;
    } else {
        s->cmdfifo_wpos = 0;
        return;
    }

    uint32_t w0 = s->cmdfifo_buf[0];
    uint32_t ptype = w0 & 7u;

    if (ptype == 0) {
        /* Packet 0: NOP (0) / JSR (1) / RET (2) / JMP local (3) */
        uint32_t op = (w0 >> 3) & 7u;
        if (op == 1 || op == 2 || op == 3) {
            uint32_t target = (w0 >> 6) << 2;
            s->cmdfifo_rdptr = MAX(target, s->cmdfifo_start);
        } else {
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        }
        s->cmdfifo_wpos = 0;
    } else if (ptype == 1) {
        uint32_t words = (w0 >> 16) & 0xffffu;
        uint32_t reg = ((w0 >> 3) & 0xffu) << 2;
        uint32_t chip = (w0 >> 11) & 0xfu;
        bool inc = (w0 & 0x8000u) != 0;
        if (1u + words > ARRAY_SIZE(s->cmdfifo_buf)) {
            s->cmdfifo_wpos = 0;
            return;
        }
        if (s->cmdfifo_wpos >= 1u + words) {
            if (unlikely(s->trace) && reg == R_FBI_INIT0) {
                fprintf(stderr, "voodoo2: PKT1 w0=0x%08x FBI_INIT0 val=0x%08x\n",
                        w0, words ? s->cmdfifo_buf[1] : 0);
            }
            for (uint32_t i = 0; i < words; i++) {
                uint32_t target = inc ? (reg + i * 4u) : reg;
                if (target < 0x400u) {
                    v2_reg_write(s, target, s->cmdfifo_buf[1 + i], chip);
                }
            }
            s->cmdfifo_wpos = 0;
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        }
    } else if (ptype == 2) {
        uint32_t mask = (w0 >> 3) & 0x1fffffffu;
        uint32_t n = ctpop32(mask);
        if (s->cmdfifo_wpos >= 1u + n) {
            uint32_t idx = 1;
            for (int b = 0; b < 29; b++) {
                if (mask & (1u << b)) {
                    v2_reg_write(s, 0x100 + b * 4, s->cmdfifo_buf[idx++], 0);
                }
            }
            s->cmdfifo_wpos = 0;
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        }
    } else if (ptype == 3) {
        uint32_t nverts = (w0 >> 6) & 0xfu;
        uint32_t vmask = (w0 >> 10) & 0xffu;
        uint32_t total_words = v2_pkt3_words(w0);
        if (total_words > ARRAY_SIZE(s->cmdfifo_buf)) {
            s->cmdfifo_wpos = 0;
            return;
        }
        if (nverts == 0 && s->cmdfifo_wpos >= total_words) {
            s->cmdfifo_wpos = 0;
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        } else if (nverts > 0 && s->cmdfifo_wpos >= total_words) {
            v2_exec_pkt3(s, w0, nverts, vmask);
            s->cmdfifo_wpos = 0;
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        }
    } else if (ptype == 4) {
        uint32_t reg = ((w0 >> 3) & 0xffu) << 2;
        uint32_t chip = (w0 >> 11) & 0xfu;
        uint32_t mask = (w0 >> 15) & 0x3fffu;
        uint32_t num_pad = (w0 >> 29) & 7u;
        uint32_t n = ctpop32(mask);
        if (1u + n + num_pad > ARRAY_SIZE(s->cmdfifo_buf)) {
            s->cmdfifo_wpos = 0;
            return;
        }
        if (s->cmdfifo_wpos >= 1u + n + num_pad) {
            uint32_t idx = 1;
            for (int b = 0; b < 14; b++) {
                if (mask & (1u << b)) {
                    uint32_t rval = s->cmdfifo_buf[idx++];
                    if (reg + b * 4u < 0x400u) {
                        v2_reg_write(s, reg + b * 4u, rval, chip);
                    }
                }
            }
            s->cmdfifo_wpos = 0;
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        }
    } else if (ptype == 5) {
        uint32_t num_words = (w0 >> 3) & 0x7ffffu;
        if (s->cmdfifo_wpos >= 2u) {
            s->cmdfifo_pkt5_space = (uint8_t)((w0 >> 30) & 3u);
            s->cmdfifo_pkt5_addr = s->cmdfifo_buf[1];
            s->cmdfifo_pkt5_rem = num_words;
            s->cmdfifo_wpos = 0;
            s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
        }
    } else {
        s->cmdfifo_wpos = 0;
        s->cmdfifo_rdptr = s->cmdfifo_start + (uint32_t)addr + 4;
    }
}

static bool v2_stages_le32(void *opaque, hwaddr addr, uint32_t value)
{
    const Voodoo2State *s = opaque;
    uint32_t header;

    if (!(s->fbi_init7 & 0x100u) || s->cmdfifo_pkt5_rem) {
        return false;
    }
    /* Only buffer data. Keep packet completion on the ordinary I/O path. */
    header = s->cmdfifo_wpos ? s->cmdfifo_buf[0] : value;
    return (header & 7u) == 3 && s->cmdfifo_wpos + 1 < v2_pkt3_words(header);
}

/*
 * Check bounds and publication before handing a packet to the parser.
 */
static unsigned v2_fifo_words(Voodoo2State *s, uint32_t h)
{
    switch (h & 7u) {
    case 0:
        if (!h || ((h & 63u) == 24u && ((h >> 6) << 2) == s->cmdfifo_start)) {
            return 1; /* NOP or JMP to base */
        }
        return 0;
    case 1:
        return (h >> 16) < ARRAY_SIZE(s->cmdfifo_buf) ? 1 + (h >> 16) : 0;
    case 2:
        return 1 + ctpop32(h >> 3);
    case 3:
        return v2_pkt3_words(h);
    case 4:
        return 1 + ctpop32((h >> 15) & 0x3fffu) + (h >> 29);
    case 5:
        return 2 + ((h >> 3) & 0x7ffffu);
    default:
        return 0;
    }
}

static void v2_fifo_drain(Voodoo2State *s, bool publish)
{
    unsigned limit = s->fifo_limit;

    if (!limit || s->fifo_draining) {
        return;
    }
    s->fifo_draining = true;
    /*
     * The producer must not overwrite unread slots. Bound malformed
     * streams even if another bus master writes concurrently.
     */
    for (unsigned budget = limit; budget && s->fifo_limit; ) {
        unsigned i = s->fifo_cursor;
        uint32_t h = qatomic_read(&s->fifo_words[i]);
        unsigned n;
        bool jump;

        if (h == V2_FIFO_EMPTY) {
            break;
        }
        n = v2_fifo_words(s, h);
        jump = (h & 63u) == 24u;
        if (!n || n > budget || n > limit - i || (!jump && n == limit - i)) {
            warn_report("voodoo2: unsupported ordered FIFO packet at %#x, "
                        "returning to MMIO", i * 4);
            v2_fifo_disable(s);
            break;
        }
        /*
         * Only headers are reserved. Any payload can equal the marker.
         * A later word or a STATUS publication resolves a matching tail.
         * A read-pointer query alone must not commit a partial packet.
         */
        if (!publish && n > 1 &&
            qatomic_read(&s->fifo_words[i + n - 1]) == V2_FIFO_EMPTY &&
            qatomic_read(&s->fifo_words[i + n]) == V2_FIFO_EMPTY) {
            break;
        }
        for (unsigned j = 0; j < n; j++) {
            uint32_t w = j ? qatomic_read(&s->fifo_words[i + j]) : h;

            qatomic_set(&s->fifo_words[i + j], V2_FIFO_EMPTY);
            v2_cmd_write(s, (i + j) * 4, w, 4);
        }
        s->fifo_cursor = jump ? 0 : i + n;
        budget -= n;
    }
    s->fifo_draining = false;
}

static const MemoryRegionOps v2_cmd_ops = {
    .stages_le32 = v2_stages_le32,
    .read = v2_cmd_read,
    .write = v2_cmd_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
    .impl = { .min_access_size = 4, .max_access_size = 4 },
};

/* Linear Frame Buffer (0x400000..0x7FFFFF): 2048-byte hardware stride */
static inline uint32_t v2_lfb_offset(const Voodoo2State *s, uint32_t buf_idx,
                                     hwaddr addr)
{
    uint32_t y = (uint32_t)addr >> 11;
    uint32_t x_byte = (uint32_t)addr & 0x7ffu;

    if (y < s->height && x_byte < s->row_stride) {
        return s->buf_offsets[buf_idx] + y * s->row_stride + x_byte;
    }
    return s->buf_offsets[buf_idx] + (uint32_t)addr;
}

static inline uint32_t v2_lfb_phys_buf(const Voodoo2State *s, uint32_t lbuf)
{
    switch (lbuf & 3u) {
    case 0: return s->front_buf;
    case 1: return s->back_buf;
    case 2: return s->aux_buf;
    default: return s->back_buf;
    }
}

static uint64_t v2_lfb_read(void *opaque, hwaddr addr, unsigned size)
{
    Voodoo2State *s = opaque;

    v2_fifo_drain(s, false);
    uint32_t lfb_mode = s->regs[R_LFB_MODE / 4];
    uint32_t buf_idx = v2_lfb_phys_buf(s, (lfb_mode >> 6) & 3u);
    uint32_t off = v2_lfb_offset(s, buf_idx, addr);
    uint64_t val = 0;

    for (unsigned i = 0; i < size && off + i < VOODOO2_FBI_RAM_SIZE; i++) {
        val |= (uint64_t)s->fbi_ram[off + i] << (i * 8);
    }
    return val;
}

static void v2_lfb_write(void *opaque, hwaddr addr, uint64_t val, unsigned size)
{
    Voodoo2State *s = opaque;

    v2_fifo_drain(s, false);
    uint32_t lfb_mode = s->regs[R_LFB_MODE / 4];
    uint32_t buf_idx = v2_lfb_phys_buf(s, (lfb_mode >> 4) & 3u);
    uint32_t off = v2_lfb_offset(s, buf_idx, addr);

    for (unsigned i = 0; i < size && off + i < VOODOO2_FBI_RAM_SIZE; i++) {
        s->fbi_ram[off + i] = (val >> (i * 8)) & 0xff;
    }
    s->lfb_dirty[buf_idx] = true;
    s->scanout_dirty |= !voodoo2_gl_active(s->v2gl) || buf_idx == s->front_buf;
}

static const MemoryRegionOps v2_lfb_ops = {
    .read = v2_lfb_read,
    .write = v2_lfb_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
    .impl = { .min_access_size = 1, .max_access_size = 4 },
};

/* Texture Memory (0x800000..0xFFFFFF) */
static uint64_t v2_tex_read(void *opaque, hwaddr addr, unsigned size)
{
    Voodoo2State *s = opaque;

    v2_fifo_drain(s, false);
    uint32_t tmu_idx = (addr >> 21) & 3u;
    uint32_t off = (uint32_t)(addr & (VOODOO2_TMU_RAM_SIZE - 1));
    uint64_t val = 0;

    if (tmu_idx >= VOODOO2_NUM_TMUS) {
        return 0xffffffffu;
    }
    for (unsigned i = 0; i < size && off + i < VOODOO2_TMU_RAM_SIZE; i++) {
        val |= (uint64_t)s->tmu[tmu_idx].ram[off + i] << (i * 8);
    }
    return val;
}

static void v2_tex_write(void *opaque, hwaddr addr, uint64_t val, unsigned size)
{
    Voodoo2State *s = opaque;

    v2_fifo_drain(s, false);
    uint32_t tmu_idx = (addr >> 21) & 3u;
    uint32_t tlod, tex_mode, lod, t, s_byte, fmt, bpp, mip_off, row_bytes, off;
    uint16_t tw = 0, th = 0;
    uint32_t dval = (uint32_t)val;

    if (tmu_idx >= VOODOO2_NUM_TMUS) {
        return;
    }
    tex_mode = s->tmu[tmu_idx].regs[0];
    tlod = s->tmu[tmu_idx].regs[1];
    fmt = (tex_mode >> 8) & 0xfu;
    bpp = (fmt >= 8) ? 2u : 1u;

    if (tlod & (1u << 25)) {
        dval = (dval >> 16) | (dval << 16);
    }
    if (tlod & (1u << 26)) {
        dval = ((dval & 0xff00ff00u) >> 8) | ((dval & 0x00ff00ffu) << 8);
    }

    uint32_t nbytes = size;
    if (tlod & (1u << 27)) {
        off = (((s->tmu[tmu_idx].regs[3] & 0x7ffffu) << 3) +
               (uint32_t)(addr & 0x1fffffu)) & (VOODOO2_TMU_RAM_SIZE - 1u);
    } else {
        lod = (addr >> 17) & 0xfu;
        if (lod > 8u) {
            return;
        }
        t = (addr >> 9) & 0xffu;
        if (fmt >= 8u) {
            s_byte = (uint32_t)(addr & 0x1ffu);
        } else if (tex_mode & (1u << 31)) {
            s_byte = (uint32_t)(addr & 0xffu);
        } else {
            s_byte = (uint32_t)((addr >> 1) & 0xffu);
        }
        voodoo2_tex_dims_for_lod(tlod, lod, &tw, &th);
        row_bytes = (uint32_t)tw * bpp;
        if (t >= th || s_byte >= row_bytes) {
            return;
        }
        nbytes = MIN(size, row_bytes - s_byte);
        mip_off = voodoo2_mip_offset(&s->tmu[tmu_idx], tlod, tex_mode, lod);
        off = mip_off + t * row_bytes + s_byte;
        if (unlikely(s->trace_regs) && s->trace_regs_budget > 0 && t < 2 && s_byte < 8) {
            s->trace_regs_budget--;
            fprintf(stderr,
                    "v2reg tex_wr tmu=%u addr=0x%06x sz=%u lod=%u t=%u s=%u tmode=0x%08x tlod=0x%08x mip=0x%06x->0x%06x\n",
                    tmu_idx, (uint32_t)addr, nbytes, lod, t, s_byte,
                    tex_mode, tlod, mip_off, off);
        }
    }

    for (unsigned i = 0; i < nbytes; i++) {
        s->tmu[tmu_idx].ram[(off + i) % VOODOO2_TMU_RAM_SIZE] =
            (dval >> (i * 8)) & 0xff;
    }
    s->tmu[tmu_idx].tex_dirty = true;
}

static const MemoryRegionOps v2_tex_ops = {
    .read = v2_tex_read,
    .write = v2_tex_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 4 },
    .impl = { .min_access_size = 1, .max_access_size = 4 },
};

static uint32_t v2_pci_read_config(PCIDevice *dev, uint32_t addr, int len)
{
    Voodoo2State *s = VOODOO2(dev);

    switch (addr) {
    case 0x40: return s->pci_init_enable;
    case 0x44: return s->pci_snoop0;
    case 0x48: return s->pci_snoop1;
    case 0x4c: return 0;
    case 0x50: return 0x00000001;
    case 0x54: return s->pci_vdo_init;
    default: return pci_default_read_config(dev, addr, len);
    }
}

static void v2_pci_write_config(PCIDevice *dev, uint32_t addr, uint32_t val,
                                int len)
{
    Voodoo2State *s = VOODOO2(dev);

    switch (addr) {
    case 0x40:
        /* Preserve read-only fbiRev nibble (bits 15:12 = 4 for SST-2/CVG) */
        s->pci_init_enable = (val & ~0x0000f000u) | 0x00004000u;
        break;
    case 0x44: s->pci_snoop0 = val; break;
    case 0x48: s->pci_snoop1 = val; break;
    case 0x54:
        if (val & 0x3fff0000u) {
            /* SiProcess monitor completes immediately: counter [27:16]=0, osc [15:0]=0x0d80 */
            s->pci_vdo_init = (val & 0xf0000000u) | 0x0d80u;
        } else {
            s->pci_vdo_init = val;
        }
        break;
    default: pci_default_write_config(dev, addr, val, len); break;
    }
}

static char *v2_gl_stats_get(Object *obj, Error **errp)
{
    return voodoo2_gl_format_stats(VOODOO2(obj));
}

static void v2_reset(DeviceState *dev)
{
    Voodoo2State *s = VOODOO2(dev);

    v2_finish_frame(s);
    memset(s->regs, 0, sizeof(s->regs));
    s->fbi_init0 = 0x00000000; /* VGA passthrough enabled at boot (bit 0 = 0) */
    s->fbi_init1 = 0x00201002;
    s->fbi_init2 = 0x80000040;
    s->fbi_init3 = 0x00000000;
    s->fbi_init4 = 0x00000001;
    s->fbi_init5 = 0x00000000;
    s->fbi_init6 = 0x00000000;
    v2_fifo_disable(s);
    s->fbi_init7 = 0x00000000;
    s->trex_init0 = 0x00000000;
    s->trex_init1 = 0x00020000;
    s->pci_init_enable = 0x00004000u; /* fbiRev = 4 (SST-2 / CVG) */
    s->pci_vdo_init = 0x00000004;
    memset(s->dac_reg, 0, sizeof(s->dac_reg));
    memset(s->dac_pll, 0, sizeof(s->dac_pll));
    s->dac_read_val = 0;
    s->width = 640;
    s->height = 480;
    s->row_stride = 640 * 2;
    s->front_buf = 0;
    s->back_buf = 1;
    s->aux_buf = 2;
    s->buf_offsets[0] = 0;
    s->buf_offsets[1] = 640 * 480 * 2;
    s->buf_offsets[2] = 640 * 480 * 4;
    s->setup_count = 0;
    s->cmdfifo_base = 0;
    s->cmdfifo_bump = 0;
    s->cmdfifo_rdptr = 0;
    s->cmdfifo_start = 0;
    s->cmdfifo_amin = 0;
    s->cmdfifo_amax = 0;
    s->cmdfifo_depth = 0;
    s->cmdfifo_holes = 0;
    s->cmdfifo_wpos = 0;
    s->cmdfifo_pkt5_addr = 0;
    s->cmdfifo_pkt5_rem = 0;
    s->cmdfifo_pkt5_space = 0;
    memset(s->lfb_dirty, 0, sizeof(s->lfb_dirty));
    memset(s->fog_table, 0, sizeof(s->fog_table));
    memset(s->fog_delta, 0, sizeof(s->fog_delta));
    for (int t = 0; t < VOODOO2_NUM_TMUS; t++) {
        memset(s->tmu[t].regs, 0, sizeof(s->tmu[t].regs));
        s->tmu[t].tex_gen = 1;
        s->tmu[t].tex_dirty = false;
    }
    voodoo2_gl_reset(s->v2gl);
    v2_update_passthrough(s);
}

static void v2_realize(PCIDevice *dev, Error **errp)
{
    Voodoo2State *s = VOODOO2(dev);

    pci_config_set_vendor_id(dev->config, VOODOO2_VENDOR_ID);
    pci_config_set_device_id(dev->config, VOODOO2_DEVICE_ID);
    pci_config_set_revision(dev->config, 0x02);
    pci_config_set_class(dev->config, PCI_CLASS_MULTIMEDIA_VIDEO);
    pci_set_word(dev->config + PCI_SUBSYSTEM_VENDOR_ID, VOODOO2_VENDOR_ID);
    pci_set_word(dev->config + PCI_SUBSYSTEM_ID, VOODOO2_DEVICE_ID);
    dev->config[PCI_INTERRUPT_PIN] = 1;

    s->fbi_ram = g_malloc0(VOODOO2_FBI_RAM_SIZE);
    for (int t = 0; t < VOODOO2_NUM_TMUS; t++) {
        s->tmu[t].ram = g_malloc0(VOODOO2_TMU_RAM_SIZE);
    }

    memory_region_init(&s->bar0, OBJECT(s), "voodoo2-bar0", VOODOO2_BAR0_SIZE);
    memory_region_init_io(&s->reg_mr, OBJECT(s), &v2_reg_ops, s,
                          "voodoo2-regs", 0x200000);
    memory_region_init_io(&s->cmd_mr, OBJECT(s), &v2_cmd_ops, s,
                          "voodoo2-cmdfifo", 0x200000);
    memory_region_init_io(&s->lfb_mr, OBJECT(s), &v2_lfb_ops, s,
                          "voodoo2-lfb", 0x400000);
    memory_region_init_io(&s->tex_mr, OBJECT(s), &v2_tex_ops, s,
                          "voodoo2-tex", 0x800000);
    memory_region_add_subregion(&s->bar0, 0x000000, &s->reg_mr);
    memory_region_add_subregion(&s->bar0, 0x200000, &s->cmd_mr);
    memory_region_add_subregion(&s->bar0, 0x400000, &s->lfb_mr);
    memory_region_add_subregion(&s->bar0, 0x800000, &s->tex_mr);
    if (s->ordered_fifo) {
#if defined(__x86_64__)
        if (kvm_enabled() && current_machine->smp.max_cpus == 1) {
            if (!memory_region_init_ram_flags_nomigrate(
                    &s->fifo_storage, OBJECT(s), "voodoo2-fifo-ram",
                    V2_FIFO_BYTES, 0, errp)) {
                return;
            }
            s->fifo_words = memory_region_get_ram_ptr(&s->fifo_storage);
            memory_region_init_alias(&s->fifo_window, OBJECT(s),
                                     "voodoo2-fifo-window", &s->fifo_storage,
                                     0, V2_FIFO_BYTES);
            memory_region_set_enabled(&s->fifo_window, false);
            memory_region_add_subregion_overlap(&s->bar0, 0x200000,
                                                &s->fifo_window, 1);
        }
#endif
        if (!s->fifo_words) {
            warn_report("voodoo2: ordered FIFO requires x86-64 KVM with "
                        "one CPU, using MMIO");
        }
    }
    pci_register_bar(dev, 0,
                     PCI_BASE_ADDRESS_SPACE_MEMORY |
                     PCI_BASE_ADDRESS_MEM_PREFETCH,
                     &s->bar0);

    s->start_ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->trace_regs = getenv("VOODOO2_TRACE_REGS") != NULL;
    s->trace_regs_budget = s->trace_regs ? 160u : 0u;
    s->v2gl = voodoo2_gl_create(s);
    if (voodoo2_gl_active(s->v2gl)) {
        qemu_event_init(&s->frame_done, false);
        s->frame_bh = qemu_bh_new(v2_finish_frame, s);
    }
}

static void v2_exit(PCIDevice *dev)
{
    Voodoo2State *s = VOODOO2(dev);

    if (s->fifo_words) {
        v2_fifo_disable(s);
        memory_region_del_subregion(&s->bar0, &s->fifo_window);
        s->fifo_words = NULL;
    }
    if (s->passthrough_active) {
        s->fbi_init0 &= ~1u;
        v2_update_passthrough(s);
    }
    if (s->own_con) {
        graphic_console_close(s->own_con);
        s->own_con = NULL;
    }
    voodoo2_gl_destroy(s->v2gl);
    if (s->frame_bh) {
        qemu_bh_delete(s->frame_bh);
        qemu_event_destroy(&s->frame_done);
    }
    s->v2gl = NULL;
    g_free(s->gl_scanout_buf);
    s->gl_scanout_buf = NULL;
    g_free(s->fbi_ram);
    s->fbi_ram = NULL;
    for (int t = 0; t < VOODOO2_NUM_TMUS; t++) {
        g_free(s->tmu[t].ram);
        s->tmu[t].ram = NULL;
    }
}

static const VMStateDescription vmstate_voodoo2 = {
    .name = "voodoo2",
    .unmigratable = 1,
};

static const Property voodoo2_properties[] = {
    DEFINE_PROP_ON_OFF_AUTO("gl", Voodoo2State, gl, ON_OFF_AUTO_OFF),
    DEFINE_PROP_BOOL("trace", Voodoo2State, trace, false),
    DEFINE_PROP_BOOL("x-ordered-fifo", Voodoo2State, ordered_fifo, false),
    DEFINE_PROP_UINT32("vram-mb", Voodoo2State, vram_mb, 12),
};

static void voodoo2_class_init(ObjectClass *klass, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);
    PCIDeviceClass *k = PCI_DEVICE_CLASS(klass);

    k->realize = v2_realize;
    k->exit = v2_exit;
    k->config_read = v2_pci_read_config;
    k->config_write = v2_pci_write_config;
    device_class_set_legacy_reset(dc, v2_reset);
    device_class_set_props(dc, voodoo2_properties);
    dc->vmsd = &vmstate_voodoo2;
    dc->desc = "3dfx Voodoo 2 (SST-2) PCI 3D Accelerator";
    set_bit(DEVICE_CATEGORY_DISPLAY, dc->categories);
    object_class_property_add_str(klass, "gl-stats", v2_gl_stats_get, NULL);
    object_class_property_add_str(klass, "x-accel-stats", v2_gl_stats_get,
                                  NULL);
}

static const TypeInfo voodoo2_info = {
    .name = TYPE_VOODOO2,
    .parent = TYPE_PCI_DEVICE,
    .instance_size = sizeof(Voodoo2State),
    .class_init = voodoo2_class_init,
    .interfaces = (const InterfaceInfo[]) {
        { INTERFACE_CONVENTIONAL_PCI_DEVICE },
        { },
    },
};

static void voodoo2_register_types(void)
{
    type_register_static(&voodoo2_info);
}

type_init(voodoo2_register_types)
