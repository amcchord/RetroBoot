/* Shared presenter CPU scaling only. No emulation, scanout or frame-rate cap.
 * From presenter/:
 * cc -O2 -std=gnu11 -Isrc tools/scale_bench.c src/scale.c src/region.c -o scale-bench
 */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#include "scale.h"

static double now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static int compare(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static void measure(int w, int h, int sw, int sh, enum rb_scaling mode, bool panel)
{
    rb_layout layout = {0};
    if (rb_layout_compute(&layout, sw, sh, w, h, mode) != 0)
        exit(1);
    size_t npixels = (size_t)sw * sh;
    uint32_t *in = malloc((size_t)w * h * sizeof *in), *out = calloc(npixels, sizeof *out);
    if (!in || !out)
        exit(1);
    for (int i = 0; i < w * h; i++)
        in[i] = (uint32_t)i * 2654435761u;
    rb_rect area = panel ? (rb_rect){0, 0, w, h} : layout.dst;
    enum { N = 7, FRAMES = 12 };
    double times[N];
    for (int run = -1; run < N; run++) {
        double start = now();
        for (int i = 0; i < FRAMES; i++) {
            if (panel)
                rb_upscale_rect(out, sw, sw, sh, in, w, area, layout.k);
            else
                rb_layout_render(&layout, out, sw, in, w, area);
        }
        if (run >= 0)
            times[run] = (now() - start) * 1000 / FRAMES;
    }
    qsort(times, N, sizeof *times, compare);
    uint32_t hash = 2166136261u;
    for (size_t i = 0; i < npixels; i++)
        hash = (hash ^ out[i]) * 16777619u;
    printf("%-7s %4dx%-4d -> %4dx%-4d   %6.3f ms/frame   %08x\n",
           panel ? "panel" : mode == RB_SCALING_FIT ? "fit" : "integer",
           w, h, sw, sh, times[N / 2], hash);
    rb_layout_free(&layout);
    free(in);
    free(out);
}

int main(void)
{
    measure(1280, 800, 1280, 800, RB_SCALING_INTEGER, false);
    measure(640, 480, 1920, 1080, RB_SCALING_INTEGER, false);
    measure(512, 342, 1920, 1080, RB_SCALING_INTEGER, false);
    measure(800, 600, 2560, 1920, RB_SCALING_INTEGER, false);
    measure(640, 480, 3840, 2160, RB_SCALING_INTEGER, false);
    measure(640, 480, 1920, 1080, RB_SCALING_FIT, false);
    measure(1024, 768, 1920, 1080, RB_SCALING_FIT, false);
    measure(1920, 1080, 1280, 800, RB_SCALING_FIT, false);
    measure(1600, 1200, 1920, 1080, RB_SCALING_FIT, false);
    measure(2048, 1536, 1920, 1080, RB_SCALING_FIT, false);
    measure(2160, 1350, 1920, 1080, RB_SCALING_FIT, false);
    measure(2560, 1440, 1920, 1080, RB_SCALING_FIT, false);
    measure(2560, 1600, 1920, 1080, RB_SCALING_FIT, false);
    measure(1440, 2560, 1920, 1080, RB_SCALING_FIT, false);
    measure(2160, 3840, 1920, 1080, RB_SCALING_FIT, false);
    measure(960, 540, 1920, 1080, RB_SCALING_INTEGER, true);
    measure(960, 540, 3840, 2160, RB_SCALING_INTEGER, true);
    return 0;
}
