#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "region.h"

#define RB_SAMPLE_MAX 64

/* Explicit lab observation: native coordinates of sparse pixels on one row. */
struct rb_sample_row { int x, y, step, count; };
bool rb_sample_row_parse(const char *text, struct rb_sample_row *row);
bool rb_sample_row_translate(const struct rb_sample_row *native, rb_rect viewport,
                             int native_w, int native_h, int frame_w, int frame_h,
                             struct rb_sample_row *frame);
/* The presenter's submitted buffers use DRM_FORMAT_XRGB8888, little-endian
 * B,G,R,X bytes. Ignore X; return visible colors as 0xRRGGBB. Never write map. */
bool rb_sample_row_read(const uint8_t *map, uint64_t size, uint32_t pitch, uint32_t offset,
                        int width, int height, const struct rb_sample_row *row,
                        uint32_t pixels[RB_SAMPLE_MAX]);

struct rb_sample_buffer {
    const uint8_t *map;
    uint64_t size;
    uint32_t pitch, offset;
};

/* One private copy of the pre-scale RGB samples, never a pointer into a
 * released frame. A surface change or a missing submission breaks the pair. */
struct rb_source_grid {
    uint32_t rgb[512];
    uint64_t surface, present;
    int pending;
    bool valid;
};

/* Return the number of changed positions or -1 when there is no pair. */
int rb_source_changes(struct rb_source_grid *last, struct rb_sample_buffer source,
                      int width, int height, uint64_t surface, uint64_t present,
                      int front, int pending);

struct rb_grid_comparison {
    unsigned pairs;
    uint32_t before, after;
};

/* Compare the outgoing and incoming XRGB buffers. An equal result requires
 * all 32 x 16 positions. A difference includes the first unequal pair. */
bool rb_compare_grid(struct rb_sample_buffer front, struct rb_sample_buffer pending,
                     int width, int height, rb_rect view, struct rb_grid_comparison *result);

/* Optional extra sample on quiet frames. Shadow pixels only select a
 * coordinate. The evidence must come from two immutable output buffers. */
struct rb_motion_grid {
    uint32_t rgb[112][90];
    uint64_t surface, present;
    rb_rect view;
    int pending;
    bool valid;
};

struct rb_motion_sample {
    int x, y;
    uint32_t before, after;
};

bool rb_compare_motion(struct rb_motion_grid *last, const uint32_t *shadow,
                       struct rb_sample_buffer front, struct rb_sample_buffer pending,
                       int width, int height, rb_rect view, uint64_t surface,
                       uint64_t present, int outgoing, int incoming,
                       struct rb_motion_sample *sample);
