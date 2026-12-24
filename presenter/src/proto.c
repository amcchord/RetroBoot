#include "proto.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "gamepad.h"
#include "gemkbd.h"
#include "keymap.h"
#include "pointer.h"
#include "touch.h"

static int parse_opt_bool(const cJSON *req, const char *key, bool *has, bool *val, char *err, size_t errlen)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(req, key);
    if (!v)
        return 0;
    if (!cJSON_IsBool(v)) {
        snprintf(err, errlen, "%s must be a boolean", key);
        return -1;
    }
    *has = true;
    *val = cJSON_IsTrue(v);
    return 0;
}

static int parse_opt_gamepad_mode(const cJSON *req, bool *has, int *val, char *err, size_t errlen)
{
    const cJSON *gm = cJSON_GetObjectItemCaseSensitive(req, "gamepad_mode");
    if (!gm)
        return 0;
    int m = cJSON_IsString(gm) ? rb_gamepad_mode_parse(gm->valuestring) : -1;
    if (m < 0) {
        snprintf(err, errlen, "gamepad_mode must be arrows, wasd, pippin or off");
        return -1;
    }
    *has = true;
    *val = m;
    return 0;
}

const char *rb_guest_family_name(enum rb_guest_family f)
{
    switch (f) {
    case RB_FAMILY_QUADRA800: return "quadra800";
    case RB_FAMILY_POWERMAC_G5: return "powermac-g5";
    case RB_FAMILY_PIPPIN: return "pippin";
    case RB_FAMILY_COMPACT68K: return "compact68k";
    case RB_FAMILY_OLDWORLD_PPC: return "oldworld-ppc";
    case RB_FAMILY_WINPC: return "winpc";
    case RB_FAMILY_POWERMAC:
    default: return "powermac";
    }
}

int rb_guest_family_parse(const char *s)
{
    if (!s)
        return -1;
    if (!strcmp(s, "powermac"))
        return RB_FAMILY_POWERMAC;
    if (!strcmp(s, "quadra800"))
        return RB_FAMILY_QUADRA800;
    if (!strcmp(s, "powermac-g5"))
        return RB_FAMILY_POWERMAC_G5;
    if (!strcmp(s, "pippin"))
        return RB_FAMILY_PIPPIN;
    if (!strcmp(s, "compact68k"))
        return RB_FAMILY_COMPACT68K;
    if (!strcmp(s, "oldworld-ppc"))
        return RB_FAMILY_OLDWORLD_PPC;
    if (!strcmp(s, "winpc"))
        return RB_FAMILY_WINPC;
    return -1;
}

const char *rb_scene_name(enum rb_scene s)
{
    switch (s) {
    case RB_SCENE_SPLASH: return "splash";
    case RB_SCENE_GUEST: return "guest";
    case RB_SCENE_PANEL: return "panel";
    case RB_SCENE_BLACK: return "black";
    }
    return "unknown";
}

const char *rb_panel_bg_name(enum rb_panel_bg b)
{
    switch (b) {
    case RB_PANEL_BG_CHECKERBOARD: return "checkerboard";
    case RB_PANEL_BG_GUEST_DIMMED: return "guest-dimmed";
    case RB_PANEL_BG_BLACK: return "black";
    }
    return "unknown";
}

const char *rb_scaling_name(enum rb_scaling s) { return s == RB_SCALING_FIT ? "fit" : "integer"; }

int rb_parse_set_scene(const cJSON *req, struct rb_scene_req *out, char *err, size_t errlen)
{
    memset(out, 0, sizeof *out);
    const cJSON *scene = cJSON_GetObjectItemCaseSensitive(req, "scene");
    if (!cJSON_IsString(scene)) {
        snprintf(err, errlen, "scene must be a string");
        return -1;
    }
    const char *s = scene->valuestring;
    if (!strcmp(s, "splash"))
        out->scene = RB_SCENE_SPLASH;
    else if (!strcmp(s, "guest"))
        out->scene = RB_SCENE_GUEST;
    else if (!strcmp(s, "panel"))
        out->scene = RB_SCENE_PANEL;
    else if (!strcmp(s, "black"))
        out->scene = RB_SCENE_BLACK;
    else {
        snprintf(err, errlen, "unknown scene '%.40s'", s);
        return -1;
    }
    const cJSON *classic = cJSON_GetObjectItemCaseSensitive(req, "classic_guest");
    if (classic && !cJSON_IsBool(classic)) {
        snprintf(err, errlen, "classic_guest must be a boolean");
        return -1;
    }
    out->classic_guest = out->scene == RB_SCENE_GUEST && cJSON_IsTrue(classic);
    const cJSON *absolute = cJSON_GetObjectItemCaseSensitive(req, "absolute_pointer");
    if (absolute && !cJSON_IsBool(absolute)) {
        snprintf(err, errlen, "absolute_pointer must be a boolean");
        return -1;
    }
    out->relative_only = out->scene == RB_SCENE_GUEST && cJSON_IsFalse(absolute);
    bool has_scroll = false, scroll = true;
    if (parse_opt_bool(req, "scroll_supported", &has_scroll, &scroll, err, errlen) < 0)
        return -1;
    out->scroll_supported = out->scene == RB_SCENE_GUEST && scroll;
    bool has_ctrl_rc = false, ctrl_rc = false;
    if (parse_opt_bool(req, "ctrl_right_click", &has_ctrl_rc, &ctrl_rc, err, errlen) < 0)
        return -1;
    out->ctrl_right_click = out->scene == RB_SCENE_GUEST && ctrl_rc;
    const cJSON *reveal = cJSON_GetObjectItemCaseSensitive(req, "reveal");
    out->reveal = RB_REVEAL_FIRST_CONTENT;
    if (reveal && !cJSON_IsNull(reveal)) {
        if (!cJSON_IsString(reveal)) {
            snprintf(err, errlen, "reveal must be a string");
            return -1;
        }
        if (!strcmp(reveal->valuestring, "first-content"))
            out->reveal = RB_REVEAL_FIRST_CONTENT;
        else if (!strcmp(reveal->valuestring, "now"))
            out->reveal = RB_REVEAL_NOW;
        else {
            snprintf(err, errlen, "unknown reveal '%.40s'", reveal->valuestring);
            return -1;
        }
    }
    const cJSON *bg = cJSON_GetObjectItemCaseSensitive(req, "background");
    out->background = RB_PANEL_BG_CHECKERBOARD;
    if (bg && !cJSON_IsNull(bg)) {
        if (!cJSON_IsString(bg)) {
            snprintf(err, errlen, "background must be a string");
            return -1;
        }
        if (!strcmp(bg->valuestring, "checkerboard"))
            out->background = RB_PANEL_BG_CHECKERBOARD;
        else if (!strcmp(bg->valuestring, "guest-dimmed"))
            out->background = RB_PANEL_BG_GUEST_DIMMED;
        else if (!strcmp(bg->valuestring, "black"))
            out->background = RB_PANEL_BG_BLACK;
        else {
            snprintf(err, errlen, "unknown background '%.40s'", bg->valuestring);
            return -1;
        }
    }
    return 0;
}

static int int_pair(const cJSON *a, int n, int *out)
{
    if (!cJSON_IsArray(a) || cJSON_GetArraySize(a) != n)
        return -1;
    for (int i = 0; i < n; i++) {
        const cJSON *v = cJSON_GetArrayItem(a, i);
        if (!cJSON_IsNumber(v) || v->valuedouble != floor(v->valuedouble) || v->valuedouble < 0 ||
            v->valuedouble > 100000)
            return -1;
        out[i] = (int)v->valuedouble;
    }
    return 0;
}

int rb_parse_display_config(const cJSON *req, struct rb_display_req *out, char *err, size_t errlen)
{
    memset(out, 0, sizeof *out);
    const cJSON *scaling = cJSON_GetObjectItemCaseSensitive(req, "scaling");
    if (scaling) {
        if (!cJSON_IsString(scaling)) {
            snprintf(err, errlen, "scaling must be a string");
            return -1;
        }
        if (!strcmp(scaling->valuestring, "integer"))
            out->scaling = RB_SCALING_INTEGER;
        else if (!strcmp(scaling->valuestring, "fit"))
            out->scaling = RB_SCALING_FIT;
        else {
            snprintf(err, errlen, "unknown scaling '%.40s'", scaling->valuestring);
            return -1;
        }
        out->has_scaling = true;
    }
    const cJSON *gs = cJSON_GetObjectItemCaseSensitive(req, "guest_size");
    if (gs) {
        out->has_guest_size = true;
        if (!cJSON_IsNull(gs)) {
            int v[2];
            if (int_pair(gs, 2, v) < 0 || v[0] < 320 || v[1] < 200 || v[0] > 4096 || v[1] > 4096) {
                snprintf(err, errlen, "guest_size must be [w,h] within 320x200..4096x4096 or null");
                return -1;
            }
            out->guest_w = v[0];
            out->guest_h = v[1];
        }
    }
    const cJSON *boot = cJSON_GetObjectItemCaseSensitive(req, "win311_boot");
    if (boot) {
        if (!cJSON_IsBool(boot) || !out->has_guest_size || (cJSON_IsTrue(boot) && !out->guest_w)) {
            snprintf(err, errlen, "win311_boot needs a fixed guest_size");
            return -1;
        }
        out->win311_boot = cJSON_IsTrue(boot);
    }
    const cJSON *osx = cJSON_GetObjectItemCaseSensitive(req, "osx_auto");
    if (osx) {
        if (!cJSON_IsBool(osx) || !out->has_guest_size || (cJSON_IsTrue(osx) && (!out->guest_w || out->win311_boot))) {
            snprintf(err, errlen, "osx_auto needs an OS X guest_size");
            return -1;
        }
        out->osx_auto = cJSON_IsTrue(osx);
    }
    const cJSON *modes = cJSON_GetObjectItemCaseSensitive(req, "radeon_panel_modes");
    if (modes) {
        if (!out->has_guest_size || out->win311_boot || out->osx_auto ||
            !cJSON_IsArray(modes) || cJSON_GetArraySize(modes) > RB_RADEON_MODE_COUNT) {
            snprintf(err, errlen, "Invalid Radeon panel list");
            return -1;
        }
        for (int i = 0; i < cJSON_GetArraySize(modes); i++) {
            int *size = out->radeon_panel_modes.sizes[i];
            if (int_pair(cJSON_GetArrayItem(modes, i), 2, size) < 0 ||
                size[0] < 640 || size[0] % 8 || size[1] < 480 ||
                size[0] > 3840 || size[1] > 3840 || (size[0] > 2160 && size[1] > 2160)) {
                snprintf(err, errlen, "Invalid Radeon panel size");
                return -1;
            }
        }
    }
    const cJSON *enf = cJSON_GetObjectItemCaseSensitive(req, "enforce_guest_size");
    if (enf) {
        if (!cJSON_IsBool(enf)) {
            snprintf(err, errlen, "enforce_guest_size must be a boolean");
            return -1;
        }
        out->has_enforce = true;
        out->enforce = cJSON_IsTrue(enf);
    }
    const cJSON *ps = cJSON_GetObjectItemCaseSensitive(req, "pixel_scale");
    if (ps) {
        if (cJSON_IsNull(ps) || (cJSON_IsString(ps) && !strcmp(ps->valuestring, "auto"))) {
            out->pixel_scale = 0;
        } else if (cJSON_IsNumber(ps) && ps->valuedouble == floor(ps->valuedouble) && ps->valuedouble >= 0 &&
                   ps->valuedouble <= RB_PIXEL_SCALE_MAX) {
            out->pixel_scale = (int)ps->valuedouble;
        } else {
            snprintf(err, errlen, "pixel_scale must be \"auto\" or 1..%d", RB_PIXEL_SCALE_MAX);
            return -1;
        }
        out->has_pixel_scale = true;
    }
    const cJSON *hm = cJSON_GetObjectItemCaseSensitive(req, "host_mode");
    if (hm) {
        out->has_host_mode = true;
        if (!cJSON_IsNull(hm)) {
            int v[3];
            if (int_pair(hm, 3, v) < 0 || v[0] < 320 || v[1] < 200) {
                snprintf(err, errlen, "host_mode must be [w,h,refresh] or null");
                return -1;
            }
            out->host_w = v[0];
            out->host_h = v[1];
            out->host_refresh = v[2];
        }
    }
    const cJSON *port = cJSON_GetObjectItemCaseSensitive(req, "main_port");
    if (port) {
        if (!cJSON_IsString(port) || !port->valuestring[0] || strlen(port->valuestring) >= sizeof out->main_port) {
            snprintf(err, errlen, "invalid main connector");
            return -1;
        }
        strcpy(out->main_port, port->valuestring);
    }
    const cJSON *sm = cJSON_GetObjectItemCaseSensitive(req, "second_mode");
    if (sm) {
        out->has_second_mode = true;
        if (!cJSON_IsNull(sm) && (int_pair(sm, 3, out->second_mode) < 0 || out->second_mode[0] < 320 ||
                                   out->second_mode[1] < 200 || out->second_mode[2] < 1)) {
            snprintf(err, errlen, "invalid second display mode");
            return -1;
        }
    }
    const cJSON *ss = cJSON_GetObjectItemCaseSensitive(req, "second_scaling");
    if (ss) {
        if (!cJSON_IsString(ss) || (strcmp(ss->valuestring, "fit") && strcmp(ss->valuestring, "integer"))) {
            snprintf(err, errlen, "invalid second screen scaling");
            return -1;
        }
        out->has_second_scaling = true;
        out->second_scaling = !strcmp(ss->valuestring, "fit") ? RB_SCALING_FIT : RB_SCALING_INTEGER;
    }
    const cJSON *arr = cJSON_GetObjectItemCaseSensitive(req, "arrangement");
    if (arr) {
        static const char *const positions[] = {"left", "right", "above", "below"};
        for (int i = RB_LEFT; cJSON_IsString(arr) && i <= RB_BELOW; i++) {
            if (!strcmp(arr->valuestring, positions[i])) {
                out->arrangement = i;
                out->has_arrangement = true;
            }
        }
        if (!out->has_arrangement) {
            snprintf(err, errlen, "invalid second screen position");
            return -1;
        }
    }
    const cJSON *pr = cJSON_GetObjectItemCaseSensitive(req, "primary");
    if (pr) {
        if (!cJSON_IsString(pr) || (strcmp(pr->valuestring, "internal") && strcmp(pr->valuestring, "external"))) {
            snprintf(err, errlen, "primary must be \"internal\" or \"external\"");
            return -1;
        }
        out->has_primary = true;
        out->primary_external = !strcmp(pr->valuestring, "external");
    }
    const cJSON *rot = cJSON_GetObjectItemCaseSensitive(req, "rotation");
    if (rot) {
        int r = cJSON_IsNumber(rot) ? (int)rot->valuedouble : -1;
        if (!cJSON_IsNumber(rot) || rot->valuedouble != r || (r != 0 && r != 90 && r != 180 && r != 270)) {
            snprintf(err, errlen, "rotation must be 0, 90, 180 or 270");
            return -1;
        }
        out->has_rotation = true;
        out->rotation = r;
    }
    if (parse_opt_bool(req, "crt_bezel", &out->has_crt_bezel, &out->crt_bezel, err, errlen) < 0)
        return -1;
    return 0;
}

int rb_parse_display_power(const cJSON *req, struct rb_power_req *out, char *err, size_t errlen)
{
    memset(out, 0, sizeof *out);
    const cJSON *o = cJSON_GetObjectItemCaseSensitive(req, "output");
    const cJSON *on = cJSON_GetObjectItemCaseSensitive(req, "on");
    if (!cJSON_IsBool(on)) {
        snprintf(err, errlen, "on must be a boolean");
        return -1;
    }
    out->on = cJSON_IsTrue(on);
    const char *name = "all";
    if (o) {
        if (!cJSON_IsString(o) || !o->valuestring[0] || strlen(o->valuestring) >= sizeof out->output) {
            snprintf(err, errlen, "output must be internal, external, all or a connector name");
            return -1;
        }
        name = o->valuestring;
    }
    snprintf(out->output, sizeof out->output, "%s", name);
    return 0;
}

int rb_parse_osd(const cJSON *req, struct rb_osd_req *out, char *err, size_t errlen)
{
    static const char *const kinds[] = {"volume", "mute", "brightness"};
    memset(out, 0, sizeof *out);
    const cJSON *k = cJSON_GetObjectItemCaseSensitive(req, "kind");
    const cJSON *lv = cJSON_GetObjectItemCaseSensitive(req, "level");
    const cJSON *m = cJSON_GetObjectItemCaseSensitive(req, "muted");
    out->kind = -1;
    for (int i = 0; cJSON_IsString(k) && i < 3; i++)
        if (!strcmp(k->valuestring, kinds[i]))
            out->kind = i;
    if (out->kind < 0) {
        snprintf(err, errlen, "kind must be volume, mute or brightness");
        return -1;
    }
    if (!cJSON_IsNumber(lv) || !(lv->valuedouble >= 0.0 && lv->valuedouble <= 1.0)) {
        snprintf(err, errlen, "level must be a number from 0 to 1");
        return -1;
    }
    out->level = lv->valuedouble;
    if (m && !cJSON_IsBool(m)) {
        snprintf(err, errlen, "muted must be a boolean");
        return -1;
    }
    out->muted = cJSON_IsTrue(m);
    return 0;
}

int rb_parse_input_config(const cJSON *req, struct rb_input_req *out, char *err, size_t errlen)
{
    memset(out, 0, sizeof *out);
    const cJSON *swap = cJSON_GetObjectItemCaseSensitive(req, "swap_command_option");
    if (swap) {
        if (!cJSON_IsBool(swap)) {
            snprintf(err, errlen, "swap_command_option must be a boolean");
            return -1;
        }
        out->has_swap = true;
        out->swap = cJSON_IsTrue(swap);
    }
    const cJSON *chord = cJSON_GetObjectItemCaseSensitive(req, "recovery_chord");
    if (chord) {
        int c = cJSON_IsString(chord) ? rb_chord_parse(chord->valuestring) : -1;
        if (c < 0) {
            snprintf(err, errlen, "recovery_chord must be ctrl+alt+delete, ctrl+alt+backspace, ctrl+alt+escape, "
                     "ctrl+shift+delete, f12, f13 or pause");
            return -1;
        }
        out->has_chord = true;
        out->chord = c;
    }
    const cJSON *speed = cJSON_GetObjectItemCaseSensitive(req, "pointer_speed");
    if (speed) {
        if (!cJSON_IsNumber(speed) || speed->valuedouble < 0.25 || speed->valuedouble > 4.0) {
            snprintf(err, errlen, "pointer_speed must be a number in 0.25..4.0");
            return -1;
        }
        out->has_speed = true;
        out->speed = speed->valuedouble;
    }
    const cJSON *legacy = cJSON_GetObjectItemCaseSensitive(req, "legacy_mouse");
    if (legacy) {
        if (!cJSON_IsBool(legacy)) {
            snprintf(err, errlen, "legacy_mouse must be a boolean");
            return -1;
        }
        out->has_legacy_mouse = true;
        out->legacy_mouse = cJSON_IsTrue(legacy);
    }
    const cJSON *dpi = cJSON_GetObjectItemCaseSensitive(req, "mouse_dpi");
    if (dpi) {
        double value = dpi->valuedouble;
        if (!cJSON_IsNumber(dpi) || value != floor(value) ||
            (value != 0 && (value < RB_MOUSE_DPI_MIN || value > RB_MOUSE_DPI_MAX))) {
            snprintf(err, errlen, "mouse_dpi must be 0 or an integer from %d to %d", RB_MOUSE_DPI_MIN, RB_MOUSE_DPI_MAX);
            return -1;
        }
        out->has_mouse_dpi = true;
        out->mouse_dpi = (int)value;
    }
    const cJSON *tg = cJSON_GetObjectItemCaseSensitive(req, "touch_gestures");
    if (tg) {
        if (!cJSON_IsBool(tg)) {
            snprintf(err, errlen, "touch_gestures must be a boolean");
            return -1;
        }
        out->has_touch_gestures = true;
        out->touch_gestures = cJSON_IsTrue(tg);
    }
    const cJSON *kl = cJSON_GetObjectItemCaseSensitive(req, "keyboard_layout");
    if (kl) {
        int l = cJSON_IsString(kl) ? rb_gemkbd_layout_parse(kl->valuestring) : -1;
        if (l < 0) {
            snprintf(err, errlen, "keyboard_layout must be us or uk");
            return -1;
        }
        out->has_keyboard_layout = true;
        out->keyboard_layout = l;
    }
    const cJSON *tt = cJSON_GetObjectItemCaseSensitive(req, "touch_transform");
    if (tt) {
        int f = cJSON_IsString(tt) ? rb_touch_transform_parse(tt->valuestring) : -1;
        if (f < 0) {
            snprintf(err, errlen, "touch_transform must list swap-xy, invert-x, invert-y or none");
            return -1;
        }
        out->has_touch_transform = true;
        out->touch_transform = f;
    }
    if (parse_opt_gamepad_mode(req, &out->has_gamepad_mode, &out->gamepad_mode, err, errlen) < 0)
        return -1;
    if (parse_opt_bool(req, "natural_scroll", &out->has_natural_scroll, &out->natural_scroll, err, errlen) < 0)
        return -1;
    if (parse_opt_bool(req, "tap_to_click", &out->has_tap_to_click, &out->tap_to_click, err, errlen) < 0)
        return -1;
    return 0;
}

int rb_parse_set_config(const cJSON *req, struct rb_set_config_req *out, char *err, size_t errlen)
{
    memset(out, 0, sizeof *out);
    if (parse_opt_gamepad_mode(req, &out->has_gamepad_mode, &out->gamepad_mode, err, errlen) < 0)
        return -1;
    if (parse_opt_bool(req, "natural_scroll", &out->has_natural_scroll, &out->natural_scroll, err, errlen) < 0)
        return -1;
    if (parse_opt_bool(req, "crt_bezel", &out->has_crt_bezel, &out->crt_bezel, err, errlen) < 0)
        return -1;
    const cJSON *sm = cJSON_GetObjectItemCaseSensitive(req, "pippin_stick_mode");
    if (sm) {
        int m = cJSON_IsString(sm) ? rb_pippin_stick_mode_parse(sm->valuestring) : -1;
        if (m < 0) {
            snprintf(err, errlen,
                     "pippin_stick_mode must be bothTrackball, leftTrackball, rightTrackball, leftDpadRightTrackball or disabled");
            return -1;
        }
        out->has_pippin_stick_mode = true;
        out->pippin_stick_mode = m;
    }
    const cJSON *gm = cJSON_GetObjectItemCaseSensitive(req, "pippin_gamepad_map");
    if (gm) {
        rb_pippin_default_map(out->pippin_gamepad_map);
        if (!cJSON_IsNull(gm)) {
            if (!cJSON_IsObject(gm)) {
                snprintf(err, errlen, "pippin_gamepad_map must be an object or null");
                return -1;
            }
            const cJSON *entry = NULL;
            cJSON_ArrayForEach(entry, gm) {
                int btn = rb_gamepad_btn_parse(entry->string);
                if (btn < 0) {
                    snprintf(err, errlen, "unknown pippin_gamepad_map button '%.32s'", entry->string ? entry->string : "");
                    return -1;
                }
                uint32_t bit = 0;
                if (!cJSON_IsString(entry) || rb_applejack_bit_parse(entry->valuestring, &bit) < 0) {
                    snprintf(err, errlen, "invalid AppleJack target for '%.32s'", entry->string);
                    return -1;
                }
                out->pippin_gamepad_map[btn] = bit;
            }
        }
        out->has_pippin_gamepad_map = true;
    }
    if (parse_opt_bool(req, "pippin_keyboard_mode", &out->has_pippin_keyboard_mode, &out->pippin_keyboard_mode,
                       err, errlen) < 0)
        return -1;
    const cJSON *gf = cJSON_GetObjectItemCaseSensitive(req, "guest_family");
    if (gf) {
        int f = cJSON_IsString(gf) ? rb_guest_family_parse(gf->valuestring) : -1;
        if (f < 0) {
            snprintf(err, errlen,
                     "guest_family must be powermac, quadra800, compact68k, oldworld-ppc, powermac-g5 or pippin");
            return -1;
        }
        out->has_guest_family = true;
        out->guest_family = f;
    }
    return 0;
}
