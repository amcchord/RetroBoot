# Windows Radeon game checks

Keep the two PCI devices. The Radeon 7000 serves the desktop, DirectDraw,
the primary Direct3D HAL and the system OpenGL driver. Retain Voodoo2 for
Glide and existing 3dfx launchers. Installing the PC firmware does not
switch any existing machine. See the [build, firmware, driver and pixel
tests](windows-radeon.md) before preparing a new test disk.

## Physical test setup

On December 17, 2026 we tested a ThinkPad X1 Carbon (Core i5-8350U,
Intel UHD 620) and a Beelink SER9 (Ryzen AI 9 HX 370, Radeon 890M). Both
used Mesa GLES on the host GPU and one active 1920 × 1080 output near
60 Hz. Results apply to these two PCs only. The Windows guests saw a
64 MiB RV100 in slot 2 and a Voodoo2 in slot 3.

We built the experimental display changes together with the Windows
performance work at `751d0f5`, using QEMU 11.0.2 with `-O2`. The
performance changes are a separate integration dependency. The tests
started QEMU directly under a diagnostic presenter. Each run used a
fresh copy of a driver-prepared Deluxe disk, restricted networking, a
1024 × 768 desktop and a WAV backend. The existing guests were suspended
during display tests. The tests did not exercise an installer upgrade,
live speaker output or fallback after a failed KVM launch.

* For Windows 98 SE use 128 MiB, one Pentium II, ES1370 and
  `-accel kvm -cpu pentium2,vendor=GenuineIntel`. The performance build
  also enabled the experimental ordered Voodoo2 FIFO for the KVM runs.
  Check the host GL renderer and QMP `query-kvm`. A translated run or
  llvmpipe has different performance.
* Run Quake II Test with `+set vid_ref gl +set gl_driver opengl32 +set vid_fullscreen 1 +set s_volume 0.5`.
  Let the built-in demo play. For Quake III Arena Demo use
  `+set r_glDriver opengl32 +set r_mode 3 +set com_introplayed 1 +set com_maxfps 125 +demo demo001`.
  The 125 fps option is confined to the test copy. Both games ran at
  640 × 480. The Quake III log from the default-cap run reported the
  ATI OpenGL driver, 32-bit color and 16-bit depth.
* For the two-game sequence, quit Quake II through its console first.
  In Quake III leave the original frame cap, enable `+set logfile 2`
  and set `s_volume` to 0.5. For the high-cap test start a fresh copy
  directly into Quake III without the console log. These are separate
  workloads. Several variables differ between them.
* Wait for more than 32 scanout readbacks and 22,000 Radeon draws for
  Quake II or 38,000 for Quake III. Wait one more second, then take 181
  counter samples at 250 ms intervals. Count the change in `rb_scanout`
  over elapsed monotonic time and check `draws3d` and Voodoo2 `swaps`.
  This estimates submitted frame rate. For Voodoo2 measure swaps instead.
* To measure presentation, sample the RGB values at intervals of 64
  columns and rows starting at the origin of each submitted buffer.
  Match each 30 × 17 grid hash to a completed kernel page flip using the
  guest, output epoch, CRTC and presentation number. Check the kernel
  monotonic clock, pitch, offset and bounds. Count the first sample and
  each subsequent changed hash inside the timed window. No interpolation
  or extrapolation across gaps. A repeated grid can miss motion between
  samples. The measurement ends at the DRM flip and excludes panel response.
  Normal builds do not perform this sampling.

## Quake results

On the final build the Windows 98 SE two-game sequence produced these
45-second measurements with the installed Quake III cap of 85. A client
can round its millisecond frame budget, so the measured submission rate
can exceed the requested setting.

| PC | Game | Radeon readbacks/s | Changed images/s | Longest gap |
| --- | --- | ---: | ---: | ---: |
| X1 | Quake II | 234.71 | 59.89 | 66.6 ms |
| X1 | Quake III | 90.87 | 60.02 | 33.3 ms |
| SER9 | Quake II | 714.23 | 59.87 | 66.7 ms |
| SER9 | Quake III | 90.91 | 60.00 | 16.7 ms |

The 95th percentile gap was 16.7 ms in all four windows. Quake II's
longer gaps clustered around second 26 on both PCs. The X1's Quake III
test after Quake II improved from 53.60 to 60.02 changed images/s when
the shader cache grew from 32 to 64 tracked modes and from 12 to 32
link attempts. Intel render-engine utilization fell from 51.8% to
19.6% of elapsed time. The earlier budget could leave the second game
using a general-purpose shader. The fallback is still available.

The high-cap Quake III trials each started from a fresh disk. The first
two builds used identical KVM dirty-page handling and the smaller shader
cache. Every observed flip in those trials had a different grid. On the
final build one X1 sample repeated. Counts above 2,700 reflect the X1's
slightly shorter refresh period.

| PC | Radeon readbacks/s | Changed images / flips in 45 s | Longest gap |
| --- | ---: | ---: | ---: |
| X1, first | 124.71 | 2,703 / 2,703 | 16.7 ms |
| X1, repeat | 124.65 | 2,702 / 2,702 | 16.7 ms |
| X1, final | 124.64 | 2,701 / 2,702 | 33.3 ms |
| SER9, first | 125.00 | 2,700 / 2,700 | 16.7 ms |
| SER9, repeat | 125.00 | 2,700 / 2,700 | 16.7 ms |
| SER9, final | 124.98 | 2,699 / 2,699 | 16.7 ms |

With the two earlier builds, the 45-second Quake II runs delivered
59.91–59.96 changed images/s on the X1 and 59.87–60.00 on the SER9.
One SER9 interval reached 83 ms. When Quake III ran second with the
original cap, the X1 delivered only 52.07–53.60 changed images/s despite
79–80 scanout readbacks/s. The SER9 delivered 60.00. An experimental
callback on GL readback completion did not improve this sequence and
was removed.

On the earlier Voodoo2 control, both games delivered about 60 changed
images/s over 20 seconds on both machines. The control used the same
dual-card guest with `3dfxgl` for Quake II and `3dfxvgl` for Quake III.
These results support keeping both paths. In earlier TCG trials Radeon
Quake III produced about 17 readbacks/s on the X1 and 51 on the SER9.
The KVM results do not generalize to translated CPUs.

Windows 95 OSR2.5 used a Pentium and 64 MiB. Stock startup under KVM
stalled with DOSIDLE. On test copies with DOSIDLE removed from AUTOEXEC,
Quake II reached 59.95 changed images/s on the X1 and 57.60 on the SER9
over 20 seconds. A previous SER9 run reached 59.95. These experimental
results do not qualify KVM for Windows 95.

### DOS Quake

The software renderer uses VGA, with neither Radeon 3D draws nor 3dfx
swaps. The 969-frame `timedemo demo1` console reported 235.4 fps on the X1
and 284.2 on the SER9. The separate 36-second opening demo measured
58.78 and 58.86 changed images/s respectively. The 95th percentile
was 16.7 ms on both, with maximum gaps of 216 and 200 ms. Both physical
sessions returned to the desktop, responded to the Start menu and resized
to 800 × 600. The timedemo number is game throughput.

### Windows 98 SE DOS exit

A longer X1 run left a black screen. We reproduced the failure in the
Linux lab with TCG. Use a fresh snapshot for every attempt. Launch the
installed Quake PIF, wait six seconds after reaching 640 × 400, open the
console, enter `quit` and check both the 1024 × 768 desktop and Start
menu. Then request 800 × 600 and inspect the result. These are small
diagnostic batches. Boot timing, run order and lab load varied.

| Primary display and driver | Restored and resized | Black | Exception |
| --- | ---: | ---: | ---: |
| Radeon 64 MiB, 9165 | 1/7 | 4 | 2 |
| Radeon 32 MiB, 9165 | 6/7 | 1 | 0 |
| Radeon 64 MiB, 9031 | 2/3 | 1 | 0 |
| Radeon 32 MiB, 9031 | 2/3 | 0 | 1 |
| Standard VGA 32 MiB, VBE Miniport | 5/5 | 0 | 0 |

Both Radeon sizes used the same 128 MiB PCI memory window. Shrinking
that window to 64 MiB with 32 MiB of VRAM still failed twice in three
attempts. The 9031 comparison used a separate installation on the same
edition of Windows. The guest reported the older driver version and the
installed VxD matched the 95 copy. Its graphics performance on 98 SE is
unqualified.

Windows sometimes reported 1024 × 768 while the entire image was black.
In one traced failure the guest used a null base with offset 0x44,
read a BIOS interrupt vector as a pointer and faulted. Other runs
displayed exception 0E at 0028:C0031CA8. The trace does not establish
the cause of the null pointer. The 64 MiB 9165 guest failed in three
of four attempts without Voodoo2 and in five of eight with a DOS prompt
open before launch. A second PC option ROM reached the desktop and
returned from DOS in three of five attempts after dismissing monitor
detection. One additional attempt stopped at hardware detection.
Changing the retrace setting or forcing fullscreen also failed to resolve it.

The DOS and OpenGL probes save the first image at each requested
desktop size and wait for two consecutive samples with more than
two colors. This rejects a blank frame and simple two-color transitions. Check the content of the saved
images and the shutdown result as well.

The repeated TCG checks of Quake II and III on Radeon and Quake II on
3dfx each had 16 distinct gameplay captures. All three showed a black
first frame at 800 × 600 followed by a visible desktop at 800 × 600,
then a visible 1024 × 768 desktop and a clean shutdown. The Radeon
runs recorded 495,155 and 458,306 draws respectively with zero Voodoo2
swaps. The 3dfx control recorded 77 swaps and zero Radeon draws. The
counts include startup and depend on the sampling window.

All four nested KVM trials with both devices and the 64 MiB 9165 guest
ended with a black desktop. These ran in the Linux VM, separate from
the two physical PCs.

The [DOS capture](../../emulator/tests/win9x/capture_dos.py)
now saves the frame hashes before quitting, checks Start, resizes to
800 × 600 and back and requires a clean Windows shutdown. The initial
run on each OS passed with 12 distinct frames. With the stricter
repaint check, Windows 95 passed again. Windows 98 SE showed 12 distinct
game frames, then stayed black at 1024 × 768 until the probe timed out.
Keep checking repeated exits before considering any default change.

## Hardware pixel checks

On both PCs the two preceding builds passed the Windows 98 SE KVM
stress suite, with 2,316,800 exact pixels in 21 frames per PC per run.
The final cache change was checked with the full graphics suite under
TCG on both guest releases and with the two Quake workloads on each
physical machine. There was no matching physical Windows 95 pixel run.

## Deluxe library checks

We enumerated the installed Games folders under Programs and copied the
shortcuts to short paths on private test disks. There are 47 entries on 95
and 61 on 98 SE. They include duplicates, a benchmark and a guide. We
captured all 108 launches across development builds, including retries
on new snapshots. The checks range from seeing a launch dialog to playing a
level. They do not establish 108 unique working games. Use the independent
pixel tests and the Hover! reference for repeatable exact comparisons.

| Titles | Observation |
| --- | --- |
| Hover! | The entire 512 × 384 title area matched standard VGA on both systems. Each run produced 16 distinct forward and 16 steering captures. |
| Quake II and Quake III | The original 3dfx shortcuts produced Voodoo2 swaps. Explicit system OpenGL runs used ATI. Both routes had gameplay captures, deferred resize and Windows shutdown checks. |
| 3DMark 99 MAX | The Direct3D race had a white sky before handling the driver's blend factors. Clouds, ship and gauges appeared on both physical systems after the fix. Only the first race scene was checked. |
| Golf 1998 Lite | The 800 × 600 menu was black except for an animation and a few controls. Handling packet 0x19 restored the background. Three paired images each differed from VGA by 106 pixels within the cursor rectangle. The course prompt requested a disc. |
| Need for Speed II SE and GTA2 | Both reached gameplay on Voodoo2. GTA2 still shows dark wedges near screen edges in some frames. |
| Doom, Doom II, Doom 95, Wolfenstein 3D, Commander Keen 4, Prince of Persia | DOS or Windows game views appeared. Wolfenstein had polled retrace indefinitely before precise VGA retrace was enabled. Doom 95 reached a level on each PC guest OS. |
| Duke Nukem 3D | The game expected IRQ 7. On 95, changing BlasterInterrupt to 5 on a test copy matched the Sound Blaster setting. We reached the rooftop, moved, fired, returned to Windows and recorded nonzero PCM with audio enabled. On 98 SE, IRQ 5 still failed. A separate copy reached the game with sound and music disabled. |
| Tomb Raider | The installed launcher could not assign D: while the CD device occupied it. With the installed data mounted on a read-only virtual CD, the opening movie and the first level rendered. One 640 × 400 gameplay pair matched VGA across all 256,000 pixels. In a second pair the differences were confined to the character. Both cards then showed a DOS exception during the input sequence in both trials. |
| Scorched Earth and Age of Empires | Scorched Earth requested a restart into DOS and reached a two-player match in a separate 95 DOS boot. A shot changed the terrain. Age of Empires rendered its menu and requested the game CD for both single-player and Scenario Builder. |
| StarCraft Demo | The Windows 98 SE Boot Camp briefing, map, units, interface and scrolling rendered. All eight samples after scrolling were distinct. Neither 3D counter advanced. |
| Civilization, SimCity Classic, SimCity 2000, SimFarm, SimTower, LEGO Island | Menu, map, skyline or introduction checks. SimCity 2000 has more than one shortcut. |
| The Oregon Trail, Amazon Trail, Yukon Trail, Odell Down Under, Storybook Weaver and the Munchers titles | Title, introduction or initial workspace checks. |
| Space Cadet, SkiFree, Chip's Challenge, Castle of the Winds, WinTrek, Indiana Jones, Yoda Stories, Lose Your Marbles and the Windows puzzle, board and card collections | Launch and initial board, dialog or scene checks. SkiFree also paused and resumed. |

The firmware and driver preparation steps, desktop resize checks and
reproducible probes are in the [Radeon developer guide](windows-radeon.md).
Retain the standard VGA path for existing disks and the current ARM builds.

## Repeat the library checks

Use the [graphics test setup](windows-radeon.md), a stopped raw Deluxe
test disk and the READY startup probe. Keep the results outside Git.
The following example uses the Windows 98 SE shortcuts. It requires
GNU cp, mtools, Python, Pillow and enough space for one temporary copy.
Choose short output paths to fit the QMP socket name.

```sh
t=emulator/tests/win9x
python3 -B -m unittest discover -s "$t" -p test_game_probes.py
python3 "$t/capture_library.py" --windows 98 --qemu "$qemu" \
  --support "$SUPPORT" --disk "$ATI_DISK" --rom "$ROM" \
  --match 'Golf 1998 Lite' --keys esc wait=1 ret --output "$PRIVATE/golf98"
```

The runner enumerates `.lnk` and `.pif` entries under the installed Games
folders. It uses the Deluxe FAT offset of 1 MiB and creates short aliases
in a new directory on a temporary copy. Each launch starts with a fresh
snapshot and ends by closing that snapshot. Use a separate, prepared
standard VGA disk without `--rom` for the control. Omit both `--match`
and `--keys` to capture every launch without further input. A complete
pass boots once per shortcut. A selected run can use `--cd` with a
read-only test ISO. The key sequence and CD options require a single match.

Review the inventory and plan, then the launch, key and final eight frames
in each numbered directory. Compare the before and after device counters.
A rise in `draws3d` indicates Radeon drawing and a rise in `swaps` indicates
3dfx swaps. Window updates can also increase `ops2d`. Distinct image hashes
can come from menus, videos or a blinking caret. Capture success alone
does not establish gameplay, a clean Windows exit or physical refresh rate.

For a Windows 95 Duke Nukem 3D trial, first check `SET BLASTER` in
`AUTOEXEC.BAT`. On the test copy with IRQ 5, change only
`BlasterInterrupt = 7` to `BlasterInterrupt = 5` in
`C:\GAMES\DUKE3D\DUKE3D.CFG`. Leave sound and music enabled.

```sh
python3 "$t/capture_library.py" --windows 95 --qemu "$qemu" \
  --support "$SUPPORT" --disk "$DUKE_COPY" --rom "$ROM" \
  --match 'Duke Nukem 3D' --delay 13 --output "$PRIVATE/duke95" \
  --keys ret wait=3 ret wait=2 ret wait=2 ret wait=3 ret wait=4 up up ctrl left ctrl
```

The library tests use a silent host audio backend. The separate PCM check used
a WAV backend. Neither verifies the speaker path.
