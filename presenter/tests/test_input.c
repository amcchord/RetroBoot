#include <math.h>
#include "input.h"
#include "rbtest.h"

static void test_legacy_mouse_props(void)
{
    /* Only mice use legacy DPI scaling. TrackPoints can also advertise ID_INPUT_MOUSE. */
    CHECK(rb_input_legacy_mouse_props("1", NULL, NULL));
    CHECK(!rb_input_legacy_mouse_props("1", NULL, "1"));
    CHECK(!rb_input_legacy_mouse_props(NULL, NULL, "1"));
    CHECK(!rb_input_legacy_mouse_props("0", NULL, "1"));
    CHECK(rb_input_legacy_mouse_props("1", "0", "0"));
    CHECK(!rb_input_legacy_mouse_props(NULL, "1", NULL));
    CHECK(!rb_input_legacy_mouse_props("1", "1", NULL));
    CHECK(!rb_input_legacy_mouse_props(NULL, "1", "1"));
    CHECK(!rb_input_legacy_mouse_props(NULL, NULL, NULL));
    CHECK(!rb_input_legacy_mouse_props("0", NULL, NULL));
    CHECK(rb_input_legacy_mouse_props("1", "0", NULL));
}

static void test_scroll_filter_finger(void)
{
    struct rb_scroll_filter f = {0};
    bool ev = false, eh = false;
    double v120 = 0, h120 = 0;

    /* Small sub-deadzone wiggle stays silent. */
    rb_scroll_filter_finger(&f, true, 1.0, true, 0.8, &ev, &v120, &eh, &h120);
    CHECK(!ev && !eh);
    CHECK(f.axis == RB_SCROLL_AXIS_NONE);

    /* Crossing the deadzone with vertical dominance locks vertical and suppresses slight horizontal drift. */
    rb_scroll_filter_finger(&f, true, 3.0, true, 1.0, &ev, &v120, &eh, &h120);
    CHECK(ev && !eh);
    CHECK(f.axis == RB_SCROLL_AXIS_V);
    CHECK(fabs(v120 - 32.0) < 1e-6); /* (1.0 + 3.0) * 8.0 */

    /* Continued diagonal drift while vertical-locked only emits vertical. */
    rb_scroll_filter_finger(&f, true, 2.0, true, 4.0, &ev, &v120, &eh, &h120);
    CHECK(ev && !eh);
    CHECK(fabs(v120 - 16.0) < 1e-6);

    /* Stop event (0.0 on the locked axis) forwards 0.0 and unlocks for the next gesture. */
    rb_scroll_filter_finger(&f, true, 0.0, false, 0.0, &ev, &v120, &eh, &h120);
    CHECK(ev && v120 == 0.0 && !eh);
    CHECK(f.axis == RB_SCROLL_AXIS_NONE);

    /* Next gesture can immediately lock horizontal cleanly. */
    rb_scroll_filter_finger(&f, true, 0.5, true, -4.0, &ev, &v120, &eh, &h120);
    CHECK(!ev && eh);
    CHECK(f.axis == RB_SCROLL_AXIS_H);
    CHECK(fabs(h120 - (-32.0)) < 1e-6);

    /* Stop event on horizontal unlocks and clears accumulators. */
    rb_scroll_filter_finger(&f, false, 0.0, true, 0.0, &ev, &v120, &eh, &h120);
    CHECK(!ev && eh && h120 == 0.0);
    CHECK(f.axis == RB_SCROLL_AXIS_NONE);
}

int main(void)
{
    test_legacy_mouse_props();
    test_scroll_filter_finger();
    TEST_DONE();
}
