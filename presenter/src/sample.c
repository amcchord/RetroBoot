#include "sample.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

static bool buffer_valid(struct rb_sample_buffer b, int width, int height)
{
    uint64_t row = (uint64_t)width * 4;
    return b.map && row <= b.pitch &&
        b.offset + (uint64_t)(height - 1) * b.pitch + row <= b.size;
}

static uint32_t read_rgb(struct rb_sample_buffer b, uint64_t x, uint64_t y)
{
    uint32_t color;
    memcpy(&color, b.map + b.offset + y * b.pitch + x * 4, sizeof color);
    return color & 0xffffffu;
}

int rb_source_changes(struct rb_source_grid *last, struct rb_sample_buffer source,
                      int width, int height, uint64_t surface, uint64_t present,
                      int front, int pending)
{
    if (width < 128 || height < 128 || !buffer_valid(source, width, height)) {
        last->valid = false;
        return -1;
    }
    bool pair = last->valid && last->surface == surface &&
                last->present + 1 == present && last->pending == front;
    int changes = 0;
    for (unsigned j = 0; j < 16; j++) {
        uint64_t y = (uint64_t)height * (8 + 3 * j) / 64;
        for (unsigned i = 0; i < 32; i++) {
            uint64_t x = (uint64_t)width * (16 + 3 * i) / 128;
            uint32_t pixel = read_rgb(source, x, y);
            unsigned k = j * 32 + i;
            if (pair && pixel != last->rgb[k])
                changes++;
            last->rgb[k] = pixel;
        }
    }
    last->surface = surface;
    last->present = present;
    last->pending = pending;
    last->valid = true;
    return pair ? changes : -1;
}

bool rb_compare_grid(struct rb_sample_buffer front, struct rb_sample_buffer pending,
                     int width, int height, rb_rect view, struct rb_grid_comparison *result)
{
    if (!result || view.x < 0 || view.y < 0 || view.w < 128 || view.h < 128 ||
        (int64_t)view.x + view.w > width || (int64_t)view.y + view.h > height ||
        !buffer_valid(front, width, height) || !buffer_valid(pending, width, height))
        return false;

    for (unsigned j = 0; j < 16; j++) {
        uint64_t y = view.y + (uint64_t)view.h * (8 + 3 * j) / 64;
        for (unsigned i = 0; i < 32; i++) {
            uint64_t x = view.x + (uint64_t)view.w * (16 + 3 * i) / 128;
            uint32_t a = read_rgb(front, x, y), b = read_rgb(pending, x, y);
            unsigned pairs = j * 32 + i + 1;
            if (a != b || pairs == 512) {
                *result = (struct rb_grid_comparison){pairs, a, b};
                return true;
            }
        }
    }
    return false;
}

static bool row_valid(const struct rb_sample_row *r, int width, int height)
{
    return r && width > 0 && height > 0 && r->x >= 0 && r->y >= 0 &&
        r->step > 0 && r->count > 0 && r->count <= RB_SAMPLE_MAX &&
        r->y < height && (int64_t)r->x + (int64_t)r->step * (r->count - 1) < width;
}

bool rb_sample_row_parse(const char *text, struct rb_sample_row *row)
{
    if (!text || !row)
        return false;
    int fields[4];
    for (int i = 0; i < 4; i++) {
        if (*text < '0' || *text > '9')
            return false;
        char *end;
        errno = 0;
        long value = strtol(text, &end, 10);
        if (errno || value < 0 || value >= 16384 || *end != (i == 3 ? '\0' : ','))
            return false;
        fields[i] = (int)value;
        text = end + (i < 3);
    }
    struct rb_sample_row r = {fields[0], fields[1], fields[2], fields[3]};
    if (!row_valid(&r, 16384, 16384))
        return false;
    *row = r;
    return true;
}

bool rb_sample_row_translate(const struct rb_sample_row *native, rb_rect viewport,
                             int native_w, int native_h, int frame_w, int frame_h,
                             struct rb_sample_row *frame)
{
    if (!frame || !row_valid(native, native_w, native_h) ||
        viewport.w != native_w || viewport.h != native_h ||
        viewport.x < 0 || viewport.y < 0 ||
        (int64_t)viewport.x + viewport.w > frame_w ||
        (int64_t)viewport.y + viewport.h > frame_h)
        return false;
    *frame = *native;
    frame->x += viewport.x;
    frame->y += viewport.y;
    return row_valid(frame, frame_w, frame_h);
}

bool rb_sample_row_read(const uint8_t *map, uint64_t size, uint32_t pitch, uint32_t offset,
                        int width, int height, const struct rb_sample_row *row,
                        uint32_t pixels[RB_SAMPLE_MAX])
{
    if (!map || !pixels || !row_valid(row, width, height) || (uint64_t)width * 4 > pitch)
        return false;
    uint64_t last = (uint64_t)row->x + (uint64_t)row->step * (row->count - 1);
    uint64_t begin = (uint64_t)offset + (uint64_t)row->y * pitch;
    if (begin + last * 4 + 4 > size)
        return false;
    for (int i = 0; i < row->count; i++) {
        const uint8_t *p = map + begin + ((uint64_t)row->x + (uint64_t)row->step * i) * 4;
        pixels[i] = (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16;
    }
    return true;
}

bool rb_compare_motion(struct rb_motion_grid *last, const uint32_t *shadow,
                       struct rb_sample_buffer front, struct rb_sample_buffer pending,
                       int width, int height, rb_rect view, uint64_t surface,
                       uint64_t present, int outgoing, int incoming,
                       struct rb_motion_sample *sample)
{
    if (!shadow || outgoing < 0 || incoming < 0 || outgoing == incoming ||
        view.x < 0 || view.y < 0 || view.w < 128 || view.h < 128 ||
        (int64_t)view.x + view.w > width || (int64_t)view.y + view.h > height ||
        !buffer_valid(front, width, height) || !buffer_valid(pending, width, height)) {
        last->valid = false;
        return false;
    }
    bool seek = sample && last->valid && last->surface == surface &&
                last->present + 1 == present && last->pending == outgoing &&
                last->view.x == view.x && last->view.y == view.y &&
                last->view.w == view.w && last->view.h == view.h;
    bool found = false;
    /* Stay inside the same central 3/4 as the fixed grid. Read at most
     * one additional pair from the potentially uncached scanout maps. */
    for (unsigned j = 0; j < 112; j++) {
        int y = view.y + (uint64_t)view.h * (39 + 2 * j) / 300;
        for (unsigned i = 0; i < 90; i++) {
            int x = view.x + (uint64_t)view.w * (61 + 4 * i) / 480;
            uint32_t pixel = shadow[(size_t)y * width + x] & 0xffffffu;
            if (seek && pixel != last->rgb[j][i]) {
                uint32_t a = read_rgb(front, x, y), b = read_rgb(pending, x, y);
                if (a != b && a == last->rgb[j][i] && b == pixel) {
                    *sample = (struct rb_motion_sample){x, y, a, b};
                    found = true;
                }
                seek = false;
            }
            last->rgb[j][i] = pixel;
        }
    }
    last->view = view;
    last->surface = surface;
    last->present = present;
    last->pending = incoming;
    last->valid = true;
    return found;
}
