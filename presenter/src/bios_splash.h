/* Fake late-90s BIOS POST preboot splash (RB_STARTUP_WINPC).
 *
 * Renders an authentic 80x25 VGA text-mode POST screen (640x400 logical) in a
 * crisp original MIT 8x16 CP437 VGA bitmap font on #000000 black, integer-scaled
 * cleanly onto desktop, laptop, rotated, and HiDPI displays.
 *
 * Shared by GRUB's background (--write-checkerboard --style winpc), the
 * initramfs splash (rb-splash), and rb-presenter so every handoff is
 * bit-identical until genuine Windows frames arrive.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "region.h"

#define RB_BIOS_COLS 80
#define RB_BIOS_ROWS 25
#define RB_BIOS_GLYPH_W 8
#define RB_BIOS_GLYPH_H 16
#define RB_BIOS_W (RB_BIOS_COLS * RB_BIOS_GLYPH_W) /* 640 */
#define RB_BIOS_H (RB_BIOS_ROWS * RB_BIOS_GLYPH_H) /* 400 */
#define RB_BIOS_STEPS 128                          /* smooth Memory Test granularity */

struct rb_bios_config {
    char cpu[64];
    int ram_kb;
    int disk_mb;
    char os_label[64];
    bool has_3d;
};

/* Populate default late-90s Pentium II / 128 MB / 4096 MB configuration. */
void rb_bios_config_default(struct rb_bios_config *cfg);

/* Expand a kernel-cmdline CPU slug (e.g. "486dx4-100", "pentium-200",
 * "pentium2-350") into a BIOS display string. */
void rb_bios_cpu_from_slug(const char *slug, char *out, size_t outsz);

/* Convert progress p in [0, 1] to discrete BIOS memory-test step 0..RB_BIOS_STEPS. */
int rb_bios_fill(double p);

/* Screen geometry (integer scale k and top-left origin ox, oy) of the 640x400
 * VGA text area inside a W x H logical frame. */
void rb_bios_geometry(int W, int H, int *ox, int *oy, int *dw, int *dh, int *k);

/* Screen rectangle covered by a cell range [row0..row0+nrows, col0..col0+ncols]. */
rb_rect rb_bios_cell_rect(int W, int H, int row0, int col0, int nrows, int ncols);

/* Render the BIOS POST screen for progress p (0.0..1.0) into px (W x H, XRGB8888),
 * clipped to `clip`. */
void rb_bios_render(uint32_t *px, int stride_px, int W, int H, rb_rect clip,
                    const struct rb_bios_config *cfg, double progress);
