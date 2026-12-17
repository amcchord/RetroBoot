#include "pen.h"
#include "guest.h"

#include <math.h>

static uint32_t axis(double pos)
{
    return (uint32_t)lround(fmin(1, fmax(0, pos)) * 65535);
}

bool rb_pen_sample(struct rb_pen *pen, struct rb_guest *guest, bool ready, uintptr_t device,
                   bool prox, double x, double y, double pressure, int tip, int barrel)
{
    if (pen->owner && pen->owner != device)
        return false;
    if (!prox || !ready || !isfinite(pressure) || !device) {
        if (pen->owner) {
            *pen = (struct rb_pen){0};
            rb_guest_send_pen(guest, 0, 0);
        }
        return false;
    }
    pen->owner = device;
    if (isfinite(x) && isfinite(y)) {
        pen->xy = axis(x) | (axis(y) << 16);
        pen->positioned = true;
    }
    if (tip >= 0)
        pen->tip = tip;
    if (barrel >= 0)
        pen->barrel = barrel;
    /* Report 2 encodes pressure as -127..127. Keep hover at -127
     * and contact above the PenPartner's -80 tip threshold. */
    uint32_t force = pen->tip ? 48 + (uint32_t)lround(fmin(1, fmax(0, pressure)) * 206) : 0;
    if (pen->positioned)
        rb_guest_send_pen(guest, pen->xy, force | 0x100u | (pen->barrel ? 0x200u : 0));
    return true;
}
