#include "desktop.h"
#include <stdlib.h>
#include <string.h>

void rb_desktop_free(struct rb_desktop *d)
{
    free(d->pixels);
    *d = (struct rb_desktop){0};
}

rb_rect rb_desktop_copy(struct rb_desktop *d, const struct rb_guest *g, bool second, rb_rect area)
{
    rb_rect dst = second ? d->second : d->main;
    if (!d->pixels || !g->px || g->pid != d->pid || strcmp(g->session, d->session) ||
        g->width != dst.w || g->height != dst.h)
        return (rb_rect){0};
    area = rb_rect_clip(area, dst.w, dst.h);
    if (rb_rect_empty(area))
        return area;
    for (int y = area.y; y < area.y + area.h; y++)
        memcpy(d->pixels + (size_t)(dst.y + y) * d->w + dst.x + area.x,
               g->px + (size_t)y * g->stride_px + area.x, (size_t)area.w * 4);
    area.x += dst.x;
    area.y += dst.y;
    return area;
}

bool rb_desktop_sync(struct rb_desktop *d, const struct rb_guest *a, const struct rb_guest *b,
                     enum rb_position position)
{
    bool active = d->pixels != NULL;
    if (!a->px || !b->px || !a->peer_pid || a->peer_pid != b->peer_pid ||
        !a->pid || a->pid != b->pid || strcmp(a->session, b->session)) {
        rb_desktop_free(d);
        return active;
    }
    rb_rect main = {position == RB_LEFT ? b->width : 0, position == RB_ABOVE ? b->height : 0, a->width, a->height};
    rb_rect second = {position == RB_RIGHT ? a->width : 0, position == RB_BELOW ? a->height : 0, b->width, b->height};
    if (active && d->pid == a->pid && !strcmp(a->session, d->session) &&
        !memcmp(&main, &d->main, sizeof main) && !memcmp(&second, &d->second, sizeof second))
        return false;
    rb_rect box = rb_rect_union(main, second);
    /* Bound both dimensions and the tap allocation even for a malformed peer. */
    uint32_t *pixels = NULL;
    if (box.w <= RBD_MAX_DIM && box.h <= RBD_MAX_DIM && (size_t)box.w * box.h <= 16 * 1024 * 1024)
        pixels = calloc((size_t)box.w * box.h, sizeof *pixels);
    rb_desktop_free(d);
    if (!pixels)
        return active;
    *d = (struct rb_desktop){.pixels = pixels, .w = box.w, .h = box.h,
                             .main = main, .second = second, .pid = a->pid};
    memcpy(d->session, a->session, sizeof d->session);
    rb_desktop_copy(d, a, false, (rb_rect){0, 0, a->width, a->height});
    rb_desktop_copy(d, b, true, (rb_rect){0, 0, b->width, b->height});
    return true;
}

/* In the unused band beside a smaller display stay on its nearest edge. */
void rb_desktop_clamp(const struct rb_desktop *d, int *x, int *y)
{
    rb_rect r = d->main;
    if (*x < r.x || *x >= r.x + r.w || *y < r.y || *y >= r.y + r.h) {
        rb_rect b = d->second;
        if (b.x != r.x ? (*x >= b.x && *x < b.x + b.w) : (*y >= b.y && *y < b.y + b.h))
            r = b;
    }
    if (*x < r.x) *x = r.x;
    if (*y < r.y) *y = r.y;
    if (*x >= r.x + r.w) *x = r.x + r.w - 1;
    if (*y >= r.y + r.h) *y = r.y + r.h - 1;
}
