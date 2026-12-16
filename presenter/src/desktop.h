/* Two guest consoles. The combined picture is for Remote Screen and for
 * access to both desktops if either physical display disappears. */
#pragma once
#include "guest.h"

enum rb_position { RB_LEFT, RB_RIGHT, RB_ABOVE, RB_BELOW };

struct rb_desktop {
    uint32_t *pixels;
    rb_rect main, second;
    int w, h;
    uint32_t pid;
    char session[41];
};

/* Return true when the geometry or the owning emulator changed. */
bool rb_desktop_sync(struct rb_desktop *d, const struct rb_guest *main, const struct rb_guest *second,
                     enum rb_position position);
void rb_desktop_free(struct rb_desktop *d);
/* Copy a console-local update. Return the affected rectangle in desktop coordinates. */
rb_rect rb_desktop_copy(struct rb_desktop *d, const struct rb_guest *g, bool second, rb_rect area);
void rb_desktop_clamp(const struct rb_desktop *d, int *x, int *y);
