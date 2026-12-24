/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * RetroBoot x86 Display Resize I/O port device (rb-display).
 *
 * Exposes host display target dimensions and Voodoo2 3D active state on
 * ISA I/O ports 0x5310..0x531F so a lightweight Windows 9x guest helper
 * (RBDISP9X.EXE) can dynamically apply host-requested resolutions without
 * colliding with full-screen 3dfx Voodoo2 rendering.
 *
 * Copyright (c) 2026 RetroBoot contributors
 */

#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/core/qdev-properties.h"
#include "hw/display/voodoo2.h"
#include "hw/misc/rb_display.h"
#include "migration/vmstate.h"
#include "qemu/error-report.h"
#include "qemu/module.h"

#define RBDISP_REG_MAGIC      0x00
#define RBDISP_REG_SERIAL     0x02
#define RBDISP_REG_WIDTH      0x04
#define RBDISP_REG_HEIGHT     0x06
#define RBDISP_REG_ACK        0x08
#define RBDISP_REG_FLAGS      0x0a
#define RBDISP_REG_VGA_RETURNS 0x0c

#define RBDISP_FLAG_PENDING   0x0001u
#define RBDISP_FLAG_VOODOO2   0x0002u

#define RBDISP_DIM_MIN        64u
#define RBDISP_DIM_MAX        16384u

static void G_GNUC_PRINTF(2, 3) rbdisp_trace(RBDisplayState *s,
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
    info_report("retroboot-display: %s", msg);
}

static bool rbdisp_voodoo2_active(void)
{
    Object *v2;

    if (!object_class_by_name(TYPE_VOODOO2)) {
        return false;
    }
    v2 = object_resolve_path_type("", TYPE_VOODOO2, NULL);
    return v2 ? VOODOO2(v2)->passthrough_active : false;
}

/* A guest helper can be suspended throughout a fullscreen DOS session.
 * Report the most recent VGA handoff even if no size change was requested.
 * Keep rb-display usable with a standard VGA adapter and older boards. */
static uint16_t rbdisp_vga_returns(void)
{
    Object *card;
    const char *property = "x-rb-vga-returns";

    if (!object_class_by_name("ati-vga")) {
        return 0;
    }
    card = object_resolve_path_type("", "ati-vga", NULL);
    if (!card || !object_property_find(card, property)) {
        return 0;
    }
    return object_property_get_uint(card, property, NULL);
}

static uint16_t rbdisp_flags_word(const RBDisplayState *s)
{
    uint16_t f = 0;

    if (s->serial != s->ack_serial) {
        f |= RBDISP_FLAG_PENDING;
    }
    if (rbdisp_voodoo2_active()) {
        f |= RBDISP_FLAG_VOODOO2;
    }
    return f;
}

static uint16_t rbdisp_read_word(const RBDisplayState *s, hwaddr word_off)
{
    switch (word_off) {
    case RBDISP_REG_MAGIC:
        return RB_DISPLAY_MAGIC;
    case RBDISP_REG_SERIAL:
        return s->serial;
    case RBDISP_REG_WIDTH:
        return s->width;
    case RBDISP_REG_HEIGHT:
        return s->height;
    case RBDISP_REG_ACK:
        return s->ack_serial;
    case RBDISP_REG_FLAGS:
        return rbdisp_flags_word(s);
    case RBDISP_REG_VGA_RETURNS:
        return rbdisp_vga_returns();
    default:
        return 0;
    }
}

static uint8_t rbdisp_read_byte(const RBDisplayState *s, hwaddr addr)
{
    uint16_t w = rbdisp_read_word(s, addr & ~1u);

    return (addr & 1u) ? (uint8_t)(w >> 8) : (uint8_t)(w & 0xffu);
}

static uint64_t rbdisp_ioport_read(void *opaque, hwaddr addr, unsigned size)
{
    RBDisplayState *s = opaque;
    uint64_t val = 0;

    if (size == 2 && addr == RBDISP_REG_VGA_RETURNS) {
        return rbdisp_vga_returns();
    }
    for (unsigned i = 0; i < size; i++) {
        val |= (uint64_t)rbdisp_read_byte(s, addr + i) << (i * 8);
    }
    return val;
}

static void rbdisp_ioport_write(void *opaque, hwaddr addr, uint64_t val,
                                unsigned size)
{
    RBDisplayState *s = opaque;

    for (unsigned i = 0; i < size; i++) {
        hwaddr a = addr + i;
        uint8_t b = (uint8_t)((val >> (i * 8)) & 0xffu);

        if (a == RBDISP_REG_ACK) {
            s->ack_serial = (s->ack_serial & 0xff00u) | b;
        } else if (a == RBDISP_REG_ACK + 1) {
            s->ack_serial = (s->ack_serial & 0x00ffu) | ((uint16_t)b << 8);
        }
    }
    if (addr <= RBDISP_REG_ACK + 1 && addr + size > RBDISP_REG_ACK) {
        rbdisp_trace(s, "guest ack_serial=%u (serial=%u)",
                     s->ack_serial, s->serial);
    }
}

static const MemoryRegionOps rbdisp_io_ops = {
    .read = rbdisp_ioport_read,
    .write = rbdisp_ioport_write,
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

static char *rbdisp_resize_get(Object *obj, Error **errp)
{
    RBDisplayState *s = RB_DISPLAY(obj);

    return g_strdup_printf("%ux%u", s->width, s->height);
}

static void rbdisp_resize_set(Object *obj, const char *value, Error **errp)
{
    RBDisplayState *s = RB_DISPLAY(obj);
    unsigned long w = 0;
    unsigned long h = 0;
    char *end = NULL;

    if (!value || !g_ascii_isdigit(value[0])) {
        error_setg(errp, "host-resize-request must be WxH");
        return;
    }
    w = strtoul(value, &end, 10);
    if (!end || (*end != 'x' && *end != 'X') || !g_ascii_isdigit(end[1])) {
        error_setg(errp, "host-resize-request must be WxH");
        return;
    }
    h = strtoul(end + 1, &end, 10);
    if (!end || *end != '\0' || w < RBDISP_DIM_MIN || w > RBDISP_DIM_MAX ||
        h < RBDISP_DIM_MIN || h > RBDISP_DIM_MAX) {
        error_setg(errp, "host-resize-request out of range (%ux%u..%ux%u)",
                   RBDISP_DIM_MIN, RBDISP_DIM_MIN,
                   RBDISP_DIM_MAX, RBDISP_DIM_MAX);
        return;
    }

    s->width = (uint16_t)w;
    s->height = (uint16_t)h;
    s->serial++;
    if (s->serial == 0) {
        s->serial = 1;
    }
    rbdisp_trace(s, "host-resize-request %ux%u -> serial=%u",
                 s->width, s->height, s->serial);
}

static void rbdisp_reset(DeviceState *dev)
{
    RBDisplayState *s = RB_DISPLAY(dev);

    /* Preserve host-requested size/serial across guest soft reboots; clear
     * ack_serial so the guest helper re-validates the mode on restart. */
    s->ack_serial = 0;
}

static void rbdisp_realize(DeviceState *dev, Error **errp)
{
    RBDisplayState *s = RB_DISPLAY(dev);
    ISADevice *isa = ISA_DEVICE(dev);

    s->ack_serial = 0;
    s->serial = (s->width > 0 && s->height > 0) ? 1 : 0;

    memory_region_init_io(&s->io, OBJECT(s), &rbdisp_io_ops, s, "rb-display",
                          RB_DISPLAY_IO_LEN);
    isa_register_ioport(isa, &s->io, s->iobase);
}

static const VMStateDescription vmstate_rb_display = {
    .name = "rb-display",
    .version_id = 1,
    .minimum_version_id = 1,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT16(width, RBDisplayState),
        VMSTATE_UINT16(height, RBDisplayState),
        VMSTATE_UINT16(serial, RBDisplayState),
        VMSTATE_UINT16(ack_serial, RBDisplayState),
        VMSTATE_END_OF_LIST()
    }
};

static const Property rbdisp_properties[] = {
    DEFINE_PROP_UINT32("iobase", RBDisplayState, iobase,
                       RB_DISPLAY_DEFAULT_BASE),
    DEFINE_PROP_UINT16("width", RBDisplayState, width, 0),
    DEFINE_PROP_UINT16("height", RBDisplayState, height, 0),
    DEFINE_PROP_BOOL("trace", RBDisplayState, trace, false),
};

static void rbdisp_class_init(ObjectClass *klass, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);

    dc->realize = rbdisp_realize;
    device_class_set_legacy_reset(dc, rbdisp_reset);
    dc->vmsd = &vmstate_rb_display;
    dc->desc = "RetroBoot x86 Dynamic Display Resize Device";
    set_bit(DEVICE_CATEGORY_DISPLAY, dc->categories);
    device_class_set_props(dc, rbdisp_properties);
    object_class_property_add_str(klass, "host-resize-request",
                                  rbdisp_resize_get, rbdisp_resize_set);
}

static const TypeInfo rb_display_info = {
    .name = TYPE_RB_DISPLAY,
    .parent = TYPE_ISA_DEVICE,
    .instance_size = sizeof(RBDisplayState),
    .class_init = rbdisp_class_init,
};

static void rb_display_register_types(void)
{
    type_register_static(&rb_display_info);
}

type_init(rb_display_register_types)
