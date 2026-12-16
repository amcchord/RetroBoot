/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Optional Windows wheel receiver. Until a helper polls, leave VMMouse,
 * PS/2 and USB input alone. Keep reversals in order even at a scroll limit.
 */
#include "qemu/osdep.h"
#include "qemu/timer.h"
#include "hw/isa/isa.h"
#include "hw/misc/rb_wheel.h"
#include "ui/input.h"

#define TYPE_RB_WHEEL "rb-wheel"
#define RB_WHEEL_PORT 0x5320
#define RB_WHEEL_ID 0x5752
#define RB_WHEEL_LEASE_MS 350

OBJECT_DECLARE_SIMPLE_TYPE(RBWheelState, RB_WHEEL)

struct RBWheelState {
    ISADevice parent_obj;
    MemoryRegion io;
    int64_t expires;
    int8_t steps[64];
    unsigned head;
    unsigned count;
};

static bool active(RBWheelState *s)
{
    if (qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) >= s->expires) {
        s->count = 0;
        return false;
    }
    return true;
}

bool rb_wheel_consume(InputBtnEvent *btn)
{
    RBWheelState *s;
    Object *obj;

    if (btn->button != INPUT_BUTTON_WHEEL_UP &&
        btn->button != INPUT_BUTTON_WHEEL_DOWN) {
        return false;
    }
    obj = object_resolve_path_type("", TYPE_RB_WHEEL, NULL);
    if (!obj) {
        return false;
    }
    s = RB_WHEEL(obj);
    if (!active(s) || !qemu_input_is_absolute(NULL)) {
        return false;
    }
    /* Drop overflow instead of sending a second stream to the native driver. */
    if (btn->down && s->count < ARRAY_SIZE(s->steps)) {
        unsigned tail = (s->head + s->count) % ARRAY_SIZE(s->steps);
        s->steps[tail] = btn->button == INPUT_BUTTON_WHEEL_DOWN ? 1 : -1;
        s->count++;
    }
    return true;
}

static uint64_t wheel_read(void *opaque, hwaddr addr, unsigned size)
{
    RBWheelState *s = opaque;
    int8_t step;

    if (addr == 0) {
        return RB_WHEEL_ID;
    }
    if (!active(s) || !s->count) {
        return 0;
    }
    step = s->steps[s->head];
    s->head = (s->head + 1) % ARRAY_SIZE(s->steps);
    s->count--;
    return (uint16_t)step;
}

static void wheel_write(void *opaque, hwaddr addr, uint64_t val, unsigned size)
{
    RBWheelState *s = opaque;

    if (addr == 0 && val == RB_WHEEL_ID) {
        active(s); /* Discard old input before renewing an expired lease. */
        s->expires = qemu_clock_get_ms(QEMU_CLOCK_VIRTUAL) + RB_WHEEL_LEASE_MS;
    }
}

static const MemoryRegionOps wheel_ops = {
    .read = wheel_read,
    .write = wheel_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 2, .max_access_size = 2 },
};

static void wheel_reset(DeviceState *dev)
{
    RBWheelState *s = RB_WHEEL(dev);

    s->expires = 0;
    s->count = 0;
}

static void wheel_realize(DeviceState *dev, Error **errp)
{
    RBWheelState *s = RB_WHEEL(dev);

    memory_region_init_io(&s->io, OBJECT(s), &wheel_ops, s, TYPE_RB_WHEEL, 4);
    isa_register_ioport(ISA_DEVICE(dev), &s->io, RB_WHEEL_PORT);
}

static void wheel_class_init(ObjectClass *klass, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);

    dc->realize = wheel_realize;
    dc->desc = "RetroBoot Windows mouse wheel";
    dc->hotpluggable = false;
    device_class_set_legacy_reset(dc, wheel_reset);
    set_bit(DEVICE_CATEGORY_INPUT, dc->categories);
}

static const TypeInfo wheel_info = {
    .name = TYPE_RB_WHEEL,
    .parent = TYPE_ISA_DEVICE,
    .instance_size = sizeof(RBWheelState),
    .class_init = wheel_class_init,
};

static void wheel_register_types(void)
{
    type_register_static(&wheel_info);
}

type_init(wheel_register_types)
