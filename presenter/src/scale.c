#include "scale.h"

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#include <immintrin.h>
#define RB_SCALE_AVX2 __attribute__((target("avx2")))
#endif

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int rb_suggested_scale(int w, int h)
{
    int lng = w > h ? w : h, sht = w > h ? h : w;
    int s = 1;
    for (int c = 2; c <= 16; c++)
        if (lng >= 720 * c && sht >= 540 * c)
            s = c;
    return s;
}

static void guest_limits(int w, int h, bool winpc, int *min_w, int *min_h, int *max_w, int *max_h)
{
    bool portrait = h > w;
    if (winpc) {
        /* Match display.py. RBDISP9X ignores widths under 640 and can
         * fault on large 32-bit surfaces in Windows 98 SE. */
        *min_w = 640;
        *min_h = portrait ? 640 : 480;
        *max_w = portrait ? 1600 : 2560;
        *max_h = portrait ? 2560 : 1600;
        return;
    }
    *min_w = portrait ? RB_GUEST_PMIN_W : RB_GUEST_MIN_W;
    *min_h = portrait ? RB_GUEST_PMIN_H : RB_GUEST_MIN_H;
    *max_w = portrait ? RB_GUEST_PMAX_W : RB_GUEST_MAX_W;
    *max_h = portrait ? RB_GUEST_PMAX_H : RB_GUEST_MAX_H;
}

void rb_guest_limits(int w, int h, int *min_w, int *min_h, int *max_w, int *max_h)
{
    guest_limits(w, h, false, min_w, min_h, max_w, max_h);
}

static void auto_guest_size(int w, int h, int s, bool winpc, int *gw, int *gh)
{
    if (s < 1)
        s = 1;
    *gw = (w / s / 8) * 8;
    *gh = h / s;
    /* The emulator's -g range (hostd uses the same rule for -g, so a new
     * guest starts at exactly this size). */
    int mnw, mnh, mxw, mxh;
    guest_limits(w, h, winpc, &mnw, &mnh, &mxw, &mxh);
    if (*gw < mnw)
        *gw = mnw;
    if (*gw > mxw)
        *gw = mxw;
    if (*gh < mnh)
        *gh = mnh;
    if (*gh > mxh)
        *gh = mxh;
}

void rb_auto_guest_size(int w, int h, int s, int *gw, int *gh)
{
    auto_guest_size(w, h, s, false, gw, gh);
}

void rb_guest_size_for(int w, int h, int s, int cfg_w, int cfg_h, int *gw, int *gh)
{
    if (cfg_w <= 0 || cfg_h <= 0) {
        rb_auto_guest_size(w, h, s, gw, gh);
        return;
    }
    *gw = cfg_w;
    *gh = cfg_h;
    if (h > w && cfg_w > cfg_h && cfg_h % 8 == 0 && cfg_h >= RB_GUEST_PMIN_W && cfg_w >= RB_GUEST_PMIN_H) {
        *gw = cfg_h;
        *gh = cfg_w;
    }
}

static bool panel_mode(const struct rb_radeon_modes *modes, int w, int h)
{
    if (modes && w > 0 && h > 0) {
        for (int i = 0; i < RB_RADEON_MODE_COUNT; i++)
            if (modes->sizes[i][0] == w && modes->sizes[i][1] == h)
                return true;
    }
    return false;
}

void rb_winpc_guest_size(int w, int h, int s, int cfg_w, int cfg_h,
                         const struct rb_radeon_modes *modes, int *gw, int *gh)
{
    if (cfg_w <= 0 || cfg_h <= 0) {
        if (s > 0 && panel_mode(modes, w / s, h / s)) {
            *gw = w / s;
            *gh = h / s;
            return;
        }
        rb_scaled_guest_size(w, h, s, gw, gh);
        if (panel_mode(modes, *gw, *gh))
            return;
        auto_guest_size(w, h, s, true, gw, gh);
        return;
    }
    rb_guest_size_for(w, h, s, cfg_w, cfg_h, gw, gh);
    if (*gw < 640 && cfg_w >= 640) {
        /* Keep 800x600 on a rotated display. 600x800 is too narrow. */
        *gw = cfg_w;
        *gh = cfg_h;
    }
    /* Stale fixed sizes can also arrive from early boot. */
    int min_w, min_h, max_w, max_h;
    guest_limits(*gw, *gh, true, &min_w, &min_h, &max_w, &max_h);
    if (*gw < min_w || *gh < min_h || *gw > max_w || *gh > max_h)
        auto_guest_size(w, h, s, true, gw, gh);
}

void rb_scaled_guest_size(int w, int h, int s, int *gw, int *gh)
{
    if (s < 1)
        s = 1;
    *gw = (w / s / 8) * 8;
    *gh = h / s;
}

static bool scale_valid(int w, int h, int s, enum rb_scale_profile profile,
                        const struct rb_radeon_modes *modes)
{
    if (s < 1 || s > RB_PIXEL_SCALE_MAX)
        return false;
    int gw, gh, mnw, mnh, mxw, mxh;
    rb_scaled_guest_size(w, h, s, &gw, &gh);
    if (profile == RB_SCALE_WIN9X && (panel_mode(modes, w / s, h / s) || panel_mode(modes, gw, gh)))
        return true;
    guest_limits(w, h, profile == RB_SCALE_WIN9X, &mnw, &mnh, &mxw, &mxh);
    if (profile == RB_SCALE_WIN311)
        mnw = 640; /* Even in portrait, VBE needs a full VGA scan line. */
    return gw >= mnw && gh >= mnh && gw <= mxw && gh <= mxh;
}

bool rb_pixel_scale_valid(int w, int h, int s)
{
    return scale_valid(w, h, s, RB_SCALE_CLASSIC, NULL);
}

int rb_guest_scale(int w, int h, int requested, enum rb_scale_profile profile)
{
    return rb_guest_scale_with_panel(w, h, requested, profile, NULL);
}

int rb_guest_scale_with_panel(int w, int h, int requested, enum rb_scale_profile profile,
                              const struct rb_radeon_modes *modes)
{
    if (requested <= 0) {
        requested = rb_suggested_scale(w, h);
        if (profile == RB_SCALE_CLASSIC || requested > RB_PIXEL_SCALE_MAX)
            return requested;
    }
    if (requested > RB_PIXEL_SCALE_MAX)
        requested = RB_PIXEL_SCALE_MAX;
    /* the nearest valid scale, preferring smaller (larger Mac pixels never
     * push the Mac screen below 640x480) */
    for (int s = requested; s >= 1; s--)
        if (scale_valid(w, h, s, profile, modes))
            return s;
    for (int s = requested + 1; s <= RB_PIXEL_SCALE_MAX; s++)
        if (scale_valid(w, h, s, profile, modes))
            return s;
    return rb_suggested_scale(w, h);
}

int rb_effective_scale(int w, int h, int requested)
{
    return rb_guest_scale(w, h, requested, RB_SCALE_CLASSIC);
}

int rb_cmdline_pixel_scale(const char *cmdline)
{
    static const char key[] = "retroboot.pixel_scale=";
    const char *p = cmdline;
    int found = 0;
    while (p && *p) {
        while (*p == ' ' || *p == '\t' || *p == '\n')
            p++;
        const char *end = p;
        while (*end && *end != ' ' && *end != '\t' && *end != '\n')
            end++;
        size_t n = (size_t)(end - p), kn = sizeof key - 1;
        if (n > kn && !strncmp(p, key, kn)) {
            /* the last occurrence wins, as for other kernel parameters */
            found = 0;
            if (n == kn + 1 && p[kn] >= '1' && p[kn] <= '0' + RB_PIXEL_SCALE_MAX)
                found = p[kn] - '0';
        }
        p = end;
    }
    return found;
}

int rb_boot_pixel_scale(const char *path)
{
    char buf[4096];
    FILE *f = fopen(path ? path : "/proc/cmdline", "re");
    if (!f)
        return 0;
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    return rb_cmdline_pixel_scale(buf);
}

void rb_layout_free(rb_layout *l)
{
    free(l->x0);
    free(l->x1);
    free(l->y0);
    free(l->y1);
    free(l->xw);
    free(l->yw);
    l->x0 = l->x1 = l->y0 = l->y1 = NULL;
    l->xw = l->yw = NULL;
}

static void build_axis(int n_src, int k, int n_dst, int *i0, int *i1, uint8_t *wt)
{
    long n_mid = (long)n_src * k;
    for (int d = 0; d < n_dst; d++) {
        double p = ((d + 0.5) * (double)n_mid) / n_dst - 0.5;
        if (p < 0)
            p = 0;
        long a = (long)p;
        if (a > n_mid - 1)
            a = n_mid - 1;
        double frac = p - (double)a;
        long b = a + 1 < n_mid ? a + 1 : a;
        int sa = (int)(a / k), sb = (int)(b / k);
        int w = (int)(frac * 256.0 + 0.5);
        if (w >= 256) {
            sa = sb;
            w = 0;
        }
        if (sa == sb)
            w = 0;
        i0[d] = sa;
        i1[d] = sb;
        wt[d] = (uint8_t)w;
    }
}

int rb_layout_compute(rb_layout *l, int screen_w, int screen_h, int src_w, int src_h, enum rb_scaling mode)
{
    return rb_layout_compute_ex(l, screen_w, screen_h, src_w, src_h, mode, 0, 1);
}

int rb_layout_logical(const rb_layout *phys, int s, rb_layout *out)
{
    memset(out, 0, sizeof *out);
    if (s < 1 || phys->mode != RB_SCALING_INTEGER || phys->k % s || phys->dst.x % s || phys->dst.y % s)
        return -1;
    out->screen_w = (phys->screen_w + s - 1) / s;
    out->screen_h = (phys->screen_h + s - 1) / s;
    out->src_w = phys->src_w;
    out->src_h = phys->src_h;
    out->requested = out->mode = RB_SCALING_INTEGER;
    out->k = phys->k / s;
    out->dst = (rb_rect){phys->dst.x / s, phys->dst.y / s, phys->src_w * out->k, phys->src_h * out->k};
    return 0;
}

int rb_layout_panel(const rb_layout *phys, int s, rb_layout *out)
{
    if (rb_layout_logical(phys, s, out) == 0)
        return 0;
    if (!phys || s < 1 || phys->screen_w <= 0 || phys->screen_h <= 0 || phys->src_w <= 0 || phys->src_h <= 0 ||
        phys->dst.w <= 0 || phys->dst.h <= 0)
        return -1;
    out->screen_w = (phys->screen_w + s - 1) / s;
    out->screen_h = (phys->screen_h + s - 1) / s;
    out->src_w = phys->src_w;
    out->src_h = phys->src_h;
    out->requested = phys->requested;
    int dx = phys->dst.x / s, dy = phys->dst.y / s;
    int dw = (phys->dst.w + s / 2) / s, dh = (phys->dst.h + s / 2) / s;
    if (dx < 0)
        dx = 0;
    if (dy < 0)
        dy = 0;
    if (dw < 1)
        dw = 1;
    if (dh < 1)
        dh = 1;
    if (dx >= out->screen_w)
        dx = out->screen_w - 1;
    if (dy >= out->screen_h)
        dy = out->screen_h - 1;
    if (dx + dw > out->screen_w)
        dw = out->screen_w - dx;
    if (dy + dh > out->screen_h)
        dh = out->screen_h - dy;
    out->mode = RB_SCALING_FIT;
    out->k = 1;
    out->dst = (rb_rect){dx, dy, dw, dh};
    out->x0 = malloc(sizeof(int) * dw);
    out->x1 = malloc(sizeof(int) * dw);
    out->xw = malloc(dw);
    out->y0 = malloc(sizeof(int) * dh);
    out->y1 = malloc(sizeof(int) * dh);
    out->yw = malloc(dh);
    if (!out->x0 || !out->x1 || !out->xw || !out->y0 || !out->y1 || !out->yw) {
        rb_layout_free(out);
        return -1;
    }
    build_axis(phys->src_w, 1, dw, out->x0, out->x1, out->xw);
    build_axis(phys->src_h, 1, dh, out->y0, out->y1, out->yw);
    return 0;
}

int rb_layout_compute_ex(rb_layout *l, int screen_w, int screen_h, int src_w, int src_h, enum rb_scaling mode,
                         int max_k, int grid)
{
    rb_layout_free(l);
    memset(l, 0, sizeof *l);
    l->screen_w = screen_w;
    l->screen_h = screen_h;
    l->src_w = src_w;
    l->src_h = src_h;
    l->requested = mode;
    if (screen_w <= 0 || screen_h <= 0 || src_w <= 0 || src_h <= 0)
        return -1;
    if (mode == RB_SCALING_INTEGER) {
        int kx = screen_w / src_w, ky = screen_h / src_h;
        int k = kx < ky ? kx : ky;
        if (max_k > 0 && k > max_k)
            k = max_k;
        if (grid < 1)
            grid = 1;
        if (k >= 1) {
            l->mode = RB_SCALING_INTEGER;
            l->k = k;
            int x = (screen_w - src_w * k) / 2, y = (screen_h - src_h * k) / 2;
            l->dst = (rb_rect){x - x % grid, y - y % grid, src_w * k, src_h * k};
            return 0;
        }
    }
    l->mode = RB_SCALING_FIT;
    int dw, dh;
    if ((long)screen_w * src_h <= (long)screen_h * src_w) {
        dw = screen_w;
        dh = (int)(((long)src_h * screen_w * 2 + src_w) / (2L * src_w));
    } else {
        dh = screen_h;
        dw = (int)(((long)src_w * screen_h * 2 + src_h) / (2L * src_h));
    }
    if (dw < 1)
        dw = 1;
    if (dh < 1)
        dh = 1;
    if (dw > screen_w)
        dw = screen_w;
    if (dh > screen_h)
        dh = screen_h;
    int k = dw / src_w < dh / src_h ? dw / src_w : dh / src_h;
    if (k < 1)
        k = 1;
    l->k = k;
    l->dst = (rb_rect){(screen_w - dw) / 2, (screen_h - dh) / 2, dw, dh};
    l->x0 = malloc(sizeof(int) * dw);
    l->x1 = malloc(sizeof(int) * dw);
    l->xw = malloc(dw);
    l->y0 = malloc(sizeof(int) * dh);
    l->y1 = malloc(sizeof(int) * dh);
    l->yw = malloc(dh);
    if (!l->x0 || !l->x1 || !l->xw || !l->y0 || !l->y1 || !l->yw) {
        rb_layout_free(l);
        return -1;
    }
    build_axis(src_w, k, dw, l->x0, l->x1, l->xw);
    build_axis(src_h, k, dh, l->y0, l->y1, l->yw);
    return 0;
}

rb_rect rb_layout_map_damage(const rb_layout *l, rb_rect r)
{
    rb_rect c;
    if (!rb_rect_intersect(r, (rb_rect){0, 0, l->src_w, l->src_h}, &c))
        return (rb_rect){0, 0, 0, 0};
    if (l->mode == RB_SCALING_INTEGER)
        return (rb_rect){l->dst.x + c.x * l->k, l->dst.y + c.y * l->k, c.w * l->k, c.h * l->k};
    long dw = l->dst.w, dh = l->dst.h;
    long x0 = (long)c.x * dw / l->src_w - 3;
    long x1 = ((long)(c.x + c.w) * dw + l->src_w - 1) / l->src_w + 3;
    long y0 = (long)c.y * dh / l->src_h - 3;
    long y1 = ((long)(c.y + c.h) * dh + l->src_h - 1) / l->src_h + 3;
    if (x0 < 0)
        x0 = 0;
    if (y0 < 0)
        y0 = 0;
    if (x1 > dw)
        x1 = dw;
    if (y1 > dh)
        y1 = dh;
    if (x1 <= x0 || y1 <= y0)
        return (rb_rect){0, 0, 0, 0};
    return (rb_rect){l->dst.x + (int)x0, l->dst.y + (int)y0, (int)(x1 - x0), (int)(y1 - y0)};
}

static inline uint32_t lerp_px(uint32_t a, uint32_t b, uint32_t w)
{
    if (!w)
        return a;
    uint32_t iw = 256 - w;
    uint32_t rb = (((a & 0xff00ffu) * iw + (b & 0xff00ffu) * w) >> 8) & 0xff00ffu;
    uint32_t g = (((a & 0x00ff00u) * iw + (b & 0x00ff00u) * w) >> 8) & 0x00ff00u;
    return rb | g;
}

#if defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#endif

/* d[2j] = d[2j + 1] = s[j] for j < n: the 2x pixel scale's rows (a 1080x540 Mac
 * screen on the Gemini PDA's 2160x1080 frame, 1920x1080 at 2x on PCs). NEON on
 * arm64: one 16-byte load, one interleaving 32-byte store per four pixels. */
static void double_row(uint32_t *d, const uint32_t *s, int n)
{
    int j = 0;
#if defined(__aarch64__) && defined(__ARM_NEON)
    for (; j + 4 <= n; j += 4) {
        uint32x4_t v = vld1q_u32(s + j);
        uint32x4x2_t z = {{v, v}};
        vst2q_u32(d + 2 * j, z);
    }
#endif
    for (; j < n; j++)
        d[2 * j] = d[2 * j + 1] = s[j];
}

/* Expand complete source pixels between the two clipped ends of a row.
 * Fixed-width loops let the compiler vectorize common game and panel scales. */
static void repeat_row(uint32_t *d, const uint32_t *s, int n, int k)
{
    if (k == 2) {
        double_row(d, s, n);
    } else if (k == 3) {
        for (int j = 0; j < n; j++)
            d[j * 3] = d[j * 3 + 1] = d[j * 3 + 2] = s[j];
    } else if (k == 4) {
        for (int j = 0; j < n; j++)
            d[j * 4] = d[j * 4 + 1] = d[j * 4 + 2] = d[j * 4 + 3] = s[j];
    } else {
        for (int j = 0; j < n; j++)
            for (int i = 0; i < k; i++)
                d[j * k + i] = s[j];
    }
}

static void render_integer(const rb_layout *l, uint32_t *dst, int dst_stride, const uint32_t *src, int src_stride,
                           rb_rect r)
{
    int k = l->k, rel = r.x - l->dst.x;
    int offset = rel / k, phase = rel % k;
    int lead = phase ? k - phase : 0;
    if (lead > r.w)
        lead = r.w;
    int n = (r.w - lead) / k;
    int prev_sy = -1;
    for (int y = r.y; y < r.y + r.h; y++) {
        int sy = (y - l->dst.y) / k;
        uint32_t *d = dst + (size_t)y * dst_stride + r.x;
        if (sy == prev_sy) {
            memcpy(d, d - dst_stride, (size_t)r.w * 4);
            continue;
        }
        prev_sy = sy;
        const uint32_t *s = src + (size_t)sy * src_stride + offset;
        if (k == 1) {
            memcpy(d, s, (size_t)r.w * 4);
            continue;
        }
        if (lead) {
            for (int i = 0; i < lead; i++)
                d[i] = *s;
            s++;
        }
        repeat_row(d + lead, s, n, k);
        for (int i = lead + k * n; i < r.w; i++)
            d[i] = s[n];
    }
}

static void hline(const rb_layout *l, uint32_t *out, const uint32_t *row, rb_rect r)
{
    for (int i = 0; i < r.w; i++) {
        int rx = r.x - l->dst.x + i;
        out[i] = lerp_px(row[l->x0[rx]], row[l->x1[rx]], l->xw[rx]);
    }
}

static void vline(uint32_t *out, const uint32_t *top, const uint32_t *bottom, int n, uint32_t weight)
{
    for (int i = 0; i < n; i++)
        out[i] = lerp_px(top[i], bottom[i], weight);
}

#ifdef RB_SCALE_AVX2
/* Each 16-bit lane computes (a * 256 + (b-a) * w) >> 8. The result
 * before shifting is in [0, 65280], including when the difference wraps. */
RB_SCALE_AVX2 static inline __m256i lerp_bytes(__m256i a, __m256i b, __m256i w)
{
    return _mm256_srli_epi16(_mm256_add_epi16(_mm256_slli_epi16(a, 8),
                              _mm256_mullo_epi16(_mm256_sub_epi16(b, a), w)), 8);
}

RB_SCALE_AVX2 static inline __m256i lerp8(__m256i a, __m256i b, __m256i weights, __m256i mask)
{
    __m256i low_bytes = _mm256_set1_epi16(255);
    __m256i rb = lerp_bytes(_mm256_and_si256(a, low_bytes), _mm256_and_si256(b, low_bytes), weights);
    __m256i gx = lerp_bytes(_mm256_srli_epi16(a, 8), _mm256_srli_epi16(b, 8), weights);
    return _mm256_and_si256(_mm256_or_si256(rb, _mm256_slli_epi16(gx, 8)), mask);
}

RB_SCALE_AVX2 static void hline8(const rb_layout *l, uint32_t *out, const uint32_t *row, rb_rect r)
{
    int i = 0, x = r.x - l->dst.x;
    for (; i + 8 <= r.w; i += 8) {
        __m256i ai = _mm256_loadu_si256((const __m256i *)(l->x0 + x + i));
        __m256i bi = _mm256_loadu_si256((const __m256i *)(l->x1 + x + i));
        /* Upscaling usually puts all sixteen taps in one source window.
         * Clamp the load at the right edge, even for an unpadded row. */
        int base = l->x0[x + i];
        if (base > l->src_w - 8)
            base = l->src_w - 8;
        __m256i a, b;
        if (l->src_w > l->dst.w && l->k == 1 && base + 9 < l->src_w &&
            l->x0[x + i + 7] - base <= 8) {
            /* Downsampling advances the left tap by at least one pixel
             * per lane. When eight lanes span at most nine pixels there
             * is at most one skip, so three overlapping loads suffice.
             * A rounded or clamped tap has weight zero. */
            __m256i expected = _mm256_add_epi32(_mm256_set1_epi32(base),
                                                 _mm256_setr_epi32(0, 1, 2, 3, 4, 5, 6, 7));
            __m256i skip = _mm256_cmpgt_epi32(ai, expected);
            __m256i first = _mm256_loadu_si256((const __m256i *)(row + base));
            __m256i middle = _mm256_loadu_si256((const __m256i *)(row + base + 1));
            __m256i last = _mm256_loadu_si256((const __m256i *)(row + base + 2));
            a = _mm256_blendv_epi8(first, middle, skip);
            b = _mm256_blendv_epi8(middle, last, skip);
        } else if (base >= 0 && l->x1[x + i + 7] - base < 8) {
            __m256i pixels = _mm256_loadu_si256((const __m256i *)(row + base));
            __m256i origin = _mm256_set1_epi32(base);
            a = _mm256_permutevar8x32_epi32(pixels, _mm256_sub_epi32(ai, origin));
            b = _mm256_permutevar8x32_epi32(pixels, _mm256_sub_epi32(bi, origin));
        } else if (base >= 0 && l->x1[x + i + 7] - base < 16) {
            /* At a modest downscale the taps straddle two windows.
             * Two contiguous loads avoid sixteen gathers on older CPUs.
             * The second window ends at the last tap, so both reads are
             * inside the row even when the windows overlap. */
            int end = l->x1[x + i + 7] - 7;
            __m256i left = _mm256_loadu_si256((const __m256i *)(row + base));
            __m256i right = _mm256_loadu_si256((const __m256i *)(row + end));
            __m256i lo = _mm256_set1_epi32(base);
            __m256i hi = _mm256_set1_epi32(end);
            __m256i last = _mm256_set1_epi32(base + 7);
            a = _mm256_blendv_epi8(_mm256_permutevar8x32_epi32(left, _mm256_sub_epi32(ai, lo)),
                                   _mm256_permutevar8x32_epi32(right, _mm256_sub_epi32(ai, hi)),
                                   _mm256_cmpgt_epi32(ai, last));
            b = _mm256_blendv_epi8(_mm256_permutevar8x32_epi32(left, _mm256_sub_epi32(bi, lo)),
                                   _mm256_permutevar8x32_epi32(right, _mm256_sub_epi32(bi, hi)),
                                   _mm256_cmpgt_epi32(bi, last));
        } else {
            a = _mm256_i32gather_epi32((const int *)row, ai, 4);
            b = _mm256_i32gather_epi32((const int *)row, bi, 4);
        }
        __m256i w = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)(l->xw + x + i)));
        /* lerp_px preserves the X byte only when no blending takes place. */
        __m256i mask = _mm256_or_si256(_mm256_cmpeq_epi32(w, _mm256_setzero_si256()),
                                       _mm256_set1_epi32(0x00ffffff));
        w = _mm256_or_si256(w, _mm256_slli_epi32(w, 16));
        _mm256_storeu_si256((__m256i *)(out + i), lerp8(a, b, w, mask));
    }
    for (; i < r.w; i++)
        out[i] = lerp_px(row[l->x0[x+i]], row[l->x1[x+i]], l->xw[x+i]);
}

RB_SCALE_AVX2 static void vline8(uint32_t *out, const uint32_t *top, const uint32_t *bottom, int n, uint32_t weight)
{
    int i = 0;
    __m256i w = _mm256_set1_epi16(weight);
    for (; i + 8 <= n; i += 8) {
        __m256i a = _mm256_loadu_si256((const __m256i *)(top + i));
        __m256i b = _mm256_loadu_si256((const __m256i *)(bottom + i));
        _mm256_storeu_si256((__m256i *)(out + i), lerp8(a, b, w, _mm256_set1_epi32(0x00ffffff)));
    }
    vline(out + i, top + i, bottom + i, n-i, weight);
}
#endif

struct tap_plan;

#ifdef RB_SCALE_AVX2
struct tap_group {
    struct tap_quad {
        int base;
        uint8_t lanes[8];
        uint8_t weights[32];
    } quad[2];
    uint32_t mask[8];
};

struct tap_plan {
    int period, step;
    struct tap_group groups[];
};

/* Four pairs of horizontal taps fit in eight source pixels up to
 * 2:1, or sixteen up to 4:1. Prepare one shuffle for all rows. */
static struct tap_plan *prepare_taps(const rb_layout *l, rb_rect r)
{
    if (l->src_w <= l->dst.w || l->src_w > 4L * l->dst.w ||
        r.w < 8 || r.h < 32 || l->k != 1)
        return NULL;
    int window = l->src_w > 2L * l->dst.w ? 16 : 8;
    int n = r.w / 8;
    struct tap_plan *plan = malloc(sizeof(*plan) + sizeof(plan->groups[0]) * n);
    if (!plan)
        return NULL;
    /* In build_axis, a whole source-pixel advance leaves the same
     * fractional taps. Look for a short cycle that fits at least twice
     * before the last group. At 2560 to 1728 this is 27 groups of eight
     * outputs per 320 inputs, even with a clipped left edge. */
    plan->period = plan->step = 0;
    for (int k = 1; k <= 64 && 2 * k < n; k++) {
        long span = 8L * k * l->src_w;
        if (span % l->dst.w == 0) {
            plan->period = k;
            plan->step = span / l->dst.w;
            break;
        }
    }
    for (int i = 0; i < n; i++) {
        struct tap_group *g = plan->groups + i;
        for (int j = 0; j < 2; j++) {
            struct tap_quad *q = &g->quad[j];
            int x = r.x - l->dst.x + 8 * i + 4 * j;
            q->base = l->x0[x];
            if (q->base > l->src_w - window)
                q->base = l->src_w - window;
            if (l->x1[x + 3] - q->base >= window) {
                free(plan);
                return NULL;
            }
            for (int k = 0; k < 4; k++) {
                int a = l->x0[x + k], b = l->x1[x + k], w = l->xw[x + k];
                g->mask[4 * j + k] = w ? 0x00ffffff : 0xffffffff;
                /* 256 cannot fit in one byte. Average a with itself. */
                q->lanes[2 * k] = a - q->base;
                q->lanes[2 * k + 1] = (w ? b : a) - q->base;
                if (!w)
                    w = 128;
                for (int c = 0; c < 4; c++) {
                    q->weights[8 * k + 2 * c] = 256 - w;
                    q->weights[8 * k + 2 * c + 1] = w;
                }
            }
        }
    }
    return plan;
}

RB_SCALE_AVX2 static inline __m256i quad_pixels(const struct tap_quad *q, const uint32_t *row, bool wide)
{
    __m256i src = _mm256_loadu_si256((const __m256i *)(row + q->base));
    __m256i lanes = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)q->lanes));
    __m256i pairs = _mm256_permutevar8x32_epi32(src, lanes);
    if (wide) {
        /* Permute uses the low three bits of each index. Bit three
         * selects the other half, including for a pair spanning both. */
        __m256i next = _mm256_loadu_si256((const __m256i *)(row + q->base + 8));
        __m256i high = _mm256_permutevar8x32_epi32(next, lanes);
        pairs = _mm256_blendv_epi8(pairs, high, _mm256_cmpgt_epi32(lanes, _mm256_set1_epi32(7)));
    }
    const __m256i interleave = _mm256_setr_epi8(
        0, 4, 1, 5, 2, 6, 3, 7, 8, 12, 9, 13, 10, 14, 11, 15,
        0, 4, 1, 5, 2, 6, 3, 7, 8, 12, 9, 13, 10, 14, 11, 15);
    pairs = _mm256_shuffle_epi8(pairs, interleave);
    /* Bias channels by -128. The byte weights sum to 256, so the signed
     * multiply-add is in [-32768,32512] and never saturates. */
    pairs = _mm256_xor_si256(pairs, _mm256_set1_epi8(-128));
    __m256i weights = _mm256_loadu_si256((const __m256i *)q->weights);
    return _mm256_srli_epi16(_mm256_maddubs_epi16(weights, pairs), 8);
}

RB_SCALE_AVX2 static inline void reduce_eight(uint32_t *out, const uint32_t *row,
                                             const struct tap_group *g, bool wide)
{
    __m256i lo = quad_pixels(g->quad, row, wide);
    __m256i hi = quad_pixels(g->quad + 1, row, wide);
    __m256i px = _mm256_permute4x64_epi64(_mm256_packus_epi16(lo, hi), 0xd8);
    px = _mm256_xor_si256(px, _mm256_set1_epi8(-128));
    px = _mm256_and_si256(px, _mm256_loadu_si256((const __m256i *)g->mask));
    _mm256_storeu_si256((__m256i *)out, px);
}

RB_SCALE_AVX2 static void reduce_row(const rb_layout *l, uint32_t *restrict out,
                                     const uint32_t *row, rb_rect r, const struct tap_plan *plan)
{
    int i = 0;
    /* Keep the final group separate. Its source loads can be clamped
     * at the right edge. Keep the single-group loop free of inner branches. */
    const struct tap_group *groups = plan->groups;
    const uint32_t *p = row;
    int period = plan->period;
    if (l->src_w > 2L * l->dst.w) {
        for (; i + 8 <= r.w; i += 8)
            reduce_eight(out + i, row, groups + i / 8, true);
    } else {
        if (period == 1) {
            for (; i + 16 <= r.w; i += 8, p += plan->step)
                reduce_eight(out + i, p, groups, false);
        } else if (period) {
            for (; i + 8 * period + 8 <= r.w; p += plan->step) {
                for (int j = 0; j < period; j++, i += 8)
                    reduce_eight(out + i, p, groups + j, false);
            }
        }
        for (; i + 8 <= r.w; i += 8)
            reduce_eight(out + i, row, groups + i / 8, false);
    }
    for (; i < r.w; i++) {
        int x = r.x - l->dst.x + i;
        out[i] = lerp_px(row[l->x0[x]], row[l->x1[x]], l->xw[x]);
    }
}

RB_SCALE_AVX2 static inline __m256i pair_blend(__m256i a, __m256i b, __m256i w)
{
    /* The horizontal pass returns biased channel values in low bytes.
     * Truncate before the vertical multiply to match the scalar filter. */
    __m256i ab = _mm256_or_si256(a, _mm256_slli_epi16(b, 8));
    return _mm256_srli_epi16(_mm256_maddubs_epi16(w, ab), 8);
}

RB_SCALE_AVX2 static inline void store_blend(uint32_t *out, __m256i a, __m256i b)
{
    __m256i px = _mm256_permute4x64_epi64(_mm256_packus_epi16(a, b), 0xd8);
    px = _mm256_xor_si256(px, _mm256_set1_epi8(-128));
    _mm256_storeu_si256((__m256i *)out, _mm256_and_si256(px, _mm256_set1_epi32(0x00ffffff)));
}

/* Blend in registers, keeping the horizontal rounding of render_fit.
 * When the next output row shares the middle source row, use its
 * filtered pixels twice. Never cross the damage or worker boundary. */
RB_SCALE_AVX2 static void reduce_fit(const rb_layout *l, uint32_t *dst, int ds,
                                    const uint32_t *src, int ss, rb_rect r,
                                    const struct tap_plan *plan, bool wide)
{
    for (int y = r.y; y < r.y + r.h; y++) {
        int ry = y - l->dst.y;
        int a = l->y0[ry], b = l->y1[ry];
        unsigned wy = l->yw[ry];
        uint32_t *d = dst + (size_t)y * ds + r.x;
        const uint32_t *top = src + (size_t)a * ss;
        if (!wy || a == b) {
            reduce_row(l, d, top, r, plan);
            continue;
        }
        bool pair = y + 1 < r.y + r.h && l->y0[ry + 1] == b &&
                    l->yw[ry + 1] && l->y1[ry + 1] != b;
        const uint32_t *mid = src + (size_t)b * ss;
        const uint32_t *bot = pair ? src + (size_t)l->y1[ry + 1] * ss : NULL;
        unsigned next = pair ? l->yw[ry + 1] : 0;
        __m256i w = _mm256_set1_epi16((wy << 8) | (256 - wy));
        __m256i v = _mm256_set1_epi16((next << 8) | (256 - next));
        int i = 0;
        for (; i + 8 <= r.w; i += 8) {
            const struct tap_quad *q = plan->groups[i / 8].quad;
            __m256i m0 = quad_pixels(q, mid, wide);
            __m256i m1 = quad_pixels(q + 1, mid, wide);
            store_blend(d + i, pair_blend(quad_pixels(q, top, wide), m0, w),
                                pair_blend(quad_pixels(q + 1, top, wide), m1, w));
            if (pair)
                store_blend(d + ds + i, pair_blend(m0, quad_pixels(q, bot, wide), v),
                                         pair_blend(m1, quad_pixels(q + 1, bot, wide), v));
        }
        for (; i < r.w; i++) {
            int x = r.x - l->dst.x + i;
            int x0 = l->x0[x], x1 = l->x1[x];
            unsigned wx = l->xw[x];
            uint32_t m = lerp_px(mid[x0], mid[x1], wx);
            d[i] = lerp_px(lerp_px(top[x0], top[x1], wx), m, wy);
            if (pair)
                d[ds + i] = lerp_px(m, lerp_px(bot[x0], bot[x1], wx), next);
        }
        if (pair)
            y++;
    }
}
#endif

static inline void render_horizontal(const rb_layout *l, uint32_t *out, const uint32_t *row,
                                     rb_rect r, const struct tap_plan *plan)
{
#ifdef RB_SCALE_AVX2
    if (plan) {
        reduce_row(l, out, row, r, plan);
        return;
    }
    if (__builtin_cpu_supports("avx2")) {
        hline8(l, out, row, r);
        return;
    }
#else
    (void)plan;
#endif
    hline(l, out, row, r);
}

static void render_fit(const rb_layout *l, uint32_t *dst, int dst_stride, const uint32_t *src, int src_stride,
                       rb_rect r)
{
    struct tap_plan *plan = NULL;
    void (*vertical)(uint32_t *, const uint32_t *, const uint32_t *, int, uint32_t) = vline;
#ifdef RB_SCALE_AVX2
    if (__builtin_cpu_supports("avx2"))
        vertical = vline8;
#endif
    uint32_t *lines = malloc((size_t)r.w * 4 * 2);
    if (!lines)
        return;
#ifdef RB_SCALE_AVX2
    if (__builtin_cpu_supports("avx2"))
        plan = prepare_taps(l, r);
    /* Above 2:1 the filter usually sees distinct input rows. Keep
     * both horizontal results in registers for the vertical pass.
     * Smaller reductions retain their optional shared-row test. */
    bool wide = plan && l->src_w > 2L * l->dst.w;
    const char *paired = plan && !wide ? getenv("RB_PRESENT_PAIRED_ROWS") : NULL;
    if (wide || (paired && !strcmp(paired, "1"))) {
        reduce_fit(l, dst, dst_stride, src, src_stride, r, plan, wide);
        free(plan);
        free(lines);
        return;
    }
#endif
    uint32_t *line[2] = {lines, lines + r.w};
    int tag[2] = {-1, -1};
    for (int y = r.y; y < r.y + r.h; y++) {
        int ry = y - l->dst.y;
        int a = l->y0[ry], b = l->y1[ry];
        uint32_t wy = l->yw[ry];
        /* Keep line[0] = row a, line[1] = row b, reusing cached rows. */
        if (tag[0] != a) {
            if (tag[1] == a) {
                uint32_t *t = line[0];
                line[0] = line[1];
                line[1] = t;
                tag[1] = tag[0];
                tag[0] = a;
            } else {
                render_horizontal(l, line[0], src + (size_t)a * src_stride, r, plan);
                tag[0] = a;
            }
        }
        uint32_t *d = dst + (size_t)y * dst_stride + r.x;
        if (!wy || a == b) {
            memcpy(d, line[0], (size_t)r.w * 4);
            continue;
        }
        if (tag[1] != b) {
            render_horizontal(l, line[1], src + (size_t)b * src_stride, r, plan);
            tag[1] = b;
        }
        vertical(d, line[0], line[1], r.w, wy);
    }
    free(plan);
    free(lines);
}

void rb_layout_render(const rb_layout *l, uint32_t *dst, int dst_stride, const uint32_t *src, int src_stride,
                      rb_rect area)
{
    rb_rect r;
    if (!src || !rb_rect_intersect(area, l->dst, &r))
        return;
    if (l->mode == RB_SCALING_INTEGER ||
        (l->dst.w == (long)l->src_w * l->k && l->dst.h == (long)l->src_h * l->k))
        render_integer(l, dst, dst_stride, src, src_stride, r);
    else
        render_fit(l, dst, dst_stride, src, src_stride, r);
}

void rb_layout_screen_to_src(const rb_layout *l, int sx, int sy, int *gx, int *gy)
{
    *gx = rb_layout_axis_to_src(sx - l->dst.x, l->dst.w, l->src_w);
    *gy = rb_layout_axis_to_src(sy - l->dst.y, l->dst.h, l->src_h);
}

double rb_layout_ratio(const rb_layout *l)
{
    if (l->src_w <= 0)
        return 1.0;
    return (double)l->dst.w / l->src_w;
}

void rb_upscale_rect(uint32_t *dst, int dst_stride, int dst_w, int dst_h, const uint32_t *src, int src_stride,
                     rb_rect lr, int s)
{
    if (s < 1)
        s = 1;
    rb_rect pr = {lr.x * s, lr.y * s, lr.w * s, lr.h * s};
    if (!rb_rect_intersect(pr, (rb_rect){0, 0, dst_w, dst_h}, &pr))
        return;
    rb_layout layout = {.k = s, .dst = {0, 0, dst_w, dst_h}};
    render_integer(&layout, dst, dst_stride, src, src_stride, pr);
}
