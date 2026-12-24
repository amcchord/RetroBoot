#include "pointer.h"
#include "guest.h"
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

void rb_pointer_panel_move(double *x, double *y, double dx, double dy, double speed, int w, int h)
{
    *x = clamp_axis(*x + dx * speed, w);
    *y = clamp_axis(*y + dy * speed, h);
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
    /* Keep exact half pixels for the next input. Otherwise rounding +0.5
     * to 1 leaves -0.5, then -1 leaves +0.5 forever. The presenter waits
     * for this queue to drain before sending any pending clicks. */
    *cx = fabs(pending->x) > 0.5 ? (int32_t)lround(fmax(-max_step, fmin(max_step, pending->x))) : 0;
    *cy = fabs(pending->y) > 0.5 ? (int32_t)lround(fmax(-max_step, fmin(max_step, pending->y))) : 0;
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

void rb_pointer_router_mode(struct rb_pointer_router *r, bool relative, bool game)
{
    r->relative_supported = true;
    game = relative && game;
    if (r->relative_pointer == relative && r->game_mouse == game)
        return;
    r->game_mouse = game;
    r->relative_pointer = relative;
    r->mouse_remainder = r->relative_remainder = (struct rb_pointer_delta){0};
    /* Do not deliver stale PS/2 deltas after VMMouse starts. Leave queued
     * buttons on the report timer so a release can still reach the guest. */
    r->rel_pending = r->rel_frac = (struct rb_pointer_delta){0};
    if (relative)
        r->rel_at = (struct rb_pointer_delta){r->gx, r->gy};
    else
        r->native_cursor = false;
}

bool rb_pointer_router_report(const struct rb_pointer_router *r, struct rb_pointer_delta *pending,
                              struct rb_pointer_delta *frac, int32_t *x, int32_t *y)
{
    if (r->classic_guest || r->winpc)
        return rb_pointer_rel_step(pending, frac, RB_OSX_REPORT_MAX, x, y);
    return rb_osx_next_report(pending, frac, x, y);
}

void rb_pointer_router_set_classic(struct rb_pointer_router *r, bool classic_guest)
{
    r->classic_guest = classic_guest;
    if (!classic_guest) {
        r->native_cursor = false;
        r->mouse_remainder = (struct rb_pointer_delta){0};
    }
}

void rb_pointer_router_set_legacy_mouse(struct rb_pointer_router *r, bool legacy_mouse)
{
    r->legacy_mouse = legacy_mouse;
    if (!legacy_mouse || !r->classic_guest) {
        r->native_cursor = false;
        r->mouse_remainder = (struct rb_pointer_delta){0};
    }
}

void rb_pointer_router_clamp(struct rb_pointer_router *r, int guest_w, int guest_h, bool has_surface)
{
    double maxx = has_surface && guest_w > 0 ? guest_w - 1 : 0;
    double maxy = has_surface && guest_h > 0 ? guest_h - 1 : 0;
    if (r->gx < 0) r->gx = 0;
    if (r->gy < 0) r->gy = 0;
    if (r->gx > maxx) r->gx = maxx;
    if (r->gy > maxy) r->gy = maxy;
}

bool rb_pointer_router_send(struct rb_pointer_router *r, struct rb_guest *guest, bool can_send,
                            int guest_w, int guest_h, bool *need_rel_report)
{
    if (need_rel_report)
        *need_rel_report = false;
    if (!r->pointer_dirty)
        return false;
    r->pointer_dirty = false;
    r->relative_remainder = (struct rb_pointer_delta){0};
    if (can_send && guest) {
        if (r->extended) {
            /* The dual Quadra backend accepts signed desktop coordinates.
             * Keep physical mouse reports relative for native ADB tracking. */
            rb_guest_send_pointer(guest, (uint32_t)((int)r->gx - r->main_x),
                                  (uint32_t)((int)r->gy - r->main_y));
        } else if (rb_pointer_abs_as_relative(r)) {
            struct rb_pointer_delta move;
            if (rb_pointer_abs_to_rel(&r->rel_at, r->gx, r->gy, guest_w, guest_h, r->speed, &move)) {
                r->rel_pending.x += move.x;
                r->rel_pending.y += move.y;
                if (need_rel_report)
                    *need_rel_report = true;
            }
        } else {
            rb_guest_send_pointer(guest, (uint32_t)r->gx, (uint32_t)r->gy);
        }
        r->native_cursor = false;
        r->mouse_remainder = (struct rb_pointer_delta){0};
        r->pointer_sent = true;
        return true;
    }
    return false;
}

void rb_pointer_router_motion(struct rb_pointer_router *r, struct rb_guest *guest, bool guest_active,
                              bool has_surface, int guest_w, int guest_h, double dx, double dy,
                              double ratio, const struct rb_mouse_motion *mouse, bool *need_rel_report)
{
    if (need_rel_report)
        *need_rel_report = false;
    if (!r->classic_guest && r->native_cursor) {
        r->native_cursor = false;
        r->mouse_remainder = (struct rb_pointer_delta){0};
    }
    bool g = guest_active && has_surface && guest;
    /* Mac OS 9 can poll a USB mouse alongside its absolute tablet. Send
     * trackpad and pointing-stick movement to that mouse so InputSprocket
     * games receive deltas even at the desktop edge. Keep libinput's
     * acceleration and scaling for these devices, independent of mouse DPI. */
    bool dual = r->relative_pointer && !r->relative_only && !r->extended;
    if (g && r->legacy_mouse && r->classic_guest && r->relative_supported && (mouse || dual)) {
        rb_pointer_router_send(r, guest, g, guest_w, guest_h, need_rel_report);
        int32_t x, y;
        bool moved = mouse ? rb_pointer_native(&r->mouse_remainder, mouse, r->mouse_dpi, r->speed, &x, &y)
                           : rb_pointer_relative(&r->relative_remainder, dx, dy, r->speed, ratio, &x, &y);
        if (moved) {
            r->native_cursor = true;
            r->pointer_sent = false;
            rb_guest_send_relative(guest, x, y);
            /* A following tablet or web click must start from the latest
             * position on Macs with no absolute pointer device. */
            if (rb_pointer_abs_as_relative(r))
                rb_pointer_rel_track(&r->rel_at, x, y, guest_w, guest_h);
        }
    } else {
        if (!r->native_cursor) {
            r->gx += dx * r->speed / ratio;
            r->gy += dy * r->speed / ratio;
            rb_pointer_router_clamp(r, guest_w, guest_h, has_surface);
        }
        if (g && (rb_pointer_abs_as_relative(r) || r->native_cursor)) {
            rb_pointer_router_send(r, guest, g, guest_w, guest_h, need_rel_report);
            int32_t x, y;
            if (rb_pointer_relative(&r->relative_remainder, dx, dy, r->speed, ratio, &x, &y)) {
                rb_guest_send_relative(guest, x, y);
                if (rb_pointer_abs_as_relative(r)) {
                    double mx = x, my = y;
                    if (!r->classic_guest && !r->winpc)
                        rb_osx_report_move(x, y, &mx, &my);
                    rb_pointer_rel_track(&r->rel_at, mx, my, guest_w, guest_h);
                }
            }
        } else if (!r->native_cursor) {
            r->relative_remainder = (struct rb_pointer_delta){0};
            r->pointer_dirty = true;
        }
    }
}

void rb_pointer_router_motion_abs(struct rb_pointer_router *r, bool update_guest, double gx, double gy)
{
    if (!r->classic_guest && r->native_cursor) {
        r->native_cursor = false;
        r->mouse_remainder = (struct rb_pointer_delta){0};
    }
    if (update_guest) {
        r->gx = gx;
        r->gy = gy;
        r->pointer_dirty = true;
    }
}

const char *rb_pointer_router_nudge(struct rb_pointer_router *r, struct rb_guest *guest,
                                    int guest_w, int guest_h, int *nudge_x, int *nudge_y, int *nudge_rel)
{
    enum { NUDGE_REL_PX = 4 };
    if (!r->classic_guest && r->native_cursor) {
        r->native_cursor = false;
        r->mouse_remainder = (struct rb_pointer_delta){0};
    }
    if (r->native_cursor)
        return "guest owns the cursor position";
    int x = (int)lround(r->gx), y = (int)lround(r->gy);
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x >= guest_w) x = guest_w - 1;
    if (y >= guest_h) y = guest_h - 1;
    int nx = x + 1 < guest_w ? x + 1 : (x > 0 ? x - 1 : x);
    *nudge_x = x;
    *nudge_y = y;
    *nudge_rel = 0;
    if (rb_pointer_abs_as_relative(r)) {
        *nudge_x = (int)lround(r->rel_at.x);
        *nudge_y = (int)lround(r->rel_at.y);
        int step = *nudge_x + NUDGE_REL_PX < guest_w ? NUDGE_REL_PX : -NUDGE_REL_PX;
        *nudge_rel = -step;
        rb_guest_send_relative(guest, step, 0);
        return NULL;
    }
    rb_guest_send_pointer(guest, (uint32_t)nx, (uint32_t)y);
    return NULL;
}
