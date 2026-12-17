/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot 3dfx Voodoo 2 (SST-2 / CVG) PCI device (121a:0002).
 *
 * Copyright (c) 2026 RetroBoot contributors
 */
#ifndef HW_DISPLAY_VOODOO2_H
#define HW_DISPLAY_VOODOO2_H

#include "hw/pci/pci_device.h"
#include "qapi/qapi-types-common.h"
#include "ui/console.h"
#include "qemu/thread.h"
#include "qom/object.h"

#define TYPE_VOODOO2 "voodoo2"
OBJECT_DECLARE_SIMPLE_TYPE(Voodoo2State, VOODOO2)

#define VOODOO2_VENDOR_ID       0x121a
#define VOODOO2_DEVICE_ID       0x0002
#define VOODOO2_BAR0_SIZE       (16u * 1024u * 1024u)
#define VOODOO2_FBI_RAM_SIZE    (4u * 1024u * 1024u)
#define VOODOO2_TMU_RAM_SIZE    (4u * 1024u * 1024u)
#define VOODOO2_NUM_TMUS        2

typedef struct Voodoo2Vertex {
    float x, y, z, w;
    float r, g, b, a;
    float s0, t0, w0;
    float s1, t1, w1;
} Voodoo2Vertex;

typedef struct Voodoo2DrawState {
    uint32_t fbz_color_path;
    uint32_t fog_mode;
    uint32_t alpha_mode;
    uint32_t fbz_mode;
    uint32_t lfb_mode;
    uint32_t clip_lr;
    uint32_t clip_tb;
    uint32_t fog_color;
    uint32_t za_color;
    uint32_t chroma_key;
    uint32_t chroma_range;
    uint32_t stipple;
    uint32_t color0;
    uint32_t color1;
    uint32_t tex_mode[VOODOO2_NUM_TMUS];
    uint32_t t_lod[VOODOO2_NUM_TMUS];
    uint32_t t_detail[VOODOO2_NUM_TMUS];
    uint32_t tex_base[VOODOO2_NUM_TMUS];
    uint32_t tex_base1[VOODOO2_NUM_TMUS];
    uint32_t tex_base2[VOODOO2_NUM_TMUS];
    uint32_t tex_base38[VOODOO2_NUM_TMUS];
    uint8_t fog_table[64];
    uint8_t fog_delta[64];
    bool trace_regs;
    uint32_t trace_regs_budget;
    uint16_t width;
    uint16_t height;
    uint32_t stride;
    uint32_t front_offset;
    uint32_t back_offset;
    uint32_t aux_offset;
} Voodoo2DrawState;

typedef struct Voodoo2GL Voodoo2GL;

typedef struct Voodoo2TMU {
    uint8_t *ram;
    uint32_t palette[256];
    uint32_t ncc_table[2][12];
    uint32_t tex_gen;
    bool tex_dirty;
    uint32_t regs[64];
} Voodoo2TMU;

typedef struct Voodoo2State {
    PCIDevice parent_obj;

    MemoryRegion bar0;
    MemoryRegion reg_mr;
    MemoryRegion cmd_mr;
    MemoryRegion lfb_mr;
    MemoryRegion tex_mr;

    OnOffAuto gl;
    bool trace;
    uint32_t vram_mb;

    /* PCI config init registers 0x40..0x54 */
    uint32_t pci_init_enable;
    uint32_t pci_snoop0;
    uint32_t pci_snoop1;
    uint32_t pci_vdo_init;

    /* FBI & TMU memory */
    uint8_t *fbi_ram;
    Voodoo2TMU tmu[VOODOO2_NUM_TMUS];

    /* SST-2 FBI registers (0x000..0x3FC) */
    uint32_t regs[256];
    uint32_t fbi_init0;
    uint32_t fbi_init1;
    uint32_t fbi_init2;
    uint32_t fbi_init3;
    uint32_t fbi_init4;
    uint32_t fbi_init5;
    uint32_t fbi_init6;
    uint32_t fbi_init7;
    uint32_t trex_init0;
    uint32_t trex_init1;
    uint8_t fog_table[64];
    uint8_t fog_delta[64];
    bool trace_regs;
    uint32_t trace_regs_budget;

    /* Display / passthrough state */
    uint16_t width;
    uint16_t height;
    uint32_t row_stride;
    uint32_t front_buf;
    uint32_t back_buf;
    uint32_t aux_buf;
    uint32_t buf_offsets[3];
    bool passthrough_active; /* true = Voodoo2 3D active, false = VGA */
    bool scanout_dirty;
    bool frame_pending;
    QEMUBH *frame_bh;
    QemuEvent frame_done;
    QemuConsole *con;
    QemuConsole *own_con;
    int64_t start_ns;

    /* Triangle setup & legacy vertex state */
    uint32_t setup_mode;
    Voodoo2Vertex setup_v[3];
    uint32_t setup_count;
    bool setup_strip;
    Voodoo2Vertex setup_cur;

    /* Statistics */
    uint64_t pixels_in;
    uint64_t chroma_fail;
    uint64_t zfunc_fail;
    uint64_t afunc_fail;
    uint64_t pixels_out;
    uint64_t triangles_out;
    uint64_t swaps;
    uint64_t sw_draws;

    /* RAMDAC state (ICS5342 / GENDAC read/write via R_DAC_DATA & 0x218) */
    uint8_t dac_reg[8];
    uint8_t dac_pll[32];
    uint8_t dac_read_val;

    /* CMDFIFO state */
    uint32_t cmdfifo_base;
    uint32_t cmdfifo_bump;
    uint32_t cmdfifo_rdptr;
    uint32_t cmdfifo_start;
    uint32_t cmdfifo_amin;
    uint32_t cmdfifo_amax;
    uint32_t cmdfifo_depth;
    uint32_t cmdfifo_holes;
    uint32_t cmdfifo_buf[4096];
    uint32_t cmdfifo_wpos;
    uint32_t cmdfifo_pkt5_addr;
    uint32_t cmdfifo_pkt5_rem;
    uint8_t cmdfifo_pkt5_space;

    /* Host GL renderer */
    Voodoo2GL *v2gl;
    uint32_t *gl_scanout_buf;
    size_t gl_scanout_cap;
    bool lfb_dirty[3];

    /* Experimental single-CPU, ordered KVM command aperture. */
    bool ordered_fifo;
    bool fifo_draining;
    MemoryRegion fifo_storage;
    MemoryRegion fifo_window;
    uint32_t *fifo_words;
    uint32_t fifo_limit;
    uint32_t fifo_cursor;
} Voodoo2State;

void voodoo2_tex_dims_for_lod(uint32_t tlod, uint32_t lod, uint16_t *w, uint16_t *h);
void voodoo2_tex_dims(uint32_t tlod, uint16_t *w, uint16_t *h);
void voodoo2_uv_bounds(uint32_t tlod, float *s_max, float *t_max);
uint32_t voodoo2_mip_offset(const Voodoo2TMU *tmu, uint32_t tlod,
                            uint32_t tex_mode, uint32_t target_lod);
uint32_t *voodoo2_decode_tex_rgba(const Voodoo2TMU *tmu, uint32_t tex_mode,
                                  uint32_t tlod, uint32_t base,
                                  uint16_t *out_w, uint16_t *out_h);

#endif /* HW_DISPLAY_VOODOO2_H */
