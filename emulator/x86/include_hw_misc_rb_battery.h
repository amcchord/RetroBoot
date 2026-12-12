/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot x86 Battery I/O port device (rb-battery).
 *
 * Copyright (c) 2026 RetroBoot contributors
 */
#ifndef HW_MISC_RB_BATTERY_H
#define HW_MISC_RB_BATTERY_H

#include "hw/isa/isa.h"
#include "chardev/char-fe.h"
#include "qom/object.h"

#define TYPE_RB_BATTERY "rb-battery"
OBJECT_DECLARE_SIMPLE_TYPE(RBBatteryState, RB_BATTERY)

#define RB_BATTERY_MAGIC         0x52
#define RB_BATTERY_DEFAULT_BASE  0x5300
#define RB_BATTERY_IO_LEN        16

typedef struct RBBatteryState {
    ISADevice parent_obj;

    MemoryRegion io;
    uint32_t iobase;
    uint8_t gpe_bit;
    bool trace;

    CharFrontend chr;
    bool bridge_open;
    GString *rxline;
    bool rx_discard;

    bool bat_present;
    bool bat_ac;
    bool bat_charging;
    uint8_t bat_percent;
    uint8_t seq;
    uint8_t event_flags;
    uint16_t rem_cap_mwh;
    uint16_t full_cap_mwh;
    uint16_t rate_mw;
    uint16_t voltage_mv;
    uint16_t tte_min;
    uint64_t bat_updates;
    uint64_t sci_events;
} RBBatteryState;

#endif /* HW_MISC_RB_BATTERY_H */
