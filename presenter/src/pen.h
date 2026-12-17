#pragma once
#include <stdbool.h>
#include <stdint.h>

struct rb_guest;

/* One logical PenPartner. Keep the last coordinates for pressure-only,
 * button and tip events. A second device cannot end another pen's stroke. */
struct rb_pen {
    uintptr_t owner;
    bool tip, barrel, positioned;
    uint32_t xy;
};

/* Returns true when the virtual tablet owns this sample. Coordinates
 * are normalized to the guest screen. NAN pressure means a non-pressure tool. */
bool rb_pen_sample(struct rb_pen *pen, struct rb_guest *guest, bool ready, uintptr_t device,
                   bool prox, double x, double y, double pressure, int tip, int barrel);
