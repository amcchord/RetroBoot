/* Display-socket message parsing and control-socket JSON request parsing. */
#include <drm_fourcc.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <linux/input-event-codes.h>
#include <stdio.h>
#include <string.h>

#include "ctl.h"
#include "guest.h"
#include "keymap.h"
#include "proto.h"
#include "rbtest.h"

static size_t put32(uint8_t *b, size_t off, uint32_t v)
{
    memcpy(b + off, &v, 4);
    return off + 4;
}

static size_t put64(uint8_t *b, size_t off, uint64_t v)
{
    memcpy(b + off, &v, 8);
    return off + 8;
}

static void test_display_messages(void)
{
    uint8_t b[2048];
    struct rbd_msg m;
    char err[160];

    size_t n = put32(b, 0, RBD_HELLO);
    n = put32(b, n, RBD_HELLO_LEN);
    n = put32(b, n, 1);
    n = put32(b, n, 4242);
    memset(b + n, 0, 40);
    memcpy(b + n, "session-abc", 11);
    n += 40;
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.type, RBD_HELLO);
    CHECK_EQ(m.u.hello.version, 1);
    CHECK_EQ(m.u.hello.pid, 4242);
    CHECK(!strcmp(m.u.hello.session, "session-abc"));
    /* session without NUL padding is still terminated */
    memset(b + 16, 'x', 40);
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(strlen(m.u.hello.session), 40);
    CHECK(rbd_parse(b, n - 1, &m, err, sizeof err) < 0);

    n = put32(b, 0, RBD_SURFACE);
    n = put32(b, n, RBD_SURFACE_LEN);
    n = put32(b, n, 640);
    n = put32(b, n, 480);
    n = put32(b, n, 2560);
    n = put32(b, n, DRM_FORMAT_XRGB8888);
    n = put64(b, n, 2560ull * 480);
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.u.surface.width, 640);
    CHECK_EQ(m.u.surface.size, 2560ull * 480);
    CHECK_EQ(rbd_check_surface(&m, err, sizeof err), 0);
    m.u.surface.stride = 2000;
    CHECK(rbd_check_surface(&m, err, sizeof err) < 0);
    m.u.surface.stride = 2560;
    m.u.surface.size = 100;
    CHECK(rbd_check_surface(&m, err, sizeof err) < 0);
    m.u.surface.size = 2560ull * 480;
    m.u.surface.format = DRM_FORMAT_RGB565;
    CHECK(rbd_check_surface(&m, err, sizeof err) < 0);
    m.u.surface.format = DRM_FORMAT_XRGB8888;
    m.u.surface.width = 0;
    CHECK(rbd_check_surface(&m, err, sizeof err) < 0);
    m.u.surface.width = 100000;
    CHECK(rbd_check_surface(&m, err, sizeof err) < 0);

    n = put32(b, 0, RBD_FRAME);
    n = put32(b, n, 8);
    n = put32(b, n, 42);
    n = put32(b, n, 3);
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.u.frame.seq, 42);
    CHECK_EQ(m.u.frame.slot, 3);
    put32(b, 12, 0);
    CHECK(rbd_parse(b, n, &m, err, sizeof err) < 0);
    put32(b, 12, RBD_FRAME_SLOTS + 1);
    CHECK(rbd_parse(b, n, &m, err, sizeof err) < 0);
    put32(b, 4, 4);
    CHECK(rbd_parse(b, n - 4, &m, err, sizeof err) < 0);

    n = put32(b, 0, RBD_DAMAGE);
    n = put32(b, n, 8 + 2 * 16);
    n = put32(b, n, 77);
    n = put32(b, n, 2);
    int32_t r1[4] = {10, 20, 30, 40}, r2[4] = {600, 470, 100, 100};
    memcpy(b + n, r1, 16);
    memcpy(b + n + 16, r2, 16);
    n += 32;
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.u.damage.seq, 77);
    CHECK_EQ(m.u.damage.count, 2);
    rb_rect r = rbd_damage_rect(&m, 0, 640, 480);
    CHECK_EQ(r.x, 10);
    CHECK_EQ(r.h, 40);
    r = rbd_damage_rect(&m, 1, 640, 480);
    CHECK_EQ(r.w, 40);
    CHECK_EQ(r.h, 10);
    /* count/length mismatch */
    put32(b, 12, 3);
    CHECK(rbd_parse(b, n, &m, err, sizeof err) < 0);
    /* hostile rect values are clipped/rejected without overflow */
    put32(b, 12, 1);
    put32(b, 4, 8 + 16);
    int32_t evil[4] = {2147483600, 5, 2147483600, 5};
    memcpy(b + 16, evil, 16);
    CHECK_EQ(rbd_parse(b, 8 + 8 + 16, &m, err, sizeof err), 0);
    CHECK(rb_rect_empty(rbd_damage_rect(&m, 0, 640, 480)));
    int32_t neg[4] = {-10, -10, 20, 20};
    memcpy(b + 16, neg, 16);
    r = rbd_damage_rect(&m, 0, 640, 480);
    CHECK_EQ(r.x, 0);
    CHECK_EQ(r.w, 10);
    int32_t negw[4] = {5, 5, -3, 4};
    memcpy(b + 16, negw, 16);
    CHECK(rb_rect_empty(rbd_damage_rect(&m, 0, 640, 480)));

    const char *ev = "{\"event\":\"boot-handoff\",\"clock\":\"real-time\"}";
    n = put32(b, 0, RBD_GUEST_EVENT);
    n = put32(b, n, (uint32_t)strlen(ev));
    memcpy(b + n, ev, strlen(ev));
    n += strlen(ev);
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.u.event.len, strlen(ev));

    n = put32(b, 0, 99);
    n = put32(b, n, 0);
    CHECK(rbd_parse(b, n, &m, err, sizeof err) < 0);
    CHECK(rbd_parse(b, 4, &m, err, sizeof err) < 0);

    /* RBD_CURSOR = 5 & RBD_MOUSE = 6 */
    uint32_t cpx[4] = {0x00112233u, 0xffaabbccu, 0x80ffffffu, 0xffffffffu};
    n = put32(b, 0, RBD_CURSOR);
    n = put32(b, n, RBD_CURSOR_HDR_LEN + 16);
    n = put32(b, n, 2);
    n = put32(b, n, 2);
    n = put32(b, n, 1);
    n = put32(b, n, 0);
    n = put32(b, n, DRM_FORMAT_ARGB8888);
    memcpy(b + n, cpx, 16);
    n += 16;
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.type, RBD_CURSOR);
    CHECK_EQ(m.u.cursor.width, 2);
    CHECK_EQ(m.u.cursor.height, 2);
    CHECK_EQ(m.u.cursor.hot_x, 1);
    CHECK_EQ(m.u.cursor.hot_y, 0);
    CHECK_EQ(m.u.cursor.format, DRM_FORMAT_ARGB8888);

    /* width=0 hides cursor */
    n = put32(b, 0, RBD_CURSOR);
    n = put32(b, n, RBD_CURSOR_HDR_LEN);
    n = put32(b, n, 0);
    n = put32(b, n, 0);
    n = put32(b, n, 0);
    n = put32(b, n, 0);
    n = put32(b, n, DRM_FORMAT_ARGB8888);
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.u.cursor.width, 0);

    /* >64x64 or wrong format rejected */
    n = put32(b, 0, RBD_CURSOR);
    n = put32(b, n, RBD_CURSOR_HDR_LEN);
    n = put32(b, n, 65);
    n = put32(b, n, 65);
    n = put32(b, n, 0);
    n = put32(b, n, 0);
    n = put32(b, n, DRM_FORMAT_ARGB8888);
    CHECK(rbd_parse(b, n, &m, err, sizeof err) < 0);

    n = put32(b, 0, RBD_MOUSE);
    n = put32(b, n, RBD_MOUSE_LEN);
    n = put32(b, n, (uint32_t)-10);
    n = put32(b, n, 24);
    n = put32(b, n, 1);
    CHECK_EQ(rbd_parse(b, n, &m, err, sizeof err), 0);
    CHECK_EQ(m.type, RBD_MOUSE);
    CHECK_EQ(m.u.mouse.x, -10);
    CHECK_EQ(m.u.mouse.y, 24);
    CHECK_EQ(m.u.mouse.visible, 1);
    CHECK(rbd_parse(b, n - 4, &m, err, sizeof err) < 0);

    /* Hardware cursor compositing (integer 2x, alpha=0/128/255, visible=0 unchanged). */
    rb_layout l = {0};
    CHECK_EQ(rb_layout_compute(&l, 16, 16, 8, 8, RB_SCALING_INTEGER), 0);
    uint32_t fb[16 * 16];
    for (int i = 0; i < 16 * 16; i++)
        fb[i] = 0x00406080u;
    struct rb_guest g = {0};
    g.cursor_defined = true;
    g.cursor_w = 2;
    g.cursor_h = 2;
    g.cursor_hot_x = 1;
    g.cursor_hot_y = 0;
    memcpy(g.cursor_px, cpx, sizeof cpx);
    g.mouse_x = 2;
    g.mouse_y = 1;
    g.mouse_visible = false;
    rb_cursor_compose(&l, fb, 16, &g, (rb_rect){0, 0, 16, 16});
    CHECK_EQ(fb[2 * 16 + 2], 0x00406080u); /* visible=0 leaves framebuffer untouched */
    g.mouse_visible = true;
    rb_cursor_compose(&l, fb, 16, &g, (rb_rect){0, 0, 16, 16});
    CHECK_EQ(fb[2 * 16 + 2], 0x00406080u); /* alpha=0 pixel leaves bg */
    CHECK_EQ(fb[2 * 16 + 4], 0x00aabbccu); /* alpha=255 pixel at (gx=2, gy=1) -> sx=4..5, sy=2..3 */
    CHECK_EQ(fb[3 * 16 + 5], 0x00aabbccu);
    CHECK_EQ(fb[4 * 16 + 4], 0x00ffffffu); /* (2,2) opaque white */
    CHECK(fb[4 * 16 + 2] != 0x00406080u && fb[4 * 16 + 2] != 0x00ffffffu); /* (1,2) alpha=0x80 blended */
    /* A one-pixel hotspot requested at the bottom-right screen edge
     * must still be visible when the guest is wider than the display. */
    CHECK_EQ(rb_layout_compute(&l, 16, 16, 32, 32, RB_SCALING_FIT), 0);
    rb_layout_screen_to_src(&l, 15, 15, &g.mouse_x, &g.mouse_y);
    CHECK(g.mouse_x == 31 && g.mouse_y == 31);
    rb_cursor_compose(&l, fb, 16, &g, l.dst);
    CHECK_EQ(fb[15 * 16 + 15], 0x00aabbccu);
    rb_layout_free(&l);

    uint8_t out[16];
    CHECK_EQ(rbd_encode(out, RBD_KEY, 36, 1, 2), 16);
    uint32_t v[4];
    memcpy(v, out, 16);
    CHECK_EQ(v[0], RBD_KEY);
    CHECK_EQ(v[1], 8);
    CHECK_EQ(v[2], 36);
    CHECK_EQ(v[3], 1);
    CHECK_EQ(rbd_encode(out, RBD_POINTER_REL, (uint32_t)-1200, 900, 2), 16);
    int32_t motion[2];
    memcpy(motion, out + 8, sizeof motion);
    CHECK_EQ(motion[0], -1200);
    CHECK_EQ(motion[1], 900);
    CHECK_EQ(rbd_encode(out, RBD_RELEASE_ALL, 0, 0, 0), 8);
    CHECK_EQ(rbd_encode(out, RBD_REFRESH_RATE, 16, 0, 1), 12);
    CHECK_EQ(rbd_encode(out, RBD_GAMEPAD, 0x3FF07u, 0, 1), 12);
    memcpy(v, out, 12);
    CHECK_EQ(v[0], RBD_GAMEPAD);
    CHECK_EQ(v[1], 4);
    CHECK_EQ(v[2], 0x3FF07u);
}

static int lines_seen;
static char last_line[256];
static void on_line(void *ctx, char *line, size_t n)
{
    (void)ctx;
    lines_seen++;
    snprintf(last_line, sizeof last_line, "%.*s", (int)n, line);
}

static void test_lines(void)
{
    char buf[128];
    strcpy(buf, "{\"a\":1}\r\n{\"b\":2}\n{\"c\"");
    size_t used = rb_ctl_split_lines(buf, strlen(buf), on_line, NULL);
    CHECK_EQ(lines_seen, 2);
    CHECK(!strcmp(last_line, "{\"b\":2}"));
    CHECK_EQ(used, strlen("{\"a\":1}\r\n{\"b\":2}\n"));
    strcpy(buf, "no newline");
    CHECK_EQ(rb_ctl_split_lines(buf, strlen(buf), on_line, NULL), 0);
}

static cJSON *J(const char *s) { return cJSON_Parse(s); }

static void test_requests(void)
{
    char err[200];
    struct rb_scene_req s;
    cJSON *j = J("{\"cmd\":\"set_scene\",\"scene\":\"guest\",\"reveal\":\"first-content\"}");
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK_EQ(s.scene, RB_SCENE_GUEST);
    CHECK_EQ(s.reveal, RB_REVEAL_FIRST_CONTENT);
    CHECK(!s.classic_guest);
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\",\"reveal\":\"now\",\"classic_guest\":true}");
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK_EQ(s.reveal, RB_REVEAL_NOW);
    CHECK(s.classic_guest);
    CHECK(!s.relative_only); /* a tablet unless hostd says otherwise */
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\",\"absolute_pointer\":false,\"scroll_supported\":false,\"ctrl_right_click\":true}");
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK(s.relative_only && !s.classic_guest && !s.scroll_supported && s.ctrl_right_click);
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\",\"absolute_pointer\":true}");
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK(!s.relative_only && s.scroll_supported && !s.ctrl_right_click);
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\",\"scroll_supported\":0}");
    CHECK(rb_parse_set_scene(j, &s, err, sizeof err) < 0);
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\",\"ctrl_right_click\":\"yes\"}");
    CHECK(rb_parse_set_scene(j, &s, err, sizeof err) < 0);
    cJSON_Delete(j);
    j = J("{\"scene\":\"panel\",\"absolute_pointer\":false}"); /* only for the guest scene */
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK(!s.relative_only);
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\",\"absolute_pointer\":0}");
    CHECK(rb_parse_set_scene(j, &s, err, sizeof err) < 0);
    cJSON_Delete(j);
    j = J("{\"scene\":\"guest\"}");
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK_EQ(s.reveal, RB_REVEAL_FIRST_CONTENT); /* default keeps the checkerboard */
    cJSON_Delete(j);
    j = J("{\"scene\":\"panel\",\"background\":\"guest-dimmed\"}");
    CHECK_EQ(rb_parse_set_scene(j, &s, err, sizeof err), 0);
    CHECK_EQ(s.scene, RB_SCENE_PANEL);
    CHECK_EQ(s.background, RB_PANEL_BG_GUEST_DIMMED);
    cJSON_Delete(j);
    const char *bad_scenes[] = {"{\"scene\":\"desktop\"}", "{\"scene\":5}", "{}",
                                "{\"scene\":\"guest\",\"reveal\":\"later\"}",
                                "{\"scene\":\"panel\",\"background\":\"blue\"}"};
    for (size_t i = 0; i < sizeof bad_scenes / sizeof bad_scenes[0]; i++) {
        j = J(bad_scenes[i]);
        CHECK(rb_parse_set_scene(j, &s, err, sizeof err) < 0);
        cJSON_Delete(j);
    }

    struct rb_display_req d;
    j = J("{\"scaling\":\"fit\",\"guest_size\":[1024,768],\"host_mode\":[1920,1080,60]}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_scaling && d.scaling == RB_SCALING_FIT);
    CHECK(d.has_guest_size && d.guest_w == 1024 && d.guest_h == 768);
    CHECK(d.has_host_mode && d.host_w == 1920 && d.host_refresh == 60);
    cJSON_Delete(j);
    j = J("{\"guest_size\":null,\"host_mode\":null}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_guest_size && d.guest_w == 0 && !d.win311_boot);
    CHECK(d.has_host_mode && d.host_w == 0);
    CHECK(!d.has_scaling);
    cJSON_Delete(j);
    j = J("{\"enforce_guest_size\":true}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_enforce && d.enforce && !d.has_guest_size && !d.has_scaling);
    cJSON_Delete(j);
    j = J("{\"guest_size\":null,\"radeon_panel_modes\":[[3840,2160],[2160,3840],[1366,768],[1512,982],[648,1008],[1964,3024],[982,1512],[846,1504]]}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.radeon_panel_modes.sizes[0][0] == 3840 && d.radeon_panel_modes.sizes[1][1] == 3840);
    CHECK_EQ(d.radeon_panel_modes.sizes[2][0], 1366);
    CHECK_EQ(d.radeon_panel_modes.sizes[6][1], 1512);
    CHECK_EQ(d.radeon_panel_modes.sizes[7][0], 846);
    cJSON_Delete(j);
    j = J("{\"guest_size\":null}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.radeon_panel_modes.sizes[0][0] == 0);
    cJSON_Delete(j);
    const char *bad_modes[] = {
        "{\"radeon_panel_modes\":[[3840,2160]]}",
        "{\"guest_size\":null,\"radeon_panel_modes\":[[639,768]]}",
        "{\"guest_size\":null,\"radeon_panel_modes\":[[3840,2161]]}",
        "{\"guest_size\":null,\"radeon_panel_modes\":[[1080,3841]]}",
        "{\"guest_size\":null,\"radeon_panel_modes\":[[0,0]]}",
        "{\"guest_size\":null,\"radeon_panel_modes\":[[800,600],[1024,768],[720,540],[960,540],[1280,720],[1920,1080],[640,480],[1440,900],[846,1504]]}",
        "{\"guest_size\":[800,600],\"win311_boot\":true,\"radeon_panel_modes\":[[3840,2160]]}",
    };
    for (size_t i = 0; i < sizeof bad_modes / sizeof *bad_modes; i++) {
        j = J(bad_modes[i]);
        CHECK(rb_parse_display_config(j, &d, err, sizeof err) < 0);
        cJSON_Delete(j);
    }
    j = J("{\"win311_boot\":true,\"guest_size\":[3840,2160]}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.win311_boot && d.guest_w == 3840 && d.guest_h == 2160);
    cJSON_Delete(j);
    j = J("{\"win311_boot\":true,\"guest_size\":null}");
    CHECK(rb_parse_display_config(j, &d, err, sizeof err) < 0);
    cJSON_Delete(j);
    j = J("{\"scaling\":\"integer\"}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(!d.has_enforce);
    cJSON_Delete(j);
    j = J("{\"enforce_guest_size\":1}");
    CHECK(rb_parse_display_config(j, &d, err, sizeof err) < 0);
    cJSON_Delete(j);
    /* pixel_scale: "auto" (or null) or 1..4 */
    j = J("{\"pixel_scale\":3,\"scaling\":\"integer\"}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_pixel_scale && d.pixel_scale == 3 && d.has_scaling);
    cJSON_Delete(j);
    j = J("{\"pixel_scale\":\"auto\"}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_pixel_scale && d.pixel_scale == 0);
    cJSON_Delete(j);
    j = J("{\"pixel_scale\":null}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_pixel_scale && d.pixel_scale == 0);
    cJSON_Delete(j);
    j = J("{\"scaling\":\"fit\"}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(!d.has_pixel_scale);
    cJSON_Delete(j);
    /* rotation: the user rotation of the primary (rotation.h) */
    j = J("{\"rotation\":270}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_rotation && d.rotation == 270 && !d.has_scaling);
    cJSON_Delete(j);
    j = J("{\"scaling\":\"fit\"}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(!d.has_rotation);
    cJSON_Delete(j);
    const char *bad_rotation[] = {"{\"rotation\":45}", "{\"rotation\":360}", "{\"rotation\":\"90\"}",
                                  "{\"rotation\":90.5}", "{\"rotation\":-90}", "{\"rotation\":null}"};
    for (size_t i = 0; i < sizeof bad_rotation / sizeof bad_rotation[0]; i++) {
        j = J(bad_rotation[i]);
        CHECK(rb_parse_display_config(j, &d, err, sizeof err) < 0);
        cJSON_Delete(j);
    }
    const char *bad_display[] = {"{\"scaling\":\"stretch\"}", "{\"guest_size\":[1024]}",
                                 "{\"guest_size\":[10,10]}", "{\"guest_size\":[1024.5,768]}",
                                 "{\"host_mode\":[1920,1080]}", "{\"guest_size\":\"auto\"}",
                                 "{\"pixel_scale\":5}", "{\"pixel_scale\":-1}", "{\"pixel_scale\":2.5}",
                                 "{\"pixel_scale\":\"2\"}", "{\"pixel_scale\":true}", "{\"crt_bezel\":1}"};
    for (size_t i = 0; i < sizeof bad_display / sizeof bad_display[0]; i++) {
        j = J(bad_display[i]);
        CHECK(rb_parse_display_config(j, &d, err, sizeof err) < 0);
        cJSON_Delete(j);
    }
    j = J("{\"crt_bezel\":true}");
    CHECK_EQ(rb_parse_display_config(j, &d, err, sizeof err), 0);
    CHECK(d.has_crt_bezel && d.crt_bezel);
    cJSON_Delete(j);

    struct rb_input_req in;
    j = J("{\"swap_command_option\":true,\"recovery_chord\":\"ctrl+alt+backspace\",\"pointer_speed\":1.5}");
    CHECK_EQ(rb_parse_input_config(j, &in, err, sizeof err), 0);
    CHECK(in.has_swap && in.swap);
    CHECK(in.has_chord && in.chord == rb_chord_parse("ctrl+alt+backspace"));
    CHECK(in.has_speed && in.speed == 1.5);
    CHECK(!in.has_touch_gestures);
    cJSON_Delete(j);
    CHECK(!in.has_legacy_mouse);
    CHECK(!in.has_mouse_dpi);
    const char *chords[] = {"ctrl+alt+delete", "ctrl+alt+backspace", "ctrl+alt+escape", "ctrl+shift+delete",
                            "f12", "f13", "pause"};
    for (size_t i = 0; i < sizeof chords / sizeof chords[0]; i++) {
        char buf[80];
        snprintf(buf, sizeof buf, "{\"recovery_chord\":\"%s\"}", chords[i]);
        j = J(buf);
        CHECK_EQ(rb_parse_input_config(j, &in, err, sizeof err), 0);
        CHECK(in.has_chord && !strcmp(rb_chord_name(in.chord), chords[i]));
        cJSON_Delete(j);
    }
    j = J("{\"touch_gestures\":false,\"touch_transform\":\"none\",\"legacy_mouse\":true,\"mouse_dpi\":64000,\"gamepad_mode\":\"wasd\",\"natural_scroll\":true,\"tap_to_click\":false}");
    CHECK_EQ(rb_parse_input_config(j, &in, err, sizeof err), 0);
    CHECK(in.has_touch_gestures && !in.touch_gestures);
    CHECK(in.has_touch_transform && in.touch_transform == 0);
    CHECK(in.has_legacy_mouse && in.legacy_mouse);
    CHECK(in.has_mouse_dpi && in.mouse_dpi == 64000);
    CHECK(in.has_gamepad_mode && in.gamepad_mode == 1);
    CHECK(in.has_natural_scroll && in.natural_scroll);
    CHECK(in.has_tap_to_click && !in.tap_to_click);
    cJSON_Delete(j);
    j = J("{\"touch_transform\":\"swap-xy,invert-x,invert-y\"}");
    CHECK_EQ(rb_parse_input_config(j, &in, err, sizeof err), 0);
    CHECK(in.has_touch_transform && in.touch_transform == 7);
    cJSON_Delete(j);
    const char *bad_input[] = {"{\"swap_command_option\":1}", "{\"recovery_chord\":\"ctrl+c\"}",
                               "{\"recovery_chord\":\"F12\"}", "{\"recovery_chord\":\"ctrl+alt+f12\"}",
                               "{\"recovery_chord\":12}",
                               "{\"pointer_speed\":0.1}", "{\"pointer_speed\":\"fast\"}",
                               "{\"pointer_speed\":5}", "{\"touch_gestures\":1}", "{\"tap_to_click\":0}",
                               "{\"touch_transform\":\"rotate-90\"}", "{\"touch_transform\":12}",
                               "{\"legacy_mouse\":\"true\"}", "{\"mouse_dpi\":99}", "{\"mouse_dpi\":100001}",
                               "{\"mouse_dpi\":1200.5}", "{\"mouse_dpi\":\"64000\"}",
                               "{\"gamepad_mode\":\"analog\"}", "{\"natural_scroll\":1}"};
    for (size_t i = 0; i < sizeof bad_input / sizeof bad_input[0]; i++) {
        j = J(bad_input[i]);
        CHECK(rb_parse_input_config(j, &in, err, sizeof err) < 0);
        cJSON_Delete(j);
    }

    struct rb_set_config_req cfg;
    j = J("{\"cmd\":\"set_config\",\"gamepad_mode\":\"off\",\"natural_scroll\":true,\"crt_bezel\":true}");
    CHECK_EQ(rb_parse_set_config(j, &cfg, err, sizeof err), 0);
    CHECK(cfg.has_gamepad_mode && cfg.gamepad_mode == 2);
    CHECK(cfg.has_natural_scroll && cfg.natural_scroll);
    CHECK(cfg.has_crt_bezel && cfg.crt_bezel);
    cJSON_Delete(j);
    j = J("{\"cmd\":\"set_config\",\"gamepad_mode\":\"arrows\"}");
    CHECK_EQ(rb_parse_set_config(j, &cfg, err, sizeof err), 0);
    CHECK(cfg.has_gamepad_mode && cfg.gamepad_mode == 0 && !cfg.has_natural_scroll && !cfg.has_crt_bezel);
    cJSON_Delete(j);
    j = J("{\"gamepad_mode\":\"bad\"}");
    CHECK(rb_parse_set_config(j, &cfg, err, sizeof err) < 0);
    cJSON_Delete(j);
    j = J("{\"natural_scroll\":\"yes\"}");
    CHECK(rb_parse_set_config(j, &cfg, err, sizeof err) < 0);
    cJSON_Delete(j);
    j = J("{\"crt_bezel\":0}");
    CHECK(rb_parse_set_config(j, &cfg, err, sizeof err) < 0);
    cJSON_Delete(j);

    /* 4.0.0 Pippin & guest_family set_config fields */
    j = J("{\"cmd\":\"set_config\",\"gamepad_mode\":\"pippin\","
          "\"pippin_stick_mode\":\"leftDpadRightTrackball\","
          "\"pippin_gamepad_map\":{\"tr\":\"blue\",\"south\":\"none\"},"
          "\"pippin_keyboard_mode\":true,\"guest_family\":\"pippin\"}");
    CHECK_EQ(rb_parse_set_config(j, &cfg, err, sizeof err), 0);
    CHECK(cfg.has_gamepad_mode && cfg.gamepad_mode == RB_GAMEPAD_PIPPIN);
    CHECK(cfg.has_pippin_stick_mode && cfg.pippin_stick_mode == RB_PIPPIN_STICK_LEFT_DPAD_RIGHT_TRACKBALL);
    CHECK(cfg.has_pippin_gamepad_map);
    CHECK_EQ(cfg.pippin_gamepad_map[RB_GP_BTN_TR], RB_AJ_BLUE);
    CHECK_EQ(cfg.pippin_gamepad_map[RB_GP_BTN_SOUTH], 0u);
    CHECK_EQ(cfg.pippin_gamepad_map[RB_GP_BTN_NORTH], RB_AJ_BLUE);
    CHECK(cfg.has_pippin_keyboard_mode && cfg.pippin_keyboard_mode);
    CHECK(cfg.has_guest_family && cfg.guest_family == RB_FAMILY_PIPPIN);
    cJSON_Delete(j);

    const char *bad_cfg[] = {
        "{\"pippin_stick_mode\":\"analog\"}",
        "{\"pippin_gamepad_map\":123}",
        "{\"pippin_gamepad_map\":{\"bogus\":\"red\"}}",
        "{\"pippin_gamepad_map\":{\"south\":\"purple\"}}",
        "{\"pippin_keyboard_mode\":\"yes\"}",
        "{\"guest_family\":\"apple2\"}",
    };
    for (size_t i = 0; i < sizeof bad_cfg / sizeof bad_cfg[0]; i++) {
        j = J(bad_cfg[i]);
        CHECK(rb_parse_set_config(j, &cfg, err, sizeof err) < 0);
        cJSON_Delete(j);
    }
    CHECK(!strcmp(rb_guest_family_name(RB_FAMILY_POWERMAC_G5), "powermac-g5"));
    CHECK(!strcmp(rb_guest_family_name(RB_FAMILY_PIPPIN), "pippin"));
    CHECK(!strcmp(rb_guest_family_name(RB_FAMILY_COMPACT68K), "compact68k"));
    CHECK(!strcmp(rb_guest_family_name(RB_FAMILY_OLDWORLD_PPC), "oldworld-ppc"));
    CHECK_EQ(rb_guest_family_parse("compact68k"), RB_FAMILY_COMPACT68K);
    CHECK_EQ(rb_guest_family_parse("oldworld-ppc"), RB_FAMILY_OLDWORLD_PPC);
    CHECK_EQ(rb_guest_family_parse("winpc"), RB_FAMILY_WINPC);
    CHECK(!strcmp(rb_guest_family_name(RB_FAMILY_WINPC), "winpc"));
    j = J("{\"guest_family\":\"winpc\"}");
    CHECK_EQ(rb_parse_set_config(j, &cfg, err, sizeof err), 0);
    CHECK(cfg.has_guest_family && cfg.guest_family == RB_FAMILY_WINPC);
    cJSON_Delete(j);
    CHECK(!strcmp(rb_scene_name(RB_SCENE_BLACK), "black"));
    CHECK(!strcmp(rb_panel_bg_name(RB_PANEL_BG_GUEST_DIMMED), "guest-dimmed"));
}

/* "osd" (osd.h): kind, level 0..1, optional muted. */
static void test_osd_request(void)
{
    char err[200];
    struct rb_osd_req o;
    cJSON *j = J("{\"cmd\":\"osd\",\"kind\":\"brightness\",\"level\":0.5}");
    CHECK_EQ(rb_parse_osd(j, &o, err, sizeof err), 0);
    CHECK_EQ(o.kind, 2);
    CHECK(o.level == 0.5 && !o.muted);
    cJSON_Delete(j);
    j = J("{\"kind\":\"mute\",\"level\":1,\"muted\":true}");
    CHECK_EQ(rb_parse_osd(j, &o, err, sizeof err), 0);
    CHECK(o.kind == 1 && o.muted && o.level == 1.0);
    cJSON_Delete(j);
    const char *bad[] = {"{\"kind\":\"contrast\",\"level\":0.5}", "{\"level\":0.5}",
                         "{\"kind\":\"volume\"}", "{\"kind\":\"volume\",\"level\":1.5}",
                         "{\"kind\":\"volume\",\"level\":-0.1}", "{\"kind\":\"volume\",\"level\":\"half\"}",
                         "{\"kind\":\"volume\",\"level\":0.2,\"muted\":1}", "{\"kind\":3,\"level\":0.2}"};
    for (size_t i = 0; i < sizeof bad / sizeof bad[0]; i++) {
        j = J(bad[i]);
        CHECK(rb_parse_osd(j, &o, err, sizeof err) < 0);
        cJSON_Delete(j);
    }
}

/* Exercise both directions of the socket with a real sealed mapping. */
static void test_frame_slots(void)
{
    char dir[] = "/tmp/rb-frame-XXXXXX";
    if (!mkdtemp(dir)) {
        CHECK(false);
        return;
    }
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    snprintf(addr.sun_path, sizeof addr.sun_path, "%s/display", dir);
    struct rb_loop *loop = rb_loop_new();
    struct rb_guest g;
    struct rb_guest_cb cb = {0};
    CHECK_EQ(rb_guest_listen(&g, loop, addr.sun_path, NULL, &cb, NULL), 0);
    int client = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
    CHECK_EQ(connect(client, (struct sockaddr *)&addr, sizeof addr), 0);
    rb_loop_dispatch(loop, 100);
    uint32_t hello[14] = {RBD_HELLO, RBD_HELLO_LEN, RBD_VERSION, 42};
    CHECK_EQ(send(client, hello, sizeof hello, 0), sizeof hello);
    rb_loop_dispatch(loop, 100);
    rb_guest_enable_frames(&g);
    uint32_t reply[4];
    CHECK_EQ(recv(client, reply, sizeof reply, MSG_DONTWAIT), 8);
    CHECK_EQ(reply[0], RBD_FRAME_ENABLE);
    int fd = memfd_create("test-frame-slots", MFD_ALLOW_SEALING | MFD_CLOEXEC);
    uint32_t pixels[] = {11, 22, 33, 44};
    CHECK_EQ(write(fd, pixels, sizeof pixels), sizeof pixels);
    CHECK_EQ(fcntl(fd, F_ADD_SEALS, F_SEAL_SHRINK), 0);
    uint8_t surface[8 + RBD_SURFACE_LEN];
    size_t n = put32(surface, 0, RBD_SURFACE);
    n = put32(surface, n, RBD_SURFACE_LEN);
    n = put32(surface, n, 1);
    n = put32(surface, n, 1);
    n = put32(surface, n, 4);
    n = put32(surface, n, DRM_FORMAT_XRGB8888);
    put64(surface, n, sizeof pixels);
    union {
        char bytes[CMSG_SPACE(sizeof(int))];
        struct cmsghdr align;
    } control = {0};
    struct iovec iov = {surface, sizeof surface};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1,
                         .msg_control = control.bytes, .msg_controllen = sizeof control.bytes};
    struct cmsghdr *c = CMSG_FIRSTHDR(&msg);
    c->cmsg_level = SOL_SOCKET;
    c->cmsg_type = SCM_RIGHTS;
    c->cmsg_len = CMSG_LEN(sizeof fd);
    memcpy(CMSG_DATA(c), &fd, sizeof fd);
    CHECK_EQ(sendmsg(client, &msg, 0), sizeof surface);
    rb_loop_dispatch(loop, 100);
    CHECK(g.px && g.px[0] == 11);
    uint32_t frame[4] = {RBD_FRAME, 8, 7, 2};
    CHECK_EQ(send(client, frame, sizeof frame, 0), sizeof frame);
    rb_loop_dispatch(loop, 100);
    CHECK(g.px && g.px[0] == 33);
    CHECK_EQ(g.last_seq, 7);
    CHECK(recv(client, reply, sizeof reply, MSG_DONTWAIT) < 0);
    frame[2] = 8;
    frame[3] = 3;
    CHECK_EQ(send(client, frame, sizeof frame, 0), sizeof frame);
    rb_loop_dispatch(loop, 100);
    CHECK(g.px && g.px[0] == 44);
    CHECK_EQ(recv(client, reply, sizeof reply, MSG_DONTWAIT), 16);
    CHECK_EQ(reply[0], RBD_FRAME_RELEASE);
    CHECK_EQ(reply[2], 7);
    CHECK_EQ(reply[3], 2);
    uint32_t damage[] = {RBD_DAMAGE, 24, 9, 1, 0, 0, 1, 1};
    CHECK_EQ(send(client, damage, sizeof damage, 0), sizeof damage);
    rb_loop_dispatch(loop, 100);
    CHECK(g.px && g.px[0] == 11);
    CHECK_EQ(recv(client, reply, sizeof reply, MSG_DONTWAIT), 16);
    CHECK_EQ(reply[0], RBD_FRAME_RELEASE);
    CHECK_EQ(reply[2], 8);
    CHECK_EQ(reply[3], 3);
    /* Declaring just the base surface must disable access to extra slots. */
    put64(surface, n, sizeof(uint32_t));
    CHECK_EQ(sendmsg(client, &msg, 0), sizeof surface);
    CHECK_EQ(send(client, frame, sizeof frame, 0), sizeof frame);
    rb_loop_dispatch(loop, 100);
    CHECK(g.px && g.px[0] == 11);
    CHECK_EQ(g.frame_slot, 0);
    close(fd);
    close(client);
    rb_guest_shutdown(&g);
    rb_loop_free(loop);
    rmdir(dir);
}

int main(void)
{
    test_display_messages();
    test_frame_slots();
    test_lines();
    test_requests();
    test_osd_request();
    TEST_DONE();
}
