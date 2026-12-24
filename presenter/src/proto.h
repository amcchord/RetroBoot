/* Control-protocol request parsing (pure functions, unit tested). */
#pragma once
#include "desktop.h"
#include <stdbool.h>
#include <stddef.h>

#include "cJSON.h"
#include "gamepad.h"
#include "scale.h"

enum rb_scene { RB_SCENE_SPLASH = 0, RB_SCENE_GUEST, RB_SCENE_PANEL, RB_SCENE_BLACK };
enum rb_reveal { RB_REVEAL_FIRST_CONTENT = 0, RB_REVEAL_NOW };
enum rb_panel_bg { RB_PANEL_BG_CHECKERBOARD = 0, RB_PANEL_BG_GUEST_DIMMED, RB_PANEL_BG_BLACK };
enum rb_guest_family {
    RB_FAMILY_POWERMAC = 0,
    RB_FAMILY_QUADRA800 = 1,
    RB_FAMILY_POWERMAC_G5 = 2,
    RB_FAMILY_PIPPIN = 3,
    RB_FAMILY_COMPACT68K = 4,
    RB_FAMILY_OLDWORLD_PPC = 5,
    RB_FAMILY_WINPC = 6,
};

const char *rb_scene_name(enum rb_scene s);
const char *rb_panel_bg_name(enum rb_panel_bg b);
const char *rb_scaling_name(enum rb_scaling s);
const char *rb_guest_family_name(enum rb_guest_family f);
int rb_guest_family_parse(const char *s);

struct rb_scene_req {
    enum rb_scene scene;
    enum rb_reveal reveal;
    enum rb_panel_bg background;
    bool classic_guest;
    /* "absolute_pointer": false: the guest's only pointer is a relative mouse
     * (Mac OS X 10.2), so absolute input becomes relative moves (pointer.h) */
    bool relative_only;
    /* "scroll_supported": false disables guest wheel/Shift+wheel scroll on
     * System 1-8.1 / no-scroll disks; defaults true when omitted. */
    bool scroll_supported;
    /* "ctrl_right_click": true turns BTN_RIGHT into Control + Left-click on
     * Mac OS 8.0-8.6 guests without USB Overdrive. */
    bool ctrl_right_click;
};

struct rb_display_req {
    bool has_scaling;
    enum rb_scaling scaling;
    bool has_guest_size;
    bool osx_auto; /* OS X chooses its own mode after startup */
    struct rb_radeon_modes radeon_panel_modes;
    bool win311_boot; /* guest_size is fixed until Windows restarts */
    int guest_w, guest_h; /* 0,0 = auto */
    bool has_host_mode;
    int host_w, host_h, host_refresh; /* 0 = auto */
    bool has_enforce;
    bool enforce; /* enforce_guest_size */
    bool has_pixel_scale;
    int pixel_scale; /* 0 = auto, 1..RB_PIXEL_SCALE_MAX */
    bool has_second_mode, has_arrangement, has_second_scaling;
    int second_mode[3];
    enum rb_scaling second_scaling;
    enum rb_position arrangement;
    char main_port[32];
    bool has_primary;
    bool primary_external; /* "primary": "internal" (default) | "external" */
    bool has_rotation;
    int rotation; /* user rotation of the primary: 0, 90, 180, 270 (rotation.h) */
    bool has_crt_bezel;
    bool crt_bezel; /* subtle 1px frame around centered 1x guest rectangle */
};

/* display_power: {"output": "internal"|"external"|"all"|<connector>, "on": bool} */
/* "osd" (osd.h): kind 0 volume, 1 mute, 2 brightness (enum rb_osd_kind). */
struct rb_osd_req {
    int kind;
    double level;   /* 0..1 */
    bool muted;
};

struct rb_power_req {
    char output[32];
    bool on;
};

struct rb_input_req {
    bool has_swap;
    bool swap;
    bool has_chord;
    int chord; /* rb_chord_parse(): evdev trigger | RB_CHORD_* modifiers */
    bool has_speed;
    double speed;
    bool has_legacy_mouse;
    bool legacy_mouse;
    bool has_mouse_dpi;
    int mouse_dpi;
    bool has_touch_gestures;
    bool touch_gestures; /* touch.h: tap, drag, two-finger tap / long press, two-finger scroll */
    bool has_keyboard_layout;
    int keyboard_layout; /* gemkbd.h: the Gemini PDA's keycaps, "us" | "uk" */
    bool has_touch_transform;
    int touch_transform; /* touch.h RB_TOUCH_* flags */
    bool has_gamepad_mode;
    int gamepad_mode; /* gamepad.h enum rb_gamepad_mode */
    bool has_natural_scroll;
    bool natural_scroll;
    bool has_tap_to_click;
    bool tap_to_click;
};

struct rb_set_config_req {
    bool has_gamepad_mode;
    int gamepad_mode;
    bool has_natural_scroll;
    bool natural_scroll;
    bool has_crt_bezel;
    bool crt_bezel;
    bool has_pippin_stick_mode;
    int pippin_stick_mode;
    bool has_pippin_gamepad_map;
    uint32_t pippin_gamepad_map[RB_GP_BTN_COUNT];
    bool has_pippin_keyboard_mode;
    bool pippin_keyboard_mode;
    bool has_guest_family;
    int guest_family;
};

int rb_parse_set_scene(const cJSON *req, struct rb_scene_req *out, char *err, size_t errlen);
int rb_parse_display_config(const cJSON *req, struct rb_display_req *out, char *err, size_t errlen);
int rb_parse_input_config(const cJSON *req, struct rb_input_req *out, char *err, size_t errlen);
int rb_parse_set_config(const cJSON *req, struct rb_set_config_req *out, char *err, size_t errlen);
int rb_parse_display_power(const cJSON *req, struct rb_power_req *out, char *err, size_t errlen);
int rb_parse_osd(const cJSON *req, struct rb_osd_req *out, char *err, size_t errlen);
