/* Fake late-90s BIOS POST preboot splash (bios_splash.h). */
#include "bios_splash.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "bios_font.h"

void rb_bios_config_default(struct rb_bios_config *cfg)
{
    if (!cfg)
        return;
    memset(cfg, 0, sizeof *cfg);
    snprintf(cfg->cpu, sizeof cfg->cpu, "Pentium(R) II 350MHz");
    cfg->ram_kb = 131072;
    cfg->disk_mb = 4096;
    snprintf(cfg->os_label, sizeof cfg->os_label, "Windows 98 SE");
    cfg->has_3d = false;
}

void rb_bios_cpu_from_slug(const char *slug, char *out, size_t outsz)
{
    if (!out || outsz == 0)
        return;
    if (!slug || !slug[0]) {
        snprintf(out, outsz, "Pentium(R) II 350MHz");
        return;
    }
    if (!strcmp(slug, "486dx4-100") || !strcmp(slug, "486dx4-100mhz") || !strcmp(slug, "486") ||
        !strcmp(slug, "win311")) {
        snprintf(out, outsz, "486DX4-100MHz");
        return;
    }
    if (!strcmp(slug, "pentium-200") || !strcmp(slug, "pentium-200-mmx") || !strcmp(slug, "pentium-mmx") ||
        !strcmp(slug, "pentium") || !strcmp(slug, "win95")) {
        snprintf(out, outsz, "Pentium 200MHz MMX");
        return;
    }
    if (!strcmp(slug, "pentium2-350") || !strcmp(slug, "pentium-ii-350") || !strcmp(slug, "pentium2") ||
        !strcmp(slug, "pii-350") || !strcmp(slug, "win98")) {
        snprintf(out, outsz, "Pentium(R) II 350MHz");
        return;
    }
    size_t i = 0;
    for (; slug[i] && i + 1 < outsz; i++)
        out[i] = slug[i] == '_' ? ' ' : slug[i];
    out[i] = 0;
}

int rb_bios_fill(double p)
{
    if (!(p > 0.0))
        return 0;
    int f = (int)floor(p * RB_BIOS_STEPS + 1e-9);
    return f > RB_BIOS_STEPS ? RB_BIOS_STEPS : f;
}

void rb_bios_geometry(int W, int H, int *ox, int *oy, int *dw, int *dh, int *k)
{
    if (W <= 0 || H <= 0) {
        if (ox) *ox = 0;
        if (oy) *oy = 0;
        if (dw) *dw = 0;
        if (dh) *dh = 0;
        if (k) *k = 0;
        return;
    }
    int kw = W / RB_BIOS_W;
    int kh = H / RB_BIOS_H;
    int s = kw < kh ? kw : kh;
    int w, h;
    if (s >= 1) {
        w = RB_BIOS_W * s;
        h = RB_BIOS_H * s;
    } else {
        /* Fallback for tiny unit-test surfaces (< 640x400): fit aspect ratio. */
        s = 0;
        if ((long)W * RB_BIOS_H <= (long)H * RB_BIOS_W) {
            w = W;
            h = (int)(((long)W * RB_BIOS_H) / RB_BIOS_W);
        } else {
            h = H;
            w = (int)(((long)H * RB_BIOS_W) / RB_BIOS_H);
        }
        if (w < 1) w = 1;
        if (h < 1) h = 1;
    }
    if (ox) *ox = (W - w) / 2;
    if (oy) *oy = (H - h) / 2;
    if (dw) *dw = w;
    if (dh) *dh = h;
    if (k) *k = s;
}

rb_rect rb_bios_cell_rect(int W, int H, int row0, int col0, int nrows, int ncols)
{
    int ox, oy, dw, dh, k;
    rb_bios_geometry(W, H, &ox, &oy, &dw, &dh, &k);
    if (dw <= 0 || dh <= 0 || nrows <= 0 || ncols <= 0)
        return (rb_rect){0, 0, 0, 0};
    if (row0 < 0) { nrows += row0; row0 = 0; }
    if (col0 < 0) { ncols += col0; col0 = 0; }
    if (row0 + nrows > RB_BIOS_ROWS) nrows = RB_BIOS_ROWS - row0;
    if (col0 + ncols > RB_BIOS_COLS) ncols = RB_BIOS_COLS - col0;
    if (nrows <= 0 || ncols <= 0)
        return (rb_rect){0, 0, 0, 0};
    if (k >= 1) {
        return (rb_rect){
            ox + col0 * RB_BIOS_GLYPH_W * k,
            oy + row0 * RB_BIOS_GLYPH_H * k,
            ncols * RB_BIOS_GLYPH_W * k,
            nrows * RB_BIOS_GLYPH_H * k,
        };
    }
    int x0 = ox + (col0 * RB_BIOS_GLYPH_W * dw) / RB_BIOS_W;
    int y0 = oy + (row0 * RB_BIOS_GLYPH_H * dh) / RB_BIOS_H;
    int x1 = ox + ((col0 + ncols) * RB_BIOS_GLYPH_W * dw + RB_BIOS_W - 1) / RB_BIOS_W;
    int y1 = oy + ((row0 + nrows) * RB_BIOS_GLYPH_H * dh + RB_BIOS_H - 1) / RB_BIOS_H;
    return (rb_rect){x0, y0, x1 - x0, y1 - y0};
}

static void put_str(char chars[RB_BIOS_ROWS][RB_BIOS_COLS], uint8_t fg[RB_BIOS_ROWS][RB_BIOS_COLS],
                    int row, int col, int max_col, uint8_t color, const char *s)
{
    if (row < 0 || row >= RB_BIOS_ROWS || !s)
        return;
    for (int i = 0; s[i] && col < max_col && col < RB_BIOS_COLS; i++, col++) {
        if (col >= 0) {
            chars[row][col] = s[i];
            fg[row][col] = color;
        }
    }
}

void rb_bios_render(uint32_t *px, int stride_px, int W, int H, rb_rect clip,
                    const struct rb_bios_config *cfg, double progress)
{
    rb_rect r;
    if (!px || W <= 0 || H <= 0 || !rb_rect_intersect(clip, (rb_rect){0, 0, W, H}, &r))
        return;

    for (int y = r.y; y < r.y + r.h; y++)
        memset(px + (size_t)y * (size_t)stride_px + r.x, 0, (size_t)r.w * sizeof(uint32_t));

    struct rb_bios_config local;
    rb_bios_config_default(&local);
    if (cfg) {
        if (cfg->cpu[0])
            snprintf(local.cpu, sizeof local.cpu, "%s", cfg->cpu);
        if (cfg->ram_kb > 0)
            local.ram_kb = cfg->ram_kb;
        if (cfg->disk_mb > 0)
            local.disk_mb = cfg->disk_mb;
        if (cfg->os_label[0])
            snprintf(local.os_label, sizeof local.os_label, "%s", cfg->os_label);
        local.has_3d = cfg->has_3d;
    }

    if (!(progress >= 0.0))
        progress = 0.0;
    if (progress > 1.0)
        progress = 1.0;

    char chars[RB_BIOS_ROWS][RB_BIOS_COLS];
    uint8_t fg[RB_BIOS_ROWS][RB_BIOS_COLS];
    memset(chars, ' ', sizeof chars);
    memset(fg, 7, sizeof fg);

    /* Award-era header (rows 0..2, leaving cols >= 61 clear for the Energy badge). */
    put_str(chars, fg, 0, 2, 60, 15, "RetroBoot Modular BIOS v7.00PG");
    put_str(chars, fg, 1, 2, 60, 7,  "An Open Classic PC BIOS");
    put_str(chars, fg, 2, 2, 60, 7,  "Copyright (C) 2026 RetroBoot Project");

    /* CPU line */
    put_str(chars, fg, 4, 2, 60, 7, "Main Processor : ");
    put_str(chars, fg, 4, 19, 60, 15, local.cpu);

    /* Memory Test counter driven smoothly by progress (finishes at ~75% before PnP/IDE) */
    const double mem_end = 0.75;
    bool mem_ok = progress >= mem_end;
    int tested_kb = local.ram_kb;
    if (!mem_ok) {
        int raw_kb = (int)llround((progress / mem_end) * (double)local.ram_kb);
        int step_kb = local.ram_kb >= 4096 ? 1024 : 64;
        tested_kb = (raw_kb / step_kb) * step_kb;
    }
    if (tested_kb < 0)
        tested_kb = 0;
    if (tested_kb > local.ram_kb)
        tested_kb = local.ram_kb;
    char mem_buf[48];
    snprintf(mem_buf, sizeof mem_buf, "%7dK%s", tested_kb, mem_ok ? " OK" : "");
    put_str(chars, fg, 5, 2, 60, 7, "Memory Test : ");
    put_str(chars, fg, 5, 16, 60, 15, mem_buf);

    /* Sequential PnP + IDE + PCI detection lines after Memory Test finishes */
    if (progress >= 0.76) {
        put_str(chars, fg, 7, 2, 78, 7, "RetroBoot Plug and Play BIOS Extension v1.0A");
        put_str(chars, fg, 8, 2, 78, 7, "Initialize Plug and Play Cards...");
    }
    if (progress >= 0.80)
        put_str(chars, fg, 9, 2, 78, 7, "PnP Init Completed");

    if (progress >= 0.83) {
        char disk_buf[64];
        snprintf(disk_buf, sizeof disk_buf, "RetroBoot Virtual Disk (%d MB)", local.disk_mb);
        put_str(chars, fg, 11, 2, 78, 7, "Detecting IDE Primary Master   ... ");
        put_str(chars, fg, 11, 37, 78, 15, disk_buf);
    }
    if (progress >= 0.86)
        put_str(chars, fg, 12, 2, 78, 7, "Detecting IDE Primary Slave    ... None");
    if (progress >= 0.89) {
        put_str(chars, fg, 13, 2, 78, 7, "Detecting IDE Secondary Master ... ");
        put_str(chars, fg, 13, 37, 78, 15, "RetroBoot ATAPI CD-ROM");
    }
    if (progress >= 0.91)
        put_str(chars, fg, 14, 2, 78, 7, "Detecting IDE Secondary Slave  ... None");

    if (progress >= 0.93) {
        if (local.has_3d) {
            put_str(chars, fg, 16, 2, 78, 7, "PCI Multimedia / 3D Graphics   ... ");
            put_str(chars, fg, 16, 37, 78, 11, "3dfx Voodoo2 (SST-2)");
        } else {
            put_str(chars, fg, 16, 2, 78, 7, "PCI Display Adapter            ... ");
            put_str(chars, fg, 16, 37, 78, 15, "RetroBoot SVGA");
        }
    }
    if (progress >= 0.96) {
        put_str(chars, fg, 18, 2, 78, 7, "Verifying DMI Pool Data ........");
        if (progress >= 0.98)
            put_str(chars, fg, 18, 35, 78, 15, "Update Success");
    }
    if (progress >= 0.99) {
        char boot_buf[80];
        snprintf(boot_buf, sizeof boot_buf, "Booting %s...", local.os_label);
        put_str(chars, fg, 20, 2, 78, 15, boot_buf);
    }

    /* Bottom prompt & Award-era BIOS ID string */
    put_str(chars, fg, 23, 2, 78, 7, "Press ");
    put_str(chars, fg, 23, 8, 78, 15, "ESC");
    put_str(chars, fg, 23, 11, 78, 7, " to enter RetroBoot SETUP");
    put_str(chars, fg, 24, 2, 78, 7, "04/23/1999-i440FX-PIIX4-RB700-00");

    int ox, oy, dw, dh, k;
    rb_bios_geometry(W, H, &ox, &oy, &dw, &dh, &k);
    rb_rect area;
    if (!rb_rect_intersect(r, (rb_rect){ox, oy, dw, dh}, &area))
        return;

    for (int y = area.y; y < area.y + area.h; y++) {
        int vy = k >= 1 ? (y - oy) / k : (int)(((long)(y - oy) * RB_BIOS_H) / dh);
        if (vy < 0 || vy >= RB_BIOS_H)
            continue;
        int row = vy >> 4;
        int gy = vy & 15;
        bool badge_y = vy >= RB_BIOS_BADGE_Y && vy < RB_BIOS_BADGE_Y + RB_BIOS_BADGE_H;
        uint32_t *dst = px + (size_t)y * (size_t)stride_px;
        for (int x = area.x; x < area.x + area.w; x++) {
            int vx = k >= 1 ? (x - ox) / k : (int)(((long)(x - ox) * RB_BIOS_W) / dw);
            if (vx < 0 || vx >= RB_BIOS_W)
                continue;
            if (badge_y && vx >= RB_BIOS_BADGE_X && vx < RB_BIOS_BADGE_X + RB_BIOS_BADGE_W) {
                uint8_t bc = rb_bios_badge[vy - RB_BIOS_BADGE_Y][vx - RB_BIOS_BADGE_X];
                if (bc)
                    dst[x] = rb_vga_pal[bc];
                continue;
            }
            int col = vx >> 3;
            unsigned char ch = (unsigned char)chars[row][col];
            if (ch > 0x20 && ch < 0x80) {
                uint8_t bits = rb_vga_font8x16[ch - 0x20][gy];
                if (bits & (0x80u >> (vx & 7)))
                    dst[x] = rb_vga_pal[fg[row][col] & 15];
            }
        }
    }
}
