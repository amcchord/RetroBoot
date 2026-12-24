#include "frame_scale.h"

#include <pthread.h>
#include <stdlib.h>
#include <unistd.h>

struct rb_frame_scale {
    pthread_t thread;
    pthread_mutex_t lock;
    pthread_cond_t wake;
    const rb_layout *layout;
    uint32_t *dst;
    const uint32_t *src;
    int dst_stride, src_stride;
    rb_rect area;
    bool stop;
};

/* Cache a failed start so a busy machine never retries thread creation
 * on every frame. The pointer is a sentinel and is never scheduled. */
static struct rb_frame_scale unavailable;

static void *render_rows(void *data)
{
    struct rb_frame_scale *w = data;
    pthread_mutex_lock(&w->lock);
    for (;;) {
        while (!w->layout && !w->stop)
            pthread_cond_wait(&w->wake, &w->lock);
        if (w->stop)
            break;
        rb_layout_render(w->layout, w->dst, w->dst_stride, w->src, w->src_stride, w->area);
        w->layout = NULL;
        w->src = w->dst = NULL;
        pthread_cond_signal(&w->wake);
    }
    pthread_mutex_unlock(&w->lock);
    return NULL;
}

static struct rb_frame_scale *start_worker(void)
{
    if (sysconf(_SC_NPROCESSORS_ONLN) < 4)
        return NULL;
    struct rb_frame_scale *w = calloc(1, sizeof(*w));
    if (!w)
        return NULL;
    if (pthread_mutex_init(&w->lock, NULL))
        goto fail;
    if (pthread_cond_init(&w->wake, NULL))
        goto destroy_lock;
    if (!pthread_create(&w->thread, NULL, render_rows, w))
        return w;
    pthread_cond_destroy(&w->wake);
destroy_lock:
    pthread_mutex_destroy(&w->lock);
fail:
    free(w);
    return NULL;
}

void rb_frame_scale_free(struct rb_frame_scale *w)
{
    if (!w || w == &unavailable)
        return;
    pthread_mutex_lock(&w->lock);
    w->stop = true;
    pthread_cond_signal(&w->wake);
    pthread_mutex_unlock(&w->lock);
    pthread_join(w->thread, NULL);
    pthread_cond_destroy(&w->wake);
    pthread_mutex_destroy(&w->lock);
    free(w);
}

void rb_frame_render(struct rb_frame_scale **worker, const rb_layout *layout,
                     uint32_t *dst, int dst_stride, const uint32_t *src, int src_stride,
                     rb_rect damage)
{
    rb_rect r;
    if (!rb_rect_intersect(damage, layout->dst, &r))
        return;
    /* A portrait game can touch several million source pixels while
     * covering only 608 x 1080 on the display. Above 2:1 the wider
     * filter loads two vectors for each group of output pixels. */
    bool wide = layout->src_w > (int64_t)layout->dst.w * 2;
    int minimum = wide ? 512 * 1024 : 1024 * 1024;
    bool large = layout->src_w > layout->dst.w && (int64_t)r.w * r.h >= minimum;
    if (large && !*worker) {
        *worker = start_worker();
        if (!*worker)
            *worker = &unavailable;
    }
    if (!large || *worker == &unavailable) {
        rb_layout_render(layout, dst, dst_stride, src, src_stride, r);
        return;
    }
    /* Filters read across the boundary but only write their own rows. */
    struct rb_frame_scale *w = *worker;
    rb_rect lower = r;
    r.h /= 2;
    lower.y += r.h;
    lower.h -= r.h;
    pthread_mutex_lock(&w->lock);
    w->dst = dst;
    w->dst_stride = dst_stride;
    w->src = src;
    w->src_stride = src_stride;
    w->area = lower;
    w->layout = layout;
    pthread_cond_signal(&w->wake);
    pthread_mutex_unlock(&w->lock);

    rb_layout_render(layout, dst, dst_stride, src, src_stride, r);
    pthread_mutex_lock(&w->lock);
    while (w->layout)
        pthread_cond_wait(&w->wake, &w->lock);
    pthread_mutex_unlock(&w->lock);
}
