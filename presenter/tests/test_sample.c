#include "sample.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void check_grid(void)
{
    /* Different pitches and offsets. Visible XRGB data starts at (2, 1).
     * The grid on this 128 x 128 view runs from (18, 17) to (111, 107). */
    static uint8_t a[7 + 540 * 129], b[12 + 528 * 129];
    struct rb_sample_buffer old = {a, sizeof a, 540, 7};
    struct rb_sample_buffer next = {b, sizeof b, 528, 12};
    struct rb_grid_comparison c;
    rb_rect view = {2, 1, 128, 128};
    a[7 + 17 * 540 + 18 * 4 + 3] = 0xff;  /* unused byte */
    b[12 + 17 * 528 + 17 * 4] = 0xff;     /* outside the grid */
    assert(rb_compare_grid(old, next, 130, 129, view, &c));
    assert(c.pairs == 512 && c.before == c.after);
    /* Check all positions individually, including a change on the last
     * pair. Restore each one before moving to the next. */
    for (int y = 17, n = 1; y <= 107; y += 6) {
        for (int x = 18; x <= 111; x += 3, n++) {
            b[12 + y * 528 + x * 4 + 2] = 0x82;
            assert(rb_compare_grid(old, next, 130, 129, view, &c));
            assert(c.pairs == (unsigned)n && !c.before && c.after == 0x820000);
            b[12 + y * 528 + x * 4 + 2] = 0;
        }
    }
    assert(!rb_compare_grid(old, next, 129, 129, view, &c));
    assert(!rb_compare_grid(old, next, 130, 128, view, &c));
    view.x = INT32_MAX;
    assert(!rb_compare_grid(old, next, 130, 129, view, &c));
    view.x = 2;
    next.size = 12 + 528 * 128 + 520 - 1;
    assert(!rb_compare_grid(old, next, 130, 129, view, &c));
    assert(!rb_compare_grid(next, old, 130, 129, view, &c));
    next.pitch = 519;
    assert(!rb_compare_grid(old, next, 130, 129, view, &c));
    puts("submitted buffer grid comparisons: OK");
}

static void check_source(void)
{
    struct rb_source_grid grid = {0};
    static uint8_t pixels[8 + 128 * 516];
    struct rb_sample_buffer src = {pixels, sizeof pixels, 516, 8};
    assert(rb_source_changes(&grid, src, 128, 128, 1, 1, 0, 1) == -1);
    pixels[8 + 16 * 516 + 16 * 4 + 3] = 7;
    assert(rb_source_changes(&grid, src, 128, 128, 1, 2, 1, 0) == 0);
    pixels[8 + 16 * 516 + 16 * 4] = 1;
    pixels[8 + 106 * 516 + 109 * 4 + 2] = 2;
    assert(rb_source_changes(&grid, src, 128, 128, 1, 3, 0, 1) == 2);
    memset(pixels, 0xee, sizeof pixels);
    assert(rb_source_changes(&grid, src, 128, 128, 1, 4, 1, 0) == 512);
    assert(rb_source_changes(&grid, src, 128, 128, 2, 5, 0, 1) == -1);
    assert(rb_source_changes(&grid, src, 128, 128, 2, 8, 1, 0) == -1);
    assert(rb_source_changes(&grid, src, 128, 128, 2, 9, 1, 0) == -1);
    src.size -= 5;
    assert(rb_source_changes(&grid, src, 128, 128, 2, 10, 0, 1) == -1);
    src.size += 5;
    assert(rb_source_changes(&grid, src, 128, 128, 2, 11, 1, 0) == -1);
    assert(rb_source_changes(&grid, src, 128, 128, 2, 12, 0, 1) == 0);
}

static void check_motion(void)
{
    static uint8_t a[7 + 540 * 129], b[12 + 528 * 129];
    static uint32_t shadow[129 * 130];
    struct rb_sample_buffer front = {a, sizeof a, 540, 7};
    struct rb_sample_buffer pending = {b, sizeof b, 528, 12};
    struct rb_motion_grid grid = {0};
    struct rb_motion_sample m;
    rb_rect view = {2, 1, 128, 128};
    /* Choose a point outside the regular grid, on a padded row. */
    const int x = 2 + 128 * 65 / 480, y = 1 + 128 * 41 / 300;
    uint32_t *p = &shadow[y * 130 + x];
    uint8_t *q = b + 12 + y * 528 + x * 4;
    struct rb_grid_comparison coarse;

    q[3] = 0xff;
    q[1] = 0x4f;
    assert(rb_compare_grid(front, pending, 130, 129, view, &coarse));
    assert(coarse.before == coarse.after && coarse.pairs == 512);
    assert(!rb_compare_motion(&grid, shadow, pending, front, 130, 129, view, 2, 1, 1, 0, NULL));
    *p = 0x4f00;
    assert(rb_compare_motion(&grid, shadow, front, pending, 130, 129, view, 2, 2, 0, 1, &m));
    assert(m.x == x && m.y == y && m.before == 0 && m.after == *p);
    /* An apparent change in the shadow alone cannot qualify. */
    *p = 0;
    q[1] = 0;
    assert(!rb_compare_motion(&grid, shadow, pending, front, 130, 129, view, 2, 3, 1, 0, &m));
    *p = 0xff000000;
    assert(!rb_compare_motion(&grid, shadow, front, pending, 130, 129, view, 2, 4, 0, 1, &m));
    q[1] = 0x4f;
    *p = 0x4f00;
    assert(!rb_compare_motion(&grid, shadow, front, pending, 130, 129, view, 2, 6, 0, 1, &m));
    *p = 0;
    assert(!rb_compare_motion(&grid, shadow, pending, front, 130, 129, view, 3, 7, 1, 0, &m));
    *p = 0x4f00;
    assert(!rb_compare_motion(&grid, shadow, front, pending, 130, 129, view, 3, 8, 2, 1, &m));
    pending.size = 10;
    assert(!rb_compare_motion(&grid, shadow, pending, front, 130, 129, view, 3, 9, 1, 0, &m));
    assert(!grid.valid);
    view.x = INT32_MAX;
    assert(!rb_compare_motion(&grid, shadow, front, front, 130, 129, view, 3, 10, 0, 1, &m));
    assert(!grid.valid);
}

int main(void)
{
    check_source();
    check_motion();
    check_grid();
    struct rb_sample_row r, f;
    assert(rb_sample_row_parse("27,63,8,28", &r));
    assert(r.x == 27 && r.y == 63 && r.step == 8 && r.count == 28);
    for (const char **p = (const char *[]){"", "1,2,3", "1,2,3,4,5", "-1,2,3,4",
             "0,0,0,1", "0,0,1,65", "16383,0,1,2", "0,16384,1,1", "0,0,1,0",
             "999999999999999999999,0,1,1", "1,2,3,4 ", NULL}; *p; p++)
        assert(!rb_sample_row_parse(*p, &r));

    /* A centered 1x native viewport, a padded buffer and a nonzero BO offset.
     * These colors are an external golden pattern, not another sampler. */
    r = (struct rb_sample_row){0, 1, 1, 4};
    assert(rb_sample_row_translate(&r, (rb_rect){2, 3, 4, 2}, 4, 2, 8, 6, &f));
    assert(f.x == 2 && f.y == 4 && f.count == 4);
    uint8_t memory[256], original[256];
    memset(memory, 0xee, sizeof memory);
    const uint8_t colors[] = {0x56,0x34,0x12,0x55, 0xef,0xcd,0xab,0xaa,
                              0x00,0x00,0x00,0xff, 0xff,0xff,0xff,0x00};
    memcpy(memory + 16 + 4 * 40 + 2 * 4, colors, sizeof colors);
    memcpy(original, memory, sizeof memory);
    uint32_t pixels[RB_SAMPLE_MAX];
    assert(rb_sample_row_read(memory, sizeof memory, 40, 16, 8, 6, &f, pixels));
    assert(pixels[0] == 0x123456 && pixels[1] == 0xabcdef && pixels[2] == 0 && pixels[3] == 0xffffff);
    assert(!memcmp(memory, original, sizeof memory));
    f.step = 2; f.count = 2;
    assert(rb_sample_row_read(memory, sizeof memory, 40, 16, 8, 6, &f, pixels));
    assert(pixels[0] == 0x123456 && pixels[1] == 0);
    assert(!rb_sample_row_read(memory, 16 + 4 * 40 + 4 * 4 + 3, 40, 16, 8, 6, &f, pixels));
    assert(!rb_sample_row_read(memory, sizeof memory, 28, 16, 8, 6, &f, pixels));
    assert(!rb_sample_row_read(NULL, sizeof memory, 40, 16, 8, 6, &f, pixels));
    assert(!rb_sample_row_translate(&r, (rb_rect){2,3,8,4}, 4, 2, 8, 6, &f)); /* scaled */
    assert(!rb_sample_row_translate(&r, (rb_rect){6,3,4,2}, 4, 2, 8, 6, &f)); /* clipped */
    assert(!rb_sample_row_translate(&r, (rb_rect){-1,3,4,2}, 4, 2, 8, 6, &f));
    puts("bounded submitted-row RGB samples: OK");
    return 0;
}
