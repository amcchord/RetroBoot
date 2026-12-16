#include "drm.h"
#include "rbtest.h"

int main(void)
{
    struct rb_output o = {.refresh = 60, .pending = -1, .on_screen = true, .flip_ok = true};
    o.xf.identity = true;
    CHECK(rb_output_can_pace(&o));
    CHECK_EQ(rb_output_flip_delay_ms(&o, 100000), 0);
    o.last_flip_us = 100000;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 100000), 13);
    CHECK_EQ(rb_output_flip_delay_ms(&o, 108000), 5);
    /* New damage never moves the deadline. The final fraction of a ms
     * rounds down so the timer cannot cause another refresh of waiting. */
    CHECK_EQ(rb_output_flip_delay_ms(&o, 113000), 0);
    CHECK_EQ(rb_output_flip_delay_ms(&o, 117000), 0);
    CHECK_EQ(rb_output_flip_delay_ms(&o, 200000), 0);
    CHECK_EQ(rb_output_flip_delay_ms(&o, 98500), 0);
    CHECK_EQ(rb_output_flip_delay_ms(&o, 99500), 14);
    o.virt = true;
    CHECK(!rb_output_can_pace(&o));
    o.virt = false;
    o.xf.identity = false;
    CHECK(!rb_output_can_pace(&o));
    o.xf.identity = true;
    o.on_screen = false;
    CHECK(!rb_output_can_pace(&o));
    o.on_screen = true;
    o.refresh = 120;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 0);
    o.refresh = 0;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 0);
    o.refresh = 50;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 16);
    o.pending = 1;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 0);
    o.pending = -1;
    o.off = true;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 0);
    o.off = false;
    o.need_modeset = true;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 0);
    o.need_modeset = false;
    o.flip_ok = false;
    CHECK_EQ(rb_output_flip_delay_ms(&o, 101000), 0);
    TEST_DONE();
}
