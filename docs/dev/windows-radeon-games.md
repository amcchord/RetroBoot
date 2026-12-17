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

The Windows 98 SE return from DOS is unreliable. A longer physical test
on the X1 left a black screen. The Linux VM reproduced intermittent black
screens and a Windows VxD exception 0E on leaving the game. Standard VGA
returned and resized in two control runs. Changing the retrace setting
alone did not resolve the fault. Running the executable directly also produced
one successful return and one black screen. The Windows 95 capture
returned and shut down normally. Keep the exit check in the regression suite. A reported
1024 × 768 mode alone can conceal a black screen.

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
level. They do not establish 108 unique working games. Only the independent
pixel tests and the Hover! reference have exact pass criteria.

| Titles | Observation |
| --- | --- |
| Hover! | The entire 512 × 384 title area matched standard VGA on both systems. Each run produced 16 distinct forward and 16 steering captures. |
| Quake II and Quake III | The original 3dfx shortcuts produced Voodoo2 swaps. Explicit system OpenGL runs used ATI. Both routes had gameplay captures, deferred resize and Windows shutdown checks. |
| 3DMark 99 MAX | The Direct3D race had a white sky before handling the driver's blend factors. Clouds, ship and gauges appeared on both physical systems after the fix. Only the first race scene was checked. |
| Golf 1998 Lite | The 800 × 600 menu was black except for an animation and a few controls. Handling packet 0x19 restored the background. Three paired images each differed from VGA by 106 pixels within the cursor rectangle. The course prompt requested a disc. |
| Need for Speed II SE and GTA2 | Both reached gameplay on Voodoo2. GTA2 still shows dark wedges near screen edges in some frames. |
| Doom, Doom II, Doom 95, Wolfenstein 3D, Commander Keen 4, Prince of Persia | DOS or Windows game views appeared. Wolfenstein had polled retrace indefinitely before precise VGA retrace was enabled. Doom 95 reached a level on each PC guest OS. |
| Duke Nukem 3D | An IRQ error blocked startup. Temporary test copies rendered the game with sound and music disabled. The shipping setup was left intact. |
| Tomb Raider | The installed launcher could not assign D: while the CD device occupied it. With the existing data mounted on a disposable virtual CD the opening movie filled the frame after the bank fix. The original launcher remains unresolved. |
| Scorched Earth and Age of Empires | Scorched Earth requested a restart into DOS and reached its menu in a separate DOS check. Age of Empires rendered its menu and requested the game CD for single-player. |
| Civilization, SimCity Classic, SimCity 2000, SimFarm, SimTower, StarCraft Demo, LEGO Island | Menu, map, skyline or introduction checks. SimCity 2000 has more than one shortcut. |
| The Oregon Trail, Amazon Trail, Yukon Trail, Odell Down Under, Storybook Weaver and the Munchers titles | Title, introduction or initial workspace checks. |
| Space Cadet, SkiFree, Chip's Challenge, Castle of the Winds, WinTrek, Indiana Jones, Yoda Stories, Lose Your Marbles and the Windows puzzle, board and card collections | Launch and initial board, dialog or scene checks. SkiFree also paused and resumed. |

The firmware and driver preparation steps, desktop resize checks and
reproducible probes are in the [Radeon developer guide](windows-radeon.md).
Retain the standard VGA path for existing disks and the current ARM builds.
