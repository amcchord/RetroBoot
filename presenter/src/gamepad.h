/* Linux evdev gamepad reader, classic Mac key injector, Pippin AppleJack
 * controller & trackball mapper, and local panel UI navigator. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct rb_loop;

enum rb_gamepad_mode {
    RB_GAMEPAD_ARROWS = 0,
    RB_GAMEPAD_WASD = 1,
    RB_GAMEPAD_OFF = 2,
    RB_GAMEPAD_PIPPIN = 3,
};

const char *rb_gamepad_mode_name(enum rb_gamepad_mode mode);
int rb_gamepad_mode_parse(const char *s); /* returns enum rb_gamepad_mode or -1 */

enum rb_pippin_stick_mode {
    RB_PIPPIN_STICK_BOTH_TRACKBALL = 0,
    RB_PIPPIN_STICK_LEFT_TRACKBALL = 1,
    RB_PIPPIN_STICK_RIGHT_TRACKBALL = 2,
    RB_PIPPIN_STICK_LEFT_DPAD_RIGHT_TRACKBALL = 3,
    RB_PIPPIN_STICK_DISABLED = 4,
};

const char *rb_pippin_stick_mode_name(enum rb_pippin_stick_mode mode);
int rb_pippin_stick_mode_parse(const char *s); /* returns enum rb_pippin_stick_mode or -1 */

/* 18-bit active-high AppleJack button bitmask matching hw/input/adb-applejack.c. */
enum {
    RB_AJ_SQUARE     = 1U << 0,
    RB_AJ_CIRCLE     = 1U << 1,
    RB_AJ_TRIANGLE   = 1U << 2,
    RB_AJ_BLUE       = 1U << 8,
    RB_AJ_YELLOW     = 1U << 9,
    RB_AJ_DPAD_UP    = 1U << 10,
    RB_AJ_DPAD_LEFT  = 1U << 11,
    RB_AJ_DPAD_RIGHT = 1U << 12,
    RB_AJ_DPAD_DOWN  = 1U << 13,
    RB_AJ_RED        = 1U << 14,
    RB_AJ_GREEN      = 1U << 15,
    RB_AJ_RTRIGGER   = 1U << 16,
    RB_AJ_LTRIGGER   = 1U << 17,
    RB_AJ_VALID_MASK = 0x3FF07U,
};

/* Logical evdev gamepad buttons supported in pippin_gamepad_map. */
enum rb_gamepad_btn {
    RB_GP_BTN_DPAD_UP = 0,
    RB_GP_BTN_DPAD_DOWN,
    RB_GP_BTN_DPAD_LEFT,
    RB_GP_BTN_DPAD_RIGHT,
    RB_GP_BTN_SOUTH,
    RB_GP_BTN_EAST,
    RB_GP_BTN_WEST,
    RB_GP_BTN_NORTH,
    RB_GP_BTN_TL,
    RB_GP_BTN_TR,
    RB_GP_BTN_TL2,
    RB_GP_BTN_TR2,
    RB_GP_BTN_SELECT,
    RB_GP_BTN_START,
    RB_GP_BTN_MODE,
    RB_GP_BTN_THUMBL,
    RB_GP_BTN_THUMBR,
    RB_GP_BTN_COUNT
};

const char *rb_gamepad_btn_name(enum rb_gamepad_btn btn);
int rb_gamepad_btn_parse(const char *s); /* returns enum rb_gamepad_btn or -1 */
int rb_applejack_bit_parse(const char *s, uint32_t *bit_out); /* 0 or -1 ("none" -> 0) */
void rb_pippin_default_map(uint32_t out_map[RB_GP_BTN_COUNT]);
uint32_t rb_pippin_keyboard_bit(uint32_t evdev_code);
void rb_pippin_stick_delta(double nx, double ny, double deadzone, double sensitivity, double *dx, double *dy);

/* Logical Mac key slots injected by arrows/wasd modes (mapped to QKeyCode by keymap). */
enum rb_gamepad_key {
    RB_GP_KEY_UP = 0,
    RB_GP_KEY_DOWN,
    RB_GP_KEY_LEFT,
    RB_GP_KEY_RIGHT,
    RB_GP_KEY_W,
    RB_GP_KEY_A,
    RB_GP_KEY_S,
    RB_GP_KEY_D,
    RB_GP_KEY_SPACE,
    RB_GP_KEY_RETURN,
    RB_GP_KEY_OPTION,
    RB_GP_KEY_CTRL,
    RB_GP_KEY_ESC,
    RB_GP_KEY_COUNT
};

/* Return QEMU QKeyCode (RB_Q_*) or 0 if invalid. Pure mapping helper. */
int rb_gamepad_key_to_qcode(enum rb_gamepad_key key);

struct rb_gamepad_abs_info {
    int32_t minimum;
    int32_t maximum;
    int32_t flat;
};

#define RB_GP_MAX_DEVS 8

/* What kind of evdev device a game controller is (rb_gamepad_classify_bits). */
enum rb_gamepad_class {
    RB_GP_CLASS_NONE = 0,
    /* The kernel's gamepad layout: BTN_SOUTH..BTN_THUMBR or BTN_DPAD_* (xpad, hid-playstation,
     * hid-nintendo, HID "Game Pad" applications). */
    RB_GP_CLASS_GAMEPAD = 1,
    /* HID "Joystick" applications: numbered buttons BTN_TRIGGER..BTN_DEAD (0x120-0x12f) with a
     * stick or hat, as the Logitech Dual Action (046d:c216) and most generic USB pads report. */
    RB_GP_CLASS_JOYSTICK = 2,
};

const char *rb_gamepad_class_name(enum rb_gamepad_class cls); /* "gamepad", "joystick" or NULL */

struct rb_gamepad_dev_info {
    char name[128];
    char devnode[128];
    char bus[16];    /* "bluetooth" or "usb" */
    char layout[16]; /* rb_gamepad_class_name: "gamepad" or "joystick" */
};

struct rb_gamepad;

typedef void (*rb_gamepad_key_fn)(void *data, int qcode, bool down);

struct rb_gamepad_pippin_cb {
    void (*applejack)(void *data, uint32_t mask);
    void (*panel_chord)(void *data);
    void (*panel_key)(void *data, int rbui_key, unsigned mods, bool down);
    void (*stick_wake)(void *data);
    void (*devices_changed)(void *data);
};

struct rb_gamepad *rb_gamepad_new(struct rb_loop *loop, rb_gamepad_key_fn on_key, void *data);
void rb_gamepad_set_pippin_cb(struct rb_gamepad *gp, const struct rb_gamepad_pippin_cb *cb, void *data);
void rb_gamepad_free(struct rb_gamepad *gp);

void rb_gamepad_set_mode(struct rb_gamepad *gp, enum rb_gamepad_mode mode);
enum rb_gamepad_mode rb_gamepad_get_mode(const struct rb_gamepad *gp);
void rb_gamepad_set_enabled(struct rb_gamepad *gp, bool enabled);
bool rb_gamepad_get_enabled(const struct rb_gamepad *gp);
void rb_gamepad_set_panel_active(struct rb_gamepad *gp, bool active);
bool rb_gamepad_get_panel_active(const struct rb_gamepad *gp);

void rb_gamepad_set_pippin_stick_mode(struct rb_gamepad *gp, enum rb_pippin_stick_mode mode);
enum rb_pippin_stick_mode rb_gamepad_get_pippin_stick_mode(const struct rb_gamepad *gp);
void rb_gamepad_set_pippin_map(struct rb_gamepad *gp, const uint32_t map[RB_GP_BTN_COUNT]);

/* 60 Hz trackball accumulator tick; returns true if non-zero (dx, dy) emitted. */
bool rb_gamepad_tick(struct rb_gamepad *gp, int32_t *dx_out, int32_t *dy_out);
bool rb_gamepad_sticks_active(const struct rb_gamepad *gp);

int rb_gamepad_count(const struct rb_gamepad *gp);
int rb_gamepad_devices(const struct rb_gamepad *gp, struct rb_gamepad_dev_info *out, int max);

/* Pure classification & event feeding (used both by Linux evdev reader and unit tests). */
bool rb_gamepad_is_gamepad_bits(const unsigned long *evbits, size_t ev_longs, const unsigned long *keybits,
                                size_t key_longs);
/* The class of a device from its EVIOCGBIT event/key/abs bits and EVIOCGPROP properties
 * (abs and prop may be NULL). Joystick-class devices need a stick or hat and are never
 * mice, keyboards, touchscreens, touchpads, tablets or accelerometers. */
enum rb_gamepad_class rb_gamepad_classify_bits(const unsigned long *evbits, size_t ev_longs,
                                               const unsigned long *keybits, size_t key_longs,
                                               const unsigned long *absbits, size_t abs_longs,
                                               const unsigned long *propbits, size_t prop_longs);
/* ABS_Z/ABS_RZ are the right stick (not analog triggers) on a device with both of them and
 * neither ABS_RX nor ABS_RY: HID "Joystick" pads and Bluetooth Xbox pads on hid-generic. */
bool rb_gamepad_z_rz_is_stick(const unsigned long *absbits, size_t abs_longs);
/* Joystick-class buttons in the DirectInput order SDL's database gives the Logitech Dual
 * Action: 1 west, 2 south, 3 east, 4 north, 5/6 TL/TR, 7/8 TL2/TR2, 9 select, 10 start,
 * 11/12 thumbs, 13 mode. Returns the equivalent BTN_* gamepad code, or 0. */
unsigned rb_gamepad_joystick_button(unsigned code);
int rb_gamepad_add_slot(struct rb_gamepad *gp, const struct rb_gamepad_abs_info *abs_x,
                        const struct rb_gamepad_abs_info *abs_y);
void rb_gamepad_set_slot_axes(struct rb_gamepad *gp, int slot, const struct rb_gamepad_abs_info *abs_rx,
                              const struct rb_gamepad_abs_info *abs_ry, const struct rb_gamepad_abs_info *abs_z,
                              const struct rb_gamepad_abs_info *abs_rz);
void rb_gamepad_set_slot_info(struct rb_gamepad *gp, int slot, const char *name, const char *devnode, const char *bus);
/* How the slot's buttons and axes read: its class (joystick-class buttons are translated with
 * rb_gamepad_joystick_button) and whether ABS_Z/ABS_RZ are the right stick. */
void rb_gamepad_set_slot_layout(struct rb_gamepad *gp, int slot, enum rb_gamepad_class cls, bool z_rz_stick);
/* Analog triggers on ABS_BRAKE (left) and ABS_GAS (right), as Bluetooth Xbox pads report them. */
void rb_gamepad_set_slot_triggers(struct rb_gamepad *gp, int slot, const struct rb_gamepad_abs_info *abs_brake,
                                const struct rb_gamepad_abs_info *abs_gas);
void rb_gamepad_remove_slot(struct rb_gamepad *gp, int slot);
void rb_gamepad_feed_ev(struct rb_gamepad *gp, int slot, uint16_t type, uint16_t code, int32_t value);
