# Intel Surface Laptop 3 touch input

The x86 image build calls `image/scripts/ipts/install.sh` for the touch
service. Rebuild the presenter as well to pick up the hold timing. No
extra boot arguments or configuration are needed. The existing kernel
driver stays in place. The decoder applies to the 045E:0984 touchscreen
with the observed 78 × 52 geometry. Compact reports support one finger.

## Why touch stopped

The [pinned kernel source](https://github.com/linux-surface/linux-surface/blob/b9c7ea762c1c4932ca804525447bc571eb88ce90/patches/7.3/0005-ipts.patch)
polls a DMA doorbell, forwards native HID data and returns each slot via
FEEDBACK. The [pinned iptsd parser](https://github.com/linux-surface/iptsd/blob/86ac2dec6080d74196cf3bf4090f3c1a53df5ccd/src/ipts/parser.hpp)
passes heatmaps to a contact finder. Both the local panel and Mac OS receive
events from the same virtual touchscreen through libinput and the presenter.

On the Intel Surface Laptop 3 model 1872, full 4,300-byte report 12
heatmaps can disappear while 212-byte report 8 continues. Its prefix
shows timestamps, dimensions and noise. A later record, type 0x12 with
flags 8, also carries contacts. The upstream switch skips it. Corner taps agreed with the decoded
axes. This layout is inferred from captures on this device.

- Walk the declared HID and report lengths. Telemetry can shift the record.
  Bytes beyond the declared length can repeat an earlier contact.
- For the observed 78-column, 52-row geometry, the payload starts with a
  little-endian 32-bit count. Zero means lift. One adds 20 bytes starting
  with two binary32 coordinates and four bounding cell indices. Normalize by
  77 and 51 as in the heatmap path. Reject invalid geometry, counts, spans
  and non-finite or out-of-range positions. Multi-contact compact records
  remain unsupported.
- Keep one contact in slot zero across format changes. Contact size is
  estimated from the bounding cells. Existing heatmap processing still
  handles multi-touch. Seed the first heatmap from matching device metadata
  because the dimensions record can follow it.
- Hold the initial point through 1.5 cells of finger settling, about 6 mm on
  this panel. This trades sensitivity to small initial movements for fewer
  false drags. A short lift gets one confirmation frame or 20 ms. The
  existing 120 ms timeout covers missing input. A heartbeat cannot prolong
  a contact.
- The presenter allows 900 ms before a stationary hold becomes a secondary
  click on this controller. Other devices retain 650 ms.

## Reproduce the test

On a Linux builder with the image build dependencies, use the archive
and Meson wraps cached by the regular installer.

```sh
export MESON_PACKAGE_CACHE_DIR="$CACHE/ipts/wraps"
RB_IPTS_REAL_PAUSE=1 image/tests/ipts/replay.sh "$CACHE/ipts/iptsd.tar.gz"
```

The test checks the pinned archive, applies the release patch and builds
the iptsd parser, contact finder, daemon and virtual input path. It
intercepts input writes and feeds one slot to the presenter gesture code.
It exercises taps, drags, holds, report transitions, bad input, missed
lifts and a return to touch after 31 seconds idle. It does not run
libinput or a guest. All reports in the test are synthetic.

## Hardware check

On December 22, 2026, a temporary boot used the standard
6.12.122+deb13-amd64 driver and the revised daemon and presenter. The
test machine also had the local pointer speed preview. The operator
reported that touch worked well overall. The virtual touchscreen emitted
47 starts and 47 releases. Only compact positions arrived during 37 of
those contacts. One moving contact crossed from full to compact reports
with a single release. After 249 seconds idle, a stationary contact and
a moving contact each had a matching release. A 19 ms contact and an
unusually large displacement within one contact still need checking.
Input events alone cannot confirm which clicks and drops Mac OS accepted.

To verify a build, switch tabs and drag a window in the local panel.
In Finder, open and dismiss a menu, then drag a window by the title bar.
Include a slow start to a drag. Wait 30 seconds and repeat in each
interface. Check the drop location, double-clicks and intentional long
presses. Repeated suspend and resume require separate testing.
