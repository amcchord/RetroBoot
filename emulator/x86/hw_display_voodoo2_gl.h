/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot 3dfx Voodoo 2 EGL / OpenGL 3.3 Core / GLES 3.0 backend interface.
 *
 * Copyright (c) 2026 RetroBoot contributors
 */
#ifndef HW_DISPLAY_VOODOO2_GL_H
#define HW_DISPLAY_VOODOO2_GL_H

#include "hw/display/voodoo2.h"

Voodoo2GL *voodoo2_gl_create(Voodoo2State *s);
void voodoo2_gl_destroy(Voodoo2GL *gl);
void voodoo2_gl_reset(Voodoo2GL *gl);
bool voodoo2_gl_active(Voodoo2GL *gl);

void voodoo2_gl_configure(Voodoo2GL *gl, uint16_t w, uint16_t h);
bool voodoo2_gl_draw_tri(Voodoo2GL *gl, const Voodoo2DrawState *st,
                         const Voodoo2Vertex v[3], const Voodoo2TMU tmu[2]);
void voodoo2_gl_fastfill(Voodoo2GL *gl, const Voodoo2DrawState *st);
void voodoo2_gl_swap(Voodoo2GL *gl, uint16_t w, uint16_t h);
void voodoo2_gl_lfb_upload(Voodoo2GL *gl, const Voodoo2DrawState *st,
                           uint32_t buf_idx, const uint32_t *rgba_fb,
                           uint16_t w, uint16_t h);
bool voodoo2_gl_read_front(Voodoo2GL *gl, uint32_t *dst_xrgb,
                           uint16_t w, uint16_t h, QEMUBH *notify,
                           QemuEvent *done);
void voodoo2_gl_invalidate_tex(Voodoo2GL *gl, int tmu_idx);
char *voodoo2_gl_format_stats(Voodoo2State *s);

#endif /* HW_DISPLAY_VOODOO2_GL_H */
