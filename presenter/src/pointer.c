#include "pointer.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

static int32_t axis(double *remainder, double motion)
{
    double total = *remainder + motion;
    if (total >= 32767 || total <= -32767) {
        *remainder = 0;
        return total > 0 ? 32767 : -32767;
    }
    int32_t pixels = (int32_t)total;
    *remainder = total - pixels;
    return pixels;
}

bool rb_pointer_relative(struct rb_pointer_delta *remainder, double dx, double dy,
                         double gain, double ratio, int32_t *x, int32_t *y)
{
    *x = *y = 0;
    if (!isfinite(dx) || !isfinite(dy) || !isfinite(gain) || !isfinite(ratio) ||
        gain <= 0 || ratio <= 0) {
        *remainder = (struct rb_pointer_delta){0};
        return false;
    }
    *x = axis(&remainder->x, dx * gain / ratio);
    *y = axis(&remainder->y, dy * gain / ratio);
    return *x || *y;
}

static double clamp_axis(double v, int extent)
{
    double max = extent > 0 ? extent - 1 : 0;
    return v < 0 ? 0 : (v > max ? max : v);
}

static double abs_axis(double *at, double target, int extent, double gain)
{
    target = clamp_axis(target, extent);
    /* Whole pixels from rounded positions: fractions never add up to drift. */
    double d = ((double)lround(target) - (double)lround(clamp_axis(*at, extent))) * gain;
    if (d < 0 && target <= 0)
        d -= extent;
    else if (d > 0 && target >= extent - 1)
        d += extent;
    *at = target;
    return d;
}

bool rb_pointer_abs_to_rel(struct rb_pointer_delta *at, double x, double y, int w, int h, double gain,
                           struct rb_pointer_delta *move)
{
    *move = (struct rb_pointer_delta){0};
    if (!isfinite(x) || !isfinite(y) || w <= 0 || h <= 0 || !isfinite(gain) || gain <= 0)
        return false;
    if (!isfinite(at->x) || !isfinite(at->y))
        *at = (struct rb_pointer_delta){x, y}; /* nothing known: no jump */
    move->x = abs_axis(&at->x, x, w, gain);
    move->y = abs_axis(&at->y, y, h, gain);
    return move->x != 0 || move->y != 0;
}

void rb_pointer_rel_track(struct rb_pointer_delta *at, double dx, double dy, int w, int h)
{
    if (!isfinite(at->x) || !isfinite(at->y) || !isfinite(dx) || !isfinite(dy))
        return;
    at->x = clamp_axis(at->x + dx, w);
    at->y = clamp_axis(at->y + dy, h);
}

/* Counts in one report -> pixels moved, Mac OS X 10.2.8 at its standard
 * tracking speed under QEMU's usb-mouse (one report per 20-60 ms, any
 * spacing gives the same result; 2026-12 lab measurement). */
static const struct {
    double counts, pixels;
} osx_curve[] = {
    {0, 0},       {1, 0.12},   {2, 0.26},    {3, 0.59},   {4, 1.25},   {6, 2.58},   {8, 3.92},  {12, 6.55},
    {16, 9.22},   {24, 14.5},  {32, 24.67},  {48, 54.7},  {64, 89.5},  {96, 154.5}, {127, 202.3},
};
#define OSX_CURVE_N (sizeof osx_curve / sizeof osx_curve[0])

double rb_osx_report_pixels(double counts)
{
    if (!(counts > 0))
        return 0;
    if (counts >= RB_OSX_REPORT_MAX)
        return osx_curve[OSX_CURVE_N - 1].pixels * counts / RB_OSX_REPORT_MAX;
    size_t i = 1;
    while (osx_curve[i].counts < counts)
        i++;
    double t = (counts - osx_curve[i - 1].counts) / (osx_curve[i].counts - osx_curve[i - 1].counts);
    return osx_curve[i - 1].pixels + t * (osx_curve[i].pixels - osx_curve[i - 1].pixels);
}

double rb_osx_report_counts(double pixels)
{
    if (!(pixels > 0))
        return 0;
    if (pixels >= osx_curve[OSX_CURVE_N - 1].pixels)
        return RB_OSX_REPORT_MAX;
    size_t i = 1;
    while (osx_curve[i].pixels < pixels)
        i++;
    double t = (pixels - osx_curve[i - 1].pixels) / (osx_curve[i].pixels - osx_curve[i - 1].pixels);
    return osx_curve[i - 1].counts + t * (osx_curve[i].counts - osx_curve[i - 1].counts);
}

static double report_size(double x, double y)
{
    x = fabs(x);
    y = fabs(y);
    return x > y ? x + y / 2 : y + x / 2;
}

void rb_osx_report_move(int32_t cx, int32_t cy, double *px, double *py)
{
    double size = report_size(cx, cy);
    double k = size > 0 ? rb_osx_report_pixels(size) / size : 0;
    *px = cx * k;
    *py = cy * k;
}

static int32_t report_axis(double *frac, double v, int32_t max_step)
{
    v += *frac;
    int32_t c = (int32_t)v; /* toward zero: the remainder keeps its sign */
    if (c > max_step)
        c = max_step;
    else if (c < -max_step)
        c = -max_step;
    *frac = fabs(v - c) < 1 ? v - c : 0;
    return c;
}

bool rb_osx_next_report(struct rb_pointer_delta *pending, struct rb_pointer_delta *frac, int32_t *cx, int32_t *cy)
{
    *cx = *cy = 0;
    if (!isfinite(pending->x) || !isfinite(pending->y) || !isfinite(frac->x) || !isfinite(frac->y)) {
        *pending = *frac = (struct rb_pointer_delta){0};
        return false;
    }
    double size = report_size(pending->x, pending->y);
    if (size < 0.5)
        return false;
    double k = rb_osx_report_counts(size) / size;
    *cx = report_axis(&frac->x, pending->x * k, RB_OSX_REPORT_MAX);
    *cy = report_axis(&frac->y, pending->y * k, RB_OSX_REPORT_MAX);
    if (!*cx && !*cy)
        return false;
    double mx, my;
    rb_osx_report_move(*cx, *cy, &mx, &my);
    pending->x -= mx;
    pending->y -= my;
    return true;
}

bool rb_pointer_rel_step(struct rb_pointer_delta *pending, struct rb_pointer_delta *frac, int32_t max_step,
                         int32_t *cx, int32_t *cy)
{
    *cx = *cy = 0;
    if (!isfinite(pending->x) || !isfinite(pending->y) || !isfinite(frac->x) || !isfinite(frac->y) || max_step <= 0) {
        *pending = *frac = (struct rb_pointer_delta){0};
        return false;
    }
    *frac = (struct rb_pointer_delta){0};
    if (fabs(pending->x) < 0.5 && fabs(pending->y) < 0.5)
        return false;
    long long sx = fabs(pending->x) >= 0.5 ? llround(pending->x) : 0;
    long long sy = fabs(pending->y) >= 0.5 ? llround(pending->y) : 0;
    if (sx > max_step)
        sx = max_step;
    else if (sx < -max_step)
        sx = -max_step;
    if (sy > max_step)
        sy = max_step;
    else if (sy < -max_step)
        sy = -max_step;
    *cx = (int32_t)sx;
    *cy = (int32_t)sy;
    if (!*cx && !*cy)
        return false;
    pending->x -= *cx;
    pending->y -= *cy;
    return true;
}

double rb_mouse_dpi(const char *property)
{
    if (!property)
        return 1000;
    const char *default_entry = strchr(property, '*');
    const char *entry = default_entry ? default_entry + 1 : property;
    char *end;
    long dpi = strtol(entry, &end, 10);
    if (end == entry || (*end && *end != '@' && *end != ' ') || dpi < RB_MOUSE_DPI_MIN || dpi > RB_MOUSE_DPI_MAX)
        return 1000;
    return dpi;
}

bool rb_pointer_native(struct rb_pointer_delta *remainder, const struct rb_mouse_motion *mouse,
                       int override_dpi, double gain, int32_t *x, int32_t *y)
{
    /* 200 counts/inch is QEMU's default ADB mouse handler resolution.
     * Use the same nominal resolution for its generic USB mouse. The guest
     * owns acceleration, so this conversion uses neither velocity nor screen fit. */
    double dpi = override_dpi ? override_dpi : mouse->dpi;
    return rb_pointer_relative(remainder, mouse->dx, mouse->dy, gain, dpi / 200, x, y);
}
