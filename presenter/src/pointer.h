#pragma once
#include <stdbool.h>
#include <stdint.h>

/* Fractional pixels survive slow trackpad motion and integer screen scaling. */
struct rb_pointer_delta { double x, y; };
/* Panel coordinates use output pixels, before the UI scale is applied. */
void rb_pointer_panel_move(double *x, double *y, double dx, double dy, double speed, int w, int h);
bool rb_pointer_relative(struct rb_pointer_delta *remainder, double dx, double dy,
                         double gain, double ratio, int32_t *x, int32_t *y);

/* A guest with only a relative mouse (Mac OS X 10.2's USB mouse; QEMU's
 * pointer-mode "relative") drops absolute positions, so a tablet, touchscreen,
 * VM's absolute pointer or the web screen moves it by the difference from
 * where earlier moves left its cursor (`at`, guest pixels), times `gain`
 * (Pointer speed). Reaching an edge of the w x h screen adds one more screen
 * width or height toward it: Mac OS stops its cursor at that edge, so the two
 * line up again whatever the moves before did. Updates `at`; *move is in
 * guest pixels; false when there is nothing to move. */
bool rb_pointer_abs_to_rel(struct rb_pointer_delta *at, double x, double y, int w, int h, double gain,
                           struct rb_pointer_delta *move);
/* Follows other moves of such a guest's cursor (clamped to its w x h screen). */
void rb_pointer_rel_track(struct rb_pointer_delta *at, double dx, double dy, int w, int h);

/* Mac OS X 10.2 accelerates each USB mouse report by its size alone (the
 * larger axis plus half the smaller, in counts; IOHIPointing), not by time.
 * These map between counts in one report and the pixels Mac OS moves for them,
 * measured at Jaguar's standard tracking speed (pointer.c). Sending
 * rb_osx_report_counts(pixels) once per report makes its cursor follow an
 * absolute pointer instead of lagging 40-90 % behind on slow moves. */
#define RB_OSX_REPORT_MAX 127 /* a HID mouse report's largest count per axis */
double rb_osx_report_pixels(double counts);
double rb_osx_report_counts(double pixels);
/* The pixels Mac OS moves for one report of (cx, cy) counts. */
void rb_osx_report_move(int32_t cx, int32_t cy, double *px, double *py);
/* The next report toward `pending` guest pixels: its counts, with what Mac OS
 * moves for them taken off `pending`; `frac` keeps the fractional counts.
 * False (nothing to send) while less than half a pixel is pending. */
bool rb_osx_next_report(struct rb_pointer_delta *pending, struct rb_pointer_delta *frac, int32_t *cx, int32_t *cy);
/* Direct relative step for ADB, quadrature and PS/2. The residual of at
 * most half a pixel per axis carries over until the next input. */
bool rb_pointer_rel_step(struct rb_pointer_delta *pending, struct rb_pointer_delta *frac, int32_t max_step,
                         int32_t *cx, int32_t *cy);

struct rb_mouse_motion {
    double dx, dy; /* raw sensor counts */
    double dpi;
};

#define RB_MOUSE_DPI_MIN 100
#define RB_MOUSE_DPI_MAX 100000

/* Default resolution from udev's MOUSE_DPI property, or 1000 if unknown. */
double rb_mouse_dpi(const char *property);
/* Convert physical travel to a 200-DPI virtual mouse report. */
bool rb_pointer_native(struct rb_pointer_delta *remainder, const struct rb_mouse_motion *mouse,
                       int override_dpi, double gain, int32_t *x, int32_t *y);

struct rb_guest;

/* Guest pointer routing state shared between presenter.c and unit tests. */
struct rb_pointer_router {
    bool classic_guest;
    bool winpc; /* PS/2 fallback on Win3.11/95, never the Jaguar transfer curve */
    bool legacy_mouse;
    bool relative_supported;
    bool relative_pointer;
    bool game_mouse; /* Explicit PS/2 request from a foreground Win98 game. */
    bool relative_only, extended;
    int main_x, main_y; /* Origin in the combined Remote Screen surface. */
    bool native_cursor;
    bool pointer_dirty;
    bool pointer_sent;
    int mouse_dpi;
    double speed;
    double gx, gy;
    struct rb_pointer_delta relative_remainder;
    struct rb_pointer_delta mouse_remainder;
    struct rb_pointer_delta rel_at;
    struct rb_pointer_delta rel_pending;
    struct rb_pointer_delta rel_frac;
};

static inline bool rb_pointer_abs_as_relative(const struct rb_pointer_router *r)
{
    return (r->relative_only || r->extended || (r->winpc && r->game_mouse)) && r->relative_pointer;
}

void rb_pointer_router_mode(struct rb_pointer_router *r, bool relative, bool game);
bool rb_pointer_router_report(const struct rb_pointer_router *r, struct rb_pointer_delta *pending,
                              struct rb_pointer_delta *frac, int32_t *x, int32_t *y);
void rb_pointer_router_set_classic(struct rb_pointer_router *r, bool classic_guest);
void rb_pointer_router_set_legacy_mouse(struct rb_pointer_router *r, bool legacy_mouse);
void rb_pointer_router_clamp(struct rb_pointer_router *r, int guest_w, int guest_h, bool has_surface);
bool rb_pointer_router_send(struct rb_pointer_router *r, struct rb_guest *guest, bool can_send,
                            int guest_w, int guest_h, bool *need_rel_report);
void rb_pointer_router_motion(struct rb_pointer_router *r, struct rb_guest *guest, bool guest_active,
                              bool has_surface, int guest_w, int guest_h, double dx, double dy,
                              double ratio, const struct rb_mouse_motion *mouse, bool *need_rel_report);
void rb_pointer_router_motion_abs(struct rb_pointer_router *r, bool update_guest, double gx, double gy);
const char *rb_pointer_router_nudge(struct rb_pointer_router *r, struct rb_guest *guest,
                                    int guest_w, int guest_h, int *nudge_x, int *nudge_y, int *nudge_rel);
