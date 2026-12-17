# Drawing tablet pressure for Mac OS 9

[Issue 30](https://github.com/amcchord/RetroBoot/issues/30) asks for pressure in classic drawing software. [Setup and fallback](../manual/05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9) describe the experimental option.

## Prototype and rights

The [contributor's prototype at bbcf822](https://github.com/ro1net/Tablet4RetroBoot/tree/bbcf8224b8fc937b2ecd9410a7a71d521d2dc768) uses a headless OpenTabletDriver output plugin, a separate socket and a patched QEMU PenPartner. Its README reports Wacom Tablet Driver 4.5.0 on Mac OS 9. The repository tree, plugin source and project files and emulator patch contained no identifiable license grant. Obtain explicit permission covering modification and redistribution before importing those files or the compiled plugin. See [GitHub's licensing guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).

[OpenTabletDriver](https://github.com/OpenTabletDriver/OpenTabletDriver) lists LGPL-3.0 for its own project. That does not establish rights to the separate plugin or the Mac driver. No redistribution permission for Wacom's 4.5.0 driver was established. Obtain it separately from Wacom before packaging the driver. No third-party plugin, driver, configuration, executable or log from the prototype is included or required on the host.

This implementation uses the presenter's existing libinput tablet events. It covers tools with a pressure axis recognized by that input stack. Devices supported only through OpenTabletDriver still need a separate input backend. The patch extends [QEMU's PenPartner device](https://gitlab.com/qemu-project/qemu/-/blob/v11.0.2/hw/usb/dev-wacom.c), preserving its permission notice and default behavior. Retain QEMU's license and corresponding source when distributing a build. The [Linux PenPartner decoder](https://github.com/torvalds/linux/blob/v6.12/drivers/hid/wacom_wac.c#L115-L154) documents the report 2 pressure threshold and barrel bit.

## Routing

Build the PowerPC package from the updated lock for each host architecture. Check for `penpartner-1` in its manifest. The host adds `usb-wacom-tablet,id=rb-pen,retroboot=on` only for an opted-in classic Mac99 disk boot with the RetroBoot display and a matching package. The existing virtio tablet and optional USB mouse remain in place. The virtual tablet can stay attached with no physical tablet.

A guest HID feature selection of mode 2 enables pressure. QEMU announces `pen-mode` with a boolean `ready` over the existing private display connection. The device never registers as a generic mouse. With no driver, an older package, a tool without pressure or a local control panel, the presenter uses ordinary pointer handling. No new listener, remote input command or device grab is needed.

The presenter's 16-byte message uses type 24, length 8 and two 32-bit words. The low and high halves of the first word are X and Y in 0–65535. The second word carries pressure in bits 0–7, proximity in bit 8 and barrel in bit 9. Zero in both words releases the tool. QEMU scales to 5040 × 3780 and emits seven-byte PenPartner report 2 with signed pressure −127 for hover and −79 through 127 for contact. The second barrel button uses the regular middle-button route. Samples with unchanged contact and barrel state can coalesce between polls. A release retains the last position.

## Regression checks

Run the [Power Mac checks](source-builds.md) and `meson test -C build/presenter` after building the presenter. The diskless test uses Mac99 PCI and OHCI transfers, including HID mode switching, malformed input, a stationary pressure ramp, a quick tap, disconnect release and a separate USB mouse. Package verification includes this test for the updated lock.

On a virtual x86-64 builder, synthetic input at the presenter's tablet callback produced 32 expected samples at the guest USB endpoint. Simulated removal and reconnection lifted the tip and restored hover. A pen display simulation mapped all four corners and the center correctly at 0°, 90°, 180° and 270° with a 640 × 480 guest at 2× on a 1600 × 1000 display. The second barrel button sent a middle click.

In a separate Mac OS 9.2.2 Mega Deluxe session without an active PenPartner driver, Kid Pix drew separate strokes with fallback pen input and a mouse. These checks leave pressure response in a Mac application unverified.

Before claiming application or hardware support, use a licensed driver in a disposable Mac OS 9 disk. Check driver detection and a light-to-firm stroke with a pressure-aware brush. Compare the same brush with pressure disabled. Test all four corners, a side click, unplug during contact, reconnect and a mouse stroke. Repeat with a physical tablet and pen display, including rotation and scaling.
