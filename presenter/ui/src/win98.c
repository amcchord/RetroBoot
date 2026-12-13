/*
 * win98.c - Windows 98 Classic panel theme controls for rbui
 *
 * Original MIT-licensed implementation of classic late-90s 3D beveled controls:
 * #C0C0C0 button face, 2-px raised/sunken bevels, #000080 -> #1084d0 title bar
 * gradient, dotted focus rings, segmented navy progress bars, dithered scrollbars,
 * and pointed trackbar sliders.
 */
#include <string.h>

#include "rbui_internal.h"

static const rb_pal kWin98Pal = {
    .face = W98_FACE,
    .text = W98_DKSHADOW,
    .disabled = W98_SHADOW,
    .dim = 0x404040u,
    .dim_disabled = W98_SHADOW,
    .placeholder = W98_SHADOW,
    .hilite = W98_NAVY,
    .hilite_off = W98_SHADOW,
    .menu_hi = W98_NAVY,
    .field = W98_HILITE,
    .field_off = W98_FACE,
};

const rb_pal *w98_pal(void) { return &kWin98Pal; }

/* ---- 3D Bevel Primitives -------------------------------------------------- */

static void draw_edge2(rb_gfx *g, rb_rect r, uint32_t otl, uint32_t itl, uint32_t ibr, uint32_t obr)
{
    if (r.w < 2 || r.h < 2) return;
    g_hline(g, r.x, r.y, r.w - 1, otl);
    g_vline(g, r.x, r.y, r.h - 1, otl);
    g_hline(g, r.x, r.y + r.h - 1, r.w, obr);
    g_vline(g, r.x + r.w - 1, r.y, r.h, obr);
    if (r.w >= 4 && r.h >= 4) {
        g_hline(g, r.x + 1, r.y + 1, r.w - 3, itl);
        g_vline(g, r.x + 1, r.y + 1, r.h - 3, itl);
        g_hline(g, r.x + 1, r.y + r.h - 2, r.w - 2, ibr);
        g_vline(g, r.x + r.w - 2, r.y + 1, r.h - 2, ibr);
    }
}

static void raised_outer(rb_gfx *g, rb_rect r)
{
    draw_edge2(g, r, W98_LIGHT, W98_HILITE, W98_SHADOW, W98_DKSHADOW);
}

static void raised_ctrl(rb_gfx *g, rb_rect r)
{
    draw_edge2(g, r, W98_HILITE, W98_LIGHT, W98_SHADOW, W98_DKSHADOW);
}

static void sunken_ctrl(rb_gfx *g, rb_rect r)
{
    draw_edge2(g, r, W98_SHADOW, W98_DKSHADOW, W98_LIGHT, W98_HILITE);
}

static void draw_disabled_text(rb_gfx *g, const rbf_font *f, int x, int baseline, int maxw, const char *s)
{
    tx_draw_fit(g, f, x + 1, baseline + 1, maxw, s, W98_HILITE);
    tx_draw_fit(g, f, x, baseline, maxw, s, W98_SHADOW);
}

static void draw_title_gradient(rb_gfx *g, rb_rect tb)
{
    if (tb.w <= 0 || tb.h <= 0) return;
    /* Smooth #000080 -> #1084d0 horizontal ramp */
    int r0 = 0x00, g0 = 0x00, b0 = 0x80;
    int r1 = 0x10, g1 = 0x84, b1 = 0xD0;
    int den = tb.w > 1 ? tb.w - 1 : 1;
    for (int i = 0; i < tb.w; ++i) {
        int r = r0 + (r1 - r0) * i / den;
        int gr = g0 + (g1 - g0) * i / den;
        int b = b0 + (b1 - b0) * i / den;
        uint32_t c = ((uint32_t)r << 16) | ((uint32_t)gr << 8) | (uint32_t)b;
        g_vline(g, tb.x + i, tb.y, tb.h, c);
    }
}

/* ---- Window --------------------------------------------------------------- */

int w98_window_extra_h(int titled)
{
    return titled ? (W98_TITLE_H + W98_FRAME) : (2 * W98_FRAME);
}

rb_rect w98_window_content(rb_rect f, int titled)
{
    int top = titled ? W98_TITLE_H : W98_FRAME;
    int h = f.h - top - W98_FRAME;
    return rr(f.x + W98_FRAME, f.y + top, f.w - 2 * W98_FRAME, h < 0 ? 0 : h);
}

void w98_window(rb_gfx *g, rb_rect f, const char *title, int titled, int close_state, const rbf_font *font)
{
    g_fillr(g, f, W98_FACE);
    raised_outer(g, f);
    if (!titled) return;

    rb_rect tb = rr(f.x + W98_FRAME, f.y + W98_FRAME, f.w - 2 * W98_FRAME, W98_CAPTION_H);
    draw_title_gradient(g, tb);
    icon_draw_named_themed(g, "winpc", 16, tb.x + 2, tb.y + 1, 0, RBUI_THEME_WIN98);

    int right_pad = close_state ? W98_CLOSE_W + 4 : 4;
    if (title && title[0] && font) {
        int maxw = tb.w - 22 - right_pad;
        if (maxw > 0)
            tx_draw_fit(g, font, tb.x + 21, tb.y + (tb.h - font->cap) / 2 + font->cap, maxw, title, W98_HILITE);
    }
    if (close_state && tb.w >= 40) {
        rb_rect cb = w98_close_rect(f);
        int shift = close_state == W98_CLOSE_DOWN;
        g_fillr(g, cb, W98_FACE);
        if (shift) g_frame(g, cb, W98_SHADOW);
        else raised_ctrl(g, cb);
        int cx = cb.x + 4 + shift, cy = cb.y + 3 + shift;
        for (int i = 0; i < 7; ++i) {
            g_pixel(g, cx + i, cy + i, W98_DKSHADOW);
            g_pixel(g, cx + i + 1, cy + i, W98_DKSHADOW);
            g_pixel(g, cx + 6 - i, cy + i, W98_DKSHADOW);
            g_pixel(g, cx + 7 - i, cy + i, W98_DKSHADOW);
        }
    }
}

/* ---- Buttons -------------------------------------------------------------- */

void w98_button(rb_gfx *g, rb_rect r, const char *label, int state, int is_default, const rbf_font *f)
{
    rb_rect inner = r;
    if (is_default) {
        g_frame(g, r, W98_DKSHADOW);
        inner = r_out(r, -1);
    }
    g_fillr(g, inner, W98_FACE);
    if (state == PT_PRESSED) {
        g_frame(g, inner, W98_SHADOW);
    } else {
        raised_ctrl(g, inner);
    }
    if (label && f) {
        int maxw = inner.w - 10;
        if (maxw > 0) {
            int tw = tx_width(f, 1, label, strlen(label));
            if (tw > maxw) tw = maxw;
            int shift = (state == PT_PRESSED) ? 1 : 0;
            int x = inner.x + (inner.w - tw) / 2 + shift;
            int base = inner.y + (inner.h - f->cap) / 2 + f->cap + shift;
            if (state == PT_DISABLED)
                draw_disabled_text(g, f, x, base, maxw, label);
            else
                tx_draw_fit(g, f, x, base, maxw, label, W98_DKSHADOW);
        }
    }
}

/* ---- Checkbox & Radio ----------------------------------------------------- */

int w98_check_text_dx(void) { return 18; }
int w98_field_text_dx(void) { return 5; }

void w98_checkmark(rb_gfx *g, int x, int y, uint32_t c)
{
    /* 7x7 Win98-weight checkmark */
    static const char *const ck[7] = {
        "......k",
        ".....kk",
        "k...kkk",
        "kk.kkk.",
        "kkkkk..",
        ".kkk...",
        "..k....",
    };
    for (int r = 0; r < 7; ++r)
        for (int col = 0; ck[r][col]; ++col)
            if (ck[r][col] == 'k') g_pixel(g, x + col, y + r, c);
}

void w98_checkbox(rb_gfx *g, int x, int y, int checked, int state)
{
    rb_rect box = rr(x, y, 13, 13);
    g_fillr(g, box, (state == PT_PRESSED || state == PT_DISABLED) ? W98_FACE : W98_HILITE);
    sunken_ctrl(g, box);
    if (checked) {
        uint32_t c = state == PT_DISABLED ? W98_SHADOW : W98_DKSHADOW;
        w98_checkmark(g, x + 3, y + 3, c);
    }
}

static const char *const kW98Radio[12] = {
    "....''''....",
    "..''KKKK''..",
    ".'KKwwwwKKD.",
    ".'KwwwwwwKW.",
    "'KwwwwwwwwDW",
    "'KwwwwwwwwDW",
    "'KwwwwwwwwDW",
    "'KwwwwwwwwDW",
    ".'KwwwwwwKW.",
    ".'KKwwwwKKW.",
    "..DDKKKKDD..",
    "....WWWW....",
};

static const char *const kW98RadioGray[12] = {
    "....''''....",
    "..''KKKK''..",
    ".'KKssssKKD.",
    ".'KssssssKW.",
    "'KssssssssDW",
    "'KssssssssDW",
    "'KssssssssDW",
    "'KssssssssDW",
    ".'KssssssKW.",
    ".'KKssssKKW.",
    "..DDKKKKDD..",
    "....WWWW....",
};

void w98_radio(rb_gfx *g, int x, int y, int on, int state)
{
    const char *const *spr = (state == PT_PRESSED || state == PT_DISABLED) ? kW98RadioGray : kW98Radio;
    for (int r = 0; r < 12; ++r)
        for (int c = 0; spr[r][c]; ++c) {
            uint32_t col;
            switch (spr[r][c]) {
            case '\'': col = W98_SHADOW; break;
            case 'K': col = W98_DKSHADOW; break;
            case 'D': col = W98_LIGHT; break;
            case 'W': col = W98_HILITE; break;
            case 'w': col = W98_HILITE; break;
            case 's': col = W98_FACE; break;
            default: continue;
            }
            g_pixel(g, x + c, y + r, col);
        }
    if (on) {
        uint32_t dot = state == PT_DISABLED ? W98_SHADOW : W98_DKSHADOW;
        g_fill(g, x + 5, y + 4, 2, 4, dot);
        g_fill(g, x + 4, y + 5, 4, 2, dot);
    }
}

/* ---- Group & Separator ---------------------------------------------------- */

void w98_group(rb_gfx *g, rb_rect r, const char *label, const rbf_font *f, int disabled)
{
    int top = r.y + 6;
    if (r.w < 4 || r.h < 10) return;
    /* Classic Win98 etched 2px groove */
    g_frame(g, rr(r.x + 1, top + 1, r.w - 1, r.h - 7), W98_HILITE);
    g_frame(g, rr(r.x, top, r.w - 1, r.h - 7), W98_SHADOW);
    g_pixel(g, r.x + r.w - 1, top, W98_FACE);
    g_pixel(g, r.x, r.y + r.h - 1, W98_FACE);

    if (label && label[0] && f) {
        int maxw = r.w - 20;
        if (maxw > 0) {
            int tw = tx_width(f, 1, label, strlen(label));
            if (tw > maxw) tw = maxw;
            g_fill(g, r.x + 7, top - 1, tw + 6, 4, W98_FACE);
            if (disabled)
                draw_disabled_text(g, f, r.x + 10, r.y + f->cap, maxw, label);
            else
                tx_draw_fit(g, f, r.x + 10, r.y + f->cap, maxw, label, W98_DKSHADOW);
        }
    }
}

void w98_separator(rb_gfx *g, int x, int y, int w)
{
    if (w <= 0) return;
    g_hline(g, x, y, w, W98_SHADOW);
    g_hline(g, x, y + 1, w, W98_HILITE);
}

/* ---- Sunken Fields & Listboxes -------------------------------------------- */

void w98_sunken(rb_gfx *g, rb_rect r, uint32_t fill)
{
    g_fillr(g, r, fill);
    sunken_ctrl(g, r);
}

void w98_field(rb_gfx *g, rb_rect c, int disabled, int focused)
{
    (void)focused;
    w98_sunken(g, c, disabled ? W98_FACE : W98_HILITE);
}

void w98_listbox(rb_gfx *g, rb_rect r, int disabled, int focused)
{
    (void)focused;
    w98_sunken(g, r, disabled ? W98_FACE : W98_HILITE);
}

/* ---- Arrows & Popup Combobox ---------------------------------------------- */

void w98_arrow(rb_gfx *g, int cx, int y, int down, uint32_t c)
{
    for (int i = 0; i < 4; ++i) {
        int yy = down ? (y + 3 - i) : (y + i);
        g_hline(g, cx - i, yy, 2 * i + 1, c);
    }
}

void w98_popup(rb_gfx *g, rb_rect r, const char *text, int state, int focused, const rbf_font *f)
{
    int dis = state == PT_DISABLED;
    w98_sunken(g, r, dis ? W98_FACE : W98_HILITE);

    int bw = r.w > 22 ? 16 : (r.w - 4 > 0 ? r.w - 4 : 0);
    rb_rect btn = rr(r.x + r.w - 2 - bw, r.y + 2, bw, r.h - 4);
    if (btn.w >= 4 && btn.h >= 4) {
        g_fillr(g, btn, W98_FACE);
        if (state == PT_PRESSED) {
            g_frame(g, btn, W98_SHADOW);
            w98_arrow(g, btn.x + btn.w / 2 + 1, btn.y + (btn.h - 4) / 2 + 1, 1, W98_DKSHADOW);
        } else {
            raised_ctrl(g, btn);
            int cx = btn.x + btn.w / 2, ay = btn.y + (btn.h - 4) / 2;
            if (dis) {
                w98_arrow(g, cx + 1, ay + 1, 1, W98_HILITE);
                w98_arrow(g, cx, ay, 1, W98_SHADOW);
            } else {
                w98_arrow(g, cx, ay, 1, W98_DKSHADOW);
            }
        }
    }
    if (focused && !dis) {
        rb_rect sel = rr(r.x + 3, r.y + 3, r.w - bw - 6, r.h - 6);
        g_fillr(g, sel, W98_NAVY);
        w98_focus_ring_xor(g, sel);
    }
    if (text && f) {
        int maxw = r.w - 8 - bw - 4;
        if (maxw > 0) {
            int base = r.y + (r.h - f->cap) / 2 + f->cap;
            if (dis)
                draw_disabled_text(g, f, r.x + 5, base, maxw, text);
            else
                tx_draw_fit(g, f, r.x + 5, base, maxw, text, focused ? W98_HILITE : W98_DKSHADOW);
        }
    }
}

/* ---- Scrollbar ------------------------------------------------------------ */

#define W98_ARROW_H 16

void w98_bar_track(rb_rect bar, int *y, int *h)
{
    int ah = bar.h >= 2 * W98_ARROW_H ? W98_ARROW_H : bar.h / 2;
    *y = bar.y + ah;
    *h = bar.h - 2 * ah;
    if (*h < 0) *h = 0;
}

int w98_bar_arrow(rb_rect bar, int y)
{
    int ah = bar.h >= 2 * W98_ARROW_H ? W98_ARROW_H : bar.h / 2;
    if (y >= bar.y && y < bar.y + ah) return SB_UP;
    if (y >= bar.y + bar.h - ah && y < bar.y + bar.h) return SB_DOWN;
    return SB_NONE;
}

int w98_thumb_h(rb_rect bar, int total, int visible)
{
    int track_y, track_h;
    w98_bar_track(bar, &track_y, &track_h);
    (void)track_y;
    if (track_h <= 0) return 0;
    if (total <= 0 || total <= visible) return track_h;
    int th = (int)((long long)track_h * visible / total);
    if (th < 12) th = 12;
    if (th > track_h) th = track_h;
    return th;
}

int w98_thumb_pos(rb_rect r, int total, int visible, int first)
{
    int track_y, track_h;
    w98_bar_track(r, &track_y, &track_h);
    int th = w98_thumb_h(r, total, visible);
    int span = track_h - th, max_first = total - visible;
    if (span <= 0 || max_first <= 0) return track_y;
    int ty = track_y + (int)((long long)first * span / max_first);
    if (ty < track_y) ty = track_y;
    if (ty > track_y + span) ty = track_y + span;
    return ty;
}

static void draw_sb_arrow_btn(rb_gfx *g, rb_rect b, int down, int active, int pressed)
{
    g_fillr(g, b, W98_FACE);
    if (pressed)
        g_frame(g, b, W98_SHADOW);
    else
        raised_ctrl(g, b);
    int sh = pressed ? 1 : 0;
    int cx = b.x + b.w / 2 + sh;
    int ay = b.y + (b.h - 4) / 2 + sh;
    if (!active) {
        w98_arrow(g, cx + 1, ay + 1, down, W98_HILITE);
        w98_arrow(g, cx, ay, down, W98_SHADOW);
    } else {
        w98_arrow(g, cx, ay, down, W98_DKSHADOW);
    }
}

void w98_scrollbar(rb_gfx *g, rb_rect r, int total, int visible, int first, int pressed, int thumb_y)
{
    int active = total > visible && visible > 0;
    int track_y, track_h;
    w98_bar_track(r, &track_y, &track_h);
    int ah = track_y - r.y;

    draw_sb_arrow_btn(g, rr(r.x, r.y, r.w, ah), 0, active, pressed == SB_UP);
    draw_sb_arrow_btn(g, rr(r.x, r.y + r.h - ah, r.w, ah), 1, active, pressed == SB_DOWN);

    /* Classic 50% #C0C0C0 / #FFFFFF dithered shaft */
    rb_rect clip = g->clip;
    clip.x -= g->dx;
    clip.y -= g->dy;
    rb_rect shaft = r_and(rr(r.x, track_y, r.w, track_h), clip);
    for (int y = shaft.y; y < shaft.y + shaft.h; ++y)
        for (int x = shaft.x; x < shaft.x + shaft.w; ++x)
            g_pixel(g, x, y, ((x + y) & 1) ? W98_HILITE : W98_FACE);

    if (!active || track_h < 12) return;
    int th = w98_thumb_h(r, total, visible);
    int ty = thumb_y >= 0 ? thumb_y : w98_thumb_pos(r, total, visible, first);
    if (ty < track_y) ty = track_y;
    if (ty > track_y + track_h - th) ty = track_y + track_h - th;

    if (pressed == SB_PAGEUP && ty > track_y)
        g_fill(g, r.x, track_y, r.w, ty - track_y, W98_DKSHADOW);
    else if (pressed == SB_PAGEDOWN && ty + th < track_y + track_h)
        g_fill(g, r.x, ty + th, r.w, track_y + track_h - (ty + th), W98_DKSHADOW);

    rb_rect thb = rr(r.x, ty, r.w, th);
    g_fillr(g, thb, W98_FACE);
    raised_ctrl(g, thb);
}

/* ---- Segmented Navy Progress Bar ------------------------------------------ */

void w98_progress(rb_gfx *g, rb_rect r, double v, int indeterminate, int phase, int disabled)
{
    g_fillr(g, r, W98_FACE);
    if (r.w >= 2 && r.h >= 2) {
        g_hline(g, r.x, r.y, r.w - 1, W98_SHADOW);
        g_vline(g, r.x, r.y, r.h - 1, W98_SHADOW);
        g_hline(g, r.x, r.y + r.h - 1, r.w, W98_HILITE);
        g_vline(g, r.x + r.w - 1, r.y, r.h, W98_HILITE);
    }
    int ix = r.x + 2, iy = r.y + 2, iw = r.w - 4, ih = r.h - 4;
    if (iw <= 0 || ih <= 0) return;

    uint32_t col = disabled ? W98_SHADOW : W98_NAVY;
    /* At 12 px tall the indicator has 6 px blocks and a 2 px gap.
     * That leaves room for all 16 OSD steps in the 132 px trough. */
    const int seg_w = (ih * 2 + 2) / 3, seg_gap = 2, seg_step = seg_w + seg_gap;
    if (indeterminate) {
        int nblocks = (iw + seg_gap) / seg_step;
        if (nblocks < 1) {
            g_fill(g, ix, iy, iw, ih, col);
            return;
        }
        int head = (phase * 2) % (nblocks + 4);
        for (int i = 0; i < nblocks; ++i) {
            int bx = ix + i * seg_step;
            if (bx + seg_w > ix + iw) break;
            if (i >= head - 4 && i <= head)
                g_fill(g, bx, iy, seg_w, ih, col);
        }
        return;
    }

    if (!(v > 0.0)) return;
    if (v > 1.0) v = 1.0;
    int max_blocks = (iw + seg_gap) / seg_step;
    if (max_blocks < 1) {
        int bw = (int)(v * iw + 0.5);
        if (bw > 0) g_fill(g, ix, iy, bw, ih, col);
        return;
    }
    int nshow = (int)(v * max_blocks + 0.5);
    if (nshow < 1) nshow = 1;
    if (nshow > max_blocks) nshow = max_blocks;
    for (int i = 0; i < nshow; ++i) {
        int bx = ix + i * seg_step;
        if (bx + seg_w > ix + iw) break;
        g_fill(g, bx, iy, seg_w, ih, col);
    }
}

/* ---- Bevel Button & Pointed Slider ---------------------------------------- */

void w98_bevel(rb_gfx *g, rb_rect r, int pressed)
{
    g_fillr(g, r, W98_FACE);
    if (pressed)
        sunken_ctrl(g, r);
    else
        raised_ctrl(g, r);
}

int w98_tab_width(const rbui *ui, const rb_opt *o)
{
    const rbf_font *f = ui_ctrl_font(ui);
    int tw = (o->label && f) ? tx_width(f, 1, o->label, strlen(o->label)) : 0;
    int iw = o->icon >= 0 ? 16 + 5 : 0;
    int w = 10 + iw + tw + 10;
    return w < 56 ? 56 : w;
}

void w98_tab(rb_gfx *g, rb_rect r, const char *label, int icon, int active, int disabled, const rbf_font *f)
{
    if (r.w < 8 || r.h < 8) return;
    rb_rect tr = active ? rr(r.x - 2, r.y, r.w + 4, r.h + 2) : r;

    /* Fill body while leaving 2px clipped top corners transparent. */
    g_fill(g, tr.x + 1, tr.y + 1, tr.w - 2, tr.h - 1, W98_FACE);
    g_pixel(g, tr.x + 1, tr.y, W98_FACE);
    g_pixel(g, tr.x + tr.w - 2, tr.y, W98_FACE);

    /* Top edge + 2px clipped top-left / top-right corners. */
    g_hline(g, tr.x + 2, tr.y, tr.w - 4, W98_HILITE);
    g_hline(g, tr.x + 2, tr.y + 1, tr.w - 4, W98_LIGHT);
    g_pixel(g, tr.x + 1, tr.y + 1, W98_HILITE);
    g_pixel(g, tr.x + tr.w - 2, tr.y + 1, W98_DKSHADOW);
    g_pixel(g, tr.x + tr.w - 3, tr.y + 1, W98_SHADOW);

    /* Left raised edge (#FFFFFF / #DFDFDF). */
    g_vline(g, tr.x, tr.y + 2, tr.h - 2, W98_HILITE);
    g_vline(g, tr.x + 1, tr.y + 2, tr.h - 2, W98_LIGHT);

    /* Right shadow edge (#808080 / #000000). */
    g_vline(g, tr.x + tr.w - 2, tr.y + 2, tr.h - 2, W98_SHADOW);
    g_vline(g, tr.x + tr.w - 1, tr.y + 2, tr.h - 2, W98_DKSHADOW);

    int ix = r.x + 10;
    int iy = r.y + (r.h - 16) / 2;
    if (icon >= 0) {
        icon_draw_themed(g, icon, 16, ix, iy, disabled, RBUI_THEME_WIN98);
        ix += 16 + 5;
    }
    if (label && label[0] && f) {
        int maxw = r.x + r.w - 8 - ix;
        if (maxw > 0) {
            int base = r.y + (r.h - f->cap) / 2 + f->cap;
            if (disabled)
                draw_disabled_text(g, f, ix, base, maxw, label);
            else
                tx_draw_fit(g, f, ix, base, maxw, label, W98_DKSHADOW);
        }
    }
}

void w98_slider(rb_gfx *g, rb_rect track, int thumb_x, int thumb_y, int pressed, int disabled)
{
    /* Sunken 4px horizontal channel centered vertically on track */
    int gy = track.y + (track.h - 4) / 2;
    g_fill(g, track.x, gy, track.w, 4, W98_FACE);
    sunken_ctrl(g, rr(track.x, gy, track.w, 4));
    /* Ticks along bottom */
    for (int x = track.x; x < track.x + track.w; x += 12)
        g_vline(g, x, track.y + track.h + 1, 3, W98_DKSHADOW);

    /* Classic 11x16 Win98 pointed trackbar slider thumb inside 13px slot */
    int tx = thumb_x + 1;
    int w = SLIDER_THUMB_W - 2; /* 11 px */
    int h = SLIDER_H;           /* 16 px */
    uint32_t body = (pressed || disabled) ? W98_LIGHT : W98_FACE;
    for (int row = 0; row < h; ++row) {
        int indent = row < 11 ? 0 : (row - 10);
        int x0 = tx + indent, x1 = tx + w - 1 - indent;
        if (x0 > x1) break;
        g_hline(g, x0, thumb_y + row, x1 - x0 + 1, body);
        if (row == 0) {
            g_hline(g, x0, thumb_y, x1 - x0, W98_HILITE);
            g_pixel(g, x1, thumb_y, W98_DKSHADOW);
        } else if (row < 11) {
            g_pixel(g, x0, thumb_y + row, W98_HILITE);
            g_pixel(g, x0 + 1, thumb_y + row, W98_LIGHT);
            g_pixel(g, x1 - 1, thumb_y + row, W98_SHADOW);
            g_pixel(g, x1, thumb_y + row, W98_DKSHADOW);
        } else {
            g_pixel(g, x0, thumb_y + row, W98_HILITE);
            if (x1 > x0) {
                if (x1 - 1 > x0) g_pixel(g, x1 - 1, thumb_y + row, W98_SHADOW);
                g_pixel(g, x1, thumb_y + row, W98_DKSHADOW);
            }
        }
    }
}

/* ---- Focus Ring, Popup Menu, Signal --------------------------------------- */

void w98_focus_ring(rb_gfx *g, rb_rect r)
{
    if (r.w < 4 || r.h < 4) return;
    for (int x = r.x; x < r.x + r.w; ++x) {
        if ((x + r.y) & 1) g_pixel(g, x, r.y, W98_DKSHADOW);
        if ((x + r.y + r.h - 1) & 1) g_pixel(g, x, r.y + r.h - 1, W98_DKSHADOW);
    }
    for (int y = r.y + 1; y < r.y + r.h - 1; ++y) {
        if ((r.x + y) & 1) g_pixel(g, r.x, y, W98_DKSHADOW);
        if ((r.x + r.w - 1 + y) & 1) g_pixel(g, r.x + r.w - 1, y, W98_DKSHADOW);
    }
}

static void xor_pixel(rb_gfx *g, int x, int y)
{
    x += g->dx;
    y += g->dy;
    if (r_has(g->clip, x, y))
        g->px[(size_t)y * (size_t)g->stride + (size_t)x] ^= 0x00FFFFFFu;
}

void w98_focus_ring_xor(rb_gfx *g, rb_rect r)
{
    if (r.w < 4 || r.h < 4) return;
    for (int x = r.x; x < r.x + r.w; ++x) {
        if ((x + r.y) & 1) xor_pixel(g, x, r.y);
        if ((x + r.y + r.h - 1) & 1) xor_pixel(g, x, r.y + r.h - 1);
    }
    for (int y = r.y + 1; y < r.y + r.h - 1; ++y) {
        if ((r.x + y) & 1) xor_pixel(g, r.x, y);
        if ((r.x + r.w - 1 + y) & 1) xor_pixel(g, r.x + r.w - 1, y);
    }
}

void w98_menu(rb_gfx *g, rb_rect r)
{
    g_fillr(g, r, W98_HILITE);
    g_frame(g, r, W98_DKSHADOW);
}

void w98_menu_row(rb_gfx *g, rb_rect row)
{
    g_fillr(g, row, W98_NAVY);
    w98_focus_ring_xor(g, row);
}

void w98_menu_check(rb_gfx *g, int x, int baseline, uint32_t c, const rbf_font *f)
{
    (void)f;
    w98_checkmark(g, x + 4, baseline - 7, c);
}

void w98_signal(rb_gfx *g, int x, int y, int bars, int dim)
{
    uint32_t on = dim ? W98_SHADOW : W98_NAVY;
    uint32_t off = dim ? W98_LIGHT : W98_SHADOW;
    for (int b = 0; b < 4; ++b) {
        int h = 3 + b * 2;
        int bx = x + b * 4, by = y + (10 - h);
        g_fill(g, bx, by, 3, h, b < bars ? on : off);
    }
}
