#include "gamepad.h"
#include "keymap.h"
#include "rbui.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef __linux__
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <libudev.h>
#include <linux/input.h>
#include <sys/epoll.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include "log.h"
#include "loop.h"
#else
/* Minimal Linux evdev numeric constants so pure gamepad state machine
 * and tests build cleanly off-target (e.g. macOS ASan unit test runner). */
#define EV_SYN 0x00
#define EV_KEY 0x01
#define EV_ABS 0x03
#define SYN_DROPPED 3
#define ABS_X 0x00
#define ABS_Y 0x01
#define ABS_Z 0x02
#define ABS_RX 0x03
#define ABS_RY 0x04
#define ABS_RZ 0x05
#define ABS_GAS 0x09
#define ABS_BRAKE 0x0a
#define ABS_HAT0X 0x10
#define ABS_HAT0Y 0x11
#define INPUT_PROP_POINTER 0x00
#define INPUT_PROP_DIRECT 0x01
#define INPUT_PROP_ACCELEROMETER 0x06
#define KEY_1 2
#define KEY_2 3
#define KEY_3 4
#define KEY_Q 16
#define KEY_E 18
#define KEY_A 30
#define KEY_Z 44
#define KEY_X 45
#define KEY_C 46
#define KEY_V 47
#define KEY_SPACE 57
#define KEY_UP 103
#define KEY_LEFT 105
#define KEY_RIGHT 106
#define KEY_DOWN 108
#define BTN_MOUSE 0x110
#define BTN_JOYSTICK 0x120
#define BTN_TRIGGER 0x120
#define BTN_THUMB 0x121
#define BTN_THUMB2 0x122
#define BTN_TOP 0x123
#define BTN_TOP2 0x124
#define BTN_PINKIE 0x125
#define BTN_BASE 0x126
#define BTN_BASE2 0x127
#define BTN_BASE3 0x128
#define BTN_BASE4 0x129
#define BTN_BASE5 0x12a
#define BTN_BASE6 0x12b
#define BTN_DEAD 0x12f
#define BTN_GAMEPAD 0x130
#define BTN_SOUTH 0x130
#define BTN_EAST 0x131
#define BTN_C 0x132
#define BTN_NORTH 0x133
#define BTN_WEST 0x134
#define BTN_Z 0x135
#define BTN_TL 0x136
#define BTN_TR 0x137
#define BTN_TL2 0x138
#define BTN_TR2 0x139
#define BTN_SELECT 0x13a
#define BTN_START 0x13b
#define BTN_MODE 0x13c
#define BTN_THUMBL 0x13d
#define BTN_THUMBR 0x13e
#define BTN_TOOL_PEN 0x140
#define BTN_TOOL_FINGER 0x145
#define BTN_TOUCH 0x14a
#define BTN_STYLUS 0x14b
#define BTN_DPAD_UP 0x220
#define BTN_DPAD_DOWN 0x221
#define BTN_DPAD_LEFT 0x222
#define BTN_DPAD_RIGHT 0x223
#endif

#define PIPPIN_STICK_DEADZONE 0.15
#define PIPPIN_STICK_SENSITIVITY 1.0

enum {
    SRC_DPAD_U = 0,
    SRC_DPAD_D,
    SRC_DPAD_L,
    SRC_DPAD_R,
    SRC_HAT_U,
    SRC_HAT_D,
    SRC_HAT_L,
    SRC_HAT_R,
    SRC_STICK_U,
    SRC_STICK_D,
    SRC_STICK_L,
    SRC_STICK_R,
    SRC_BTN_SOUTH,
    SRC_BTN_EAST,
    SRC_BTN_WEST,
    SRC_BTN_NORTH,
    SRC_BTN_START,
    SRC_BTN_SELECT,
    SRC_BTN_TL,
    SRC_BTN_TR,
    SRC_BTN_TL2,
    SRC_BTN_TR2,
    SRC_ABS_TL2,
    SRC_ABS_TR2,
    SRC_ABS_BRAKE,
    SRC_ABS_GAS,
    SRC_BTN_MODE,
    SRC_BTN_THUMBL,
    SRC_BTN_THUMBR,
    SRC_COUNT
};

enum {
    PNAV_UP = 0,
    PNAV_DOWN,
    PNAV_LEFT,
    PNAV_RIGHT,
    PNAV_RETURN,
    PNAV_ESC,
    PNAV_TAB,
    PNAV_SHIFT_TAB,
    PNAV_SPACE,
    PNAV_COUNT
};

struct gp_slot {
    bool used;
    enum rb_gamepad_class cls;
    bool z_rz_stick; /* ABS_Z/ABS_RZ are the right stick (rb_gamepad_z_rz_is_stick) */
    struct rb_gamepad_abs_info abs_x, abs_y, abs_rx, abs_ry, abs_z, abs_rz, abs_gas, abs_brake;
    double lx, ly, rx, ry;
    bool src[SRC_COUNT];
    /* Held when the guest got the controllers back (the button that chose Return to Mac OS
     * in the panel): not passed to the guest until released (rb_gamepad_set_enabled). */
    bool mute[SRC_COUNT];
    bool chord_active;
    char name[128];
    char devnode[128];
    char bus[16];
#ifdef __linux__
    int fd;
    struct rb_watch *watch;
    struct rb_gamepad *parent;
#endif
};

struct rb_gamepad {
    struct rb_loop *loop;
    rb_gamepad_key_fn on_key;
    void *data;
    struct rb_gamepad_pippin_cb pippin_cb;
    void *pippin_data;
    enum rb_gamepad_mode mode;
    enum rb_pippin_stick_mode stick_mode;
    uint32_t pippin_map[RB_GP_BTN_COUNT];
    bool enabled;
    bool panel_active;
    struct gp_slot slots[RB_GP_MAX_DEVS];
    int count;
    uint16_t key_ref[RB_GP_KEY_COUNT];
    uint32_t last_aj_mask;
    bool panel_held[PNAV_COUNT];
    double stick_rem_x, stick_rem_y;
#ifdef __linux__
    struct udev *udev;
    struct udev_monitor *mon;
    struct rb_watch *mon_watch;
#endif
};

static const char *const gp_btn_names[RB_GP_BTN_COUNT] = {
    [RB_GP_BTN_DPAD_UP] = "dpad_up",
    [RB_GP_BTN_DPAD_DOWN] = "dpad_down",
    [RB_GP_BTN_DPAD_LEFT] = "dpad_left",
    [RB_GP_BTN_DPAD_RIGHT] = "dpad_right",
    [RB_GP_BTN_SOUTH] = "south",
    [RB_GP_BTN_EAST] = "east",
    [RB_GP_BTN_WEST] = "west",
    [RB_GP_BTN_NORTH] = "north",
    [RB_GP_BTN_TL] = "tl",
    [RB_GP_BTN_TR] = "tr",
    [RB_GP_BTN_TL2] = "tl2",
    [RB_GP_BTN_TR2] = "tr2",
    [RB_GP_BTN_SELECT] = "select",
    [RB_GP_BTN_START] = "start",
    [RB_GP_BTN_MODE] = "mode",
    [RB_GP_BTN_THUMBL] = "thumbl",
    [RB_GP_BTN_THUMBR] = "thumbr",
};

static const struct {
    const char *name;
    uint32_t bit;
} aj_bit_table[] = {
    {"dpad_up", RB_AJ_DPAD_UP},
    {"dpad_down", RB_AJ_DPAD_DOWN},
    {"dpad_left", RB_AJ_DPAD_LEFT},
    {"dpad_right", RB_AJ_DPAD_RIGHT},
    {"red", RB_AJ_RED},
    {"green", RB_AJ_GREEN},
    {"yellow", RB_AJ_YELLOW},
    {"blue", RB_AJ_BLUE},
    {"ltrigger", RB_AJ_LTRIGGER},
    {"rtrigger", RB_AJ_RTRIGGER},
    {"square", RB_AJ_SQUARE},
    {"circle", RB_AJ_CIRCLE},
    {"triangle", RB_AJ_TRIANGLE},
    {"none", 0},
};

const char *rb_gamepad_mode_name(enum rb_gamepad_mode mode)
{
    switch (mode) {
    case RB_GAMEPAD_WASD: return "wasd";
    case RB_GAMEPAD_OFF: return "off";
    case RB_GAMEPAD_PIPPIN: return "pippin";
    case RB_GAMEPAD_ARROWS:
    default: return "arrows";
    }
}

int rb_gamepad_mode_parse(const char *s)
{
    if (!s)
        return -1;
    if (!strcmp(s, "arrows"))
        return RB_GAMEPAD_ARROWS;
    if (!strcmp(s, "wasd"))
        return RB_GAMEPAD_WASD;
    if (!strcmp(s, "pippin"))
        return RB_GAMEPAD_PIPPIN;
    if (!strcmp(s, "off"))
        return RB_GAMEPAD_OFF;
    return -1;
}

const char *rb_pippin_stick_mode_name(enum rb_pippin_stick_mode mode)
{
    switch (mode) {
    case RB_PIPPIN_STICK_LEFT_TRACKBALL: return "leftTrackball";
    case RB_PIPPIN_STICK_RIGHT_TRACKBALL: return "rightTrackball";
    case RB_PIPPIN_STICK_LEFT_DPAD_RIGHT_TRACKBALL: return "leftDpadRightTrackball";
    case RB_PIPPIN_STICK_DISABLED: return "disabled";
    case RB_PIPPIN_STICK_BOTH_TRACKBALL:
    default: return "bothTrackball";
    }
}

int rb_pippin_stick_mode_parse(const char *s)
{
    if (!s)
        return -1;
    if (!strcmp(s, "bothTrackball"))
        return RB_PIPPIN_STICK_BOTH_TRACKBALL;
    if (!strcmp(s, "leftTrackball"))
        return RB_PIPPIN_STICK_LEFT_TRACKBALL;
    if (!strcmp(s, "rightTrackball"))
        return RB_PIPPIN_STICK_RIGHT_TRACKBALL;
    if (!strcmp(s, "leftDpadRightTrackball"))
        return RB_PIPPIN_STICK_LEFT_DPAD_RIGHT_TRACKBALL;
    if (!strcmp(s, "disabled"))
        return RB_PIPPIN_STICK_DISABLED;
    return -1;
}

const char *rb_gamepad_btn_name(enum rb_gamepad_btn btn)
{
    if ((unsigned)btn >= RB_GP_BTN_COUNT)
        return NULL;
    return gp_btn_names[btn];
}

int rb_gamepad_btn_parse(const char *s)
{
    if (!s)
        return -1;
    for (int i = 0; i < RB_GP_BTN_COUNT; i++)
        if (!strcmp(s, gp_btn_names[i]))
            return i;
    return -1;
}

int rb_applejack_bit_parse(const char *s, uint32_t *bit_out)
{
    if (!s)
        return -1;
    for (size_t i = 0; i < sizeof aj_bit_table / sizeof aj_bit_table[0]; i++) {
        if (!strcmp(s, aj_bit_table[i].name)) {
            if (bit_out)
                *bit_out = aj_bit_table[i].bit;
            return 0;
        }
    }
    return -1;
}

void rb_pippin_default_map(uint32_t out_map[RB_GP_BTN_COUNT])
{
    memset(out_map, 0, sizeof(uint32_t) * RB_GP_BTN_COUNT);
    out_map[RB_GP_BTN_DPAD_UP] = RB_AJ_DPAD_UP;
    out_map[RB_GP_BTN_DPAD_DOWN] = RB_AJ_DPAD_DOWN;
    out_map[RB_GP_BTN_DPAD_LEFT] = RB_AJ_DPAD_LEFT;
    out_map[RB_GP_BTN_DPAD_RIGHT] = RB_AJ_DPAD_RIGHT;
    out_map[RB_GP_BTN_NORTH] = RB_AJ_BLUE;
    out_map[RB_GP_BTN_WEST] = RB_AJ_YELLOW;
    out_map[RB_GP_BTN_EAST] = RB_AJ_GREEN;
    out_map[RB_GP_BTN_SOUTH] = RB_AJ_RED;
    out_map[RB_GP_BTN_SELECT] = RB_AJ_SQUARE;
    out_map[RB_GP_BTN_TL] = RB_AJ_CIRCLE;
    out_map[RB_GP_BTN_START] = RB_AJ_TRIANGLE;
    out_map[RB_GP_BTN_TL2] = RB_AJ_LTRIGGER;
    out_map[RB_GP_BTN_TR2] = RB_AJ_RTRIGGER;
}

uint32_t rb_pippin_keyboard_bit(uint32_t evdev_code)
{
    switch (evdev_code) {
    case KEY_UP: return RB_AJ_DPAD_UP;
    case KEY_DOWN: return RB_AJ_DPAD_DOWN;
    case KEY_LEFT: return RB_AJ_DPAD_LEFT;
    case KEY_RIGHT: return RB_AJ_DPAD_RIGHT;
    case KEY_Z: return RB_AJ_RED;
    case KEY_X: return RB_AJ_YELLOW;
    case KEY_C: return RB_AJ_GREEN;
    case KEY_V: return RB_AJ_BLUE;
    case KEY_Q: return RB_AJ_LTRIGGER;
    case KEY_E: return RB_AJ_RTRIGGER;
    case KEY_1: return RB_AJ_SQUARE;
    case KEY_2: return RB_AJ_CIRCLE;
    case KEY_3: return RB_AJ_TRIANGLE;
    default: return 0;
    }
}

void rb_pippin_stick_delta(double nx, double ny, double deadzone, double sensitivity, double *dx, double *dy)
{
    if (deadzone < 0.05)
        deadzone = 0.05;
    if (deadzone > 0.50)
        deadzone = 0.50;
    if (sensitivity < 0.25)
        sensitivity = 0.25;
    if (sensitivity > 3.0)
        sensitivity = 3.0;
    double len = hypot(nx, ny);
    if (!(len > deadzone) || !(len > 0.0)) {
        *dx = 0.0;
        *dy = 0.0;
        return;
    }
    double clamped = len > 1.0 ? 1.0 : len;
    double denom = 1.0 - deadzone;
    if (denom < 0.001)
        denom = 0.001;
    double norm = (clamped - deadzone) / denom;
    double speed = norm * norm * sensitivity * 14.0;
    *dx = (nx / len) * speed;
    *dy = (ny / len) * speed;
}

int rb_gamepad_key_to_qcode(enum rb_gamepad_key key)
{
    switch (key) {
    case RB_GP_KEY_UP: return RB_Q_UP;
    case RB_GP_KEY_DOWN: return RB_Q_DOWN;
    case RB_GP_KEY_LEFT: return RB_Q_LEFT;
    case RB_GP_KEY_RIGHT: return RB_Q_RIGHT;
    case RB_GP_KEY_W: return RB_Q_W;
    case RB_GP_KEY_A: return RB_Q_A;
    case RB_GP_KEY_S: return RB_Q_S;
    case RB_GP_KEY_D: return RB_Q_D;
    case RB_GP_KEY_SPACE: return RB_Q_SPC;
    case RB_GP_KEY_RETURN: return RB_Q_RET;
    case RB_GP_KEY_OPTION: return RB_Q_ALT;
    case RB_GP_KEY_CTRL: return RB_Q_CTRL;
    case RB_GP_KEY_ESC: return RB_Q_ESC;
    default: return 0;
    }
}

static bool bit_in(const unsigned long *bits, size_t nlongs, unsigned bit)
{
    size_t idx = bit / (8 * sizeof(unsigned long));
    if (idx >= nlongs)
        return false;
    return (bits[idx] >> (bit % (8 * sizeof(unsigned long)))) & 1UL;
}

const char *rb_gamepad_class_name(enum rb_gamepad_class cls)
{
    switch (cls) {
    case RB_GP_CLASS_GAMEPAD: return "gamepad";
    case RB_GP_CLASS_JOYSTICK: return "joystick";
    default: return NULL;
    }
}

enum rb_gamepad_class rb_gamepad_classify_bits(const unsigned long *evbits, size_t ev_longs,
                                               const unsigned long *keybits, size_t key_longs,
                                               const unsigned long *absbits, size_t abs_longs,
                                               const unsigned long *propbits, size_t prop_longs)
{
    if (!evbits || !keybits || !bit_in(evbits, ev_longs, EV_KEY))
        return RB_GP_CLASS_NONE;
    for (unsigned b = BTN_GAMEPAD; b <= BTN_THUMBR; b++)
        if (bit_in(keybits, key_longs, b))
            return RB_GP_CLASS_GAMEPAD;
    for (unsigned b = BTN_DPAD_UP; b <= BTN_DPAD_RIGHT; b++)
        if (bit_in(keybits, key_longs, b))
            return RB_GP_CLASS_GAMEPAD;

    /* HID "Joystick" pads: numbered buttons in BTN_TRIGGER..BTN_DEAD plus a stick or a hat. */
    bool numbered = false;
    for (unsigned b = BTN_JOYSTICK; b <= BTN_DEAD && !numbered; b++)
        numbered = bit_in(keybits, key_longs, b);
    if (!numbered || !absbits || !bit_in(evbits, ev_longs, EV_ABS))
        return RB_GP_CLASS_NONE;
    /* Mouse buttons (a mouse with more than 16 runs into the joystick range, as udev's
     * input_id notes), pens, touch and keyboard keys belong to libinput's devices. */
    for (unsigned b = BTN_MOUSE; b < BTN_JOYSTICK; b++)
        if (bit_in(keybits, key_longs, b))
            return RB_GP_CLASS_NONE;
    if (bit_in(keybits, key_longs, BTN_TOOL_PEN) || bit_in(keybits, key_longs, BTN_STYLUS) ||
        bit_in(keybits, key_longs, BTN_TOOL_FINGER) || bit_in(keybits, key_longs, BTN_TOUCH))
        return RB_GP_CLASS_NONE;
    if (bit_in(keybits, key_longs, KEY_A) || bit_in(keybits, key_longs, KEY_Z) ||
        bit_in(keybits, key_longs, KEY_SPACE))
        return RB_GP_CLASS_NONE;
    if (propbits && (bit_in(propbits, prop_longs, INPUT_PROP_POINTER) ||
                     bit_in(propbits, prop_longs, INPUT_PROP_DIRECT) ||
                     bit_in(propbits, prop_longs, INPUT_PROP_ACCELEROMETER)))
        return RB_GP_CLASS_NONE;
    bool stick = bit_in(absbits, abs_longs, ABS_X) && bit_in(absbits, abs_longs, ABS_Y);
    bool hat = bit_in(absbits, abs_longs, ABS_HAT0X) && bit_in(absbits, abs_longs, ABS_HAT0Y);
    return stick || hat ? RB_GP_CLASS_JOYSTICK : RB_GP_CLASS_NONE;
}

bool rb_gamepad_is_gamepad_bits(const unsigned long *evbits, size_t ev_longs, const unsigned long *keybits,
                                size_t key_longs)
{
    return rb_gamepad_classify_bits(evbits, ev_longs, keybits, key_longs, NULL, 0, NULL, 0) == RB_GP_CLASS_GAMEPAD;
}

bool rb_gamepad_z_rz_is_stick(const unsigned long *absbits, size_t abs_longs)
{
    return absbits && bit_in(absbits, abs_longs, ABS_Z) && bit_in(absbits, abs_longs, ABS_RZ) &&
           !bit_in(absbits, abs_longs, ABS_RX) && !bit_in(absbits, abs_longs, ABS_RY);
}

unsigned rb_gamepad_joystick_button(unsigned code)
{
    switch (code) {
    case BTN_TRIGGER: return BTN_WEST;   /* 1 */
    case BTN_THUMB: return BTN_SOUTH;    /* 2 */
    case BTN_THUMB2: return BTN_EAST;    /* 3 */
    case BTN_TOP: return BTN_NORTH;      /* 4 */
    case BTN_TOP2: return BTN_TL;        /* 5 */
    case BTN_PINKIE: return BTN_TR;      /* 6 */
    case BTN_BASE: return BTN_TL2;       /* 7 */
    case BTN_BASE2: return BTN_TR2;      /* 8 */
    case BTN_BASE3: return BTN_SELECT;   /* 9 */
    case BTN_BASE4: return BTN_START;    /* 10 */
    case BTN_BASE5: return BTN_THUMBL;   /* 11 */
    case BTN_BASE6: return BTN_THUMBR;   /* 12 */
    case BTN_JOYSTICK + 12: return BTN_MODE; /* 13: the "PS" / home button of generic pads */
    default: return 0;
    }
}

static int map_source_key(enum rb_gamepad_mode mode, int src)
{
    if (mode != RB_GAMEPAD_ARROWS && mode != RB_GAMEPAD_WASD)
        return -1;
    bool wasd = mode == RB_GAMEPAD_WASD;
    switch (src) {
    case SRC_DPAD_U:
    case SRC_HAT_U:
    case SRC_STICK_U: return wasd ? RB_GP_KEY_W : RB_GP_KEY_UP;
    case SRC_DPAD_D:
    case SRC_HAT_D:
    case SRC_STICK_D: return wasd ? RB_GP_KEY_S : RB_GP_KEY_DOWN;
    case SRC_DPAD_L:
    case SRC_HAT_L:
    case SRC_STICK_L: return wasd ? RB_GP_KEY_A : RB_GP_KEY_LEFT;
    case SRC_DPAD_R:
    case SRC_HAT_R:
    case SRC_STICK_R: return wasd ? RB_GP_KEY_D : RB_GP_KEY_RIGHT;
    case SRC_BTN_SOUTH: return RB_GP_KEY_SPACE;
    case SRC_BTN_EAST:
    case SRC_BTN_TR: return RB_GP_KEY_OPTION;
    case SRC_BTN_WEST:
    case SRC_BTN_TL: return RB_GP_KEY_CTRL;
    case SRC_BTN_NORTH:
    case SRC_BTN_START: return RB_GP_KEY_RETURN;
    case SRC_BTN_SELECT: return RB_GP_KEY_ESC;
    default: return -1;
    }
}

static void emit_key_ref(struct rb_gamepad *gp, int k, bool down)
{
    if (k < 0 || k >= RB_GP_KEY_COUNT)
        return;
    if (down) {
        if (gp->key_ref[k]++ == 0 && gp->on_key) {
            int q = rb_gamepad_key_to_qcode((enum rb_gamepad_key)k);
            if (q)
                gp->on_key(gp->data, q, true);
        }
    } else if (gp->key_ref[k] > 0 && --gp->key_ref[k] == 0 && gp->on_key) {
        int q = rb_gamepad_key_to_qcode((enum rb_gamepad_key)k);
        if (q)
            gp->on_key(gp->data, q, false);
    }
}

static bool active_key_routing(const struct rb_gamepad *gp)
{
    return gp->enabled && (gp->mode == RB_GAMEPAD_ARROWS || gp->mode == RB_GAMEPAD_WASD);
}

static bool active_pippin_routing(const struct rb_gamepad *gp)
{
    return gp->enabled && gp->mode == RB_GAMEPAD_PIPPIN;
}

/* A source as the guest sees it: pressed, and not held over from the panel. */
static bool guest_src(const struct gp_slot *sl, int s) { return sl->src[s] && !sl->mute[s]; }

static uint32_t compute_pippin_mask(const struct rb_gamepad *gp)
{
    if (!active_pippin_routing(gp))
        return 0;
    uint32_t mask = 0;
    for (int i = 0; i < RB_GP_MAX_DEVS; i++) {
        const struct gp_slot *sl = &gp->slots[i];
        if (!sl->used)
            continue;
        if (guest_src(sl, SRC_DPAD_U) || guest_src(sl, SRC_HAT_U))
            mask |= gp->pippin_map[RB_GP_BTN_DPAD_UP];
        if (guest_src(sl, SRC_DPAD_D) || guest_src(sl, SRC_HAT_D))
            mask |= gp->pippin_map[RB_GP_BTN_DPAD_DOWN];
        if (guest_src(sl, SRC_DPAD_L) || guest_src(sl, SRC_HAT_L))
            mask |= gp->pippin_map[RB_GP_BTN_DPAD_LEFT];
        if (guest_src(sl, SRC_DPAD_R) || guest_src(sl, SRC_HAT_R))
            mask |= gp->pippin_map[RB_GP_BTN_DPAD_RIGHT];
        if (guest_src(sl, SRC_BTN_SOUTH))
            mask |= gp->pippin_map[RB_GP_BTN_SOUTH];
        if (guest_src(sl, SRC_BTN_EAST))
            mask |= gp->pippin_map[RB_GP_BTN_EAST];
        if (guest_src(sl, SRC_BTN_WEST))
            mask |= gp->pippin_map[RB_GP_BTN_WEST];
        if (guest_src(sl, SRC_BTN_NORTH))
            mask |= gp->pippin_map[RB_GP_BTN_NORTH];
        if (guest_src(sl, SRC_BTN_TL))
            mask |= gp->pippin_map[RB_GP_BTN_TL];
        if (guest_src(sl, SRC_BTN_TR))
            mask |= gp->pippin_map[RB_GP_BTN_TR];
        if (guest_src(sl, SRC_BTN_TL2) || guest_src(sl, SRC_ABS_TL2) || guest_src(sl, SRC_ABS_BRAKE))
            mask |= gp->pippin_map[RB_GP_BTN_TL2];
        if (guest_src(sl, SRC_BTN_TR2) || guest_src(sl, SRC_ABS_TR2) || guest_src(sl, SRC_ABS_GAS))
            mask |= gp->pippin_map[RB_GP_BTN_TR2];
        if (guest_src(sl, SRC_BTN_SELECT))
            mask |= gp->pippin_map[RB_GP_BTN_SELECT];
        if (guest_src(sl, SRC_BTN_START))
            mask |= gp->pippin_map[RB_GP_BTN_START];
        if (guest_src(sl, SRC_BTN_MODE))
            mask |= gp->pippin_map[RB_GP_BTN_MODE];
        if (guest_src(sl, SRC_BTN_THUMBL))
            mask |= gp->pippin_map[RB_GP_BTN_THUMBL];
        if (guest_src(sl, SRC_BTN_THUMBR))
            mask |= gp->pippin_map[RB_GP_BTN_THUMBR];
        if (gp->stick_mode == RB_PIPPIN_STICK_LEFT_DPAD_RIGHT_TRACKBALL) {
            if (guest_src(sl, SRC_STICK_U))
                mask |= RB_AJ_DPAD_UP;
            if (guest_src(sl, SRC_STICK_D))
                mask |= RB_AJ_DPAD_DOWN;
            if (guest_src(sl, SRC_STICK_L))
                mask |= RB_AJ_DPAD_LEFT;
            if (guest_src(sl, SRC_STICK_R))
                mask |= RB_AJ_DPAD_RIGHT;
        }
    }
    return mask & RB_AJ_VALID_MASK;
}

static void sync_pippin_mask(struct rb_gamepad *gp)
{
    uint32_t next = compute_pippin_mask(gp);
    if (next == gp->last_aj_mask)
        return;
    gp->last_aj_mask = next;
    if (gp->pippin_cb.applejack)
        gp->pippin_cb.applejack(gp->pippin_data, next);
}

static void panel_nav_key_spec(int pnav, int *rbkey, unsigned *mods)
{
    *mods = 0;
    switch (pnav) {
    case PNAV_UP: *rbkey = RBUI_KEY_UP; break;
    case PNAV_DOWN: *rbkey = RBUI_KEY_DOWN; break;
    case PNAV_LEFT: *rbkey = RBUI_KEY_LEFT; break;
    case PNAV_RIGHT: *rbkey = RBUI_KEY_RIGHT; break;
    case PNAV_RETURN: *rbkey = RBUI_KEY_RETURN; break;
    case PNAV_ESC: *rbkey = RBUI_KEY_ESCAPE; break;
    case PNAV_TAB: *rbkey = RBUI_KEY_TAB; break;
    case PNAV_SHIFT_TAB:
        *rbkey = RBUI_KEY_TAB;
        *mods = RBUI_MOD_SHIFT;
        break;
    case PNAV_SPACE: *rbkey = RBUI_KEY_SPACE; break;
    default: *rbkey = RBUI_KEY_NONE; break;
    }
}

static void sync_panel_nav(struct rb_gamepad *gp)
{
    bool next[PNAV_COUNT] = {0};
    if (gp->panel_active && gp->mode != RB_GAMEPAD_OFF) {
        for (int i = 0; i < RB_GP_MAX_DEVS; i++) {
            const struct gp_slot *sl = &gp->slots[i];
            if (!sl->used)
                continue;
            if (sl->src[SRC_DPAD_U] || sl->src[SRC_HAT_U] || sl->src[SRC_STICK_U])
                next[PNAV_UP] = true;
            if (sl->src[SRC_DPAD_D] || sl->src[SRC_HAT_D] || sl->src[SRC_STICK_D])
                next[PNAV_DOWN] = true;
            if (sl->src[SRC_DPAD_L] || sl->src[SRC_HAT_L] || sl->src[SRC_STICK_L])
                next[PNAV_LEFT] = true;
            if (sl->src[SRC_DPAD_R] || sl->src[SRC_HAT_R] || sl->src[SRC_STICK_R])
                next[PNAV_RIGHT] = true;
            if (sl->src[SRC_BTN_SOUTH] || (sl->src[SRC_BTN_START] && !sl->chord_active && !sl->src[SRC_BTN_SELECT]))
                next[PNAV_RETURN] = true;
            if (sl->src[SRC_BTN_EAST])
                next[PNAV_ESC] = true;
            if (sl->src[SRC_BTN_TR])
                next[PNAV_TAB] = true;
            if (sl->src[SRC_BTN_TL])
                next[PNAV_SHIFT_TAB] = true;
            /* North (Y / Triangle, button 4) presses the focused control, as Space does:
             * a button that isn't the default one, a checkbox, a popup menu. */
            if (sl->src[SRC_BTN_NORTH])
                next[PNAV_SPACE] = true;
        }
    }
    for (int k = 0; k < PNAV_COUNT; k++) {
        if (next[k] == gp->panel_held[k])
            continue;
        gp->panel_held[k] = next[k];
        if (gp->pippin_cb.panel_key) {
            int rbkey = RBUI_KEY_NONE;
            unsigned mods = 0;
            panel_nav_key_spec(k, &rbkey, &mods);
            if (rbkey != RBUI_KEY_NONE)
                gp->pippin_cb.panel_key(gp->pippin_data, rbkey, mods, next[k]);
        }
    }
}

static void sync_all_keys(struct rb_gamepad *gp, enum rb_gamepad_mode prev_mode, bool prev_key_active)
{
    bool next_key_active = active_key_routing(gp);
    if (prev_key_active && (!next_key_active || prev_mode != gp->mode)) {
        for (int k = 0; k < RB_GP_KEY_COUNT; k++) {
            if (gp->key_ref[k] > 0) {
                gp->key_ref[k] = 0;
                if (gp->on_key) {
                    int q = rb_gamepad_key_to_qcode((enum rb_gamepad_key)k);
                    if (q)
                        gp->on_key(gp->data, q, false);
                }
            }
        }
    }
    if (next_key_active && (!prev_key_active || prev_mode != gp->mode)) {
        for (int i = 0; i < RB_GP_MAX_DEVS; i++) {
            if (!gp->slots[i].used)
                continue;
            for (int s = 0; s < SRC_COUNT; s++) {
                if (guest_src(&gp->slots[i], s))
                    emit_key_ref(gp, map_source_key(gp->mode, s), true);
            }
        }
    }
    if (!active_pippin_routing(gp) || gp->stick_mode == RB_PIPPIN_STICK_DISABLED) {
        gp->stick_rem_x = 0.0;
        gp->stick_rem_y = 0.0;
    }
    sync_pippin_mask(gp);
    sync_panel_nav(gp);
}

static void set_src(struct rb_gamepad *gp, struct gp_slot *sl, int src, bool down)
{
    if (src < 0 || src >= SRC_COUNT || sl->src[src] == down)
        return;
    sl->src[src] = down;
    bool muted = sl->mute[src];
    if (!down)
        sl->mute[src] = false;
    if (!muted && active_key_routing(gp))
        emit_key_ref(gp, map_source_key(gp->mode, src), down);
}

static void clear_slot_sources(struct rb_gamepad *gp, struct gp_slot *sl)
{
    for (int s = 0; s < SRC_COUNT; s++)
        set_src(gp, sl, s, false);
    sl->lx = sl->ly = sl->rx = sl->ry = 0.0;
    sl->chord_active = false;
    sync_pippin_mask(gp);
    sync_panel_nav(gp);
}

static void stick_dir(const struct rb_gamepad_abs_info *info, int32_t value, bool prev_neg, bool prev_pos,
                      bool *neg_out, bool *pos_out)
{
    int32_t mn = info->minimum, mx = info->maximum;
    if (mx <= mn) {
        mn = -32768;
        mx = 32767;
    }
    int64_t mid = ((int64_t)mn + (int64_t)mx) / 2;
    int64_t half = ((int64_t)mx - (int64_t)mn) / 2;
    if (half <= 0)
        half = 1;
    int64_t hi = half / 2;        /* 50% threshold to press */
    int64_t lo = (half * 7) / 20; /* 35% threshold to release (hysteresis) */
    if (info->flat > lo)
        lo = info->flat;
    if (lo > hi)
        hi = lo;
    int64_t d = (int64_t)value - mid;
    *neg_out = d <= -(prev_neg ? lo : hi);
    *pos_out = d >= (prev_pos ? lo : hi);
}

static double norm_axis(const struct rb_gamepad_abs_info *info, int32_t value)
{
    int32_t mn = info->minimum, mx = info->maximum;
    if (mx <= mn) {
        mn = -32768;
        mx = 32767;
    }
    double mid = ((double)mn + (double)mx) * 0.5;
    double half = ((double)mx - (double)mn) * 0.5;
    if (half <= 0.0)
        return 0.0;
    double v = ((double)value - mid) / half;
    if (v < -1.0)
        v = -1.0;
    if (v > 1.0)
        v = 1.0;
    return v;
}

static bool trigger_pressed(const struct rb_gamepad_abs_info *info, int32_t value, bool prev)
{
    int32_t mn = info->minimum, mx = info->maximum;
    if (mx <= mn) {
        mn = 0;
        mx = 255;
    }
    double span = (double)mx - (double)mn;
    double frac = ((double)value - (double)mn) / (span > 0.0 ? span : 1.0);
    return frac > (prev ? 0.15 : 0.25);
}

int rb_gamepad_add_slot(struct rb_gamepad *gp, const struct rb_gamepad_abs_info *abs_x,
                        const struct rb_gamepad_abs_info *abs_y)
{
    if (!gp)
        return -1;
    for (int i = 0; i < RB_GP_MAX_DEVS; i++) {
        if (!gp->slots[i].used) {
            memset(&gp->slots[i], 0, sizeof gp->slots[i]);
            gp->slots[i].used = true;
            if (abs_x && abs_x->maximum > abs_x->minimum)
                gp->slots[i].abs_x = *abs_x;
            else
                gp->slots[i].abs_x = (struct rb_gamepad_abs_info){-32768, 32767, 4096};
            if (abs_y && abs_y->maximum > abs_y->minimum)
                gp->slots[i].abs_y = *abs_y;
            else
                gp->slots[i].abs_y = (struct rb_gamepad_abs_info){-32768, 32767, 4096};
            gp->slots[i].abs_rx = (struct rb_gamepad_abs_info){-32768, 32767, 4096};
            gp->slots[i].abs_ry = (struct rb_gamepad_abs_info){-32768, 32767, 4096};
            gp->slots[i].abs_z = (struct rb_gamepad_abs_info){0, 255, 0};
            gp->slots[i].abs_rz = (struct rb_gamepad_abs_info){0, 255, 0};
            gp->slots[i].abs_gas = (struct rb_gamepad_abs_info){0, 1023, 0};
            gp->slots[i].abs_brake = (struct rb_gamepad_abs_info){0, 1023, 0};
            gp->slots[i].cls = RB_GP_CLASS_GAMEPAD;
            snprintf(gp->slots[i].bus, sizeof gp->slots[i].bus, "%s", "usb");
            snprintf(gp->slots[i].name, sizeof gp->slots[i].name, "gamepad-%d", i);
#ifdef __linux__
            gp->slots[i].fd = -1;
            gp->slots[i].parent = gp;
#endif
            gp->count++;
            return i;
        }
    }
    return -1;
}

void rb_gamepad_set_slot_axes(struct rb_gamepad *gp, int slot, const struct rb_gamepad_abs_info *abs_rx,
                              const struct rb_gamepad_abs_info *abs_ry, const struct rb_gamepad_abs_info *abs_z,
                              const struct rb_gamepad_abs_info *abs_rz)
{
    if (!gp || slot < 0 || slot >= RB_GP_MAX_DEVS || !gp->slots[slot].used)
        return;
    struct gp_slot *sl = &gp->slots[slot];
    if (abs_rx && abs_rx->maximum > abs_rx->minimum)
        sl->abs_rx = *abs_rx;
    if (abs_ry && abs_ry->maximum > abs_ry->minimum)
        sl->abs_ry = *abs_ry;
    if (abs_z && abs_z->maximum > abs_z->minimum)
        sl->abs_z = *abs_z;
    if (abs_rz && abs_rz->maximum > abs_rz->minimum)
        sl->abs_rz = *abs_rz;
}

void rb_gamepad_set_slot_info(struct rb_gamepad *gp, int slot, const char *name, const char *devnode, const char *bus)
{
    if (!gp || slot < 0 || slot >= RB_GP_MAX_DEVS || !gp->slots[slot].used)
        return;
    struct gp_slot *sl = &gp->slots[slot];
    if (name && name[0])
        snprintf(sl->name, sizeof sl->name, "%s", name);
    if (devnode)
        snprintf(sl->devnode, sizeof sl->devnode, "%s", devnode);
    if (bus && (!strcmp(bus, "bluetooth") || !strcmp(bus, "usb")))
        snprintf(sl->bus, sizeof sl->bus, "%s", bus);
}

void rb_gamepad_set_slot_layout(struct rb_gamepad *gp, int slot, enum rb_gamepad_class cls, bool z_rz_stick)
{
    if (!gp || slot < 0 || slot >= RB_GP_MAX_DEVS || !gp->slots[slot].used)
        return;
    struct gp_slot *sl = &gp->slots[slot];
    clear_slot_sources(gp, sl);
    sl->cls = cls == RB_GP_CLASS_JOYSTICK ? RB_GP_CLASS_JOYSTICK : RB_GP_CLASS_GAMEPAD;
    sl->z_rz_stick = z_rz_stick;
}

void rb_gamepad_set_slot_triggers(struct rb_gamepad *gp, int slot, const struct rb_gamepad_abs_info *abs_brake,
                                  const struct rb_gamepad_abs_info *abs_gas)
{
    if (!gp || slot < 0 || slot >= RB_GP_MAX_DEVS || !gp->slots[slot].used)
        return;
    struct gp_slot *sl = &gp->slots[slot];
    if (abs_brake && abs_brake->maximum > abs_brake->minimum)
        sl->abs_brake = *abs_brake;
    if (abs_gas && abs_gas->maximum > abs_gas->minimum)
        sl->abs_gas = *abs_gas;
}

void rb_gamepad_remove_slot(struct rb_gamepad *gp, int slot)
{
    if (!gp || slot < 0 || slot >= RB_GP_MAX_DEVS || !gp->slots[slot].used)
        return;
    clear_slot_sources(gp, &gp->slots[slot]);
#ifdef __linux__
    if (gp->slots[slot].watch)
        rb_watch_remove(gp->slots[slot].watch);
    if (gp->slots[slot].fd >= 0)
        close(gp->slots[slot].fd);
#endif
    memset(&gp->slots[slot], 0, sizeof gp->slots[slot]);
#ifdef __linux__
    gp->slots[slot].fd = -1;
#endif
    gp->count--;
}

void rb_gamepad_feed_ev(struct rb_gamepad *gp, int slot, uint16_t type, uint16_t code, int32_t value)
{
    if (!gp || slot < 0 || slot >= RB_GP_MAX_DEVS || !gp->slots[slot].used)
        return;
    struct gp_slot *sl = &gp->slots[slot];
    if (type == EV_SYN && code == SYN_DROPPED) {
        clear_slot_sources(gp, sl);
        return;
    }
    if (type == EV_KEY) {
        if (sl->cls == RB_GP_CLASS_JOYSTICK && code >= BTN_JOYSTICK && code <= BTN_DEAD) {
            code = (uint16_t)rb_gamepad_joystick_button(code);
            if (!code)
                return;
        }
        bool down = value != 0;
        bool was_both = sl->src[SRC_BTN_SELECT] && sl->src[SRC_BTN_START];
        bool mode_edge = (code == BTN_MODE) && down && !sl->src[SRC_BTN_MODE];
        switch (code) {
        case BTN_DPAD_UP: set_src(gp, sl, SRC_DPAD_U, down); break;
        case BTN_DPAD_DOWN: set_src(gp, sl, SRC_DPAD_D, down); break;
        case BTN_DPAD_LEFT: set_src(gp, sl, SRC_DPAD_L, down); break;
        case BTN_DPAD_RIGHT: set_src(gp, sl, SRC_DPAD_R, down); break;
        case BTN_SOUTH: set_src(gp, sl, SRC_BTN_SOUTH, down); break;
        case BTN_EAST: set_src(gp, sl, SRC_BTN_EAST, down); break;
        case BTN_WEST: set_src(gp, sl, SRC_BTN_WEST, down); break;
        case BTN_NORTH: set_src(gp, sl, SRC_BTN_NORTH, down); break;
        case BTN_START: set_src(gp, sl, SRC_BTN_START, down); break;
        case BTN_SELECT: set_src(gp, sl, SRC_BTN_SELECT, down); break;
        case BTN_TL: set_src(gp, sl, SRC_BTN_TL, down); break;
        case BTN_TR: set_src(gp, sl, SRC_BTN_TR, down); break;
        case BTN_TL2: set_src(gp, sl, SRC_BTN_TL2, down); break;
        case BTN_TR2: set_src(gp, sl, SRC_BTN_TR2, down); break;
        case BTN_MODE: set_src(gp, sl, SRC_BTN_MODE, down); break;
        case BTN_THUMBL: set_src(gp, sl, SRC_BTN_THUMBL, down); break;
        case BTN_THUMBR: set_src(gp, sl, SRC_BTN_THUMBR, down); break;
        default: break;
        }
        bool now_both = sl->src[SRC_BTN_SELECT] && sl->src[SRC_BTN_START];
        if (!sl->src[SRC_BTN_SELECT] && !sl->src[SRC_BTN_START])
            sl->chord_active = false;
        bool combo_edge = !was_both && now_both;
        if (combo_edge)
            sl->chord_active = true;
        sync_pippin_mask(gp);
        sync_panel_nav(gp);
        if ((mode_edge || combo_edge) && gp->mode != RB_GAMEPAD_OFF && gp->pippin_cb.panel_chord)
            gp->pippin_cb.panel_chord(gp->pippin_data);
        return;
    }
    if (type == EV_ABS) {
        if (code == ABS_HAT0X) {
            set_src(gp, sl, SRC_HAT_L, value < 0);
            set_src(gp, sl, SRC_HAT_R, value > 0);
        } else if (code == ABS_HAT0Y) {
            set_src(gp, sl, SRC_HAT_U, value < 0);
            set_src(gp, sl, SRC_HAT_D, value > 0);
        } else if (code == ABS_X) {
            sl->lx = norm_axis(&sl->abs_x, value);
            bool neg = false, pos = false;
            stick_dir(&sl->abs_x, value, sl->src[SRC_STICK_L], sl->src[SRC_STICK_R], &neg, &pos);
            set_src(gp, sl, SRC_STICK_L, neg);
            set_src(gp, sl, SRC_STICK_R, pos);
        } else if (code == ABS_Y) {
            sl->ly = norm_axis(&sl->abs_y, value);
            bool neg = false, pos = false;
            stick_dir(&sl->abs_y, value, sl->src[SRC_STICK_U], sl->src[SRC_STICK_D], &neg, &pos);
            set_src(gp, sl, SRC_STICK_U, neg);
            set_src(gp, sl, SRC_STICK_D, pos);
        } else if (code == ABS_RX) {
            sl->rx = norm_axis(&sl->abs_rx, value);
        } else if (code == ABS_RY) {
            sl->ry = norm_axis(&sl->abs_ry, value);
        } else if (code == ABS_Z && sl->z_rz_stick) {
            sl->rx = norm_axis(&sl->abs_z, value);
        } else if (code == ABS_RZ && sl->z_rz_stick) {
            sl->ry = norm_axis(&sl->abs_rz, value);
        } else if (code == ABS_Z) {
            set_src(gp, sl, SRC_ABS_TL2, trigger_pressed(&sl->abs_z, value, sl->src[SRC_ABS_TL2]));
        } else if (code == ABS_RZ) {
            set_src(gp, sl, SRC_ABS_TR2, trigger_pressed(&sl->abs_rz, value, sl->src[SRC_ABS_TR2]));
        } else if (code == ABS_BRAKE) {
            set_src(gp, sl, SRC_ABS_BRAKE, trigger_pressed(&sl->abs_brake, value, sl->src[SRC_ABS_BRAKE]));
        } else if (code == ABS_GAS) {
            set_src(gp, sl, SRC_ABS_GAS, trigger_pressed(&sl->abs_gas, value, sl->src[SRC_ABS_GAS]));
        }
        sync_pippin_mask(gp);
        sync_panel_nav(gp);
        if (active_pippin_routing(gp) && gp->pippin_cb.stick_wake && rb_gamepad_sticks_active(gp))
            gp->pippin_cb.stick_wake(gp->pippin_data);
    }
}

void rb_gamepad_set_mode(struct rb_gamepad *gp, enum rb_gamepad_mode mode)
{
    if (!gp)
        return;
    if (mode != RB_GAMEPAD_ARROWS && mode != RB_GAMEPAD_WASD &&
        mode != RB_GAMEPAD_OFF && mode != RB_GAMEPAD_PIPPIN)
        mode = RB_GAMEPAD_ARROWS;
    if (mode == gp->mode)
        return;
    enum rb_gamepad_mode prev_mode = gp->mode;
    bool prev_active = active_key_routing(gp);
    gp->mode = mode;
    sync_all_keys(gp, prev_mode, prev_active);
}

enum rb_gamepad_mode rb_gamepad_get_mode(const struct rb_gamepad *gp)
{
    return gp ? gp->mode : RB_GAMEPAD_OFF;
}

void rb_gamepad_set_enabled(struct rb_gamepad *gp, bool enabled)
{
    if (!gp || enabled == gp->enabled)
        return;
    bool prev_active = active_key_routing(gp);
    gp->enabled = enabled;
    if (enabled) {
        /* The button that closed the panel (A on Return to Mac OS) is still down: Mac OS or the
         * Pippin gets it only once it is released and pressed again. */
        for (int i = 0; i < RB_GP_MAX_DEVS; i++)
            if (gp->slots[i].used)
                memcpy(gp->slots[i].mute, gp->slots[i].src, sizeof gp->slots[i].mute);
    }
    sync_all_keys(gp, gp->mode, prev_active);
}

bool rb_gamepad_get_enabled(const struct rb_gamepad *gp) { return gp && gp->enabled; }

void rb_gamepad_set_panel_active(struct rb_gamepad *gp, bool active)
{
    if (!gp || active == gp->panel_active)
        return;
    gp->panel_active = active;
    sync_panel_nav(gp);
}

bool rb_gamepad_get_panel_active(const struct rb_gamepad *gp) { return gp && gp->panel_active; }

void rb_gamepad_set_pippin_stick_mode(struct rb_gamepad *gp, enum rb_pippin_stick_mode mode)
{
    if (!gp)
        return;
    if ((unsigned)mode > RB_PIPPIN_STICK_DISABLED)
        mode = RB_PIPPIN_STICK_BOTH_TRACKBALL;
    if (mode == gp->stick_mode)
        return;
    gp->stick_mode = mode;
    gp->stick_rem_x = 0.0;
    gp->stick_rem_y = 0.0;
    sync_pippin_mask(gp);
}

enum rb_pippin_stick_mode rb_gamepad_get_pippin_stick_mode(const struct rb_gamepad *gp)
{
    return gp ? gp->stick_mode : RB_PIPPIN_STICK_BOTH_TRACKBALL;
}

void rb_gamepad_set_pippin_map(struct rb_gamepad *gp, const uint32_t map[RB_GP_BTN_COUNT])
{
    if (!gp || !map)
        return;
    for (int i = 0; i < RB_GP_BTN_COUNT; i++)
        gp->pippin_map[i] = map[i] & RB_AJ_VALID_MASK;
    sync_pippin_mask(gp);
}

static void sum_stick_deltas(const struct rb_gamepad *gp, double *dx_sum, double *dy_sum)
{
    *dx_sum = 0.0;
    *dy_sum = 0.0;
    if (!active_pippin_routing(gp) || gp->stick_mode == RB_PIPPIN_STICK_DISABLED)
        return;
    for (int i = 0; i < RB_GP_MAX_DEVS; i++) {
        const struct gp_slot *sl = &gp->slots[i];
        if (!sl->used)
            continue;
        double lx = 0.0, ly = 0.0, rx = 0.0, ry = 0.0;
        if (gp->stick_mode == RB_PIPPIN_STICK_BOTH_TRACKBALL || gp->stick_mode == RB_PIPPIN_STICK_LEFT_TRACKBALL)
            rb_pippin_stick_delta(sl->lx, sl->ly, PIPPIN_STICK_DEADZONE, PIPPIN_STICK_SENSITIVITY, &lx, &ly);
        if (gp->stick_mode == RB_PIPPIN_STICK_BOTH_TRACKBALL || gp->stick_mode == RB_PIPPIN_STICK_RIGHT_TRACKBALL ||
            gp->stick_mode == RB_PIPPIN_STICK_LEFT_DPAD_RIGHT_TRACKBALL)
            rb_pippin_stick_delta(sl->rx, sl->ry, PIPPIN_STICK_DEADZONE, PIPPIN_STICK_SENSITIVITY, &rx, &ry);
        *dx_sum += lx + rx;
        *dy_sum += ly + ry;
    }
}

bool rb_gamepad_sticks_active(const struct rb_gamepad *gp)
{
    if (!active_pippin_routing(gp) || gp->stick_mode == RB_PIPPIN_STICK_DISABLED)
        return false;
    double dx = 0.0, dy = 0.0;
    sum_stick_deltas(gp, &dx, &dy);
    return dx != 0.0 || dy != 0.0 || fabs(gp->stick_rem_x) >= 1.0 || fabs(gp->stick_rem_y) >= 1.0;
}

bool rb_gamepad_tick(struct rb_gamepad *gp, int32_t *dx_out, int32_t *dy_out)
{
    if (dx_out)
        *dx_out = 0;
    if (dy_out)
        *dy_out = 0;
    if (!active_pippin_routing(gp) || gp->stick_mode == RB_PIPPIN_STICK_DISABLED) {
        if (gp)
            gp->stick_rem_x = gp->stick_rem_y = 0.0;
        return false;
    }
    double dx = 0.0, dy = 0.0;
    sum_stick_deltas(gp, &dx, &dy);
    if (dx == 0.0 && dy == 0.0) {
        gp->stick_rem_x = 0.0;
        gp->stick_rem_y = 0.0;
        return false;
    }
    gp->stick_rem_x += dx;
    gp->stick_rem_y += dy;
    int32_t ix = (int32_t)trunc(gp->stick_rem_x);
    int32_t iy = (int32_t)trunc(gp->stick_rem_y);
    if (ix == 0 && iy == 0)
        return false;
    gp->stick_rem_x -= (double)ix;
    gp->stick_rem_y -= (double)iy;
    if (dx_out)
        *dx_out = ix;
    if (dy_out)
        *dy_out = iy;
    return true;
}

int rb_gamepad_count(const struct rb_gamepad *gp) { return gp ? gp->count : 0; }

int rb_gamepad_devices(const struct rb_gamepad *gp, struct rb_gamepad_dev_info *out, int max)
{
    if (!gp || !out || max <= 0)
        return 0;
    int n = 0;
    for (int i = 0; i < RB_GP_MAX_DEVS && n < max; i++) {
        if (!gp->slots[i].used)
            continue;
        snprintf(out[n].name, sizeof out[n].name, "%s", gp->slots[i].name);
        snprintf(out[n].devnode, sizeof out[n].devnode, "%s", gp->slots[i].devnode);
        snprintf(out[n].bus, sizeof out[n].bus, "%s", gp->slots[i].bus);
        snprintf(out[n].layout, sizeof out[n].layout, "%s", rb_gamepad_class_name(gp->slots[i].cls));
        n++;
    }
    return n;
}

#ifdef __linux__
#define NLONGS(n) (((n) + 8 * sizeof(unsigned long) - 1) / (8 * sizeof(unsigned long)))

static int slot_by_devnode(const struct rb_gamepad *gp, const char *devnode)
{
    for (int i = 0; i < RB_GP_MAX_DEVS; i++)
        if (gp->slots[i].used && !strcmp(gp->slots[i].devnode, devnode))
            return i;
    return -1;
}

static void gp_fd_ready(void *data, int fd, uint32_t events)
{
    struct gp_slot *sl = data;
    struct rb_gamepad *gp = sl->parent;
    int slot = (int)(sl - gp->slots);
    if (events & (EPOLLHUP | EPOLLERR)) {
        rb_log("gamepad: removed %s", sl->devnode);
        rb_gamepad_remove_slot(gp, slot);
        if (gp->pippin_cb.devices_changed)
            gp->pippin_cb.devices_changed(gp->pippin_data);
        return;
    }
    struct input_event evs[64];
    for (;;) {
        ssize_t n = read(fd, evs, sizeof evs);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK)
                break;
            rb_log("gamepad: %s read error: %s", sl->devnode, strerror(errno));
            rb_gamepad_remove_slot(gp, slot);
            if (gp->pippin_cb.devices_changed)
                gp->pippin_cb.devices_changed(gp->pippin_data);
            return;
        }
        if (n == 0) {
            rb_gamepad_remove_slot(gp, slot);
            if (gp->pippin_cb.devices_changed)
                gp->pippin_cb.devices_changed(gp->pippin_data);
            return;
        }
        size_t count = (size_t)n / sizeof evs[0];
        for (size_t i = 0; i < count; i++)
            rb_gamepad_feed_ev(gp, slot, evs[i].type, evs[i].code, evs[i].value);
    }
}

static struct rb_gamepad_abs_info read_abs_info(int fd, int code, struct rb_gamepad_abs_info fallback)
{
    struct input_absinfo ai = {0};
    if (ioctl(fd, EVIOCGABS(code), &ai) >= 0 && ai.maximum > ai.minimum)
        return (struct rb_gamepad_abs_info){ai.minimum, ai.maximum, ai.flat};
    return fallback;
}

static void try_open_devnode(struct rb_gamepad *gp, const char *devnode)
{
    if (!gp->loop || !devnode || strncmp(devnode, "/dev/input/event", 16) || strlen(devnode) >= 128)
        return;
    if (slot_by_devnode(gp, devnode) >= 0)
        return;
    int fd = open(devnode, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return;
    unsigned long evbits[NLONGS(EV_MAX + 1)] = {0};
    unsigned long keybits[NLONGS(KEY_MAX + 1)] = {0};
    unsigned long absbits[NLONGS(ABS_MAX + 1)] = {0};
    unsigned long propbits[NLONGS(INPUT_PROP_MAX + 1)] = {0};
    if (ioctl(fd, EVIOCGBIT(0, sizeof evbits), evbits) < 0 ||
        ioctl(fd, EVIOCGBIT(EV_KEY, sizeof keybits), keybits) < 0) {
        close(fd);
        return;
    }
    /* Devices without them (no EV_ABS, an old kernel's EVIOCGPROP) read as empty. */
    if (ioctl(fd, EVIOCGBIT(EV_ABS, sizeof absbits), absbits) < 0)
        memset(absbits, 0, sizeof absbits);
    if (ioctl(fd, EVIOCGPROP(sizeof propbits), propbits) < 0)
        memset(propbits, 0, sizeof propbits);
    enum rb_gamepad_class cls = rb_gamepad_classify_bits(evbits, NLONGS(EV_MAX + 1), keybits, NLONGS(KEY_MAX + 1),
                                                         absbits, NLONGS(ABS_MAX + 1), propbits,
                                                         NLONGS(INPUT_PROP_MAX + 1));
    if (cls == RB_GP_CLASS_NONE) {
        close(fd);
        return;
    }
    bool z_rz_stick = rb_gamepad_z_rz_is_stick(absbits, NLONGS(ABS_MAX + 1));
    struct rb_gamepad_abs_info def_stick = {-32768, 32767, 4096};
    struct rb_gamepad_abs_info def_trig = {0, 255, 0};
    struct rb_gamepad_abs_info def_pedal = {0, 1023, 0};
    struct rb_gamepad_abs_info ax = read_abs_info(fd, ABS_X, def_stick);
    struct rb_gamepad_abs_info ay = read_abs_info(fd, ABS_Y, def_stick);
    struct rb_gamepad_abs_info arx = read_abs_info(fd, ABS_RX, def_stick);
    struct rb_gamepad_abs_info ary = read_abs_info(fd, ABS_RY, def_stick);
    struct rb_gamepad_abs_info az = read_abs_info(fd, ABS_Z, z_rz_stick ? def_stick : def_trig);
    struct rb_gamepad_abs_info arz = read_abs_info(fd, ABS_RZ, z_rz_stick ? def_stick : def_trig);
    struct rb_gamepad_abs_info abrake = read_abs_info(fd, ABS_BRAKE, def_pedal);
    struct rb_gamepad_abs_info agas = read_abs_info(fd, ABS_GAS, def_pedal);
    int slot = rb_gamepad_add_slot(gp, &ax, &ay);
    if (slot < 0) {
        close(fd);
        return;
    }
    rb_gamepad_set_slot_axes(gp, slot, &arx, &ary, &az, &arz);
    rb_gamepad_set_slot_triggers(gp, slot, &abrake, &agas);
    rb_gamepad_set_slot_layout(gp, slot, cls, z_rz_stick);
    char name[128] = "gamepad";
    if (ioctl(fd, EVIOCGNAME(sizeof name), name) < 0 || !name[0])
        snprintf(name, sizeof name, "%s", devnode);
    struct input_id iid = {0};
    const char *bus = "usb";
    if (ioctl(fd, EVIOCGID, &iid) >= 0 && iid.bustype == BUS_BLUETOOTH)
        bus = "bluetooth";
    rb_gamepad_set_slot_info(gp, slot, name, devnode, bus);
    struct gp_slot *sl = &gp->slots[slot];
    sl->fd = fd;
    sl->watch = rb_loop_watch(gp->loop, fd, EPOLLIN, gp_fd_ready, sl);
    if (!sl->watch) {
        rb_gamepad_remove_slot(gp, slot);
        return;
    }
    rb_log("gamepad: connected '%s' (%s, %s, %s%s)", sl->name, sl->devnode, sl->bus, rb_gamepad_class_name(sl->cls),
           sl->z_rz_stick ? ", right stick on Z/RZ" : "");
    if (gp->pippin_cb.devices_changed)
        gp->pippin_cb.devices_changed(gp->pippin_data);
}

static void gp_udev_ready(void *data, int fd, uint32_t events)
{
    (void)fd;
    (void)events;
    struct rb_gamepad *gp = data;
    struct udev_device *ud;
    while ((ud = udev_monitor_receive_device(gp->mon))) {
        const char *act = udev_device_get_action(ud);
        const char *devnode = udev_device_get_devnode(ud);
        if (devnode) {
            if (act && !strcmp(act, "remove")) {
                int slot = slot_by_devnode(gp, devnode);
                if (slot >= 0) {
                    rb_gamepad_remove_slot(gp, slot);
                    if (gp->pippin_cb.devices_changed)
                        gp->pippin_cb.devices_changed(gp->pippin_data);
                }
            } else if (!act || !strcmp(act, "add") || !strcmp(act, "change")) {
                try_open_devnode(gp, devnode);
            }
        }
        udev_device_unref(ud);
    }
}

static void scan_initial_gamepads(struct rb_gamepad *gp)
{
    DIR *d = opendir("/dev/input");
    if (!d)
        return;
    struct dirent *de;
    while ((de = readdir(d))) {
        if (strncmp(de->d_name, "event", 5))
            continue;
        char path[128];
        if (snprintf(path, sizeof path, "/dev/input/%s", de->d_name) < (int)sizeof path)
            try_open_devnode(gp, path);
    }
    closedir(d);
}
#endif

struct rb_gamepad *rb_gamepad_new(struct rb_loop *loop, rb_gamepad_key_fn on_key, void *data)
{
    struct rb_gamepad *gp = calloc(1, sizeof *gp);
    if (!gp)
        return NULL;
    gp->loop = loop;
    gp->on_key = on_key;
    gp->data = data;
    gp->mode = RB_GAMEPAD_ARROWS;
    gp->stick_mode = RB_PIPPIN_STICK_BOTH_TRACKBALL;
    rb_pippin_default_map(gp->pippin_map);
#ifdef __linux__
    for (int i = 0; i < RB_GP_MAX_DEVS; i++)
        gp->slots[i].fd = -1;
    if (loop) {
        scan_initial_gamepads(gp);
        gp->udev = udev_new();
        if (gp->udev) {
            gp->mon = udev_monitor_new_from_netlink(gp->udev, "udev");
            if (gp->mon) {
                udev_monitor_filter_add_match_subsystem_devtype(gp->mon, "input", NULL);
                udev_monitor_enable_receiving(gp->mon);
                gp->mon_watch = rb_loop_watch(loop, udev_monitor_get_fd(gp->mon), EPOLLIN, gp_udev_ready, gp);
            }
        }
    }
#endif
    return gp;
}

void rb_gamepad_set_pippin_cb(struct rb_gamepad *gp, const struct rb_gamepad_pippin_cb *cb, void *data)
{
    if (!gp)
        return;
    if (cb)
        gp->pippin_cb = *cb;
    else
        memset(&gp->pippin_cb, 0, sizeof gp->pippin_cb);
    gp->pippin_data = data;
}

void rb_gamepad_free(struct rb_gamepad *gp)
{
    if (!gp)
        return;
    rb_gamepad_set_enabled(gp, false);
    rb_gamepad_set_panel_active(gp, false);
    for (int i = 0; i < RB_GP_MAX_DEVS; i++)
        if (gp->slots[i].used)
            rb_gamepad_remove_slot(gp, i);
#ifdef __linux__
    if (gp->mon_watch)
        rb_watch_remove(gp->mon_watch);
    if (gp->mon)
        udev_monitor_unref(gp->mon);
    if (gp->udev)
        udev_unref(gp->udev);
#endif
    free(gp);
}
