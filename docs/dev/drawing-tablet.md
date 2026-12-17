# Drawing tablet pressure for Mac OS 9

[Issue 30](https://github.com/amcchord/RetroBoot/issues/30) asks for pressure in classic drawing software. [Setup and fallback](../manual/05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9) describe the experimental option.

## Prototype and rights

The [contributor's prototype at bbcf822](https://github.com/ro1net/Tablet4RetroBoot/tree/bbcf8224b8fc937b2ecd9410a7a71d521d2dc768) uses a headless OpenTabletDriver output plugin, a separate socket and a patched QEMU PenPartner. Its README reports Wacom Tablet Driver 4.5.0 on Mac OS 9. The repository tree, plugin source and project files and emulator patch contained no identifiable license grant. Obtain explicit permission covering modification and redistribution before importing those files or the compiled plugin. See [GitHub's licensing guidance](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).

[OpenTabletDriver](https://github.com/OpenTabletDriver/OpenTabletDriver) lists LGPL-3.0 for its own project. That does not establish rights to the separate plugin or the Mac driver. No third-party plugin, driver, configuration, executable or log from the prototype is included or required on the host.

The [PenPartner license](https://cdn-media.wacom.com/en-us/for-business/-/media/graveyard/wacomdotcom/files/store-manuals/legacy-models/penpartner-usb-manual.pdf?hash=AC0DEE08DD38A5628B2D46DF2A4A36A8&rev=-1#page=58) and the 4.5.0 installer restrict use to a Wacom product at one location. The private test relied on separate permission for the virtual tablet. For another test, verify permission for that use. Keep the driver and any disk containing it out of the repository, catalog and releases. Bundling would require redistribution rights and the applicable Wacom copyright and license notices.

This implementation uses the presenter's existing libinput tablet events. It covers tools with a pressure axis recognized by that input stack. Devices supported only through OpenTabletDriver still need a separate input backend. The patch extends [QEMU's PenPartner device](https://gitlab.com/qemu-project/qemu/-/blob/v11.0.2/hw/usb/dev-wacom.c), preserving its permission notice and default behavior. Retain QEMU's license and corresponding source when distributing a build. The [Linux PenPartner decoder](https://github.com/torvalds/linux/blob/v6.12/drivers/hid/wacom_wac.c#L115-L154) documents the report 2 pressure threshold and barrel bit.

## Routing

Build the PowerPC package from the updated lock for each host architecture. Check for `penpartner-1` in its manifest. The host adds `usb-wacom-tablet,id=rb-pen,retroboot=on` only for an opted-in classic Mac99 disk boot with the RetroBoot display and a matching package. The existing virtio tablet and optional USB mouse remain in place. The virtual tablet can stay attached with no physical tablet.

QEMU announces `pen-mode` with a boolean `ready` over the existing private display connection. The device never registers as a generic mouse. With no driver, an older package, a tool without pressure or a local control panel, the presenter uses ordinary pointer handling. No new listener, remote input command or device grab is needed.

The guest can enable pressure in either of two ways.

- A HID feature write selecting mode 2 uses the full PenPartner axes, 0–5040 by 0–3780.
- Wacom 4.5.0 on Mac OS 9 selects report protocol and requests HID report descriptor 1 with length 102, without a feature write. Use its default inset rectangle, X 200–4839 and Y 200–3579. The driver expands that area to the whole display. Ordinary Mac USB enumeration with descriptor 0 leaves pointer fallback active. Selecting boot protocol or resetting the device clears tablet mode.

The presenter's 16-byte message uses type 24, length 8 and two 32-bit words. The low and high halves of the first word are X and Y in 0–65535. The second word carries pressure in bits 0–7, proximity in bit 8 and barrel in bit 9. Zero in both words releases the tool. In seven-byte PenPartner report 2, byte offset 5 carries proximity in bit 7 and the first barrel button in bit 6. Offset 6 holds signed pressure −127 for hover and −79 through 127 for contact. The second barrel button uses the regular middle-button route. Samples with unchanged contact and barrel state can coalesce between polls. A release retains the last position.

On entry into range, the 4.5.0 path sends a neutral hover at the new coordinates before delivering the first sample. This gives the driver time to move the cursor before a click, including when switching from a mouse. The USB test covers a tap with the barrel switch already pressed on entry.

## Regression checks

Run the [Power Mac checks](source-builds.md) and `meson test -C build/presenter` after building the presenter. The diskless test uses Mac99 PCI and OHCI transfers, including HID mode switching, malformed input, a stationary pressure ramp, a quick tap, disconnect release and a separate USB mouse. Package verification includes this test for the updated lock.

On a virtual x86-64 builder, synthetic input at the presenter's tablet callback produced 32 expected samples at the guest USB endpoint. Simulated removal and reconnection lifted the tip and restored hover. A pen display simulation mapped all four corners and the center correctly at 0°, 90°, 180° and 270° with a 640 × 480 guest at 2× on a 1600 × 1000 display. The second barrel button sent a middle click.

## Mac OS 9.2.2 results

The private test used a disposable Power Mac guest on an x86-64 Proxmox builder. It injected synthetic samples at the presenter's tablet callback and measured black pixels in guest screenshots. The driver identified a USB PenPartner 4×5. Its Diagnostics window showed tip contact, pressure, the first barrel switch and proximity out on lift.

| Guest drawing area | 10% input | 50% input | 90% input | Rising pressure |
| --- | ---: | ---: | ---: | ---: |
| Wacom 4.5.0, Tip Feel | 2 px | 5 px | 8 px | 3–8 px |
| Pen Study, pressure on | 5 px | 16 px | 27 px | 3–30 px |
| Pen Study, fixed brush | 12 px | 12 px | 12 px | 12 px |

For Tip Feel, draw the same path at each pressure and capture before release. The panel clears the stroke on lift. The widths above cover 63 interior columns. Pen Study is a private native QuickDraw test app. Wacom handled the Mac cursor and tip. The app read signed pressure directly via USB HID `GET_REPORT` and used it to set pen size. We replayed the same four paths with pressure disabled in the app, compared the captured USB reports and measured 481 interior columns per stroke. An independent run read the USB interrupt endpoint without Wacom installed. In a separate session without a tablet driver, Kid Pix drew separate strokes with fallback pen input and a mouse.

These tests do not establish pressure support in a commercial painting program or through a Wacom application SDK. Before claiming support for an application, test a pressure-sensitive brush and a fixed brush in that application. Repeat with a physical tablet and pen display, checking all four corners, rotation, a side click, unplug during contact, reconnect and a mouse stroke.
