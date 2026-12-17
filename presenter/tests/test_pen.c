#include <math.h>
#include <sys/socket.h>
#include <unistd.h>

#include "guest.h"
#include "pen.h"
#include "rbtest.h"

static void sample(int fd, uint32_t xy, uint32_t state)
{
    uint32_t msg[4] = {0};
    CHECK_EQ(recv(fd, msg, sizeof msg, MSG_DONTWAIT), sizeof msg);
    CHECK_EQ(msg[0], RBD_PEN);
    CHECK_EQ(msg[1], 8);
    CHECK_EQ(msg[2], xy);
    CHECK_EQ(msg[3], state);
}

int main(void)
{
    int fd[2];
    CHECK_EQ(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, fd), 0);
    struct rb_guest g = {.fd = fd[0]};
    struct rb_pen p = {0};
    /* No driver, no pressure axis, or no tablet: leave the pointer alone. */
    CHECK(!rb_pen_sample(&p, &g, false, 1, true, 0, 1, .5, 1, -1));
    CHECK(!rb_pen_sample(&p, &g, true, 1, true, 0, 1, NAN, 1, -1));
    CHECK(!rb_pen_sample(&p, &g, true, 0, true, 0, 1, .5, 1, -1));
    CHECK(!rb_pen_sample(&p, &g, true, 1, false, NAN, NAN, NAN, -1, -1));
    /* A button before the first coordinates must not move to (0,0). */
    CHECK(rb_pen_sample(&p, &g, true, 1, true, NAN, NAN, 0, -1, 1));
    uint8_t b;
    CHECK(recv(fd[1], &b, 1, MSG_DONTWAIT) < 0);
    CHECK(rb_pen_sample(&p, &g, true, 1, true, -.1, 1.1, .8, -1, -1));
    sample(fd[1], 0xffff0000, 0x300);
    CHECK(rb_pen_sample(&p, &g, true, 1, true, .5, .5, 0, 1, 0));
    sample(fd[1], 0x80008000, 0x100 + 48);
    CHECK(rb_pen_sample(&p, &g, true, 1, true, NAN, NAN, .5, -1, -1));
    sample(fd[1], 0x80008000, 0x100 + 151);
    CHECK(rb_pen_sample(&p, &g, true, 1, true, 1, 0, 1.2, -1, 1));
    sample(fd[1], 0xffff, 0x300 + 254);

    /* Unrelated removal, unplug mid-stroke, then a new device and driver reset. */
    CHECK(!rb_pen_sample(&p, &g, true, 2, false, NAN, NAN, NAN, -1, -1));
    CHECK_EQ(p.owner, 1);
    CHECK(!rb_pen_sample(&p, &g, true, 1, false, NAN, NAN, NAN, -1, -1));
    sample(fd[1], 0, 0);
    CHECK(!p.owner && !p.positioned && !p.tip && !p.barrel);
    CHECK(rb_pen_sample(&p, &g, true, 2, true, 0, 0, 1, 1, -1));
    sample(fd[1], 0, 0x100 + 254);
    CHECK(rb_pen_sample(&p, &g, true, 2, true, NAN, NAN, 1, 0, -1));
    sample(fd[1], 0, 0x100);
    CHECK(!rb_pen_sample(&p, &g, false, 2, true, .4, .3, .9, 1, -1));
    sample(fd[1], 0, 0);
    rb_guest_send_button(&g, 0, true);
    uint32_t msg[4];
    CHECK_EQ(recv(fd[1], msg, sizeof msg, 0), sizeof msg);
    CHECK_EQ(msg[0], RBD_BUTTON);
    CHECK_EQ(msg[3], 1);
    close(fd[0]);
    close(fd[1]);
    TEST_DONE();
}
