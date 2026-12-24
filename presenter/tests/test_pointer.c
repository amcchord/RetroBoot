#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#include "guest.h"
#include "pointer.h"
#include "rbtest.h"

static void test_panel_speed(void)
{
    double x = 100, y = 100;
    rb_pointer_panel_move(&x, &y, 8, -6, 1.5, 2496, 1664);
    CHECK(x == 112 && y == 91);
    for (int i = 0; i < 4; ++i)
        rb_pointer_panel_move(&x, &y, 1, -1, 0.25, 2496, 1664);
    CHECK(x == 113 && y == 90);
    rb_pointer_panel_move(&x, &y, -1000, 1000, 4, 2496, 1664);
    CHECK(x == 0 && y == 1663);
    rb_pointer_panel_move(&x, &y, 4, -4, 1, 2496, 1664);
    CHECK(x == 4 && y == 1659);
}

static void test_native_mouse(void)
{
    CHECK_EQ(rb_mouse_dpi(NULL), 1000);
    CHECK_EQ(rb_mouse_dpi("800@125"), 800);
    CHECK_EQ(rb_mouse_dpi("400@125 *64000@1000 3200@500"), 64000);
    CHECK_EQ(rb_mouse_dpi("bogus"), 1000);
    CHECK_EQ(rb_mouse_dpi("0"), 1000);

    struct rb_pointer_delta remainder = {0};
    struct rb_mouse_motion mouse = {40, -20, 800};
    int32_t x, y;
    CHECK(rb_pointer_native(&remainder, &mouse, 0, 1, &x, &y));
    CHECK_EQ(x, 10);
    CHECK_EQ(y, -5);

    /* The same physical movement at 64,000 DPI gives the same reports. */
    mouse = (struct rb_mouse_motion){3200, -1600, 64000};
    CHECK(rb_pointer_native(&remainder, &mouse, 0, 1, &x, &y));
    CHECK_EQ(x, 10);
    CHECK_EQ(y, -5);

    /* A manual DPI overrides an absent/wrong device resolution. */
    mouse = (struct rb_mouse_motion){160, -80, 1000};
    CHECK(!rb_pointer_native(&remainder, &mouse, 64000, 1, &x, &y));
    CHECK(rb_pointer_native(&remainder, &mouse, 64000, 1, &x, &y));
    CHECK_EQ(x, 1);
    CHECK_EQ(y, 0);
    CHECK(!rb_pointer_native(&remainder, &mouse, 64000, 1, &x, &y));
    CHECK(rb_pointer_native(&remainder, &mouse, 64000, 1, &x, &y));
    CHECK_EQ(x, 1);
    CHECK_EQ(y, -1);
    CHECK(rb_pointer_native(&remainder, &mouse, 64000, 4, &x, &y));
    CHECK_EQ(x, 2);
    CHECK_EQ(y, -1);
}

/* #15: an absolute host pointer (VirtualBox Mouse Integration, a USB tablet,
 * a touchscreen, the web screen) driving Mac OS X 10.2's relative USB mouse. */
static bool near(double a, double b, double eps) { return fabs(a - b) <= eps; }

static void test_absolute_to_relative(void)
{
    struct rb_pointer_delta at = {16, 16}, m; /* Mac OS's cursor when it starts */
    /* The first position moves from where Mac OS put its cursor. */
    CHECK(rb_pointer_abs_to_rel(&at, 116, 66, 1024, 768, 1, &m));
    CHECK(m.x == 100 && m.y == 50);
    CHECK(at.x == 116 && at.y == 66);
    /* The same position again moves nothing; small steps move their difference. */
    CHECK(!rb_pointer_abs_to_rel(&at, 116, 66, 1024, 768, 1, &m));
    CHECK(m.x == 0 && m.y == 0);
    CHECK(rb_pointer_abs_to_rel(&at, 113, 70, 1024, 768, 1, &m));
    CHECK(m.x == -3 && m.y == 4);
    /* Fractional positions never accumulate drift: moves sum to whole pixels. */
    double sum = 0;
    for (int i = 1; i <= 10; i++) {
        rb_pointer_abs_to_rel(&at, 113 + i * 0.3, 70, 1024, 768, 1, &m);
        sum += m.x;
        CHECK(m.y == 0);
    }
    CHECK(sum == 3);
    /* Pointer speed scales the move. */
    CHECK(rb_pointer_abs_to_rel(&at, 136, 70, 1024, 768, 1.5, &m));
    CHECK(m.x == 30 && m.y == 0);
    /* Arriving at an edge pushes one more screen toward it, so Mac OS's cursor
     * stops at that edge too (re-aligning after its acceleration); the push
     * is not scaled, so a low Pointer speed still reaches the edge. */
    at = (struct rb_pointer_delta){500, 300};
    CHECK(rb_pointer_abs_to_rel(&at, 0, 300, 1024, 768, 0.5, &m));
    CHECK(m.x == -250 - 1024 && m.y == 0);
    CHECK(!rb_pointer_abs_to_rel(&at, 0, 300, 1024, 768, 1, &m)); /* staying there: nothing */
    CHECK(rb_pointer_abs_to_rel(&at, 1023, 767, 1024, 768, 1, &m));
    CHECK(m.x == 1023 + 1024 && m.y == 467 + 768);
    CHECK(rb_pointer_abs_to_rel(&at, 1000, 0, 1024, 768, 1, &m)); /* the menu bar */
    CHECK(m.x == -23 && m.y == -767 - 768);
    /* Leaving an edge is an ordinary move; positions outside the screen clamp. */
    CHECK(rb_pointer_abs_to_rel(&at, 990, 10, 1024, 768, 1, &m));
    CHECK(m.x == -10 && m.y == 10);
    CHECK(rb_pointer_abs_to_rel(&at, 5000, -40, 1024, 768, 1, &m));
    CHECK(m.x == 33 + 1024 && m.y == -10 - 768);
    CHECK(at.x == 1023 && at.y == 0);
    /* No screen, a broken position or gain: nothing, and the estimate stays. */
    CHECK(!rb_pointer_abs_to_rel(&at, 10, 10, 0, 768, 1, &m));
    CHECK(!rb_pointer_abs_to_rel(&at, NAN, 10, 1024, 768, 1, &m));
    CHECK(!rb_pointer_abs_to_rel(&at, 10, 10, 1024, 768, 0, &m));
    CHECK(at.x == 1023 && at.y == 0);
    /* An unknown estimate starts where the pointer is (no jump). */
    at = (struct rb_pointer_delta){NAN, NAN};
    CHECK(!rb_pointer_abs_to_rel(&at, 300, 200, 1024, 768, 1, &m));
    CHECK(at.x == 300 && at.y == 200);

    /* A relative mouse used in between moves the estimate with Mac OS's cursor. */
    at = (struct rb_pointer_delta){100, 100};
    rb_pointer_rel_track(&at, 25, -30, 1024, 768);
    CHECK(at.x == 125 && at.y == 70);
    rb_pointer_rel_track(&at, -500, 5000, 1024, 768); /* Mac OS stops it at its edges */
    CHECK(at.x == 0 && at.y == 767);
    rb_pointer_rel_track(&at, NAN, 1, 1024, 768);
    CHECK(at.x == 0 && at.y == 767);
    at = (struct rb_pointer_delta){NAN, 5};
    rb_pointer_rel_track(&at, 3, 3, 1024, 768);
    CHECK(isnan(at.x));
}

/* Mac OS X 10.2's per-report acceleration and the paced reports that undo it. */
static void test_osx_reports(void)
{
    /* The measured curve: slow reports move far less than their counts, fast
     * ones more; the inverse maps back. */
    CHECK(near(rb_osx_report_pixels(1), 0.12, 1e-9));
    CHECK(near(rb_osx_report_pixels(16), 9.22, 1e-9));
    CHECK(near(rb_osx_report_pixels(20), (9.22 + 14.5) / 2, 1e-9));
    CHECK(near(rb_osx_report_pixels(127), 202.3, 1e-9));
    CHECK(rb_osx_report_pixels(0) == 0 && rb_osx_report_pixels(-3) == 0 && rb_osx_report_pixels(NAN) == 0);
    for (double c = 0.5; c < 127; c += 0.5)
        CHECK(near(rb_osx_report_counts(rb_osx_report_pixels(c)), c, 1e-9));
    CHECK(rb_osx_report_counts(1000) == RB_OSX_REPORT_MAX);
    CHECK(rb_osx_report_counts(0) == 0 && rb_osx_report_counts(NAN) == 0);
    double mx, my;
    rb_osx_report_move(16, 0, &mx, &my);
    CHECK(near(mx, 9.22, 1e-9) && my == 0);
    rb_osx_report_move(-16, 8, &mx, &my); /* size = 16 + 8 / 2 = 20 */
    double k = rb_osx_report_pixels(20) / 20;
    CHECK(near(mx, -16 * k, 1e-9) && near(my, 8 * k, 1e-9));

    /* A 10-pixel move is one 17-count report, not ten counts' 5.6 pixels. */
    struct rb_pointer_delta pend = {10, 0}, frac = {0}, moved = {0};
    int32_t cx, cy;
    CHECK(rb_osx_next_report(&pend, &frac, &cx, &cy));
    CHECK(cx == 17 && cy == 0);
    CHECK(near(rb_osx_report_counts(10), 16 + 8 * (10 - 9.22) / (14.5 - 9.22), 1e-9));
    CHECK(near(frac.x, rb_osx_report_counts(10) - 17, 1e-9));
    CHECK(fabs(pend.x) < 1 && pend.y == 0);

    /* Any move is delivered as reports of at most 127 counts per axis whose
     * modelled pixels add up to the move (within half a pixel). */
    const struct rb_pointer_delta moves[] = {{0.6, 0}, {-3, 2}, {250, -40}, {-1500, 900}, {37.5, 37.5}};
    for (size_t i = 0; i < sizeof moves / sizeof moves[0]; i++) {
        pend = moves[i];
        frac = moved = (struct rb_pointer_delta){0};
        int reports = 0;
        while (rb_osx_next_report(&pend, &frac, &cx, &cy)) {
            CHECK(abs(cx) <= RB_OSX_REPORT_MAX && abs(cy) <= RB_OSX_REPORT_MAX);
            rb_osx_report_move(cx, cy, &mx, &my);
            moved.x += mx;
            moved.y += my;
            CHECK(++reports < 100);
        }
        CHECK(fabs(pend.x) < 0.5 && fabs(pend.y) < 0.5);
        CHECK(near(moved.x, moves[i].x, 0.5) && near(moved.y, moves[i].y, 0.5));
    }
    /* Under half a pixel waits for more; broken input is dropped. */
    pend = (struct rb_pointer_delta){0.3, -0.2};
    frac = (struct rb_pointer_delta){0};
    CHECK(!rb_osx_next_report(&pend, &frac, &cx, &cy));
    CHECK(pend.x == 0.3 && cx == 0 && cy == 0);
    pend = (struct rb_pointer_delta){NAN, 4};
    CHECK(!rb_osx_next_report(&pend, &frac, &cx, &cy));
    CHECK(pend.x == 0 && pend.y == 0);
    /* Direct uncurved relative stepping for Classic ADB / Old World / Compact 68k */
    struct rb_pointer_delta cpend = {200, -50}, cfrac = {0};
    int32_t ccx, ccy;
    CHECK(rb_pointer_rel_step(&cpend, &cfrac, 127, &ccx, &ccy));
    CHECK_EQ(ccx, 127); CHECK_EQ(ccy, -50);
    CHECK(near(cpend.x, 73, 1e-9) && near(cpend.y, 0, 1e-9));
    CHECK(rb_pointer_rel_step(&cpend, &cfrac, 127, &ccx, &ccy));
    CHECK_EQ(ccx, 73); CHECK_EQ(ccy, 0);
    CHECK(!rb_pointer_rel_step(&cpend, &cfrac, 127, &ccx, &ccy));
    cpend = (struct rb_pointer_delta){0.4, 0.4};
    cfrac = (struct rb_pointer_delta){0};
    CHECK(!rb_pointer_rel_step(&cpend, &cfrac, 127, &ccx, &ccy));
    cpend.x += 0.4;
    CHECK(rb_pointer_rel_step(&cpend, &cfrac, 127, &ccx, &ccy));
    CHECK_EQ(ccx, 1); CHECK_EQ(ccy, 0);
}

/* rel_report() also uses a copy of the next step as a dry run. It must
 * eventually return false so queued button presses reach the guest. */
static void test_fractional_clicks(void)
{
    struct rb_pointer_delta frac = {0}, pending = {0.5, -0.5};
    int32_t x, y;
    CHECK(!rb_pointer_rel_step(&pending, &frac, 127, &x, &y));
    CHECK(pending.x == 0.5 && pending.y == -0.5);
    pending.x += 0.5;
    pending.y -= 0.5;
    CHECK(rb_pointer_rel_step(&pending, &frac, 127, &x, &y));
    CHECK(x == 1 && y == -1);
    CHECK(!rb_pointer_rel_step(&pending, &frac, 127, &x, &y));

    /* All offered tracking speeds, including multi-report diagonal motion. */
    for (int speed = 1; speed <= 16; speed++) {
        pending = (struct rb_pointer_delta){0};
        double target_x = 0, target_y = 0;
        int actual_x = 0, actual_y = 0;
        bool settled = true;
        for (int i = 0; i < 100; i++) {
            double dx = ((int)(rbt_rand() % 1001) - 500) * (speed / 4.0);
            double dy = ((int)(rbt_rand() % 1001) - 500) * (speed / 4.0);
            pending.x += dx;
            pending.y += dy;
            target_x += dx;
            target_y += dy;
            int n = 0;
            while (rb_pointer_rel_step(&pending, &frac, 127, &x, &y)) {
                if (++n > 16 || abs(x) > 127 || abs(y) > 127) {
                    settled = false;
                    break;
                }
                actual_x += x;
                actual_y += y;
            }
            if (!settled || fabs(target_x - actual_x) > 0.5 || fabs(target_y - actual_y) > 0.5) {
                settled = false;
                break;
            }
        }
        CHECK(settled);
    }
}

/* A native ADB move followed by a web click at the new position must not
 * apply the native motion twice. Keep the estimate inside the guest. */
static void test_mixed_classic_input(void)
{
    struct rb_guest g = {.fd = -1}; /* no socket needed to check routing state */
    struct rb_pointer_router r = {
        .classic_guest = true, .legacy_mouse = true, .relative_supported = true,
        .relative_pointer = true, .relative_only = true, .speed = 1.0,
        .gx = 16, .gy = 16, .rel_at = {16, 16},
    };
    struct rb_mouse_motion mouse = {120, -80, 800};
    bool need_rel = false;
    rb_pointer_router_motion(&r, &g, true, true, 512, 342, 120, -80, 2.0, &mouse, &need_rel);
    CHECK(r.native_cursor && !need_rel);
    CHECK(r.rel_at.x == 46 && r.rel_at.y == 0);
    rb_pointer_router_motion_abs(&r, true, 46, 0);
    CHECK(rb_pointer_router_send(&r, &g, true, 512, 342, &need_rel));
    CHECK(!need_rel && !r.native_cursor);
    CHECK(r.rel_pending.x == 0 && r.rel_pending.y == 0);
}

static bool recv_guest_msg(int fd, uint32_t *type, uint32_t *a, uint32_t *b)
{
    uint8_t buf[32];
    ssize_t n = recv(fd, buf, sizeof buf, MSG_DONTWAIT);
    if (n < 8)
        return false;
    uint32_t hdr[2];
    memcpy(hdr, buf, sizeof hdr);
    *type = hdr[0];
    *a = *b = 0;
    if (hdr[1] >= 8 && n >= 16) {
        uint32_t args[2];
        memcpy(args, buf + 8, sizeof args);
        *a = args[0];
        *b = args[1];
    }
    return true;
}

/* Mac OS 9 with both the tablet and USB Overdrive. The trackpad supplies
 * accelerated deltas but no raw mouse sample. InputSprocket needs movement
 * even when the desktop cursor has already reached a corner. */
static void test_classic_trackpad(void)
{
    int sv[2];
    CHECK_EQ(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, sv), 0);
    struct rb_guest g = {.fd = sv[0], .hello = true};
    struct rb_pointer_router r = {
        .classic_guest = true, .legacy_mouse = true, .speed = 1.5, .mouse_dpi = 64000,
        .gx = 636, .gy = 3,
    };
    bool pending = false;
    uint32_t type = 0, x = 0, y = 0;
    rb_pointer_router_mode(&r, false, false);
    rb_pointer_router_motion(&r, &g, true, true, 640, 480, 6, -6, 3, NULL, &pending);
    CHECK(rb_pointer_router_send(&r, &g, true, 640, 480, &pending));
    CHECK(recv_guest_msg(sv[1], &type, &x, &y));
    CHECK(type == RBD_POINTER_ABS && x == 639 && y == 0);

    rb_pointer_router_mode(&r, true, false);
    for (int i = 0; i < 2; i++) {
        rb_pointer_router_motion(&r, &g, true, true, 640, 480, 1, -1, 3, NULL, &pending);
        CHECK(!pending && !r.pointer_dirty);
    }
    CHECK(recv_guest_msg(sv[1], &type, &x, &y));
    CHECK(type == RBD_POINTER_REL && (int32_t)x == 1 && (int32_t)y == -1);
    CHECK(r.native_cursor);
    CHECK(!rb_pointer_router_send(&r, &g, true, 640, 480, &pending));
    CHECK(!recv_guest_msg(sv[1], &type, &x, &y));

    /* A touch and the next trackpad move can arrive in the same batch. */
    rb_pointer_router_motion_abs(&r, true, 120, 240);
    rb_pointer_router_motion(&r, &g, true, true, 640, 480, 12, -8, 3, NULL, &pending);
    CHECK(recv_guest_msg(sv[1], &type, &x, &y));
    CHECK(type == RBD_POINTER_ABS && x == 120 && y == 240);
    CHECK(recv_guest_msg(sv[1], &type, &x, &y));
    CHECK(type == RBD_POINTER_REL && (int32_t)x == 6 && (int32_t)y == -4);
    CHECK(!recv_guest_msg(sv[1], &type, &x, &y));

    /* Without a relative device, or with Legacy tracking disabled, the
     * tablet continues to provide positions. */
    for (int i = 0; i < 2; i++) {
        rb_pointer_router_mode(&r, i == 1, false);
        rb_pointer_router_set_legacy_mouse(&r, i == 0);
        rb_pointer_router_motion(&r, &g, true, true, 640, 480, 6, 4, 3, NULL, &pending);
        CHECK(rb_pointer_router_send(&r, &g, true, 640, 480, &pending));
        CHECK(recv_guest_msg(sv[1], &type, &x, &y));
        CHECK(type == RBD_POINTER_ABS);
    }
    close(sv[0]);
    close(sv[1]);
}

static void test_vmmouse_fallback(void)
{
    int sv[2];
    CHECK_EQ(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, sv), 0);
    struct rb_guest g = {.fd = sv[0], .hello = true};
    struct rb_pointer_router r = {
        .winpc = true, .legacy_mouse = true, .relative_only = true, .speed = 1.0,
        .gx = 638, .gy = 16,
    };
    struct rb_mouse_motion mouse = {40, -12, 800};
    bool need_rel = false;
    uint32_t type = 0, a = 0, b = 0;
    int32_t x, y;

    /* A game using PS/2 must keep turning even at the desktop boundary. */
    rb_pointer_router_mode(&r, true, false);
    rb_pointer_router_motion(&r, &g, true, true, 640, 480, 40, -12, 2, &mouse, &need_rel);
    CHECK(!need_rel && !r.native_cursor && !r.pointer_dirty);
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_REL);
    CHECK_EQ((int32_t)a, 20);
    CHECK_EQ((int32_t)b, -6);
    CHECK(r.rel_at.x == 639 && r.rel_at.y == 10);

    /* Tablet, VM console and browser motion use unaccelerated counts. */
    rb_pointer_router_motion_abs(&r, true, 439, 20);
    CHECK(rb_pointer_router_send(&r, &g, true, 640, 480, &need_rel));
    CHECK(need_rel && r.rel_pending.x == -200 && r.rel_pending.y == 10);
    CHECK(rb_pointer_router_report(&r, &r.rel_pending, &r.rel_frac, &x, &y));
    CHECK(x == -127 && y == 10);
    rb_pointer_router_mode(&r, true, false); /* a duplicate notification loses nothing */
    CHECK(r.rel_pending.x == -73 && r.rel_pending.y == 0);

    /* Driver activation cancels the remaining PS/2 motion, then VMMouse
     * receives one absolute coordinate pair, with no extra motion. */
    rb_pointer_router_mode(&r, false, false);
    CHECK(!rb_pointer_router_report(&r, &r.rel_pending, &r.rel_frac, &x, &y));
    rb_pointer_router_motion_abs(&r, true, 255, 99);
    CHECK(rb_pointer_router_send(&r, &g, true, 640, 480, &need_rel));
    CHECK(!need_rel && recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_ABS);
    CHECK(a == 255 && b == 99);
    CHECK(!recv_guest_msg(sv[1], &type, &a, &b));

    /* Return to a relative DOS mouse after the Windows driver stopped. */
    rb_pointer_router_mode(&r, true, false);
    rb_pointer_router_motion_abs(&r, true, 265, 99);
    CHECK(rb_pointer_router_send(&r, &g, true, 640, 480, &need_rel));
    CHECK(need_rel && r.rel_pending.x == 10 && r.rel_pending.y == 0);
    CHECK(rb_pointer_router_report(&r, &r.rel_pending, &r.rel_frac, &x, &y));
    CHECK(x == 10 && y == 0);
    r.winpc = false; /* Jaguar keeps its measured curve. */
    r.rel_pending.x = 10;
    CHECK(rb_pointer_router_report(&r, &r.rel_pending, &r.rel_frac, &x, &y));
    CHECK(x == 17 && y == 0);
    close(sv[0]);
    close(sv[1]);
}

/* Bug #1: Win98 with usb-tablet (classic_guest=false, legacy_mouse=true,
 * relative_supported=true, relative_pointer=false) must ALWAYS emit
 * RBD_POINTER_ABS and never RBD_POINTER_REL or snap back to (0,0)/(1,1). */
static void test_win98_usb_tablet_routing(void)
{
    int sv[2];
    CHECK_EQ(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, sv), 0);
    struct rb_guest g = {0};
    g.fd = sv[0];
    g.hello = true;
    struct rb_pointer_router r = {
        .classic_guest = false,
        .winpc = true,
        .legacy_mouse = true,
        .relative_supported = true,
        .relative_pointer = false,
        .relative_only = false,
        .speed = 1.0,
        .gx = 16,
        .gy = 16,
        .rel_at = {16, 16},
    };
    struct rb_mouse_motion mouse = {120, 80, 800};
    bool need_rel = false;
    uint32_t type = 0, a = 0, b = 0;

    /* Relative host mouse motion on Win98 usb-tablet must update gx/gy and send ABS. */
    rb_pointer_router_motion(&r, &g, true, true, 1024, 768, 120, 80, 1.0, &mouse, &need_rel);
    CHECK(!need_rel);
    CHECK(!r.native_cursor);
    CHECK(r.pointer_dirty);
    CHECK(!recv_guest_msg(sv[1], &type, &a, &b));

    CHECK(rb_pointer_router_send(&r, &g, true, 1024, 768, &need_rel));
    CHECK(!need_rel);
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_ABS);
    CHECK_EQ(a, 136u);
    CHECK_EQ(b, 96u);

    /* Click stability: flush before button press without further motion emits nothing extra. */
    CHECK(!rb_pointer_router_send(&r, &g, true, 1024, 768, &need_rel));
    CHECK(!recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ((uint32_t)r.gx, 136u);
    CHECK_EQ((uint32_t)r.gy, 96u);

    /* Absolute motion (e.g. tablet/touch) updates gx/gy and emits RBD_POINTER_ABS. */
    rb_pointer_router_motion_abs(&r, true, 512, 384);
    CHECK(rb_pointer_router_send(&r, &g, true, 1024, 768, &need_rel));
    CHECK(!need_rel);
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_ABS);
    CHECK_EQ(a, 512u);
    CHECK_EQ(b, 384u);

    /* Pointer nudge on Win98 emits RBD_POINTER_ABS near (512,384), never (0,0)/(1,1). */
    int nx = 0, ny = 0, nrel = 0;
    CHECK(rb_pointer_router_nudge(&r, &g, 1024, 768, &nx, &ny, &nrel) == NULL);
    CHECK_EQ(nrel, 0);
    CHECK_EQ(nx, 512);
    CHECK_EQ(ny, 384);
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_ABS);
    CHECK_EQ(a, 513u);
    CHECK_EQ(b, 384u);

    /* Even if QEMU briefly reports pointer-mode relative=true (e.g. PS/2 during BIOS),
     * relative_only=false keeps usb-tablet emitting ABS on Win98. */
    r.relative_pointer = true;
    rb_pointer_router_motion(&r, &g, true, true, 1024, 768, 40, 20, 1.0, &mouse, &need_rel);
    CHECK(!need_rel);
    CHECK(!r.native_cursor);
    CHECK(rb_pointer_router_send(&r, &g, true, 1024, 768, &need_rel));
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_ABS);
    CHECK_EQ(a, 552u);
    CHECK_EQ(b, 404u);

    /* Only a game request opts Win98 into relative motion. Moving past
     * the desktop edge must continue turning, even on a scaled panel. */
    r.relative_pointer = false;
    struct rb_pointer_router game = r;
    rb_pointer_router_mode(&game, true, true);
    CHECK(rb_pointer_abs_as_relative(&game));
    game.gx = 1023;
    rb_pointer_router_motion(&game, &g, true, true, 1024, 768, 40, 20, 2.0, &mouse, &need_rel);
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_REL);
    CHECK_EQ(a, 20u);
    CHECK_EQ(b, 10u);
    rb_pointer_router_mode(&game, true, false);
    CHECK(!rb_pointer_abs_as_relative(&game));
    rb_pointer_router_mode(&game, true, true);
    rb_pointer_router_mode(&game, false, true);
    CHECK(!rb_pointer_abs_as_relative(&game));
    CHECK(!game.game_mouse);

    /* Switching from a classic guest (native_cursor=true, non-zero mouse_remainder)
     * to classic_guest=false must reset native_cursor and mouse_remainder immediately. */
    rb_pointer_router_set_classic(&r, true);
    rb_pointer_router_motion(&r, &g, true, true, 1024, 768, 10, 10, 1.0, &mouse, &need_rel);
    CHECK(r.native_cursor);
    r.mouse_remainder = (struct rb_pointer_delta){0.4, -0.3};
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_REL);

    rb_pointer_router_set_classic(&r, false);
    CHECK(!r.native_cursor);
    CHECK(r.mouse_remainder.x == 0.0 && r.mouse_remainder.y == 0.0);

    rb_pointer_router_motion(&r, &g, true, true, 1024, 768, 25, 15, 1.0, &mouse, &need_rel);
    CHECK(!r.native_cursor);
    CHECK(rb_pointer_router_send(&r, &g, true, 1024, 768, &need_rel));
    CHECK(recv_guest_msg(sv[1], &type, &a, &b));
    CHECK_EQ(type, RBD_POINTER_ABS);
    CHECK_EQ(a, 577u);
    CHECK_EQ(b, 419u);

    /* Disabling legacy_mouse also resets native_cursor and mouse_remainder. */
    rb_pointer_router_set_classic(&r, true);
    r.native_cursor = true;
    r.mouse_remainder = (struct rb_pointer_delta){0.25, 0.75};
    rb_pointer_router_set_legacy_mouse(&r, false);
    CHECK(!r.native_cursor);
    CHECK(r.mouse_remainder.x == 0.0 && r.mouse_remainder.y == 0.0);

    close(sv[0]);
    close(sv[1]);
}

int main(void)
{
    test_panel_speed();
    test_native_mouse();
    test_absolute_to_relative();
    test_osx_reports();
    test_fractional_clicks();
    test_mixed_classic_input();
    test_classic_trackpad();
    test_vmmouse_fallback();
    test_win98_usb_tablet_routing();
    struct rb_pointer_delta r = {0};
    int32_t x, y;
    /* Four half-pixel reports at 2x scaling still move one guest pixel. */
    for (int i = 0; i < 3; i++)
        CHECK(!rb_pointer_relative(&r, 0.5, -0.5, 1, 2, &x, &y));
    CHECK(rb_pointer_relative(&r, 0.5, -0.5, 1, 2, &x, &y));
    CHECK_EQ(x, 1); CHECK_EQ(y, -1);
    CHECK(rb_pointer_relative(&r, -100, 70, 2, 1, &x, &y));
    CHECK_EQ(x, -200); CHECK_EQ(y, 140);
    /* Large reports cannot overflow guest HID accumulators or retain a tail. */
    CHECK(rb_pointer_relative(&r, 1e100, -1e100, 1, 1, &x, &y));
    CHECK_EQ(x, 32767); CHECK_EQ(y, -32767);
    CHECK(!rb_pointer_relative(&r, 0, 0, 1, 1, &x, &y));
    CHECK(!rb_pointer_relative(&r, NAN, 0, 1, 1, &x, &y));
    CHECK(!rb_pointer_relative(&r, 1, 1, 1, 0, &x, &y));
    CHECK_EQ(x, 0); CHECK_EQ(y, 0);
    /* A blocked display connection must sum deltas rather than replace them. */
    struct rb_guest g = {0};
    g.fd = 42; /* No writes: the existing queue item takes the coalescing path. */
    g.qcount = 1;
    g.qlen_of[0] = (uint8_t)rbd_encode(g.q[0], RBD_POINTER_REL, 50, (uint32_t)-100, 2);
    rb_guest_send_relative(&g, -70, 80);
    int32_t accumulated[2];
    memcpy(accumulated, g.q[0] + 8, sizeof accumulated);
    CHECK_EQ(g.qcount, 1);
    CHECK_EQ(accumulated[0], -20); CHECK_EQ(accumulated[1], -20);
    rb_guest_send_relative(&g, INT32_MAX, INT32_MIN);
    memcpy(accumulated, g.q[0] + 8, sizeof accumulated);
    CHECK_EQ(accumulated[0], 32767); CHECK_EQ(accumulated[1], -32767);
    TEST_DONE();
}
