#include "desktop.h"
#include <assert.h>
#include <string.h>

int main(void)
{
    uint32_t a[] = {1, 2, 0, 3, 4, 0}, b[] = {5, 6, 0};
    struct rb_guest first = {.pid=42, .peer_pid=42, .session="a", .px=a, .width=2, .height=2, .stride_px=3};
    struct rb_guest other = {.pid=42, .peer_pid=42, .session="b", .px=b, .width=2, .height=1, .stride_px=3};
    struct rb_desktop d = {0};
    assert(!rb_desktop_sync(&d, &first, &other, RB_LEFT));
    strcpy(other.session, "a");
    assert(rb_desktop_sync(&d, &first, &other, RB_LEFT));
    assert(!rb_desktop_sync(&d, &first, &other, RB_LEFT));
    assert(d.w == 4 && d.h == 2);
    assert(!memcmp(d.pixels, (uint32_t[]){5,6,1,2,0,0,3,4}, 32));
    int x = 1, y = 1;
    rb_desktop_clamp(&d, &x, &y);
    assert(x == 1 && y == 0);
    a[1] = 7;
    rb_rect r = rb_desktop_copy(&d, &first, false, (rb_rect){1,0,10,1});
    assert(r.x == 3 && r.w == 1 && d.pixels[3] == 7);
    assert(rb_desktop_sync(&d, &first, &other, RB_RIGHT));
    assert(d.pixels[2] == 5);
    assert(rb_desktop_sync(&d, &first, &other, RB_BELOW));
    assert(d.pixels[4] == 5);
    assert(rb_desktop_sync(&d, &first, &other, RB_ABOVE));
    assert(d.pixels[2] == 1 && d.h == 3 && d.w == 2);
    other.pid++;
    assert(rb_desktop_sync(&d, &first, &other, RB_ABOVE));
    assert(!d.pixels);
    return 0;
}
