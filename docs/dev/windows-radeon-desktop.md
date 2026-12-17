# Windows desktop responsiveness with Radeon and standard VGA

Keep standard VGA as the default primary display. The Radeon 7000 can
accelerate Windows drawing and run games via its Direct3D HAL and OpenGL
driver. The clearest desktop benefit was on the X1 running Windows 95.
Windows 98 SE results were mixed, and VGA supported more desktop sizes.
Keep Voodoo2 installed for Glide in either configuration. Voodoo2 does
not draw the Windows desktop. Its swap count stayed at zero throughout
these measurements.

## Windows 98 SE

Times are median / 95th percentile in milliseconds from host input
injection to the page flip containing the resulting pixels. Lower is
faster. A refresh takes about 16.7 ms. The X1 is a ThinkPad X1 Carbon
with an i5-8350U. The SER9 uses a Ryzen AI 9 HX 370.

| Action | X1 VGA | X1 Radeon | SER9 VGA | SER9 Radeon |
| --- | ---: | ---: | ---: | ---: |
| Move pointer | 11.6 / 21.7 | 11.7 / 18.6 | 13.5 / 21.4 | 10.2 / 18.5 |
| Type a character | 15.9 / 35.1 | 16.5 / 26.3 | 17.9 / 28.0 | 15.8 / 21.4 |
| Open Start, first change | 42.9 / 90.4 | 47.4 / 82.9 | 43.5 / 75.3 | 46.0 / 67.3 |
| Open Start, final image | 157.7 / 207.0 | 159.9 / 216.1 | 155.9 / 192.0 | 153.4 / 183.9 |
| Close Start | 17.9 / 27.6 | 14.5 / 22.0 | 14.3 / 34.5 | 14.7 / 21.3 |
| Wheel, three lines | 53.9 / 86.8 | 47.0 / 76.5 | 52.5 / 77.2 | 57.2 / 109.2 |
| Page Down or Up, first change | 16.7 / 28.0 | 16.2 / 23.6 | 15.3 / 33.3 | 14.2 / 21.1 |
| Page Down or Up, final text | 18.9 / 36.6 | 32.1 / 40.2 | 15.3 / 33.3 | 14.2 / 21.1 |

On the X1, Radeon began a page redraw about as quickly but often needed
another refresh to finish the sampled text. The wheel result favored
Radeon on the X1 and VGA on the SER9. The smaller differences in typing
and pointer motion varied across boots. These measurements cover two
runs per card per PC. There are only 16 Start openings per column, so
the nearest-rank 95th percentile for those is the maximum.

We used the [physical game test build](windows-radeon-games.md) on
December 17, 2026 with the same KVM settings. We kept the presenter,
disk contents, Voodoo2, guest CPU, memory and audio configuration fixed
within each comparison. The primary was either standard VGA with 32 MiB
or RV100 with 64 MiB and the ATI 9165 driver. The X1 ran VGA, Radeon,
Radeon, VGA in that order. The SER9 used the reverse card assignment.
We excluded the initial pilot on each PC because it stopped at the
Notepad save confirmation. All eight measured boots saved the expected
file and shut down through Windows. The four Radeon runs each recorded
over 63,000 2D operations and zero 3D draws during the workload.

## Windows 95

We repeated the same workload with TCG, one Pentium, 64 MiB, Sound
Blaster 16 and DOSIDLE. The X1 ran Radeon, VGA, VGA, Radeon. The SER9
used the opposite order. We allowed another 21 seconds after startup
before testing, closing the welcome window when present. The two OS
tests used different CPU backends, so compare adapters within each OS.

| Action | X1 VGA | X1 Radeon | SER9 VGA | SER9 Radeon |
| --- | ---: | ---: | ---: | ---: |
| Move pointer | 13.5 / 22.2 | 11.6 / 18.9 | 13.5 / 20.3 | 10.5 / 17.4 |
| Type a character | 42.9 / 49.3 | 30.6 / 41.8 | 13.9 / 31.4 | 16.2 / 23.1 |
| Open Start, first change | 57.4 / 109.5 | 31.5 / 98.0 | 31.0 / 67.2 | 25.2 / 63.9 |
| Open Start, final image | 91.7 / 142.8 | 66.2 / 131.3 | 41.7 / 83.9 | 31.9 / 63.9 |
| Close Start | 30.9 / 39.8 | 15.0 / 38.0 | 15.0 / 21.8 | 14.0 / 20.7 |
| Wheel, three lines | 80.6 / 129.9 | 63.9 / 98.9 | 53.5 / 110.4 | 54.7 / 92.1 |
| Page Down or Up, first change | 43.3 / 57.3 | 29.4 / 42.8 | 13.5 / 29.2 | 13.9 / 22.4 |
| Page Down or Up, final text | 47.3 / 60.4 | 34.6 / 43.8 | 16.1 / 36.3 | 13.9 / 22.4 |

On the X1, the median for typing, opening Start, scrolling and paging
was lower with Radeon in both pairs. On the SER9, Start opened about
10 ms faster with Radeon. Typing and wheel medians were slightly
higher. All eight Windows 95 runs matched the saved file after shutdown.

## Repeating the interaction test

* Boot a fresh copy of the same driver-prepared Deluxe disk per visit.
  Center 1024 × 768 at 1:1 on a single 1920 × 1080 output near 60 Hz.
  Use the presenter remote input socket. Record the host monotonic time
  immediately before each event. Space events apart with jitter to
  sample different phases of the refresh cycle.
* Alternate the pointer between (686, 460) and (501, 460) 72 times at
  99–152 ms intervals. Move it away, then alternate Ctrl+Esc and Esc
  eight times each, holding Esc for 45 ms and waiting another 400–520 ms.
* Maximize Notepad on a file with a blank first line and 499 numbered
  lines. Move the pointer away from the text. Alternate down and up
  30 times with the wheel at 340–420 ms intervals. Start at the top
  again and alternate Page Down and Page Up 24 times at 355–465 ms
  intervals. Use Ctrl+Home and type 20 lowercase x characters at
  148–203 ms intervals. Close Notepad, confirm Save and check the file
  byte for byte after shutdown.
* The lab presenter sampled RGB from the submitted output buffer in
  `trace_submitted_buffer`. Match samples to the kernel flip timestamp
  by presentation number, guest PID and CRTC. Check the pointer destination,
  the Start menu at (24, 564) over 130 × 158 pixels, the numbered text
  at (19, 69) over 166 × 111 pixels and the first line at (6, 39) over
  232 × 17 pixels. Sample at strides of 2 × 2, 5 × 5, 4 × 3 and 1 × 2
  respectively. Use the first flip of the final uninterrupted sequence of
  matching hashes in each response window. We used 98 ms for motion,
  145 ms for typing, 435 ms for Start, 334 ms for the wheel and 350 ms
  for Page Down or Up. For first change, use the first
  hash different from the previous image. Verify the first wheel pair
  against a 45-pixel shift and an exact return. Compare the first page
  pair, typed text and saved bytes across adapters.

All 2,592 inputs across the 16 measured boots produced the expected
region changes. The sampled Notepad text matched across cards within
each OS. The original guests resumed after the tests.
The measurements include diagnostic overhead. They exclude the physical
input device, panel scanout and pixel response. The sampled regions cannot
prove that every pixel in a window has finished drawing.

## Desktop sizes

The [resize probe](../../emulator/tests/win9x/capture_modes.py) uses
the same READY helper and snapshot setup as the [game probes](windows-radeon.md).
Run it twice on a private Windows 98 SE disk with both primary drivers
installed. Start each run from the same disk state.

```sh
t=emulator/tests/win9x
python3 "$t/capture_modes.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
  --disk "$DISK" --output "$PRIVATE/vga-modes"
python3 "$t/capture_modes.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
  --disk "$DISK" --rom "$ROM" --output "$PRIVATE/radeon-modes"
```

The probe compares each requested mode with the guest acknowledgment
and two visible screenshots one second apart. It saves the observations
in `modes.json`, returns to 1024 × 768, checks for a Start menu change
and requests shutdown. It exits with an error for any unconfirmed mode.
Review the screenshots and QEMU trace in the private output folder.

In the Linux VM under TCG, standard VGA reached all seven modes. The
ATI driver reached 1280 × 720, 1280 × 1024, 800 × 600 and 1024 × 768.
The other requests received acknowledgments at these fallback sizes.

| Requested | Radeon desktop |
| --- | --- |
| 1920 × 1080 | 1280 × 1024 |
| 1600 × 900 | 1152 × 864 |
| 960 × 540 | 848 × 480 |

Setting the virtual monitor's preferred mode to 1920 × 1080 with
`xres=1920,yres=1080` on the ATI device gave the same seven results.
The 1080p fallback also occurred in a separate nested KVM test.

### Additional 1600 × 900 experiment

On a disposable 98 SE disk, replacing the first ATI custom mode
list lost the existing 1280 × 720 setting. We discarded that copy.
On a fresh copy, appending a single 1600 × 900, 60 Hz entry to the
fourth list preserved the four working resolutions above and enabled
1600 × 900. We verified the registry entry after import and reran the
probe after a full Windows shutdown. The two other fallbacks remained.

The tested 9165 installation used `DALNonStandardModesBCD4` in the
ATI display adapter's `DAL` key. Its previous six entries were retained.
The additional eight bytes were `16 00 09 00 00 00 00 60` in hexadecimal.
Adapter numbers and existing entries can vary. We have no evidence for
changing installed machines automatically. The branch leaves guest
registry settings alone.
