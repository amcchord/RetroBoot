/* Keyboard tables: evdev (linux/input-event-codes.h) -> QEMU QKeyCode,
 * position based, cross-checked against QEMU 11.0.2 keycodemapdb; recovery
 * chords; and panel key mapping (xkb keysym -> RBUI_KEY_*). */
#pragma once
#include <stdbool.h>
#include <stdint.h>

/* QKeyCode values (qapi/ui.json order, QEMU 11.0.2) used by the presenter. */
enum {
    RB_Q_UNMAPPED = 0,
    RB_Q_SHIFT = 1,
    RB_Q_SHIFT_R = 2,
    RB_Q_ALT = 3,
    RB_Q_ALT_R = 4,
    RB_Q_CTRL = 5,
    RB_Q_CTRL_R = 6,
    RB_Q_ESC = 8,
    RB_Q_W = 24,
    RB_Q_RET = 35,
    RB_Q_A = 36,
    RB_Q_S = 37,
    RB_Q_D = 38,
    RB_Q_SPC = 60,
    RB_Q_LEFT = 99,
    RB_Q_UP = 100,
    RB_Q_DOWN = 101,
    RB_Q_RIGHT = 102,
    RB_Q_DELETE = 104,
    RB_Q_META_L = 117,
    RB_Q_META_R = 118,
    RB_Q_POWER = 129,
    RB_Q_COUNT = 162,
};

int rb_evdev_to_qcode(unsigned code);
/* Applies the Command/Option swap: alt<->meta_l, alt_r<->meta_r. */
int rb_qcode_swap_command_option(int qcode);
/* Translates qcode for the active guest family: when is_winpc is true,
 * Command/Option are never swapped so Left/Right Meta pass as Windows Start keys. */
int rb_qcode_for_guest(int qcode, bool swap_command_option, bool is_winpc);
const char *rb_qcode_name(int qcode);
bool rb_evdev_is_modifier(unsigned code);

/* Recovery chord: an evdev trigger key plus the modifiers held with it, in one
 * int. "ctrl+alt+delete" is KEY_DELETE | RB_CHORD_CTRL | RB_CHORD_ALT; a single
 * key ("f12", "f13", "pause") has no modifier bits and opens RetroBoot whatever
 * else is held, so that key never reaches Mac OS. */
#define RB_CHORD_CTRL 0x10000
#define RB_CHORD_ALT 0x20000
#define RB_CHORD_SHIFT 0x40000
#define RB_CHORD_KEY(chord) ((unsigned)(chord) & 0xffffu)
/* The chord for "ctrl+alt+delete" etc., or -1. */
int rb_chord_parse(const char *name);
const char *rb_chord_name(int chord);
/* Whether pressing evdev `code` with these modifiers held completes the chord
 * (extra modifiers are allowed; F13's chord also takes a PC's Print Screen). */
bool rb_chord_match(int chord, unsigned code, bool ctrl, bool alt, bool shift);

/* Panel keys. keysym is an xkb keysym (uint32). Returns RBUI_KEY_* or 0. */
int rb_keysym_to_rbui(uint32_t keysym);
/* Fallback when no xkb keymap is available: US layout from evdev codes.
 * Writes UTF-8 text (or "") and returns RBUI_KEY_* or 0. */
int rb_evdev_to_rbui_fallback(unsigned code, bool shift, char utf8[8]);
