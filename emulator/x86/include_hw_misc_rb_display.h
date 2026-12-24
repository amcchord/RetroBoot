/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot x86 Display Resize I/O port device (rb-display).
 *
 * Copyright (c) 2026 RetroBoot contributors
 */
#ifndef HW_MISC_RB_DISPLAY_H
#define HW_MISC_RB_DISPLAY_H

#include "hw/isa/isa.h"
#include "qemu/timer.h"
#include "qom/object.h"

#define TYPE_RB_DISPLAY "rb-display"
OBJECT_DECLARE_SIMPLE_TYPE(RBDisplayState, RB_DISPLAY)

#define RB_DISPLAY_MAGIC        0x5242 /* "RB" */
#define RB_DISPLAY_DEFAULT_BASE 0x5310
#define RB_DISPLAY_IO_LEN       16

typedef struct RBDisplayState {
    ISADevice parent_obj;

    MemoryRegion io;
    uint32_t iobase;
    uint16_t width;
    uint16_t height;
    uint16_t serial;
    uint16_t ack_serial;
    QEMUTimer *mouse_timer;
    int tablet_id, mouse_id;
    bool game_mouse;
    bool trace;
} RBDisplayState;

#endif /* HW_MISC_RB_DISPLAY_H */
