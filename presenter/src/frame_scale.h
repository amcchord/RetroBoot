#pragma once

#include "scale.h"

/* Only for a retained frame slot. The render is synchronous and neither
 * the layout nor the two pixel buffers are retained after it returns. */
struct rb_frame_scale;
void rb_frame_render(struct rb_frame_scale **worker, const rb_layout *layout,
                     uint32_t *dst, int dst_stride, const uint32_t *src, int src_stride,
                     rb_rect damage);
void rb_frame_scale_free(struct rb_frame_scale *worker);
