/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot x86 Battery I/O port device (rb-battery).
 *
 * Connects to hostd's /run/retroboot/power.sock JSON bridge (same protocol as
 * hostd/retroboot/battery.py) and exposes host AC/battery status via I/O ports
 * 0x5300..0x530F for quiet SeaBIOS APM 1.2 (INT 15h AH=53h) and the
 * acpi-rb-battery.aml SSDT (AC0/ACPI0003 and BAT0/PNP0C0A + GPE _E00).
 *
 * Copyright (c) 2026 RetroBoot contributors
 */

#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/core/qdev-properties.h"
#include "hw/core/qdev-properties-system.h"
#include "hw/acpi/acpi.h"
#include "hw/acpi/acpi_dev_interface.h"
#include "hw/misc/rb_battery.h"
#include "migration/vmstate.h"
#include "qemu/cutils.h"
#include "qemu/error-report.h"
#include "qemu/module.h"
#include "qobject/qbool.h"
#include "qobject/qdict.h"
#include "qobject/qjson.h"
#include "qobject/qnum.h"
#include "system/runstate.h"

#define RBAT_BRIDGE_VERSION 1
#define RBAT_RX_LINE_MAX    4096
#define RBAT_FULL_CAP_MWH   44000
#define RBAT_DEFAULT_MV     11400
#define RBAT_DEFAULT_DISCHG_MW 10000
#define RBAT_DEFAULT_CHG_MW    22000

#define RBAT_FLAG_PRESENT   0x01
#define RBAT_FLAG_AC        0x02
#define RBAT_FLAG_CHARGING  0x04
#define RBAT_FLAG_DISCHG    0x08
#define RBAT_FLAG_CRITICAL  0x10
#define RBAT_FLAG_LOW       0x20
#define RBAT_FLAG_BRIDGE    0x80

static void G_GNUC_PRINTF(2, 3) rbat_trace(RBBatteryState *s,
                                            const char *fmt, ...)
{
    va_list ap;
    g_autofree char *msg = NULL;

    if (!s->trace) {
        return;
    }
    va_start(ap, fmt);
    msg = g_strdup_vprintf(fmt, ap);
    va_end(ap);
    info_report("retroboot-battery: %s", msg);
}

static void rbat_defaults(RBBatteryState *s)
{
    s->bat_present = false;
    s->bat_ac = true;
    s->bat_charging = false;
    s->bat_percent = 100;
    s->seq = 0;
    s->event_flags = 0;
    s->rem_cap_mwh = 0;
    s->full_cap_mwh = 0;
    s->rate_mw = 0;
    s->voltage_mv = RBAT_DEFAULT_MV;
    s->tte_min = 0xffff;
}

static uint8_t rbat_flags_byte(const RBBatteryState *s)
{
    uint8_t f = 0;

    if (s->bat_present) {
        f |= RBAT_FLAG_PRESENT;
        if (!s->bat_ac) {
            f |= RBAT_FLAG_DISCHG;
            if (s->bat_percent <= 5) {
                f |= RBAT_FLAG_CRITICAL;
            }
            if (s->bat_percent <= 15) {
                f |= RBAT_FLAG_LOW;
            }
        }
    }
    if (s->bat_ac) {
        f |= RBAT_FLAG_AC;
    }
    if (s->bat_charging) {
        f |= RBAT_FLAG_CHARGING;
    }
    if (s->bridge_open) {
        f |= RBAT_FLAG_BRIDGE;
    }
    return f;
}

static void rbat_send_sci(RBBatteryState *s)
{
    Object *acpi = object_resolve_path_type("", TYPE_ACPI_DEVICE_IF, NULL);

    if (!acpi || s->gpe_bit >= 8) {
        return;
    }
    acpi_send_event(DEVICE(acpi), (AcpiEventStatusBits)(1u << s->gpe_bit));
    s->sci_events++;
}

static int64_t rbat_qdict_num(QDict *d, const char *key, int64_t dflt)
{
    QNum *n = qobject_to(QNum, qdict_get(d, key));
    double v;
    int64_t i;

    if (!n) {
        return dflt;
    }
    if (qnum_get_try_int(n, &i)) {
        return i;
    }
    v = qnum_get_double(n);
    return (int64_t)(v + (v < 0 ? -0.5 : 0.5));
}

static bool rbat_qdict_flag(QDict *d, const char *key, bool dflt)
{
    QBool *b = qobject_to(QBool, qdict_get(d, key));

    return b ? qbool_get_bool(b) : dflt;
}

static void rbat_bridge_send(RBBatteryState *s, const char *line)
{
    if (!s->bridge_open) {
        return;
    }
    qemu_chr_fe_write(&s->chr, (const uint8_t *)line, strlen(line));
}

static void rbat_handle_battery(RBBatteryState *s, QDict *d)
{
    bool present = rbat_qdict_flag(d, "present", false);
    bool ac = rbat_qdict_flag(d, "ac", true);
    bool charging = ac && present && rbat_qdict_flag(d, "charging", false);
    int64_t pct = rbat_qdict_num(d, "percent", -1);
    int64_t tte = rbat_qdict_num(d, "time_to_empty_min", -1);
    int64_t ttf = rbat_qdict_num(d, "time_to_full_min", -1);
    int64_t mv = rbat_qdict_num(d, "voltage_mv", -1);

    uint16_t rem = 0;
    uint16_t full = 0;
    uint16_t rate = 0;
    uint16_t volt = RBAT_DEFAULT_MV;
    uint16_t tte_out = 0xffff;
    uint8_t pct_u8 = 0xff;
    bool changed;

    if (pct < 0 || pct > 100) {
        present = false;
        charging = false;
    }
    if (present) {
        pct_u8 = (uint8_t)pct;
        full = RBAT_FULL_CAP_MWH;
        rem = (uint16_t)(((uint32_t)pct_u8 * full + 50) / 100);
        if (mv >= 6000 && mv <= 20000) {
            volt = (uint16_t)mv;
        }
        if (!ac) {
            if (tte > 0) {
                uint32_t r = ((uint32_t)rem * 60u) / (uint32_t)tte;
                rate = (uint16_t)CLAMP(r, 1u, 65000u);
                tte_out = (uint16_t)MIN(tte, 65534);
            } else {
                rate = RBAT_DEFAULT_DISCHG_MW;
                tte_out = (uint16_t)MIN(((uint32_t)rem * 60u) / rate, 65534u);
            }
        } else if (charging) {
            if (ttf > 0 && full > rem) {
                uint32_t r = ((uint32_t)(full - rem) * 60u) / (uint32_t)ttf;
                rate = (uint16_t)CLAMP(r, 1u, 65000u);
            } else {
                rate = RBAT_DEFAULT_CHG_MW;
            }
        }
    }

    changed = (present != s->bat_present) || (ac != s->bat_ac) ||
              (charging != s->bat_charging) || (pct_u8 != s->bat_percent) ||
              (rem != s->rem_cap_mwh) || (rate != s->rate_mw);

    s->bat_present = present;
    s->bat_ac = ac;
    s->bat_charging = charging;
    s->bat_percent = pct_u8;
    s->rem_cap_mwh = rem;
    s->full_cap_mwh = full;
    s->rate_mw = rate;
    s->voltage_mv = volt;
    s->tte_min = tte_out;
    s->bat_updates++;

    rbat_trace(s, "battery: present=%d ac=%d charging=%d pct=%u rem=%u/%u mWh "
               "rate=%u mW %u mV tte=%u%s",
               present, ac, charging, pct_u8, rem, full, rate, volt, tte_out,
               changed ? " (changed)" : "");

    if (changed) {
        s->seq++;
        s->event_flags |= 0x01;
        rbat_send_sci(s);
    }
}

static void rbat_bridge_message(RBBatteryState *s, const char *line)
{
    Error *err = NULL;
    QObject *obj = qobject_from_json(line, &err);
    QDict *d = qobject_to(QDict, obj);
    const char *type;

    if (!d) {
        rbat_trace(s, "bridge: malformed message ignored");
        error_free(err);
        qobject_unref(obj);
        return;
    }
    type = qdict_get_try_str(d, "type");
    if (type && !strcmp(type, "battery")) {
        rbat_handle_battery(s, d);
    } else if (type && !strcmp(type, "wake")) {
        rbat_trace(s, "bridge: host wake request");
        qemu_system_wakeup_request(QEMU_WAKEUP_REASON_OTHER, NULL);
    } else if (type && !strcmp(type, "hello")) {
        rbat_trace(s, "bridge: host hello version %" PRId64,
                   qdict_get_try_int(d, "version", 0));
    }
    qobject_unref(obj);
}

static int rbat_bridge_can_read(void *opaque)
{
    return 4096;
}

static void rbat_bridge_read(void *opaque, const uint8_t *buf, int size)
{
    RBBatteryState *s = opaque;

    for (int i = 0; i < size; i++) {
        if (buf[i] != '\n') {
            if (s->rx_discard) {
                continue;
            }
            if (s->rxline->len >= RBAT_RX_LINE_MAX) {
                rbat_trace(s, "bridge: oversized message discarded");
                s->rx_discard = true;
                g_string_truncate(s->rxline, 0);
                continue;
            }
            g_string_append_c(s->rxline, buf[i]);
            continue;
        }
        if (!s->rx_discard && s->rxline->len) {
            rbat_bridge_message(s, s->rxline->str);
        }
        s->rx_discard = false;
        g_string_truncate(s->rxline, 0);
    }
}

static void rbat_bridge_event(void *opaque, QEMUChrEvent event)
{
    RBBatteryState *s = opaque;

    switch (event) {
    case CHR_EVENT_OPENED:
        s->bridge_open = true;
        g_string_truncate(s->rxline, 0);
        s->rx_discard = false;
        rbat_trace(s, "bridge connected");
        rbat_bridge_send(s,
            "{\"type\":\"hello\",\"version\":"
            G_STRINGIFY(RBAT_BRIDGE_VERSION)
            ",\"battery\":true,\"backlight\":false}\n");
        break;
    case CHR_EVENT_CLOSED:
        s->bridge_open = false;
        g_string_truncate(s->rxline, 0);
        s->rx_discard = false;
        rbat_trace(s, "bridge disconnected");
        break;
    default:
        break;
    }
}

static uint8_t rbat_read_reg8(RBBatteryState *s, hwaddr addr)
{
    switch (addr) {
    case 0x00:
        return RB_BATTERY_MAGIC;
    case 0x01:
        return rbat_flags_byte(s);
    case 0x02:
        return s->bat_present ? s->bat_percent : 0xff;
    case 0x03:
        return s->seq;
    case 0x04:
        return s->rem_cap_mwh & 0xff;
    case 0x05:
        return s->rem_cap_mwh >> 8;
    case 0x06:
        return s->full_cap_mwh & 0xff;
    case 0x07:
        return s->full_cap_mwh >> 8;
    case 0x08:
        return s->rate_mw & 0xff;
    case 0x09:
        return s->rate_mw >> 8;
    case 0x0a:
        return s->voltage_mv & 0xff;
    case 0x0b:
        return s->voltage_mv >> 8;
    case 0x0c:
        return s->tte_min & 0xff;
    case 0x0d:
        return s->tte_min >> 8;
    case 0x0e:
        return 0;
    case 0x0f: {
        uint8_t ev = s->event_flags;
        s->event_flags &= ~0x01u;
        return ev;
    }
    default:
        return 0xff;
    }
}

static uint64_t rbat_ioport_read(void *opaque, hwaddr addr, unsigned size)
{
    RBBatteryState *s = opaque;
    uint64_t val = 0;

    for (unsigned i = 0; i < size; i++) {
        val |= (uint64_t)rbat_read_reg8(s, addr + i) << (i * 8);
    }
    return val;
}

static void rbat_ioport_write(void *opaque, hwaddr addr, uint64_t val,
                              unsigned size)
{
    RBBatteryState *s = opaque;

    if (addr == 0x0e) {
        if (val & 0x01) {
            s->event_flags &= ~0x01u;
        }
        if (val & 0x02) {
            rbat_bridge_send(s, "{\"type\":\"sleep\",\"reason\":\"apm\"}\n");
        }
        if (val & 0x04) {
            rbat_trace(s, "guest APM poweroff requested");
            qemu_system_shutdown_request(SHUTDOWN_CAUSE_GUEST_SHUTDOWN);
        }
    }
}

static const MemoryRegionOps rbat_io_ops = {
    .read = rbat_ioport_read,
    .write = rbat_ioport_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = {
        .min_access_size = 1,
        .max_access_size = 4,
    },
    .impl = {
        .min_access_size = 1,
        .max_access_size = 4,
    },
};

static char *rbat_status_get(Object *obj, Error **errp)
{
    RBBatteryState *s = RB_BATTERY(obj);

    return g_strdup_printf(
        "present=%d ac=%d charging=%d percent=%u rem_mwh=%u full_mwh=%u "
        "rate_mw=%u voltage_mv=%u tte_min=%u updates=%" PRIu64
        " sci=%" PRIu64 " bridge=%d",
        s->bat_present, s->bat_ac, s->bat_charging, s->bat_percent,
        s->rem_cap_mwh, s->full_cap_mwh, s->rate_mw, s->voltage_mv,
        s->tte_min, s->bat_updates, s->sci_events, s->bridge_open);
}

static void rbat_reset(DeviceState *dev)
{
    RBBatteryState *s = RB_BATTERY(dev);

    /* Preserve host-reported battery state across guest soft reboots; clear
     * only transient event flags so SeaBIOS/ACPI starts clean. */
    s->event_flags = 0;
}

static void rbat_realize(DeviceState *dev, Error **errp)
{
    RBBatteryState *s = RB_BATTERY(dev);
    ISADevice *isa = ISA_DEVICE(dev);

    rbat_defaults(s);
    s->rxline = g_string_sized_new(256);

    memory_region_init_io(&s->io, OBJECT(s), &rbat_io_ops, s, "rb-battery",
                          RB_BATTERY_IO_LEN);
    isa_register_ioport(isa, &s->io, s->iobase);

    if (qemu_chr_fe_backend_connected(&s->chr)) {
        qemu_chr_fe_set_handlers(&s->chr, rbat_bridge_can_read,
                                 rbat_bridge_read, rbat_bridge_event,
                                 NULL, s, NULL, true);
    }
}

static void rbat_unrealize(DeviceState *dev)
{
    RBBatteryState *s = RB_BATTERY(dev);

    qemu_chr_fe_deinit(&s->chr, false);
    if (s->rxline) {
        g_string_free(s->rxline, true);
        s->rxline = NULL;
    }
}

static const VMStateDescription vmstate_rb_battery = {
    .name = "rb-battery",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_BOOL(bat_present, RBBatteryState),
        VMSTATE_BOOL(bat_ac, RBBatteryState),
        VMSTATE_BOOL(bat_charging, RBBatteryState),
        VMSTATE_UINT8(bat_percent, RBBatteryState),
        VMSTATE_UINT8(seq, RBBatteryState),
        VMSTATE_UINT8(event_flags, RBBatteryState),
        VMSTATE_UINT16(rem_cap_mwh, RBBatteryState),
        VMSTATE_UINT16(full_cap_mwh, RBBatteryState),
        VMSTATE_UINT16(rate_mw, RBBatteryState),
        VMSTATE_UINT16(voltage_mv, RBBatteryState),
        VMSTATE_UINT16(tte_min, RBBatteryState),
        VMSTATE_END_OF_LIST()
    }
};

static const Property rbat_properties[] = {
    DEFINE_PROP_UINT32("iobase", RBBatteryState, iobase, RB_BATTERY_DEFAULT_BASE),
    DEFINE_PROP_UINT8("gpe-bit", RBBatteryState, gpe_bit, 0),
    DEFINE_PROP_CHR("chardev", RBBatteryState, chr),
    DEFINE_PROP_BOOL("trace", RBBatteryState, trace, false),
};

static void rbat_class_init(ObjectClass *klass, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);

    dc->realize = rbat_realize;
    dc->unrealize = rbat_unrealize;
    device_class_set_legacy_reset(dc, rbat_reset);
    dc->vmsd = &vmstate_rb_battery;
    dc->desc = "RetroBoot x86 Host Battery Bridge";
    set_bit(DEVICE_CATEGORY_MISC, dc->categories);
    device_class_set_props(dc, rbat_properties);
    object_class_property_add_str(klass, "battery-status", rbat_status_get,
                                  NULL);
}

static const TypeInfo rb_battery_info = {
    .name = TYPE_RB_BATTERY,
    .parent = TYPE_ISA_DEVICE,
    .instance_size = sizeof(RBBatteryState),
    .class_init = rbat_class_init,
};

static void rb_battery_register_types(void)
{
    type_register_static(&rb_battery_info);
}

type_init(rb_battery_register_types)
