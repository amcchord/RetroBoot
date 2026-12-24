# Windows Radeon game checks

Keep the two PCI devices. The Radeon 7000 serves the desktop, DirectDraw,
the primary Direct3D HAL and the system OpenGL driver. Retain Voodoo2 for
Glide and existing 3dfx launchers. Installing the PC firmware does not
switch any existing machine. See the [build, firmware, driver and pixel
tests](windows-radeon.md) before preparing a new test disk.

## Choose a check for the change

Group related driver, image, emulator and display work into one build.
Start with the smallest check that could expose the fault. Keep the
same build for the next check when possible.

| Change | First check |
| --- | --- |
| Mode list or private image preparation | Run the [image builder tests](../../apps/windows/radeon/test_radeon.py) and compare the requested panel sizes with the installed list. |
| Radeon command or drawing behavior | Run the affected device cases with a small synthetic surface. For clipping, check both pages, the edge pixels and a smaller viewport. |
| Display scaling | Compare pixels with the scalar filter in `test_scale`. Time the affected sizes with [scale_bench.c](../../presenter/tools/scale_bench.c) and compare output hashes. |
| Frame timing or pixel analysis | Run `test_game_frames` and replay saved logs through [game_frames.py](../../presenter/tools/game_frames.py). Use [the turn check](../../emulator/tests/win9x/check_quake3_turn.py) for existing pairs of game captures. |

Use one disposable Windows session for related changes that need the
installed driver. For example, combine a portrait turn, an icon check
and two DOS exits on the same boot. Run a full mode sweep when changes
can affect the whole list. Reserve physical play for questions that
require the real panel or GPU, and full installation and upgrade checks
for changes to those paths or a release candidate.

A higher guest submission rate alone cannot establish faster play.
For a card comparison, match the system, game settings, map, input,
display and power policy. Keep the full play window and count skipped
refreshes and repeated samples separately.

## Choosing a card for Quake III

Prefer Radeon system OpenGL for Quake III on a prepared PC image.
Keep the Voodoo2 for Glide. For a comparison, separate shared modes
from sizes where one game driver failed to launch.

We replayed saved physical traces from the same 640 × 480, 16-bit
match procedure. Both cards changed the sampled display on every
refresh. The last two columns measure the median time between receipt
of a display update and a completed flip. This excludes input and
game rendering.

| PC | Changed samples / flips per card | Radeon | Voodoo2 |
| --- | ---: | ---: | ---: |
| SER9 | 3,590 / 3,590 | 19.09 ms | 21.17 ms |
| X1 | 3,593 / 3,593 | 19.12 ms | 21.06 ms |

In separate [Radeon preset runs](#all-12-quake-iii-presets-on-the-expanded-9138-image),
800 × 600 changed on every refresh for about 18 seconds on both PCs.
On the tested Windows 98 SE disk the Quake III 3dfx driver failed to
start at that size. Record this as a launch failure. Other Voodoo2
games can use 800 × 600. These tests establish neither a general
resolution limit nor an uncapped frame rate advantage.

## December 23 physical play

The [game procedure](windows-radeon.md#extended-desktop-and-game-tests)
measures changes on the connected display. With the candidate emulator,
presenter and a private Windows 98 SE disk, we ran Quake III Arena Demo
1.11 in ordinary game time with sound routed to a WAV file. We sent
movement, turning, firing and jump keys through the presenter during a
three-bot match. Each sample covered about 30 seconds after loading.
The table shows changed RGB samples per second on one 1080p output
near 60 Hz. A repeated sample can also occur in a still scene.

| Radeon game size | SER9 | ThinkPad X1 | Gaps over 25 ms on SER9 / X1 |
| --- | ---: | ---: | ---: |
| 640 × 480 | 60.01 | 60.05 | 0 / 0 |
| 1024 × 768 | 59.98 | 60.07 | 0 / 0 |
| 1280 × 1024 | 60.01 | 58.07 | 0 / 59 |
| 1600 × 1200 | 60.01 | 57.83 | 0 / 66 |

Both PCs also changed on every measured refresh in Quake II at 640 × 480
and in the Quake III Voodoo2 comparison at that size. Voodoo2 failed to
launch at 800 × 600 on the tested disk. These visits do not establish an
overall speed advantage for Radeon.

With new bots joining at 1024 × 768, the longest gaps reached 217 ms
on the SER9 and 283 ms on the X1. The optional single-model shortcut
setting cut the longest gap to 33 ms on both systems. One sample repeated
in about 42 seconds on the SER9 and one in 60 seconds on the X1. This
changes how opponents look. The [image builder](../../apps/windows/radeon/README.md)
leaves it off unless requested. The tests used temporary diagnostic launches.
They do not establish speaker quality, end-to-end input latency, or
continuous 60 FPS across maps, game types and resolutions.

### December 23 follow-up

The revised RV100 path clears consumed VGA damage, waits for the requested
readback and uses a reusable pixel buffer for large packed surfaces. The
presenter can use overlapping AVX2 loads for small reductions in size.
These trials used the same 1080p physical outputs and 32-bit Quake III
on q3dm7. In the fixed match Daemia, Visor and Major loaded before the
measurement. For the join test the game filled an initially empty map
with bots. The optional single-model setting applied only to the join
rows in this table.

| PC | Match | Guest size | Seconds | Changes/s | Skipped refreshes | Repeated samples |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| SER9 | Fixed | 640 × 480 through 2048 × 1536¹ | 23.9 each | 60.01 | 0 | 0 |
| X1 | Fixed | 1280 × 1024 | 47.9 | 60.03 | 0 | 0 |
| X1 | Fixed | 1600 × 1200 | 47.9 | 60.005 | 2 | 0 |
| X1 | Fixed, simplified transfer | 1600 × 1200 | 47.9 | 59.88 | 7 | 1 |
| X1 | Fixed, simplified transfer | 2048 × 1536 | 47.9 | 59.29 | 27 | 9 |
| SER9 | Joins | 1024 × 768 | 59.8 | 59.99 | 0 | 0 |
| X1 | Joins | 1024 × 768 | 59.8 | 60.04 | 0 | 0 |
| X1 | Joins | 1600 × 1200 | 59.8 | 59.92 | 7 | 0 |
| X1 | Joins | 2048 × 1536 | 59.8 | 59.49 | 24 | 9 |

¹ The SER9 ran 640 × 480, 1024 × 768, 1280 × 1024, 1600 × 1200 and
2048 × 1536. The initial transfer implementation recorded no draws
overlapping a pending transfer on either PC. We removed that scheduling
code. The join runs used the simplified implementation. A separate SER9
run with individual models and deferred loading still paused for 200 ms.

In the Windows 98 SE lab, the game displayed 400 × 300 correctly after
the emulator started honoring the double-scan flag. At 320 × 240,
ATI 9165 rejected the mode and the game drew in the corner of a
640 × 480 desktop. Check both the game log and the visible size. The
[trace analysis options](windows-radeon.md#extended-desktop-and-game-tests)
can reject the fallback even if the game reports fullscreen at 60 FPS.

### PC display refresh and driver comparison

The RV100 renderer now wakes a visible, actively sampled console when a
scanout read finishes. A disconnected or idle display keeps its usual
refresh policy. The X1 repeated the fixed match with this emulator and
the same presenter. The first two rows used the private 9165 image.
The other three used an experimental 9031 driver set on a separate copy
of Windows 98 SE. All five used individual player models and 32-bit color.

| ATI version | Game size | Seconds | Changes/s | Skipped refreshes | Repeated samples |
| --- | --- | ---: | ---: | ---: | ---: |
| 9165 | 1600 × 1200 | 47.86 | 60.046 | 0 | 0 |
| 9165 | 2048 × 1536 | 47.86 | 59.587 | 7 | 15 |
| 9031 | 320 × 240 | 29.91 | 60.044 | 0 | 0 |
| 9031 | 1024 × 768 | 29.91 | 60.041 | 0 | 0 |
| 9031 | 2048 × 1536 | 29.91 | 58.634 | 35 | 7 |

The 9031 game filled the 320 × 240 screen and changed on all 1,796
refreshes. A separate DirectDraw 7 probe on that driver set crashed in
ATI3DUAG.DLL during initialization. The fault persisted after a clean
shutdown and reboot. A separate DOS Quake run on that installation
returned a corrupted 1024 × 768 screen and an unresponsive Start menu.
The 9165 probe initialized but rejected 320 × 200 and 320 × 240 at both
16 and 32 bits. Test DirectDraw separately from GDI and OpenGL. The
image builder keeps the existing driver profiles.

### Compare Radeon with Voodoo2 on the same Windows image

Use fresh copies of one private Windows 98 SE disk with both cards.
Use the same emulator, RAM, audio, power policy and presenter on each
visit. The [comparison tool](../../emulator/tests/win9x/quake3_compare.py)
creates a new directory per card under an existing private `$OUT`.

```sh
probe=emulator/tests/win9x/quake3_compare.py
python3 "$probe" voodoo2 --prepare "$OUT/voodoo2"
python3 "$probe" radeon --prepare "$OUT/radeon"
```

On each disposable disk, put the two generated CFG files in
`C:\Q3ADEMO\DEMOQ3` and the batch file in `C:\`. Start Windows and
run `C:\RBQ3.BAT`. The batch files differ only in the requested GL
library. The game loads q3dm7 with Daemia, Visor and Major at skill 3,
a 125 FPS cap, fullscreen 640 × 480, 16-bit color, depth and textures.
It uses ordinary game time and sound.

Let the match start. For about a minute, alternate the turn direction
every six seconds. Each cycle starts with forward movement, then a
turn and firing. Three seconds in, release forward and tap jump.
Stop firing at five seconds. Release the turn just before changing
direction. After quitting and shutting down, copy `qconsole.log` and
`rbpair.log` from DEMOQ3 into each test directory. Check both logs.

```sh
for card in voodoo2 radeon
do
    python3 "$probe" "$card" --check "$OUT/$card/qconsole.log" "$OUT/$card/rbpair.log"
done
```

Verify the selected card's counters advance in that same interval
and run the [physical display check](#count-visible-changes-during-play)
from the first forward key through the final release. For automated
matches add `--play-events "$OUT/$card/phases.jsonl"` to `--check`.
This checks ten alternating 5.98 second cycles, starting with a right
turn. Each input must fall within 100 ms of its scheduled time. The
trace uses host microseconds and records the two device counters in
Voodoo2, Radeon order. The checker verifies only the selected device
advanced, computes its update rate and reports the two timestamps
for the display check. The counters measure guest activity. Only
the display trace measures visible changes. A capped tie does not
establish spare capacity.

### Matched 16-bit results on the X1 and SER9

On December 23, 2026 UTC each visit covered 59.82 seconds of play.
Both devices drove the same 1280 × 960 viewport on the 1080p output.
All four logs confirmed 16-bit color, depth and textures. The Radeon
driver supplied zero stencil bits and Voodoo2 supplied eight. The
game requested zero on both. We tested Radeon first on the X1 and
Voodoo2 first on the SER9.

| PC | Card | Guest updates/s | Changed / flips | Fewest changes in a second | Missed refreshes | Longest gap | Median guest update to flip |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SER9 | Radeon | 124.93 | 3,590 / 3,590 | 60 | 0 | 16.677 ms | 19.15 ms |
| SER9 | Voodoo2 | 124.95 | 3,589 / 3,589 | 60 | 0 | 16.676 ms | 21.14 ms |
| X1 | Radeon | 124.80 | 3,592 / 3,592 | 60 | 0 | 16.668 ms | 19.11 ms |
| X1 | Voodoo2 | 124.54 | 3,593 / 3,593 | 60 | 0 | 16.670 ms | 21.10 ms |

The guest counts are Radeon updates and Voodoo2 swaps. Every measured
flip showed a changed sample. Each capture covered all of the flips in
that interval. Differences of one flip reflect the measurement boundary.
Radeon showed about 2 ms less time between the presenter receiving a
guest update and the kernel completing the flip. This interval excludes
the input path and rendering before the presenter received the update.
The tests show a tie in visible cadence on both PCs.

#### Reversed order with the timer queue enabled

We repeated these matches with the combined desktop profile and
[deferred timer interrupts](#keeping-windows-time-during-play).
Radeon ran first on SER9 and Voodoo2 first on X1. Both tests used
the same Windows 98 SE installation on each PC. All four runs passed
the input and counter checks, as did the four earlier traces.

| PC | Card | Updates/s | Changed / flips | Longest gap | Median update to flip |
| --- | --- | ---: | ---: | ---: | ---: |
| SER9 | Radeon | 125.00 | 3590 / 3590 | 16.678 ms | 19.09 ms |
| SER9 | Voodoo2 | 125.00 | 3590 / 3590 | 16.678 ms | 21.17 ms |
| X1 | Radeon | 123.51 | 3593 / 3593 | 16.675 ms | 19.12 ms |
| X1 | Voodoo2 | 124.89 | 3593 / 3593 | 16.668 ms | 21.06 ms |

No refreshes were missed in these 59.82 second intervals. Bot
behavior can vary even with matching inputs. The player died five
times on the SER9 Radeon run and once on its Voodoo2 control. Both
cards again reached the display limit. The shorter time after
receipt of a Radeon update does not measure input latency.

### X1 power settings

On AC power the Intel UHD 620 reported 300–317 MHz during a sample
of the 2048 × 1536 game. The maximum was 1100 MHz. We repeated the
fixed match on the same X1 using the wake-up build, 9165, individual
opponent models and the physical 1080p output. Each row covers about
48 seconds. The Windows guest and monitor kept their usual clocks.

| GPU minimum | Game size | Changes/s | Skipped refreshes | Repeated samples |
| --- | --- | ---: | ---: | ---: |
| 300 MHz | 2048 × 1536 | 59.587 | 7 | 15 |
| 600 MHz | 2048 × 1536 | 59.981 | 0 | 3 |
| 800 MHz | 2048 × 1536 | 60.002 | 3 | 0 |
| 600 MHz | 1600 × 1200 | 60.067 | 0 | 0 |
| 800 MHz | 1600 × 1200 | 60.046 | 0 | 0 |
| 800 MHz | 1280 × 1024 | 60.048 | 0 | 0 |

Both higher minima left three gaps at 2048 × 1536. Setting the CPU
energy preference to performance with a 600 MHz GPU minimum produced
eight skipped refreshes at that size. Leave the CPU settings unchanged.

The verified Windows Radeon launch now requests a 900 MHz minimum on AC
for the tested i915 device (8086:5917) when its minimum is 300 MHz.
The guest service restores that setting on disconnect from AC or guest
exit, including forced stops. Test power transitions separately from
frame timing. The physical tests used a disposable session and a private
restore marker. Battery transitions and forced stops used simulated
device files.

On Windows 95 the staged 9031 profile passed all ten DirectDraw 7
mode switches from 320 × 200 through 640 × 480 at 16 and 32 bits.
The capture size matched each request. On Windows 98 SE, 9165 accepted
320 × 256 and 328 × 240 in a GDI test of additional timings. It still
rejected 320 × 200 and 320 × 240. The 9031 DirectDraw initialization
fault on Windows 98 SE reproduced with both KVM and TCG.

### PC Radeon frame slots

The emulator and presenter can now keep a complete frame stable while
the CPU resizes it for the monitor. The PC Radeon backend offers
`frame-slots-v1` over the existing display socket. If the presenter
accepts, the shared surface can hold the regular desktop and three
full-size frames. A flip retains its slot until a matching release or
a surface change. Moving between frames keeps the remote input session
on the same screen. Unmodified peers keep the original protocol.

The shared image always has four bytes per visible pixel. At 2160 × 1350
Windows uses an 8704-byte pitch. Copy 8640 bytes from each row into
the slot and leave out the 64 bytes of padding. The shared mapping is
46,656,000 bytes with three slots plus the regular desktop. A mapping
of 11,664,000 bytes at that size carries only the regular desktop and
does not enable the parallel frame scaler. Both mappings advertise a
stride of 8640 bytes. Check the size as well as the stride.

The presenter can retain a 4K game frame in either orientation. Each
page including its guest pitch is limited to 32 MiB for this path.
At 3840 × 2160 or 2160 × 3840 the base image and three slots share a
132,710,400-byte mapping. Check that the trace shows frame messages
and valid guest samples. A 4K game on a 1080p monitor still requires
scaling. Count its completed changes at the actual output size.

On x86 with SSE2 the emulator uses streaming stores for padded frames
of at least 1 MiB when the destination and visible rows align to 64
bytes. A store fence completes the copy before the slot is published.
Other padded frames use a copy per row. Contiguous frames still use
one copy. Run `qtest_x86_radeon.py --group slots` for the 1440 × 2560
and 2160 × 1350 padded cases, a 1368 × 768 row ending in half a cache
line and the small unpadded case. The checks include delayed releases,
partial redraw, resize and reconnect.

On the X1 we verified the four-image mapping during one Windows 98 SE
Local Play match on q3dm7 at 2160 × 1350. The 1920 × 1080 panel showed
a 1728 × 1080 viewport. The game issued 5349 direct presents in 59.834
seconds. The display completed 3593 flips with no skipped refreshes.
3568 sampled views changed, or 59.632 per second. The slowest rolling
second had 36 changes. All 25 repeated samples had fresh guest updates
between 23.27 and 24.29 seconds into play. The longest gap between
changes was 166.53 ms. The first local player death in the server log
was near this interval. The log alone cannot identify the repeated view.

The presenter compared the actual outgoing and pending buffers.
The median comparison checked one position. The slowest took 206 µs.
Windows responded to Start after exit and shut down. The earlier
single-image run lost pixel measurement partway through. This test
does not establish a frame rate improvement over that run.

Run `emulator/tests/qtest_x86_radeon.py` with `--qemu` and `--support`
on Linux. It exercises the original single image, all slots held,
delayed releases, partial writes, mode changes and reconnection. The
presenter tests also check the displayed pixels and remote generation.

We repeated the three-bot match on the X1 with individual models loaded
before measurement, Windows 98 SE, ATI 9165, 32-bit color and sound.
These rows use the final paired build and a 1080p panel near 60 Hz.
The counts use completed physical flips with changed RGB samples.

| GPU minimum | Game size | Seconds | Changed / flips | Changes/s | Fewest in 1 s | Skipped | Repeated | Longest gap |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 600 MHz | 1280 × 1024 | 47.86 | 2,874 / 2,874 | 60.049 | 60 | 0 | 0 | 16.67 ms |
| 600 MHz | 1600 × 1200 | 47.86 | 2,853 / 2,874 | 59.607 | 39 | 0 | 21 | 366.37 ms |
| 600 MHz | 2048 × 1536 | 47.86 | 2,873 / 2,873 | 60.023 | 59 | 1 | 0 | 33.30 ms |
| 900 MHz | 1600 × 1200 | 65.81 | 3,952 / 3,952 | 60.051 | 60 | 0 | 0 | 16.67 ms |
| 900 MHz | 2048 × 1536 | 65.82 | 3,951 / 3,951 | 60.029 | 58 | 2 | 0 | 33.31 ms |

At 2048 × 1536 the earlier 600 MHz run had three repeats. Two runs
with separate frames each missed one refresh and repeated no samples.
Raising the GPU minimum to 900 MHz still left two missed refreshes over
a longer interval. These runs used the original single-threaded scaler.

At 1600 × 1200 the 21 repeats were consecutive, starting 11.98 seconds
into play. The guest sent new updates during the entire pause. The
console showed a death and the image changed shortly after the next
fire input. We could not verify the exact time of death. The earlier
600 MHz test of the new protocol passed every refresh at that size.
Count the pause in the results.

### High-resolution play with two scaling threads

On hosts with at least four logical CPUs, the presenter divides a
downscaled immutable frame into two horizontal sections when the
clipped damage covers at least 1,048,576 output pixels. For horizontal
reductions greater than 2:1 the minimum is 524,288 pixels. A portrait
1440 × 2560 game scaled to 608 × 1080 qualifies even though it uses
only part of a landscape display. A persistent worker processes the
lower rows. The presenter waits for
both sections before applying overlays and drawing the cursor. A
single-threaded fallback handles smaller regions and older senders.
The pixel test compares full and partial results including untouched
padding across changes of resolution.

We compared power settings on the physical X1 with Windows 98 SE,
ATI 9165 and system OpenGL in 32-bit color. Each run used a fresh
copy of the same disk and the same movement, turning, jumping and
firing sequence. Daemia, Visor and Major joined the q3dm7 match at
skill 3 before the measured interval. The 1080p panel ran near 60 Hz.
The guest ran Quake III at 2048 × 1536 in ordinary game time with audio
recorded to a file. All three rows used the same emulator and presenter.

| GPU minimum | Seconds | Changed / flips | Changes/s | Fewest in 1 s | Skipped | Longest gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 900 MHz | 119.66 | 7,186 / 7,186 | 60.052 | 60 | 0 | 16.67 ms |
| 900 MHz | 119.66 | 7,185 / 7,185 | 60.045 | 60 | 0 | 16.67 ms |
| 600 MHz | 119.66 | 7,180 / 7,180 | 60.003 | 57 | 6 | 33.32 ms |

The two 900 MHz sessions produced fewer guest updates per second than
the 600 MHz control, but met more display deadlines. The 900 MHz floor
is scoped to the tested Intel device on AC, with the stock 300 MHz
minimum and a maximum of at least 900 MHz. We left the maximum, thermal
controls and CPU policy unchanged.

An earlier two-thread build at 600 MHz missed two refreshes at
2048 × 1536 in 65.81 seconds. At 1600 × 1200 it missed none, but
32 samples repeated over another 65.81 seconds. The longest interval
without a changed sample was 416 ms. The guest continued to produce
updates and reported three player deaths. Their timing was unavailable.
This remains an unresolved pause.

### Expanded 9138 image on the X1 and SER9

On December 23 we tested the [57-size Windows 98 SE profile](../../apps/windows/radeon/README.md#windows-98-se-low-game-resolutions)
with the same 9165 3D libraries. We played q3dm7 in normal time with
Daemia, Visor and Major at skill 3, individual models, sound, repeated
movement, turning, firing and jumps. The presenter used automatic
scaling on physical 1080p outputs near 60 Hz. Each row covers 59.82
to 59.83 seconds. The X1 used a 900 MHz minimum on AC.

| PC | Graphics and color | Game size | Changes / flips | Changes/s | Missed | Longest gap |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| X1 | Voodoo2 16-bit | 640 × 480 | 3,592 / 3,592 | 60.044 | 0 | 16.67 ms |
| X1 | Radeon 32-bit | 640 × 480 | 3,592 / 3,592 | 60.043 | 0 | 16.67 ms |
| X1 | Radeon 32-bit | 1024 × 768 | 3,593 / 3,593 | 60.060 | 0 | 16.67 ms |
| X1 | Radeon 32-bit | 2048 × 1536 | 3,588 / 3,588 | 59.967 | 5 | 33.31 ms |
| SER9 | Voodoo2 16-bit | 640 × 480 | 3,582 / 3,589 | 59.877 | 0 | 100.00 ms |
| SER9 | Radeon 32-bit | 640 × 480 | 3,589 / 3,589 | 59.994 | 0 | 16.68 ms |
| SER9 | Radeon 32-bit | 1024 × 768 | 3,589 / 3,589 | 59.992 | 0 | 16.68 ms |
| SER9 | Radeon 32-bit | 2048 × 1536 | 3,547 / 3,578 | 59.291 | 12 | 733.41 ms |

Both cards reached the X1 display limit at 640 × 480. The SER9 Voodoo2
run repeated seven samples. Earlier Voodoo2 runs changed every refresh.
These tests do not show a consistent speed lead at the common size.

At 2048 × 1536 a diagnostic captured the SER9 death scoreboard after
eight repeated samples. The capture itself took 260 ms and overlapped
all twelve missed refreshes. Keep that run separate from measurements
with no screenshot during play.

Fresh 2048 × 1536 matches of about 120 seconds each missed no refreshes
on either PC. The X1 at a temporary 1100 MHz minimum repeated 3 of 7,186
samples with a 33.32 ms maximum gap. The SER9 repeated 6 of 7,179 with
a 100.01 ms maximum. Every repeat had a new guest update. The samples
cannot distinguish identical game frames from a stale buffer on their
own. Keep the 900 MHz policy until a matched comparison shows a benefit.

### All 12 Quake III presets on the expanded 9138 image

The X1 and SER9 ran the same three-bot match on disposable Windows 98 SE
copies. We used KVM, Radeon system OpenGL, individual models, sound,
movement, firing and jumps. Both hosts drove 1080p outputs at about 60 Hz.
The X1 used the 900 MHz AC minimum. We checked the requested game size at
both ends of each interval, counted changed samples on completed flips
and checked Start after each game. Captures were outside the measured
interval. Each short interval was about 18 seconds. The longer interval
was about 120 seconds.

| Quake III size | X1 changes / flips | SER9 changes / flips | Seconds per PC |
| --- | ---: | ---: | ---: |
| 320 × 240 | 1,077 / 1,077 | 1,077 / 1,077 | 18 |
| 400 × 300 | 1,077 / 1,077 | 1,077 / 1,077 | 18 |
| 512 × 384 | 1,078 / 1,078 | 1,077 / 1,077 | 18 |
| 640 × 480 | 1,077 / 1,077 | 1,077 / 1,077 | 18 |
| 800 × 600 | 1,078 / 1,078 | 1,077 / 1,077 | 18 |
| 960 × 720 | 1,077 / 1,077 | 1,077 / 1,077 | 18 |
| 1024 × 768 | 1,078 / 1,078 | 1,077 / 1,077 | 18 |
| 1152 × 864 | 1,076 / 1,077 | 1,077 / 1,077 | 18 |
| 1280 × 1024 | 1,078 / 1,078 | 1,077 / 1,077 | 18 |
| 1600 × 1200 | 1,078 / 1,078 | 1,077 / 1,077 | 18 |
| 856 × 480 | 1,077 / 1,077 | 1,077 / 1,077 | 18 |
| 2048 × 1536 | 7,164 / 7,184 | 7,177 / 7,179 | 120 |

No short test skipped a refresh. At 1152 × 864 the X1 repeated one
sample despite new damage. Its longest gap was 33.30 ms. The remaining
short tests changed every refresh on both machines. These runs do not
establish sustained performance.

At 2048 × 1536 the X1 produced 86.0 guest updates/s. The screen changed
59.868 times/s, with two missed refreshes, 20 repeated samples and a
349.72 ms longest gap. One update reached the presenter 17.27 ms after
the last flip. The SER9 produced 124.93 guest updates/s. The screen
changed 59.983 times/s, with no skips, two repeats and a 33.33 ms longest
gap. Every repeat on both machines had new damage. A repeated sample
alone cannot identify a frozen display.

The AVX2 scaler prepares horizontal taps once per region. In the long
matches the median time from both a free flip slot and new damage to
submission was 4.25 ms on the X1 and 1.53 ms on the SER9. Earlier
runs with the old scaler measured 4.87 ms and 1.77 ms.
Gameplay varied. The tests do not isolate the scaler's effect on skips.
A separate CPU benchmark reproduced all 12 output hashes.

In a separate diagnostic match on the X1, all 57 repeated screen
samples coincided with fresh rendered frames. In 53 cases the two
central source grids were unchanged. Four had a difference in the
denser source grid. Those observations cannot explain the holds in
other matches. The earlier Voodoo2 comparison and the stalls during
late arrivals remain relevant when choosing the default.

### Opponents joining at 1024 × 768

The game filled a four-player match using `bot_minplayers 4`. In each
case the X1 used the 600 MHz minimum and the same input sequence. Each
measurement covered about 60 seconds. The two matches drew different bots.

| Player models | Changes/s | Fewest in 1 s | Skipped | Repeated | Longest gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| Individual | 59.524 | 43 | 30 | 1 | 299.77 ms |
| Single | 60.044 | 60 | 0 | 0 | 16.67 ms |

During the first match the next guest updates arrived 282 and 225 ms
after the preceding flips. Composing and submitting each frame took
about 1 ms once the corresponding update arrived. With `cg_forceModel 1` the
output changed on all 3,592 flips. This setting changes opponent models.
It remains optional. This comparison does not establish a general
performance advantage over Voodoo2.

### Quake III player preloading

The optional `--quake3 --bot-match` [image switches](../../apps/windows/radeon/README.md)
add a local q3dm7 match. The demo cycles through six player appearances on
map startup, restores the saved settings and lets the game fill three
bot slots. This moves model loading to the start of this match. It can
still pause before play or when loading assets outside this set.

We used Windows 98 SE, ATI 9165, the PC frame slots and system OpenGL at
1024 × 768, 32-bit color. The two physical displays ran at 1080p near
60 Hz. We measured the changed RGB grid on completed flips while moving,
turning, jumping and firing at normal game speed. The X1 used a 600 MHz
GPU minimum on AC. The SER9 used its normal power settings.

| PC and test | Seconds | Changes/s | Fewest in 1 s | Skipped | Repeated | Longest gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| X1, named bots, load on join | 41.88 | 59.460 | 48 | 24 | 0 | 216.50 ms |
| X1, named bots, preload | 41.88 | 60.057 | 60 | 0 | 0 | 16.67 ms |
| X1, bot match shortcut | 59.82 | 60.043 | 60 | 0 | 0 | 16.67 ms |
| SER9, bot match shortcut | 59.83 | 60.007 | 60 | 0 | 0 | 16.68 ms |

For the named pair, Stripe, Visor and Daemia joined at skill 3 in that
order. Preloading ran first. Both runs used identical wait commands.
In the shortcut tests, the game chose different bots. On both PCs the
game saved and restored the Krusade skin and kept individual models.
Audio samples were present in the recording throughout each run.
We did not measure speakers or audio latency. The table excludes startup.
The interval from the desktop probe through entering the Run command,
loading the map and taking a reference capture to the first movement
was 12.82 seconds on the X1 and 11.14 seconds on the SER9.

For new input measurements use the [keyed arrival test](#local-play-across-maps).
The original pair queued movement commands behind the scripted waits.
To reproduce that earlier pair, prepare six command files on the host.

```sh
python3 emulator/tests/win9x/quake3_joins.py --prepare "$WORK/joins"
```

Use a disposable demo installation. Copy the six files to
`C:\Q3ADEMO\DEMOQ3`. From `C:\Q3ADEMO`, run the following commands
one at a time. After each launch, start moving as soon as the map loads,
continue for at least 42 seconds, then quit normally. Copy
`DEMOQ3\qconsole.log` out after each game before the next run overwrites it.

```bat
quake3.exe +set r_glDriver opengl32 +set r_mode 6 +set com_introplayed 1 +exec rbplay6b.cfg
quake3.exe +set r_glDriver opengl32 +set r_mode 6 +set com_introplayed 1 +exec rbplay6a.cfg
```

Check the on-demand log first and the preload log second. The check
requires the default player name, the correct renderer and mode, the
test skin before and after preloading, the expected player meshes and
the three arrivals. A console buffer overflow invalidates the run.

```sh
python3 emulator/tests/win9x/quake3_joins.py --check "$WORK/game6a.log" "$WORK/game6b.log"
```

Check [physical display changes](#count-visible-changes-during-play)
separately. To repeat the comparison at the highest preset, use
`+set r_mode 10` in both commands with the same configuration files.
Add `--r-mode 10` to the log checker and use `--expect-size 2048 1536`
in the display check. The checker rejects unexpected mode changes.

### Large Radeon flips under KVM

On Windows 98 SE, a 2048 × 1536 frame in 32-bit color occupies 12 MiB.
Comparing the completed frame with video memory reads 24 MiB. The x86
Radeon now checks KVM and VGA writes first. It can skip the byte comparison
for a complete, page-aligned packed flip of at least 4 MiB when VGA alone
is tracking writes. A write, a lost part of the dirty bitmap or an
overlapping texture check can force the full comparison. Translated guests
retain the previous comparison.

On the X1 an instrumented build still compared all the bytes. During
59.83 seconds of play it found 5,117 clean cases in 5,230 checks. All
5,117 matched. Run the additional CPU write test on a KVM-capable host
with the x86 Radeon build and its support tree.

```sh
python3 emulator/tests/qtest_x86_radeon.py --qemu "$QEMU" --support "$SUPPORT" --kvm-flips
```

The test writes the last pixel with an emulated PC's CPU, then draws a
triangle elsewhere. Both changes survived readback with and without a
display refresh between the write and draw.

The two-minute matches below used all three individual opponent models
from the start, continuous input, normal game time, stereo audio capture
and the same 1080p outputs as the preset sweep. The X1 ran with a 900 MHz
GPU minimum on AC. The guest rate counts Radeon updates. A change is a
different sample of the game view at a completed physical flip.

| PC at 2048 × 1536 | Guest updates/s | Changes / flips | Changes/s | Skips | Longest gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| X1, earlier | 86.00 | 7,164 / 7,184 | 59.868 | 2 | 349.72 ms |
| X1, write tracking | 100.19 | 7,146 / 7,186 | 59.717 | 0 | 399.68 ms |
| SER9, earlier | 124.93 | 7,177 / 7,179 | 59.983 | 0 | 33.33 ms |
| SER9, write tracking | 124.93 | 7,179 / 7,179 | 60.001 | 0 | 16.68 ms |

On the X1 the 99th percentile time between incoming updates fell from
17.32 to 16.53 ms. All 40 repeated samples had fresh guest updates.
They clustered around 16.6 and 83.8 seconds. The matches varied. The
higher guest rate alone cannot establish smoother play.

Both PCs repeated the fixed match at 1152 × 864, 1280 × 1024 and
1600 × 1200 for about 36 seconds each. The X1 changed on all 6,466
physical flips and the SER9 on all 6,462. Each run had at least 60
changes in every rolling second. Only the two larger sizes reach
the 4 MiB threshold.

A separate X1 diagnostic captured the guest when the sample repeated
five times. At 154.54 seconds the screen showed the scoreboard after
Major killed the player. Applying the presenter scaler and the recorded
viewport to the screenshot reproduced the display sample for all 29
consecutive updates, including the six before capture. The screenshot
took 745 ms to save. All 38 missed refreshes in this diagnostic fell
inside the capture. It cannot establish sustained performance or explain
the different repeated samples in the two-minute match.

### Opponents joining at 2048 × 1536

The same two PCs also ran the [named pair](#quake-iii-player-preloading)
on the updated KVM build. The game used the same three individual
opponents, order, input sequence and delays in both matches. Each
measurement lasted 59.83 seconds. Preloading ran first. The logs
confirmed the renderer, requested size, model lists, arrivals and
restoration of the player's original skin.

| PC | Model loading | Changes / flips | Skips | Repeats | Longest gap |
| --- | --- | ---: | ---: | ---: | ---: |
| X1 | On demand | 3,583 / 3,583 | 10 | 0 | 99.91 ms |
| X1 | Preload | 3,591 / 3,592 | 0 | 1 | 33.32 ms |
| SER9 | On demand | 3,573 / 3,573 | 16 | 0 | 183.33 ms |
| SER9 | Preload | 3,590 / 3,590 | 0 | 0 | 16.68 ms |

On demand, both machines had three long gaps between guest updates.
The longest was 107.67 ms on the X1 and 189.03 ms on the SER9. Preloading
removed the missed refreshes in this pair. The remaining X1 repeat had
new guest damage. This test covers the demo roster on q3dm7. It leaves
other maps, unprepared opponents and the Voodoo2 comparison open.

### Local Play across maps

Use `--quake3 --local-play` on a new private Windows 98 SE Radeon demo
image. The shortcut opens the menu and keeps the saved resolution. It
cycles through six free-for-all appearances on each map. These can be
visible while the game restores the original player. It adds no bots.
The fixed Bot Match shortcut is a separate option.

To measure arrivals during play, generate test files outside the
image. Use a fresh copy with no saved settings. These files include a
test `q3config.cfg` and must stay off user disks.

```sh
python3 emulator/tests/win9x/quake3_joins.py --r-mode 10 --prepare-local "$NEW_DIR"
```

Copy the two test files into `C:\Q3ADEMO\DEMOQ3` on the disposable
disk. Launch **Quake III Local Play (Radeon)** once. Enter
`/map q3tourney2` in the console. Wait for the original player to
return, enter `/exec rbtest.cfg` and close the console. Turn for about
half a second, release the key and press F5. This logs the new angle.
Wait three seconds and start measuring. Move, turn, jump and fire.
Press F6, F7 and F8 about 8, 14 and 20 seconds into play to bring in
Stripe, Visor and Daemia. Stop measuring after 30 seconds. Enter
`/disconnect` and repeat from the menu on q3dm7, q3dm1 and q3dm17.
Quit and shut down Windows. Check both logs together.

```sh
python3 emulator/tests/win9x/quake3_joins.py --r-mode 10 \
  --check-local "$DIR/qconsole.log" "$DIR/rbmatch.log"
```

The checker pairs the maps, verifies the Radeon renderer and mode,
checks six appearance changes and the restored player, and requires
a changed angle before the first of three named arrivals. It accepts
the intentional disconnect between maps after the last join. Review
the map list and [display trace](#count-visible-changes-during-play)
separately.

Add `--play-events "$DIR/phases.jsonl"` to `--check-local` to compare
the time between the first and third commands with the time between
their arrivals in the server log. Record one JSON object per line.
Use monotonic host microseconds in `us`. Set `phase` to `start` and
`end` with the map name in `mode` around each play interval. Between
them record `phase` as `key`, the Linux key code in `key` and 1 for
press or 0 for release in `down`. Press F6, F7 and F8 once each in
order (codes 64, 65 and 66). Space the commands well apart because
the server logs only whole seconds. This comparison includes any
difference in join delays. Measure frame cadence independently.

For a one-minute match with three late arrivals, check the saved files
before scheduling another run.

```sh
python3 emulator/tests/win9x/quake3_joins.py \
  --check-local "$DIR/game.log" "$DIR/server.txt" --play-events "$DIR/phases.jsonl" \
  --single-map q3dm7 --custom-size 2160x1350 --require-direct --check-minute
```

For a new image built with `--fit-menus`, add `--require-menu-driver`.
It checks for one successful load of `rbq3gl.dll` at startup and rejects
a fallback to the system driver. Both can report the same Radeon renderer.

The check expects ten 5.98-second cycles with 86 press and release
events. Press F6, F7 and F8 at 2.3 seconds into cycles 2, 5 and 8.
Release each after 80 ms. Record the guest size and both card counters
in the start event and the final counters in a counts event after the
end. Only the Radeon counter should advance. The output gives the
host interval for the display trace. `match_local_deaths` lists the
local player's deaths during the whole match in server minutes and
seconds. It includes time outside the measured interval. Keep all
frames even if the player dies or the camera stops.

For a separate respawn check on a temporary disk, add `--respawn` to
`--prepare-local` and to the command above. Use the same custom size for
both. Finish the ordinary minute first. Keep logging display samples.
The extra bindings make F9 request an in-game death and F10 report
the current view. They apply only to the test configuration.

Record `life_start` with the map, size and graphics counters. Hold right and
forward for ten seconds. At two seconds mark `fall` and tap F9 for 90 ms.
At four seconds mark `return` and press fire for 250 ms. At 4.5 seconds
jump for 150 ms. Mark `alive` at 5.5 seconds and tap F10 for 90 ms.
Hold fire from 5.8 to 9.5 seconds, then tap F10 for 90 ms. Release
forward and right at ten seconds, record `life_end` with the map, then
record `life_counts` with the final counters. Save each key transition
on the same monotonic clock as the preceding minute.

The verifier checks the server's local death time against the last bot
join, both view samples after the respawn input, the key timings and
both graphics counters. Use the
reported event times to measure the whole interval, the death view
and the movement following it separately. Keep repeated samples and
missed refreshes in the totals.

On a ThinkPad X1 with the development renderer in `08a0083`, Windows
98 SE ran q3dm7 at 2560 × 1600 on a 1920 × 1080 panel at 60.049 Hz.
The normal minute had 3,592 changed display samples in 59.834 seconds
with one skipped refresh at 47.425 seconds. The longest gap was 33.308 ms.
The following 10.007 seconds including death and respawn had 601 changed
samples, zero skips and a longest gap of 16.667 ms. These numbers describe
one run on AC power with a temporary 900 MHz GPU minimum. Sample changes
measure visible motion at the display flips. They do not measure input lag.

To isolate Windows timing, run the [clock probe](#windows-clock-check)
in a separate replay of the same workload.

For a control, use another fresh copy. Add `--on-demand` to both
commands and copy all three generated files. This replaces
`rb3load.cfg` only on that copy, retaining setup waits and removing
the model changes. Run the same maps in the same order.

**Timing correction.** The earlier `--prepare` pair and the original
four-file local test scheduled arrivals with `wait`. In a lab replay
Quake queued two input checks until after all three arrival commands.
Both returned the original position and angle. The earlier display
counts stand, but those runs cannot show when movement began. The
keyed test keeps delays out of the game command queue during play.

On December 23, 2026 UTC both PCs ran the scaled 9138 Windows 98 SE
image with KVM, 128 MiB, audio, a 125 FPS cap and 2048 × 1536 fullscreen.
The output was 1920 × 1080 near 60 Hz. Each row covers 29.91–29.92 s of
normal game time after map loading and model setup. We confirmed a
turn before the first arrival on every map.

| Map with preload | X1 changes / flips | X1 max gap | SER9 changes / flips | SER9 max gap |
| --- | ---: | ---: | ---: | ---: |
| q3tourney2 | 1,796 / 1,796 | 16.67 ms | 1,795 / 1,795 | 16.68 ms |
| q3dm7 | 1,796 / 1,796 | 16.67 ms | 1,795 / 1,795 | 16.68 ms |
| q3dm1 | 1,796 / 1,796 | 16.67 ms | 1,795 / 1,795 | 16.68 ms |
| q3dm17 | 1,654 / 1,797 | 1,215.69 ms | 1,480 / 1,794 | 1,216.63 ms |

Neither display skipped a refresh between flips. All six runs on the
first three maps had at least 60 changes in every rolling second.
On q3dm17 the game logged two falls on the X1 and five on the SER9.
Keep all repeated views in the counts, including death screens.
Both machines had rolling seconds with no change on this map.

In separate 42-second q3dm17 diagnostics, the presenter saved a small
sample of the displayed buffer when the pixel grid repeated. All 474
repeats on the X1 and 456 on the SER9 matched samples showing a death
scoreboard. Each had a new guest update. Neither display skipped a
refresh. This identifies the views in those diagnostics only. Capturing
a sample took up to 3.33 ms. We excluded those runs from the tables.

| Control without preload | X1 skips | X1 max gap | SER9 skips | SER9 max gap |
| --- | ---: | ---: | ---: | ---: |
| q3tourney2 | 54 | 349.71 ms | 35 | 233.33 ms |
| q3dm7 | 8 | 66.62 ms | 7 | 100.00 ms |

Gaps clustered at all three arrivals. On the first map both systems
made 7,922 disk reads during the control and nine during preload play.
On q3dm7 the X1 missed eight refreshes even with no reads, so disk
traffic alone cannot explain the difference. Map startup costs are
outside these windows. The tests cover a known local roster.

In a separate X1 test, loading Stripe, Visor and Daemia on demand
caused 7,922 guest disk reads and 52 missed refreshes. The paired
preload had zero reads during play and no missed refreshes. Tracing
the reads on another visit located 7,816 single-sector reads in the
demo archive. Doubling RAM to 256 MiB left that count unchanged.
This evidence covers the demo's local roster. Other assets, team play,
network opponents and other games need their own measurements.

### Widescreen Local Play

Use `--custom-size 1920x1080` or `--custom-size 2048x1152` in place of
`--r-mode 10` in **both** Local Play commands above. This selects mode
−1, sets the width, height and square pixel aspect, and checks the
fullscreen dimensions reported by the game at startup and on each map.

We used the scaled Windows 98 SE image, the Local Play shortcut, audio,
movement, firing, turns and three keyed joins per map on the same
1080p displays. Each sample covers about 41.88 seconds of normal game
time after loading. The 1920 run used the earlier emulator. The 2048
run used an earlier version of the wider back-buffer fix. The two
runs used different resolutions and cannot isolate the effect of the fix.

| Guest size | Map | X1 changes / flips | X1 longest gap | SER9 changes / flips | SER9 longest gap |
| --- | --- | ---: | ---: | ---: | ---: |
| 1920 × 1080 | q3dm7 | 2515 / 2515 | 16.67 ms | 2512 / 2513 | 33.33 ms |
| 1920 × 1080 | q3tourney2 | 2467 / 2515 | 376.37 ms | 2512 / 2513 | 29.54 ms |
| 1920 × 1080 | q3dm1 | 2515 / 2515 | 16.67 ms | 2513 / 2513 | 16.68 ms |
| 2048 × 1152 | q3dm7 | 2515 / 2515 | 16.67 ms | 2511 / 2513 | 38.64 ms |
| 2048 × 1152 | q3tourney2 | 2515 / 2515 | 16.67 ms | 2512 / 2513 | 33.33 ms |
| 2048 × 1152 | q3dm1 | 2515 / 2515 | 16.67 ms | 2502 / 2513 | 166.66 ms |

Neither display skipped a refresh. All 64 repeated pixel samples had
new guest updates. The logs record player deaths on the
maps with the longest holds. We did not record images for every repeat,
so their causes remain uncertain. Some one-second intervals had fewer
than 60 visible changes.

#### Starting above 2048 pixels wide

With the original Windows 98 SE OpenGL library, starting directly at
2560 × 1440 or 2560 × 1600 failed pixel format selection. On a new
expanded or scaled 9138 image, add `--wide-opengl --quake3 --local-play`
to the builder. Choose a resolution installed on the image. Local Play
then starts at the saved size. We verified direct startup, a turn,
three bot arrivals and two maps at both sizes with Windows 98 SE KVM.

Use `--custom-size 2560x1600` on both Local Play test commands. Add
`--require-direct` to `--check-local` to require a single renderer
initialization before the first map and reject the video restart script.
Check the game and server logs. The menu alone can produce high frame counts.

For a fixed size at startup, add `--local-size WIDTHxHEIGHT` to a
Windows 98 SE Local Play build with an expanded 9138 profile. Use
`--wide-opengl` above 2048 on either axis. Check the shortcut against
the final set of installed desktop timings after any substitutions.
Test direct startup from the Start menu with a fresh game configuration.
The launch should select the requested size without a video restart.

For portrait sizes, verify the right edge of each menu item and compare
the scene above and behind the status bar during a turn. Check the
ammo and player icons against the same game in landscape. In the
[Local Play menu driver](windows-radeon.md#portrait-menus-in-local-play)
check, require the console to show the `rbq3gl` driver and the Radeon
renderer. Open Choose Level and check the rightmost map and Fight.
Return to the main menu, start a game and check the pause panel over
the level. Resume and verify the view still turns. Check the main menu
again after leaving the match. The original 7.7.0 shortcut uses
`opengl32` and still clips at 1440 × 2560.

Compare two saved fullscreen captures from before and after a large
turn in a textured area, outside the performance measurement interval.

```sh
python3 emulator/tests/win9x/check_quake3_turn.py 1440x2560 "$before" "$after"
```

The checker flags 64-pixel strips that have one color in either image
or fewer than one in eight pixels changing by at least four values in
any RGB channel. It exits with status 1 for a size mismatch or a strip
requiring review. A blank alternating page can change every pixel.
A fixed overlay can cause a warning even on a working card. Inspect
the reported areas and the menu. This check cannot measure FPS.

For a different panel, see the [builder options](../../apps/windows/radeon/README.md).

For a fixed-size shortcut with the original OpenGL library, use
`--quake3 --local-play --local-wide 2560x1600`. This starts at mode 6
even when the saved setting is −1. It runs the local setup, yields
20 times for renderer initialization, sets the requested custom
dimensions and restarts video before the first map. Omit
`--require-direct` for that test. The checker allows one initial
1024 × 768 context for `rb3wide.cfg`, followed by the requested
size in the menu and every match.

#### Earlier tests with the fixed-size shortcut

Before the frame copy optimizations, q3dm7, q3tourney2 and q3dm1 each
produced 2,154 changed frames on 2,154 physical flips on the SER9 in
35.9 seconds at 2560 × 1600.
The longest gap was 16.68 ms. The X1 initially showed 48.27 and 47.35
changes per second on the first two maps, with 422 and 456 skipped
refreshes. Its third map had an incomplete display trace. These runs
used a 1920 × 1080 output, so the presenter scaled the guest image.

After optimizing copies and checking guest writes under KVM, we
repeated the same input and bot joins on 1080p displays. The guest
rendered at 2560 × 1600 in 32-bit color. The table includes the
first movement key and about 35.9 seconds of play on each map.

| Map | X1 changes / flips | X1 skips | X1 longest gap | SER9 changes / flips | SER9 skips | SER9 longest gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| q3dm7 | 2,155 / 2,156 | 0 | 22.44 ms | 2,153 / 2,153 | 0 | 16.68 ms |
| q3tourney2 | 2,155 / 2,156 | 0 | 23.06 ms | 2,152 / 2,154 | 0 | 35.53 ms |
| q3dm1 | 2,156 / 2,156 | 0 | 16.67 ms | 2,154 / 2,154 | 0 | 16.68 ms |

Guest updates ranged from 80.32 to 85.36 per second on the X1 and
124.85 to 124.94 on the SER9. Visible changes averaged 60.028 and
59.972 per second respectively. Some one-second windows had
fewer than 60 changes.

The X1 sampler stopped during q3dm1 when a sample exceeded its 1 ms
limit. The X1 q3dm1 row uses a separate fresh boot. For a single
match add `--single-map q3dm1` to `--check-local`. This verifies that
exact match. Omit the option to require at least two maps and check
the transitions.

#### Saved 2560 × 1600 setting on the X1 and SER9

Both PCs started directly at the saved size using the updated Windows
98 SE driver and the eight-row alignment fix. Each match covers about
35.9 seconds of movement, turns, firing and three opponent arrivals
after map loading and local model preparation. The 32-bit game was
scaled to 1728 × 1080 on a 1920 × 1080 output. We paired sampled
image changes with physical display flips. The X1 used a temporary
900 MHz GPU minimum on AC.

| PC | Map | Guest updates/s | Changes / flips | Skipped refreshes | Longest flip interval | Minimum changes in 1 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| X1 | q3dm7 | 83.14 | 2,154 / 2,154 | 2 | 33.305 ms | 58 |
| X1 | q3tourney2 | 80.35 | 2,156 / 2,156 | 0 | 16.668 ms | 60 |
| X1 | q3dm1 | 80.38 | 2,156 / 2,156 | 0 | 16.668 ms | 60 |
| SER9 | q3dm7 | 124.91 | 2,154 / 2,155 | 0 | 17.909 ms | 59 |
| SER9 | q3tourney2 | 124.91 | 2,154 / 2,154 | 0 | 16.677 ms | 60 |
| SER9 | q3dm1 | 124.89 | 2,154 / 2,154 | 0 | 16.677 ms | 60 |

Both X1 misses came during the first turn on q3dm7, before the
first bot joined. The SER9 repeated one sampled image just after
the first key. The other four matches had at least 60 changes in
each rolling second. These results describe short local matches on
1080p displays. They exclude loading and do not cover new models
arriving without preparation.

#### Paired-row scaler comparison

For a lab comparison only, launch the presenter with
`RB_PRESENT_PAIRED_ROWS=1`. On AVX2 hosts this lets two adjacent output
rows share one filtered source row when downscaling through 2:1.
Leave the variable unset for the existing scaler. The same option works
with [scale_bench.c](../../presenter/tools/scale_bench.c).

On the same Windows 98 SE image and 1080p outputs, we repeated the
three 2560 × 1600 matches above. The experiment used a build with
paired rows enabled. We added the opt-in switch after testing.

| PC | Median of three submission medians | Changed / flips | Missed refreshes | Longest change gap |
| --- | ---: | ---: | ---: | ---: |
| X1, existing | 5.76 ms | 6,466 / 6,466 | 2 | 33.31 ms |
| X1, paired | 5.03 ms | 6,415 / 6,415 | 53 | 33.32 ms |
| SER9, existing | 2.05 ms | 6,462 / 6,463 | 0 | 17.91 ms |
| SER9, paired | 1.58 ms | 6,461 / 6,462 | 0 | 19.66 ms |

A separate X1 attempt missed eight refreshes. Its pixel sampler stopped
at the menu after a read exceeded 1 ms, so it contributes no image
counts to the table. In the complete X1 repeat, 47 of 53 missed
refreshes had a guest update at least 10 ms after the previous flip.
These are short live matches and the game workload varied. Quicker
submission did not establish more consistent play. Use the
[frame report](#count-visible-changes-during-play) for both timing and
visible changes.

#### Direct RV100 readback at 2560 × 1600

We repeated the three saved-mode matches with the existing scaler.
The first build read the compact back buffer directly. The second
also published completed transfers at display polls. Both used the
same prepared 98 SE image and the 900 MHz X1 minimum on AC. Each map
included about 35.9 seconds of moving, turning, shooting and bot joins.
Both physical outputs were 1920 × 1080.

| PC and build | Maps sampled | Changed / flips | Missed refreshes | Longest change gap |
| --- | ---: | ---: | ---: | ---: |
| X1, direct | 2 | 4,312 / 4,312 | 0 | 16.67 ms |
| X1, direct with display poll | 3 | 6,467 / 6,467 | 1 | 33.31 ms |
| SER9, direct | 3 | 6,462 / 6,462 | 0 | 16.68 ms |
| SER9, direct with display poll | 3 | 6,433 / 6,462 | 0 | 299.99 ms |

The first X1 trace exceeded the sampling time limit before q3dm1.
That map had no skipped flips and is excluded from the pixel totals.
The next run had a single missed refresh 2.11 seconds into q3dm7.
The update arrived 13.74 ms after the last flip and took another
6.73 ms to submit.

All 29 SER9 repeats occurred near the end of q3tourney2. The guest
sent new frames throughout. The server logged the player's death
and the next screenshot showed the scoreboard. Its sampled pixels
matched a frame just after the timed interval. We could not verify
the contents of every earlier repeat. Keep them in the results.

The X1 averaged about 85 guest updates/s across the three maps on
both builds, up from 81 on the earlier build. The SER9 stayed near
125. The poll fixes delivery of the last frame when the guest stops
drawing. The matches do not establish a separate speed gain from
polling or uninterrupted 60 FPS.

#### Persistent readback at 2560 × 1600

The next build allowed the renderer to process more draws while
waiting for the previous read. We repeated the same three matches
with sound and the prepared local roster. Each measurement includes
the first movement through the last input, about 35.9 seconds.

| PC | Map | Guest updates/s | Changed / flips | Missed refreshes | Longest change gap |
| --- | --- | ---: | ---: | ---: | ---: |
| X1 | q3dm7 | 85.81 | 2,154 / 2,155 | 1 | 33.32 ms |
| X1 | q3tourney2 | 87.40 | 2,155 / 2,155 | 1 | 33.30 ms |
| X1 | q3dm1 | 84.53 | 2,156 / 2,156 | 0 | 16.67 ms |
| SER9 | q3dm7 | 124.88 | 2,096 / 2,154 | 0 | 966.63 ms |
| SER9 | q3tourney2 | 124.88 | 2,153 / 2,153 | 0 | 16.68 ms |
| SER9 | q3dm1 | 124.91 | 2,154 / 2,154 | 0 | 16.68 ms |

The X1 issued a later draw before the fence signaled on 2,482 reads.
It averaged 85.91 guest updates/s, compared with 85.32 previously.
The SER9 had no such draws and stayed at 124.89. Neither set of
matches establishes a visible gain. Both late X1 frames arrived
too late to finish scaling and submission by the next refresh.

The SER9 repeated one sample at the start and 57 in a row about
33 seconds into q3dm7. The game continued to send frames. A player
death appears in the server log near that time, but the next capture
did not match the repeated image. All repeats count in the table.

#### Two mapped buffers at 2560 × 1600

The renderer can now hand a completed buffer to the device without
copying it into an intermediate image. A second buffer lets the device
retain the previous frame while the renderer issues the next read.
We repeated q3dm7, q3tourney2 and q3dm1 for about 53.85 seconds each.

The SER9 averaged 124.83 guest updates/s and changed on all 9,692
refreshes. No rolling second had fewer than 60 changes. On the X1
the guest submitted 96.21, 94.35 and 87.78 updates/s respectively.
The display still missed 28 refreshes on q3tourney2 and 13 on q3dm1.
This diagnostic presenter saved small images after gaps. Several took
3–4 ms each and could affect subsequent frames. The input and display
traces were complete. The X1 reached Start and the shutdown prompt
before the service timer expired. The two in-game logs were unavailable
for that visit. Keep those measurements separate from verified matches.

The X1 then repeated the same three intervals with the regular
presenter and enough time for shutdown. The console and server logs
confirmed direct startup and the three joins on each map.

| Map | Guest updates/s | Changed / flips | Missed refreshes | Longest gap | Fewest changes in a second |
| --- | ---: | ---: | ---: | ---: | ---: |
| q3dm7 | 89.56 | 3,233 / 3,234 | 0 | 19.518 ms | 59 |
| q3tourney2 | 93.46 | 3,234 / 3,234 | 0 | 16.668 ms | 60 |
| q3dm1 | 86.94 | 3,234 / 3,234 | 0 | 16.668 ms | 60 |

In q3dm7 the first flip was submitted 7.016 ms before measurement
began. The first movement key followed the start marker by 0.171 ms.
The queued picture repeated at 2.873 ms and a changed picture arrived
at 19.518 ms. This is a timing observation. The first change could
already have been in progress when the player pressed the key.
The strict check rejected q3dm7. Both other maps passed. This run
averaged 60.047 visible changes/s. It cannot establish uninterrupted
60 FPS on unprepared maps or on other machines.

#### Padded rows at 2160 × 1350

This mode uses 2176 pixels of storage per row. Read the 2160 visible
pixels directly and preserve the other 16 on the guest side. We tested
the same Windows 98 SE Local Play image and 1080p outputs with and
without the [padded copy](windows-radeon.md#ring-and-game-checks).
We moved, turned and fired for about 107.7 seconds per map. Stripe,
Visor and Daemia joined about 20, 56 and 92 seconds into each interval.
The six appearances were loaded at map startup. The X1 used the same
900 MHz GPU minimum on AC in both runs.

| PC | Map | Guest updates/s before → after | Missed refreshes before → after | Changed / flips after | Longest gap after |
| --- | --- | ---: | ---: | ---: | ---: |
| X1 | q3dm7 | 55.52 → 83.47 | 488 → 0 | 6465 / 6467 | 33.32 ms |
| X1 | q3tourney2 | 58.22 → 88.58 | 198 → 0 | 6384 / 6467 | 699.43 ms |
| SER9 | q3dm7 | 103.40 → 124.90 | 0 → 0 | 6461 / 6461 | 16.68 ms |
| SER9 | q3tourney2 | 103.87 → 124.85 | 0 → 0 | 6463 / 6463 | 16.68 ms |

All four runs with the change used direct reads for every game update.
The X1 still repeated 85 samples with new guest updates. The server
logged the local player's death in the same second as the third bot
arrival on q3tourney2. The display samples alone cannot identify a
scoreboard. Keep the full interval, including the hold.

Compare game time with host time as well. The first and third join
commands were about 71.8 seconds apart. Between those arrivals on
q3dm7 and q3tourney2 the X1 server logged 43 and 37 seconds before
the change and 58 and 55 seconds after. On the SER9 the same intervals
went from 59 and 59 seconds to 71 and 72. Test guest timing separately
before claiming real-time gameplay on the X1.

#### X1 comparison with late arrivals

Two shorter q3dm7 matches used the same local game setup with the
three arrivals 18 seconds apart. In the second build, the emulator
batched register writes and reused draw state. When eight output pixels
span a whole number of inputs, the AVX2 scaler now reuses the filter
weights. This includes fitting 2160 × 1350 into 1728 × 1080. The final
group keeps its own bounded loads.

| X1 on AC, 900 MHz minimum | Earlier build | Combined build |
| --- | ---: | ---: |
| Guest updates/s | 89.40 | 95.40 |
| Changed screen samples / flips | 3568 / 3593 | 3593 / 3593 |
| Skipped refreshes | 0 | 0 |
| Longest screen sample gap | 166.532 ms | 16.668 ms |
| Local deaths in the match | 2 | 0 |

At 29.963 seconds in the second run, the first 510 panel samples
matched. The red channel differed by one level at sample 511. All
512 guest samples matched on that flip. The longest gap between
changes in guest samples was 33.306 ms. The two runs used the same
86 key events. The second match did not reproduce the earlier death
or establish how the game behaves during respawn.

#### Scaling wide modes after 7.7.0

The AVX2 filter now also reuses patterns longer than eight pixels.
Fitting 2560 × 1600 into 1728 × 1080 repeats the same interpolation
weights every 216 output pixels. Each repetition advances the source
by 320 pixels. The final eight-pixel group keeps its own bounded loads.

The CPU benchmark in `presenter/tools/scale_bench.c` ran four times per
build in alternating order on the x86 lab VM. At this size the median
of the four reported times fell from 1.910 to 1.509 ms per frame.
All five output hashes matched. This test excludes the game, the second
scaling thread and display timing. The X1 respawn measurement above
predates this change.

#### Windows clock check

Build the [Win9x probes](../../emulator/tests/win9x/build-probes.sh)
and put `RBTIMER.EXE` on a disposable Windows 98 SE disk. Use a
Pentium II guest with the time stamp counter available. Wait for the
startup probe to finish. Start recording on the same host as the input
trace, using the current QEMU debugcon file.

```sh
python3 emulator/tests/win9x/game_clock.py "$DIR/clocks" --record "$DIR/dbg"
```

Run `RBTIMER.EXE` in Windows, wait four seconds and start the game.
The probe reads the clocks, writes one line to debugcon and calls
`Sleep(750)` between samples. It leaves timer resolution unchanged.
After quitting the game hold F12 for two seconds, then stop the
recorder with Ctrl+C. The probe also stops after 640 samples.

```sh
python3 emulator/tests/win9x/game_clock.py "$DIR/clocks" \
  --play-events "$DIR/phases.jsonl"
```

Compare the elapsed seconds between the first and last samples inside
each play interval. Use the same two samples for every clock. The
host timestamps come from polling the debug log every 25 ms. QPC is
the Windows performance counter divided by its reported frequency.
The wall clock comes from Windows system time. TSC MHz is the guest
time stamp counter delta divided by host microseconds. Several Windows
APIs may share a timer. These diagnostic runs add guest I/O and host
polling. Repeat the display benchmark without the probe.

On the X1 with the same 2160 × 1350 matches and the 900 MHz GPU
minimum we measured the following intervals. Both builds read compact
rows. The second build [reuses the previous frame](windows-radeon.md#ring-and-game-checks)
when the dirty log and the final row check allow it.

| Map | Reuse | Host seconds | timeGetTime seconds | QPC seconds | Updates/s |
| --- | --- | ---: | ---: | ---: | ---: |
| q3dm7 | Off | 106.515 | 84.552 | 84.539 | 83.61 |
| q3tourney2 | Off | 106.821 | 82.934 | 82.922 | 83.48 |
| q3dm7 | On | 107.030 | 92.693 | 92.679 | 98.10 |
| q3tourney2 | On | 106.982 | 92.423 | 92.409 | 99.71 |

GetTickCount agreed with timeGetTime and the TSC advanced at about
1896 MHz in each interval. With reuse the server logged 62 seconds
between arrivals on each map. The commands were 71.8 seconds apart.
On q3dm7, 6463 of 6467 flips changed with no missed refreshes. A
1028 µs grid read disabled observation before q3tourney2. Exclude
that map from visible change counts. The clock records are separate.

#### Keeping Windows time during play

On the same X1 we tested the [split interrupt controller](windows-radeon.md#reproduce)
with and without its optional queue for delayed timer interrupts.
Both runs used the same emulator, compact frame reuse, guest image and
900 MHz minimum on AC power. We tested the queue first.

| Map | Queue | Host seconds | timeGetTime seconds | QPC seconds | Server interval | Updates/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| q3dm7 | Off | 106.563 | 80.325 | 80.313 | 55 s | 85.20 |
| q3tourney2 | Off | 106.614 | 80.195 | 80.183 | 54 s | 88.06 |
| q3dm7 | On | 106.991 | 106.999 | 106.983 | 72 s | 95.02 |
| q3tourney2 | On | 107.389 | 107.392 | 107.375 | 72 s | 93.54 |

With the queue enabled, Windows elapsed time matched host time within
the 25 ms polling interval. The server logged whole seconds between
the first and third bot arrivals. The commands were 71.8 seconds apart.
Keeping time did not guarantee a new image at each refresh. The X1
still repeated 5 and 20 samples across the two maps with the queue on.

The presenter received 19,790 and 19,861 update messages for 10,233
and 10,074 guest frames. After each full repaint the emulator marked
the partial page at the end of the buffer dirty again. Leave its
existing dirty bits alone. Keep checking the visible tail of the
frame for guest writes.

With this change and the queue enabled, we replayed both maps without
the clock probe. The server logged 72 seconds across 71.8 seconds of
host input in all four intervals. Each map lasted about 107.7 seconds.

| PC | Map | Guest updates/s | Display messages / updates | Physical flips | Missed refreshes | Changed samples |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| SER9 | q3dm7 | 125.01 | 13462 / 13463 | 6461 | 0 | 6461 |
| SER9 | q3tourney2 | 124.99 | 13459 / 13460 | 6461 | 0 | 6461 |
| X1 | q3dm7 | 93.53 | 10072 / 10073 | 6467 | 0 | Incomplete |
| X1 | q3tourney2 | 97.93 | 10546 / 10547 | 6467 | 0 | Incomplete |

On the SER9 the longest interval between changed samples was
16.679 ms. On the X1 a 1033 µs read about 20 seconds into q3dm7
disabled pixel sampling for the rest of the visit. The kernel flip
sequence remained available. It cannot tell us whether an image
repeated. Exclude both X1 maps from the visible frame rate result.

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

With the rectangle and clipping fixes applied, the Windows 98 SE two-game sequence
produced these 45-second measurements with the installed Quake III
cap of 85. A client
can round its millisecond frame budget, so the measured submission rate
can exceed the requested setting.

| PC | Game | Radeon readbacks/s | Changed images/s | Longest gap |
| --- | --- | ---: | ---: | ---: |
| X1 | Quake II | 235.07 | 59.84 | 66.6 ms |
| X1 | Quake III | 90.87 | 60.04 | 16.7 ms |
| SER9 | Quake II | 709.56 | 59.84 | 83.3 ms |
| SER9 | Quake III | 90.91 | 60.02 | 16.7 ms |

The 95th percentile gap was 16.7 ms in all four windows. In Quake II
the grid changed on 2,693 of 2,702 X1 flips and 2,693 of 2,700 SER9
flips. All repeats occurred between 26.12 and 26.35 seconds. Across the
two quarter-second samples covering that interval, the X1 recorded
116 scanout readbacks and the SER9 recorded 289. In Quake III the grid
changed on all 2,702 X1 and 2,701 SER9 flips. Both Windows guests shut
down and both original guests resumed.

We checked Quake II again in a separate 29-second run. From seconds
25.4 to 27.2 we copied the full 640 × 480 presenter remote image on
each update. All consecutive images differed across 113 captures on
the X1 and 112 on the SER9. Sampling the same 64-pixel grid on those
images missed changes in five X1 and seven SER9 pairs. In each pair,
2,028–2,582 RGB pixels changed around a small particle effect.
This demonstrates that a grid repeat can miss visible movement. The
remote image updates and kernel flips have separate timing, so the
45-second measurements above retain all grid repeats.

Before the scaling fixes, the same test measured 59.84 and 59.89
changed images/s in Quake II and 60.04 and 60.00 in Quake III.
Before the disabled-menu and sloped-line fixes we measured 59.98 and 59.91
changed images/s in Quake II and 60.04 and 60.02 in Quake III.

In the earlier shader cache comparison, the X1's Quake III
test after Quake II improved from 53.60 to 60.02 changed images/s when
the shader cache grew from 32 to 64 tracked modes and from 12 to 32
link attempts. Intel render-engine utilization fell from 51.8% to
19.6% of elapsed time. The earlier budget could leave the second game
using a general-purpose shader. The fallback is still available.

The high-cap Quake III trials each started from a fresh disk. The first
two builds used identical KVM dirty-page handling and the smaller shader
cache. Every observed flip in those trials had a different grid. On the
larger cache build one X1 sample repeated. Counts above 2,700 reflect the X1's
slightly shorter refresh period.

| PC | Radeon readbacks/s | Changed images / flips in 45 s | Longest gap |
| --- | ---: | ---: | ---: |
| X1, first | 124.71 | 2,703 / 2,703 | 16.7 ms |
| X1, repeat | 124.65 | 2,702 / 2,702 | 16.7 ms |
| X1, larger cache | 124.64 | 2,701 / 2,702 | 33.3 ms |
| SER9, first | 125.00 | 2,700 / 2,700 | 16.7 ms |
| SER9, repeat | 125.00 | 2,700 / 2,700 | 16.7 ms |
| SER9, larger cache | 124.98 | 2,699 / 2,699 | 16.7 ms |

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

The repeated Windows 98 SE TCG checks of Quake II and III on both Radeon and 3dfx
each had 16 distinct gameplay captures, a visible 800 × 600 desktop,
a visible 1024 × 768 desktop and a clean shutdown. The Radeon runs
recorded 526,140 and 478,751 draws with zero Voodoo2 swaps.
The 3dfx runs recorded 82 and 120 swaps with zero Radeon draws. The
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

The [standalone mode test](../../emulator/tests/win9x/capture_vga.py)
reproduced a failure without Quake on Windows 98 SE under TCG. Standard
VGA and two Radeon attempts each matched all 256,000 displayed RGB
pixels of the mode 13h test. Standard VGA printed the mode 03 prompt,
waited for the second key, returned to Windows and passed the input,
resize and shutdown checks. Both 64 MiB Radeon attempts stopped after
the graphics marker, before the text marker or program exit. This narrows
the failure to the return from graphics through printing the text prompt.

The Windows 98 SE KVM check with the expanded 9138 display driver,
wide OpenGL support and the row alignment correction also produced
12 distinct DOS Quake frames. After quitting, all 1024 × 768 pixels
remained black when the desktop check timed out.

We repeated the KVM check with the combined mode list and deferred
timer interrupts. One run lost its QMP connection after 12 distinct
frames. A second run paused on shutdown so we could inspect the
result. After 12 distinct frames and a black 1024 × 768 screen, QMP
reported a shutdown with reason `guest-reset` and stopped the VM.
The last image showed a DOS window on a black background. This
identifies the stop reason in that run. The cause of the reset is
still unknown.

An additional KVM snapshot with 256 MiB of guest RAM instead of 128 MiB
produced six distinct fullscreen frames. After `quit`, the DOS caption
and frame appeared over a black desktop. Ctrl+Esc produced no visible
change. The DOS and VGA return checks now wait for two consecutive
frames with detail in the Start button area on the prepared images.
The menu must then respond, both resizes must work and Windows must shut
down. Keep the original RAM setting.

With the updated VGA mapping, 128 MiB of RAM and the combined 9138
profile, another KVM snapshot produced 12 distinct fullscreen captures.
After `quit`, Winoldap reported an invalid page fault. The Details
dialog showed an unknown module at 823FD6AC. The displayed instructions
matched a single location in the prepared image's ATI2CQAG.DLL, at
relative address 46AC. That implies an aligned load base of 823F9000.
The match identifies a likely fault site. We have yet to determine the
source of the invalid pointer. Preserve the Details dialog on any repeat.

The experimental `--queue-storage` option for 9138 puts the saved list
in the queue object. The original cleanup callback clears a caller's slot
and passes the old value to the destructor. The new version keeps that
operation local to the queue. Stage a fresh private image and check at
least two separate fullscreen exits without rebooting Windows.

In one combined Windows 98 SE session, both launches showed 12 distinct
640 × 400 frames. The first return showed a working Start menu and
resized to 800 × 600 and back. The second return timed out after
45 polls. The saved desktop images were black. The ring read and write pointers matched and the
sampled display words were zero. We saw no fault dialog. The harness
ended the guest.

A later KVM session with the [VGA return check](windows-radeon.md#repeated-mode-changes-on-windows-98-se)
and queue storage completed both fullscreen exits in one boot.
Each game showed 12 different 640 × 400 frames. The helper observed
both returns and Windows accepted both repaint requests. After each
exit Start opened, the desktop changed to 800 × 600 and returned to
1024 × 768. Windows then shut down cleanly. This is one successful
pair on a disposable 98 SE disk. The earlier fault was intermittent.

For a manual workaround, press **Alt+Enter** during fullscreen DOS Quake,
wait for the windowed game, then open the console and enter `quit`.
Four runs of `capture_dos.py --windowed-exit` on two builds each showed
12 distinct fullscreen captures, the windowed console, the finished DOS
window, Start, both requested sizes and a clean shutdown. This remains
an opt-in test. It does not resolve the fullscreen return failure.

## Hardware pixel checks

On both PCs two earlier builds passed the Windows 98 SE KVM
stress suite, with 2,316,800 exact pixels in 21 frames per PC per run.
The expanded 24-frame suite, including clipped bitmap scaling, ran
under TCG on both guest releases.
There was no matching physical Windows 95 pixel run.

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
| Need for Speed II SE and GTA2 | Both reached gameplay on Voodoo2. GTA2 also played on Radeon Direct3D without the Glide edge artifacts in the opening scene. |
| Doom, Doom II, Doom 95, Wolfenstein 3D, Commander Keen 4, Prince of Persia | DOS or Windows game views appeared. Wolfenstein had polled retrace indefinitely before precise VGA retrace was enabled. Doom 95 reached a level on each PC guest OS. |
| Duke Nukem 3D | The game expected IRQ 7. On 95, changing BlasterInterrupt to 5 on a test copy matched the Sound Blaster setting. We reached the rooftop, moved, fired, returned to Windows and recorded nonzero PCM with audio enabled. On 98 SE, IRQ 5 still failed. A separate copy reached the game with sound and music disabled. |
| Tomb Raider | The installed launcher could not assign D: while the CD device occupied it. With the installed data mounted on a read-only virtual CD, the opening movie and the first level rendered. One 640 × 400 gameplay pair matched VGA across all 256,000 pixels. In a second pair the differences were confined to the character. Both cards then showed a DOS exception during the input sequence in both trials. |
| Scorched Earth and Age of Empires | Scorched Earth requested a restart into DOS and reached a two-player match in a separate 95 DOS boot. A shot changed the terrain. Age of Empires rendered its menu and requested the game CD for both single-player and Scenario Builder. |
| StarCraft Demo | The Windows 98 SE Boot Camp briefing, map, units, interface and scrolling rendered. All eight samples after scrolling were distinct. Neither 3D counter advanced. |
| LEGO Island | Registered a player locally, selected a character, reached the gas station and garage, then walked and turned on the street. Six consecutive movement captures differed. The installed shortcut used 2D transfers with zero Radeon 3D draws and zero Voodoo2 swaps. |
| SimCity 2000, SimFarm and SimTower | On 98 SE the Maxis SimCity shortcut opened the city charter, terrain and map. SimFarm showed the selected region, farm and overview. A drag in SimTower built a lobby as the sky changed color. |
| Windows editions of the Trail games | In Oregon we bought supplies and started travel. In Amazon we chose a guide and reached the river and jungle. In Yukon we visited the Seattle wharf and outfitter. Amazon and Yukon displayed 256-color warnings on the true-color desktop. |
| Munchers and Odell Down Under | Word and Math each scored five on a move. Knowledge displayed the Animals board and moved the character. Odell showed the reef and a changing score after selecting a fish. |
| Castle of the Winds and WinTrek | Castle reached the village after character and spell selection. WinTrek showed the short-range scan and switched between navigation and shields. |
| Indiana Jones and Yoda Stories | Both outdoor scenes scrolled in response to arrow keys. In Yoda Stories, click the arrow on the dialogue box first. |
| Space Cadet, Lose Your Marbles and Spider Solitaire | Launched the ball and reached 12,500 points on 95. On 98 SE the marbles moved on both boards. A drag between Spider stacks moved a card and exposed a new one. |
| Windows 95 Entertainment Pack | Dr. Black Jack dealt and resolved a hand. Fuji Golf reached the first tee. Klotski displayed the Daisy puzzle. TriPeaks dealt cards. JigSawed loaded a fish picture as scattered puzzle pieces. |
| Civilization, SimCity Classic, SkiFree, Chip's Challenge and the other Windows puzzle, board and card collections | Coverage ranges from the initial dialog to a board or map. SkiFree also paused and resumed. |

The firmware and driver preparation steps, desktop resize checks and
reproducible probes are in the [Radeon developer guide](windows-radeon.md).
Retain the standard VGA path for existing disks and the current ARM builds.

### Storybook Weaver Deluxe

On Windows 98 SE the border picker originally drew partial triangles
in place of the previews. A white triangle remained on the desktop
after the picker closed. The trace showed eight 3D draws while opening
the picker, selecting and applying a border. The driver used textured
rectangles to scale the bitmaps. Correcting the fourth corner and
texture coordinates restored the previews. A separate partial redraw
test exposed a missing clip. The [device changes](windows-radeon.md#pc-device-changes)
also cover that case.

Use the [library runner](#repeat-the-library-checks) on both displays.
Start at 1024 × 768. Enter dismisses the startup warning when present.
Wait for the room, click the open book, choose New, enter a title and
select a border. Check the named captures before comparing results.
Different startup times can put the clicks on the wrong screen.

```sh
python3 "$t/capture_library.py" --windows 98 --qemu "$qemu" \
  --support "$SUPPORT" --disk "$ATI_DISK" --rom "$ROM" \
  --match 'Storybook Weaver Deluxe' --output "$PRIVATE/book" --delay 6 \
  --keys ret wait=20 click=483,502 wait=1 click=421,438 wait=2 \
  click=493,420 t e s t click=210,307 wait=1 click=694,477 \
  click=489,564 click=573,571 move=1000,735
```

On the matched VGA run omit `--rom` and change the disk and output.
Compare the same numbered directories. The preview strip in `key11.png`
still differed at 7,158 pixels within the rectangle from (241,441)
through (804,512). In a separate 146 × 146 coordinate test, reducing to
72 × 72 selected different source pixels on the two drivers. Radeon
sampled at pixel centers. Both displays agreed when enlarging to
200 × 171. Clipping a 72 × 72 destination to 36 × 46 now changed only
1,656 pixels, down from 5,184.

The finished page previously had 1,653 incorrect pixels outside the
window. On the new build the only 106 differences in `key15.png`
were at the pointer. After parking it, `check_boards.py` matched all
719,200 pixels in `key16.png`.

### GTA2 on Direct3D and Glide

For the tested opening, use **Direct3D** and **Primary Display Driver**
on the Video tab in GTA2 Manager. Keep Voodoo2 available for Glide games.
We changed this setting only on disposable Windows 98 SE snapshots.

1. Open `C:\GAMES\GTA2\GTA2MA~1.EXE`. Leave the frame limiter on, lighting
   at Dusk and display mode at Full Screen. Use 800 × 600 in both runs.
   On the control snapshot keep the original 3DFX Glide selection.
2. Click GTA2. Wait for the 640 × 480 menu and press Enter on Play.
   Press Enter on Start Play in Area 1 and wait through loading.
3. Capture four views at the initial position, then eight more while
   pressing Up for about 320 ms per second. Check the side walls, road,
   roof, HUD and scrolling. Check the counters on both devices.

Each run produced 12 distinct 800 × 600 captures. Between the first and
last captures the Radeon trial added 53,260 draws and zero Voodoo2 swaps.
The Glide trial added 135 swaps and zero Radeon draws. The lab VM used
TCG, Mesa llvmpipe for Radeon and the software Voodoo2 renderer.

At the initial camera position the Glide images had black triangular
gaps in the walls and road. In the rightmost 48 columns, rows 110–489,
each of the first four frames contained 2,155 pure black pixels on
Glide and zero on Direct3D. The earlier physical SER9 Glide test also
showed the gaps. The count describes that region only. Legitimate dark
pixels occur elsewhere. A separate Direct3D run returned through the
game menus to the 1024 × 768 desktop and opened Start.

We repeated the Direct3D test on both physical PCs with KVM and host
GPU rendering. The first automation attempt clicked before the manager
appeared. Neither PC recorded any draws, so we discarded those attempts.
Wait for the window and verify the selected renderer before launching.
On both PCs all four opening views had zero black pixels in the same
right-edge strip, with no visible wedges. Each PC produced 12 distinct
gameplay captures. Between the first and last, the X1 recorded 53,915
Radeon draws and the SER9 recorded 53,440. Both had zero Voodoo2 swaps,
returned to 1024 × 768 and shut down through Windows. This comparison
covers the opening area. The Glide rendering issue remains open.

### Comparing Windows games against standard VGA

Use matching Deluxe snapshots with Voodoo2 installed, the same desktop
theme and 1024 × 768 true color. Compare RGB values in the upper left
992 × 725 rectangle (719,200 pixels). Exclude the taskbar and park the
pointer outside the rectangle. These checks ran under TCG. Counts are
pixels differing from the standard VGA capture of the same OS and scene.

| Scene | Windows | Before | After |
| --- | --- | ---: | ---: |
| FreeCell deal 1 | 95 | 17,977 | 0 |
| FreeCell deal 1 | 98 SE | 17,966 | 0 |
| FreeCell deal 42 | 98 SE | 12,212 | 0 |
| Minesweeper, initial board | 95 and 98 SE, each | 2,261 | 0 |
| Pegged, initial board | 95 | 858 | 0 |
| Chess, initial board and controls | 95 | 3,413 | 0 |
| Chess, initial board and controls | 98 SE | 3,599 | 279 |
| Klotski, initial dialog and disabled menu | 98 SE | 1,896 | 0 |

* In FreeCell press F3, enter 1 and press Enter. Capture the deal, press
  1 to select the first stack and press 0 to move a card to a free cell.
  The selection and move also matched on both releases. On 98 SE press
  F3, confirm with Y, enter 42 and press Enter for the second deal.
  Missing slot outlines accounted for 2,770 pixels on the first deal.
  Byte-aligned card bitmaps accounted for the remaining 15,196 on 98 SE.
* On 98 SE the remaining Chess differences form one row at Y=39 above
  the board. The driver copied a repeating 32-pixel tile there. The
  disabled button labels now match. No correction targets individual
  games or screen positions.
* In Bang! Bang! the sky filled green through gaps in the hillside.
  Rendering the original sloping segments closed those gaps. The sky
  and terrain became distinct. Hills and clouds varied by launch.
  A separate pair of 320 × 200 test images covered 320 short line
  segments across all octants and matched the VGA reference.
* We also checked 24 puzzle, card and arcade shortcuts across both
  systems in two sequences per OS, one per adapter. Matching initial
  views included Tic Tac Toe, Tic Tac Drop, JigSawed and LifeGenesis on
  95, Taipei and Tetris on 98 SE and Fuji Golf on both. Several matches
  are dialogs or title screens. Random deals, moving sprites and windows
  left open behind other games prevented whole-scene comparisons in
  some runs. These observations cover the captured states only.

To repeat a board comparison with the [library runner](#repeat-the-library-checks),
use `--match FreeCell --keys f3 1 ret 1 0` on both configurations. Use
the matching numbered game directories from the two runs for `VGA_GAME`
and `ATI_GAME`. Confirm the control shows deal 1, the selected card
and the move. Pass the corresponding frames in action order.

```sh
python3 emulator/tests/win9x/check_boards.py "$VGA_GAME" "$ATI_GAME" \
  key02.png key03.png key04.png
```

The checker rejects an unexpected desktop size, a blank or two-color
region and consecutive identical control states. It counts a pixel once
if any RGB channel differs and reports the bounding rectangle of the
first failing image. Equal images alone cannot identify the game or
confirm the expected action.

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

On Windows 98 SE the USB tablet accepts `click=x,y` and `move=x,y`
in the current display's pixel coordinates, starting at the top left.
The runner saves a frame before each pointer action to check the mode
and rejects coordinates outside it. The Windows 95 probe uses a relative
mouse and accepts keyboard input and waits only. For Word Munchers
Deluxe, use `--delay 14 --keys spc wait=1 click=349,576 ret right spc up left up move=1000,735`
and check the category screen, character position and score.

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

## Count visible changes during play

Use a disposable machine on a single display. Enable `RB_PRESENT_TRACE=1`
and `RB_PRESENT_TRACE_GRID=compare` on the presenter. Keep its standard error
log private. The extra reads stop if a sample costs more than 1 ms.

To exclude loading from the pixel observer, set
`RB_PRESENT_TRACE_GRID_ARM` to an absent file in the private run
directory. Create the file after loading. Allow several changing
frames before the first timed input to initialize the source comparison.
Without this option the grid starts immediately. Display submissions
and flips are recorded throughout. Removing the file after sampling
starts has no effect. A comparison above 1 ms still disables sampling
for the rest of the process. Reject intervals with missing samples.

The presenter compares the outgoing and pending display buffers before
the flip callback can release the old buffer. It records the first unequal
RGB pair or checks all 512 positions to establish a repeated grid. It
ignores the unused X byte. A mode change, a gap in submissions or a
change of display invalidates the comparison. The report includes
`median_pairs` and `max_sample_us`. A still image can cost more to check
than a moving one. Keep the full interval, including any stalls.

On a negotiated frame slot the presenter also samples the guest image
before scaling, using the same fractional positions. It keeps one
512-element RGB grid in memory. The log includes the number of changed
guest samples in `source_changes`. A missing comparison is −1. Mutable
surfaces, a surface change or a break in buffer order invalidate the pair.
Both sampling steps share the 1 ms budget.

`source_pairs` counts valid guest comparisons. Screen repeats are split
into `repeated_with_same_source`, `repeated_with_changed_source` and
`repeated_unknown_source`. A change in the guest grid warrants checking
scaling and presentation. The two grids can sample different pixels after
scaling. Agreement alone cannot identify a death screen. All three counts
stay in the cadence result, including repeats in older traces.

Check the opposite case too. `source_changed` counts changed guest
grids among the valid pairs. `max_source_gap_ms` measures gaps between
those changes at flip time, including the interval edges. It is null
without complete source coverage. `changed_with_same_source` counts
flips where the panel grid changed and the guest grid matched.
`first_changed_with_same_source` identifies the first such flip and
its first differing RGB pair. The two grids are sparse. One changed
color level is enough to change the screen result.

Use `RB_PRESENT_TRACE_GRID=adaptive` when motion covers only a small
part of the screen. The fixed grid still runs first. On a tie the
presenter can check one additional position. It picks the first change
in a 90 × 112 sample of the composited image within the central three
quarters of the game view. Both scanout buffers must confirm the old
and new RGB values at that position. The extra check shares the 1 ms
budget. It can miss motion elsewhere.

Each adaptive record contains `localized`. An empty list means no
additional proof. A nonempty list gives the output x and y coordinates
and the two confirmed colors. `fixed_grid_repeats` includes all ties
on the original grid. `localized_changes` counts ties resolved by the
extra pair. Unresolved ties remain repeats. Mixed sampling methods
invalidate the interval. Existing recordings retain their original
results.

The earlier `RB_PRESENT_TRACE_GRID=1` computes a separate hash of all
512 positions on each submitted buffer. The analyzer reads all three formats.
Use the same method on both cards throughout a comparison.

Use the regular game clock with sound and the usual desktop launch path.
For Quake III use `timedemo 0`. Record the renderer, pixel format, mode,
map, bot names and join times, movement, firing, deaths and respawns.
Keep separate runs for demo playback and a controlled match. Mark the
start and end of play in microseconds with the same host's monotonic
clock. Keep a preceding frame at the same size. Include stalls after
play begins. Check return to Windows, Start menu input and shutdown.

```sh
python3 presenter/tools/game_frames.py "$TRACE" "$START_US" "$END_US" \
  --expect-size 1024 768 --every-refresh
```

Set the expected size to the game preset. Use `--every-refresh` for
continuous motion on a 60 Hz output. It rejects repeated samples, skipped
refreshes and gaps longer than 17 ms, including at the window edges.

Compare the mean with `fewest_changes_in_second`. It counts the fewest
changed samples in any full rolling second during play. A trace shorter
than a second returns `null`. Even a perfect run on a 59.94 Hz panel
can have a second with 59 refreshes. Use the refresh sequence and the
gap checks to distinguish that case from a missed frame.

To compare the longest gap with recorded input, add `max_gap_start_ms`
to the start of play in milliseconds. If several gaps tie, the tool
reports the first. `max_gap_repeats` counts completed flips with the
same sampled image during that gap. `max_gap_repeats_with_damage`
counts the subset with a new guest update. Compare these with
`max_gap_skipped_between_flips`, which counts missing refreshes between
recorded flips up to and including the flip that ends the gap. The
first and last gaps include time up to the requested window boundaries.

The report pairs each submitted buffer with its completed page flip.
On a physical output it uses the DRM timestamp and sequence. A virtual
output reports the scheduled refresh after its timer fires. Compare
skipped refreshes with the number of flips where a 32 by 16 grid of RGB
samples changed inside the game view. A still scene, an obscured view
or motion between samples can produce the same grid on consecutive
frames. This measure cannot establish panel response time. Keep game
FPS, device counters, virtual output and physical display results separate.

On physical runs, `ready_to_submit_ms` starts at the later of two
events. RetroBoot receives the matching guest update and the previous
flip callback releases the display slot. The interval ends when
the main display flush returns, before tracing pixels. The
`submit` record follows the pixel record so its timestamp can
be earlier than the preceding line. In older builds the timestamp
included sampling and writing the sample record.

The interval includes scheduling and copying. Composition can begin before the
slot becomes free. The separate `damage_to_flip_ms` interval runs from
the matching guest update to the kernel timestamp of the completed flip.
It includes waiting for refresh. Neither measures input to photon latency.

On matched physical frames, `scale_ms` gives the cumulative time
rendering guest rectangles into the shadow buffer since the last
successful main display flush. It includes work on coalesced
updates. `flush_ms` measures the successful flush call including
copying and submitting the buffer. These values can overlap the
wait for a previous flip or the ready-to-submit interval. Avoid
adding them. Virtual runs and older traces have no breakdown.

The `first_frame` record shows the first completed flip in the interval.
Its `submit_offset_us` and `flip_offset_us` are relative to the start of
measurement. A negative submission offset means that frame was already
queued. If `repeated` is true, the grid matched the preceding flip.
The strict check still counts that repeat.

Both timing fields report the count of matched updates, median, 99th percentile
and maximum. Compare the count with total flips. An update received
while a flip is pending belongs to a later submission. Missing updates,
reused sequences and virtual flips contribute no timing samples.

`observed_refresh_hz` estimates refresh rate from the sequence and
timestamps between the first and last recorded flips, including skipped
ticks. It needs at least two flips. Compare `fewest_flips_in_second` with
`fewest_changes_in_second`. Timing variation or fractional refresh can
leave a one-second window with 59 flips even when the image changes on
every refresh. Keep the skipped and repeated counts in the report.
