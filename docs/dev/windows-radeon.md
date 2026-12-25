# Windows 95 and 98 SE graphics experiments

Since RetroBoot 7.7.0, the five Windows 95 and 98 SE downloads for x86-64 PCs include the ATI driver and use Radeon by default. See the [7.7.0 comparison with Voodoo2](7.7.0-testing.md) and [7.7.1 display and gameplay checks](7.7.1-testing.md). The experiments below describe the builds used for each test.

The experimental Radeon 7000 PCI primary passes the Windows 95 and 98 SE
pixel workloads below with the real ATI driver. Keep Voodoo2 for Glide and retain
the standard VGA configuration for existing guests. These probes used an experimental build based
on 7.4.0 (`db49318`). The x86-64 PC package includes the opt-in device
starting with `linux-x86-r6` in 7.5.0. That build left PowerPC, ARM and the default Windows
graphics settings unchanged.
The tests below separate software GL in a Linux VM from KVM and host GPU
results on two PCs. No ARM hardware was tested.

See the [desktop latency and resolution comparison](windows-radeon-desktop.md)
for the physical input tests and the Windows 98 SE widescreen fallbacks.

## Panel sizes during installation

RetroBoot 7.7.1 adds this feature. The [factory builder](../../apps/windows/radeon/README.md) and [installer](../../hostd/retroboot/radeon_install.py) share [timing generation](../../hostd/retroboot/radeon_modes.py). The installation hook applies to verified 7.7.0 Windows 95 and 98 SE PC archives on x86-64. Catalog installs require both the template ID and archive digest. USB imports require the verified digest. Without a display mode or additional sizes the installer skips the operation.

The installer uses the launcher's geometry rules. It prepares missing sizes for the connected orientation first, then the rotation. When space is tight, it drops a rounded size only if neither orientation selects it at Automatic or 1× through 4×. For example, on a 3828 × 2148 display, 3× selects 1276 × 716 in place of 1272 × 716.

Both systems can add eight sizes. The ninth registry value holds up to thirteen pairs, including five existing entries. Windows 98 SE has nine replaceable high refresh rates. On Windows 95 the usual 165 records have five. To add a sixth size, the installer includes seven earlier records in the same table, including 720 × 576 at 100 Hz. For the seventh and eighth it checks the preceding 720 × 480 records at 100 Hz and 90 Hz respectively. Both systems keep every existing size and every rate through 75 Hz.

On output sizes above the Windows desktop range, Automatic can select a different scale from the four manual choices. A simulated 6016 × 3384 panel required eight entries. Windows 95 Deluxe v6 and Windows 98 SE Deluxe v10 displayed the OpenGL pattern through the last row and column at all eight. The final entry was 846 × 1504 for 4× after rotation. The largest guest dimension in this check was 3008 pixels.

On a simulated 3024 × 1964 panel, Windows 95 Deluxe v6 and Windows 98 SE Deluxe v10 displayed the full OpenGL test pattern in all seven additional modes. The last two entries provided 1964 × 3024 at 1× and 982 × 1512 at 2× in portrait.

The driver gains one 60 Hz record per missing timing. Windows 95 extends the custom mode list into the unused large desktop list. Windows 98 SE extends the allocation reserved for the relocated list. Both copies of the ninth registry value keep their first five entries. New MODES entries cover 8, 16 and 32 bits.

The installer checks the driver and startup file digests on the new staging copy. It writes and reads back the one-time registry file and driver before registration. A failed check discards the staging copy. Existing disks and uploaded machines bypass this hook. New archives need independent layout and startup checks before inclusion.

On a simulated 3696 × 2310 output, Windows 95 and 98 SE booted at 920 × 577, switched to 1848 × 1155, 1232 × 770, 768 × 1232, 1152 × 1848, 1024 × 768 and 1440 × 2560, then returned to 920 × 577. Both Start menus responded. On 98 SE Deluxe v10, Quake III Local Play opened at 640 × 480 and switched to 1848 × 1155 with the game's custom mode. Turning and firing on q3dm7 changed the view. The game returned to the original desktop and Windows shut down. Software rendering in this VM checks dimensions and interaction only.

### Larger Windows desktops

The installer can add desktop sizes up to 3840 × 2160 or 2160 × 3840.
It records the verified additions in `machine.json` as `radeon_panel_modes`.
The launcher, settings, status and presenter check for an exact match before
using an extra size outside the normal Windows limits. Changing machines
replaces the list. Connecting a new display never edits the guest disk.

The emulated CRT uses `x-vblank-hz` (60 by default) for the vertical
interrupt and scan line counter. The Win9x driver still checks the analog
pixel clock. For these additional large desktops the installer caps that
field at the existing 2560 × 1600 setting of 260.88 MHz. These timings are
specific to the emulated RV100. Never use them on a physical CRT.

On temporary copies of Base v5, Windows 95 and 98 SE both rejected
3440 × 1440 with the calculated analog clock. Both accepted the capped
clock. With the installer and a simulated 4K display, Windows 95 booted
at 2160 × 3840 and 98 SE at 3840 × 2160. Both switched to 2× and
Automatic, then to 1× in the opposite orientation and back. Check the
guest acknowledgment, two matching visible surfaces, the taskbar, Start
menu input and clean shutdown. These tests cover the 32-bit desktop.
The game renderer retains its own size and memory limits.

On Windows 98 SE Deluxe v10, stretching the factory wallpaper caused
RBDISP9X to fault during the initial 3840 × 2160 switch. Windows did
draw a surface of that size. It never acknowledged the switch. The
usual wallpaper setup skips an existing PRE.REG. When adding modes
to a clean Deluxe or Mega Deluxe disk, check the factory INI settings
and bitmap digest and include the center setting in the same import.
The original bitmap stays on the disk.

### Windows 95 and 98 SE OpenGL above 2560 pixels

The development installer checks the exact OpenGL library on new,
verified disks. Windows 95 Base v5 and Deluxe v6 use 9031. Windows
98 SE Base v5, Deluxe v10 and Mega Deluxe v6 use 9165. If an added
panel timing exceeds 2560 on either axis, raise the first pixel format
query limit from 2560 to 3840. Check even and odd widths alike. Verify the
result on disk before setting `radeon_large_gl`. The profile, source,
flag and matching panel modes must agree before the launcher assigns
128 MiB of video memory. Existing installs keep their original allocation.

For prepared Windows 95 disks only, set `x-linear-aper-size=268435456`
on the 128 MiB adapter. The device reports half the BAR as each
aperture. The 9031 driver uses that value to program `MC_FB_LOCATION`.
Its two full-size 4K pages extend beyond 64 MiB with the observed
front offset. A smaller aperture produced a black image even though
Windows reported the Radeon renderer and a successful swap. Verify
all four color regions, including the final row and column. Both
editions passed 3840 × 2160 and its rotation in the lab. After the
test Windows returned to the saved desktop size, 800 × 600 on Base
and 1024 × 768 on Deluxe. Neither restored the temporary 960 × 540
boot setting during this check.

A 64 MiB Windows 98 SE control rendered 3840 × 2160. At 2160 × 3840
the driver identified the Radeon but the top 1791 rows stayed black.
At 128 MiB the lab's full-frame color check passed in both orientations
and at 2560 × 1600, 2880 × 1800, 3440 × 1440 and 1440 × 3440.
Use `capture_gl.py --fresh-process` with the prepared sizes on each disk.

For compact 32-bit pages the driver still uses a 2048-pixel back-buffer
pitch. Keep extra columns on the host and align the front allocation
to eight rows and then 4096 bytes. Match the scanout, stride, page
offset and available VRAM before extending a target. Restore each
saturated axis independently. A depth clear can stop at 2047.625 on
both axes. Treat it as a clear only after checking the depth state,
masks and strip corners. A projected status icon has its own viewport.
Use that transform to recover the right edge when the register reads
zero and the icon crosses column 2048.

The color check alone missed stale scenery at the bottom of q3dm7.
Run `qtest_x86_radeon.py` with `--group wide --group portrait` and
compare two in-game turns with `check_quake3_turn.py`. Check the final
row and column separately. On a Windows 98 SE Deluxe v10 copy with
the fitted menu driver, the game rendered through both edges at
3840 × 2160 and 2160 × 3840. These checks used software GL in a VM.
They do not establish the frame rate on a 4K monitor.

### Desktops with partial eight-pixel characters

Install the matching emulator, host and presenter together. Earlier
emulators showed only 1360 columns at 1366 × 768 even when Windows
acknowledged 1366. The installer now requests the exact width when
both dimensions divide evenly by the selected scale. Unprepared
disks keep the previous eight-pixel alignment.

The RV100 counts horizontal positions in groups of eight. For the last
one to seven pixels, the new timing adds their count to 18 horizontal
blank characters and adds 13 blank lines to the usual vertical total.
The emulator checks both sync pulses, active dimensions, pixel depth,
pitch and framebuffer bounds before extending the visible width. Row
padding alone cannot select a wider mode.

On Windows 95 and 98 SE Base v5, boot at 1366 × 768, switch to
1360 × 768, 768 × 1366 and 1024 × 768, then switch back. Both guests
passed. The last six taskbar columns matched the end of the 1360-wide
taskbar. Device tests exercise each remainder, invalid sync and short
pitch.

Use the same validated width for the 3D viewport and the final copy.
At 2049 through 2055 the whole characters still encode 2048 pixels,
so a wide render target also needs the extra scissor bit. Device tests
check the last pixel, row padding and readback. Before the fix the
2731 × 480 target produced no GL presentation and a black last pixel.

On a new Windows 98 SE Deluxe v10 installation for a 2731 × 1537
panel, separate applications filled every pixel at 1360 × 768,
2731 × 1537 and 1537 × 2731 with the expected four colors. Each used
the Radeon OpenGL driver. A second installation for 2731 × 1536 ran
Quake III Local Play fullscreen. During a turn in q3dm7, 949 pixels
in the last column and 2275 in the bottom row changed. Both tests
returned to a responsive Start menu in the VM.

## Extended desktop and game tests

The [private image builder](../../apps/windows/radeon/README.md) pairs the RV100 CRT changes with a Windows display helper and updated timings. This work follows the 7.6.2 comparison. Older results below describe their original builds. The changes are experimental and do not migrate existing profiles.

Measure play on the physical display with `RB_PRESENT_TRACE=1` and `RB_PRESENT_TRACE_GRID=compare` on one connected output. For small changes during a scoreboard, use [adaptive sampling](windows-radeon-games.md#count-visible-changes-during-play) for the whole run. Keep the clock and display unchanged. Record the interval using `CLOCK_MONOTONIC` on the presenter host. Analyze the completed flips with the command below.

```sh
python3 presenter/tools/game_frames.py "$TRACE" "$START_US" "$END_US"
```

Pass `--expect-size 1024 768` to check a requested 1024 × 768 mode. Use the
expected guest dimensions even when the monitor runs at a different size.
Add `--every-refresh` for continuous motion on a 60 Hz panel. This rejects
missed refreshes, repeated samples and gaps over 17 ms, including at the
edges of the interval. The command prints the report before returning
failure. Check the actual game view as well. A game can report fullscreen
after Windows has silently selected a larger desktop.

The RV100 renderer stages packed BGRA scanout reads of at least 1 MiB in
a reusable pixel buffer when the host supports the format. The
`packed_reads` counter records completed transfers. It is independent of
presentation rate. Other layouts and failed transfers use client memory.
The synthetic PC checks include a 1600 × 1200 page flip, a CPU edit and
a 400 × 300 double-scan mode with a padded pitch.

Run `MODEINFO.EXE` to test small fullscreen modes through
`ChangeDisplaySettingsA`. Depth zero leaves the color depth unspecified.
Check the game's console for failed mode requests and compare the captured
framebuffer size with the requested size.

The diagnostic samples a 32 × 16 grid of RGB pixels inside the submitted game viewport. It pairs the samples with the kernel's completed flips. A repeated image can mean a stationary view, so use continuous motion. Check gaps, repeated samples and missed flips alongside the average. `repeated_with_damage` counts unchanged samples when the guest display update sequence advanced. `repeated_without_damage` counts the remaining repeats. A new update can contain the same pixels. A game counter, a timedemo, the virtual display or a recorded audio file cannot establish physical display and speaker performance.

For a reproducible Quake III comparison, use the installed Arena Demo 1.11, sound enabled, 640 × 480, the same Windows disk and first-boot IDE settings. Use `opengl32` for Radeon and `3dfxvgl` for Voodoo2. Run `q3dm7` in free-for-all mode with `timedemo 0`, `com_maxfps 125`, `cg_deferPlayers 0` and `bot_minplayers 0`. Add Daemia, Visor and Major at skill 3 after map load. Once the players join, move forward, alternate turn directions, fire and jump for at least 29 seconds. Record load and join interruptions separately. For the [late-join comparison](windows-radeon-games.md#december-23-physical-play) start with an empty map at 1024 × 768, set `bot_minplayers 4` and record the first minute with `cg_forceModel 0`. Repeat on a fresh boot with `cg_forceModel 1`. Repeat at increasing resolutions, verify the actual game size and renderer, quit, open Start and shut down Windows normally.

## What the guest actually uses

* [The launcher](../../hostd/retroboot/winpc.py) pairs standard VGA
  (`1234:1111`, 32 MiB) with `rb-display` on supported packages.
  [RBDISP9X](../../apps/windows/win98/rbdisp9x.c) polls the I/O ports starting
  at `0x5310` every 400 ms. It requests a 32-bit Windows mode through
  `ChangeDisplaySettingsA` and defers requests while Voodoo2 or a fullscreen
  application owns the screen. Mode fallback can acknowledge a request.
  Check the resulting image dimensions too.
* On the Deluxe disks, DirectDraw 7 reports `vmhal486.dll` on 95 and
  `vmhal9x.dll` on 98 SE. The primary driver reports blits, creates an
  offscreen video-memory surface, and exposes the Microsoft RGB software
  Direct3D device. System OpenGL chose Microsoft GDI Generic. The
  [DirectDraw driver capabilities](https://learn.microsoft.com/en-us/windows/win32/api/ddraw/nf-ddraw-idirectdraw7-getcaps)
  alone say nothing about physical GPU execution.
* Enumerating non-display devices exposes a separate `121a:0002` adapter.
  `3dfx32v2.dll` reports the Voodoo2 DirectX 6 driver and a Direct3D HAL
  accessible through Direct3D 7. We selected that adapter explicitly.
  A game restricted to the primary adapter can still get software rendering.
* Quake II Test's `3dfxgl.dll` imports `glide2x.dll`. The installed
  `3dfxVGL.dll` imports `glide3x.dll`. This game-specific OpenGL route and
  the Direct3D HAL are distinct. Both exercise the emulated PCI board.
  [The Voodoo2 device](../../emulator/x86/hw_display_voodoo2.c) handles
  registers, the command FIFO, linear framebuffer and texture writes at BAR0
  offsets 0, 2, 4 and 8 MiB. It switches the displayed output between VGA
  and Voodoo2. The host renderer can use GL or the software fallback.
  Radeon does not implement the Glide interface.

## Transfer from the Mac

The PC and classic PowerPC manifests pin QEMU 11.0.2 at the same revision.
[The PC build](../../emulator/x86/prepare_x86_sources.py) verifies
the patch digests and applies the display hunks of 11 shared patches
in manifest order followed by the Windows Radeon patch. It leaves UniNorth out of the PC build. This reuses the R100-family
2D engine, PCI address translation, command processor, texture cache, GL
renderer and readback logic. The separate G5 Radeon 9800 implementation
was outside this test.

The two [Mac ROM downloads](../../hostd/retroboot/roms.py) matched their
pinned digests. Each has a single Open Firmware image (PCI code type 1).
Two PC option ROMs tested privately on the emulated
64 MiB Radeon 7000 PCI (`1002:5159`)
had x86 code type 0 and valid image checksums. Both booted through SeaBIOS.
The driver and game runs used a 36 KiB VGA-only [PC board BIOS](https://adrianwnuk.pl/tech/r100).
The [Storage page](../manual/06-display-and-3d-graphics.md) offers a separate
Windows entry through the same copyright acknowledgment, download, digest
check and local upload process as the Mac entries. The PC firmware has its
own URL on mcchord.net. The notice is enforced in the application. The
static file server does not enforce it. There is no firmware or driver in Git.

Only a prepared Windows 95 or 98 SE machine with
`template.win9xDisplay = "radeon7000"` selects the PC ROM. The launcher
checks for both `win9x-radeon-1` and `rb-display-1`, validates the ROM and
stages it in the machine directory. An unavailable package or missing BIOS
stops that launch with a diagnostic. The 3dfx setting remains independent.
The ARM64 PC package omits the experimental device patches and feature.

The `linux-x86-r7` PC package supports the extended modes and
`x86-defer-ticks-2`. For an archive, use the [image builder](../../apps/windows/radeon/README.md)
with `--machine-dir`. The importer accepts `win9xDisplay` only for
Windows 95 and 98 SE and only with the value `radeon7000`. Without that
field, the normal Windows adapter remains in use. Older importers can
discard this field even when their emulator supports Radeon. Install
the matching RetroBoot build before importing the disk.

The PC build ordinarily packages standard and Cirrus VGA firmware.
For the initial stock QEMU check we supplied its separate `vgabios-ati.bin`.
Windows fell back to 640 × 480 at 16 colors after driver installation.

[AMD's Catalyst 6.2 package for Windows 98/Me](https://www.amd.com/en/support/downloads/drivers.html/graphics/legacy-graphics/radeon-7xxx-series/ati-radeon-7000-series.html)
contains a generic `PCI\VEN_1002&DEV_5159` match in `C5_30314.INF` under
`RV100_ENU`. The driver version was 4.15.1.9165. The package includes
`ATI2DRAG.DRV`, `ATI2VXAG.VXD`, Direct3D components and `ATIO9XXX.DLL`.
The running DirectDraw driver identified itself as `ati3duag.dll`. Its event utility
imports `ChangeDisplaySettingsExA`, missing on the tested Windows 95 disk.
That combination stayed in fallback VGA.

For 95 OSR2.5 use the older 4.13.01.9031 driver. The April 2002 package
listed by [Phil's Computer Lab](https://www.philscomputerlab.com/radeon-9x-drivers.html)
has an explicit Radeon 7000 / VE match for the same PCI ID in
`Atidrive/atii9xag.inf`. DirectDraw reported `ati3d1ag.dll`.
The tests used the extracted display driver only.
The results below apply to these specific guest configurations.

## Initial failures before the PC patch

| Experiment | Observation |
| --- | --- |
| PC bus test without Windows or an option ROM | RV100 and R100 each passed explicit-pitch 32-bit fill, copy and guard-pixel checks. Two textured triangles submitted through a PM4 indirect buffer returned the expected colors on Mesa llvmpipe. |
| Mac display patches and either PC ROM | The Windows 98 SE driver programmed the PCI GART (`0x1d0`–`0x1e0`), ring base/control (`0x700`, `0x704`), read pointer address (`0x70c`) and scratch writeback (`0x770`, `0x774`). It then polled BAR2 + `0x7b0` for low bits equal to 8. Reads returned zero. No 2D or 3D work followed. |
| Seed that emulated register once through qtest, VGA-only PC ROM | 1024 × 768 × 32 desktop, GDI and DirectDraw copies. Missing text and black icons. Windows submitted opcode `0x93`, unimplemented in `ati_2d_packet`. Its exact contribution to the corruption remains unproven. Direct3D reached 640 × 480 and polled `0x210` at zero. |
| Also simulate a moving scanline | The HAL created a device. QEMU counted two draws, six vertices and two readbacks. Both captured frames were solid blue, missing both triangles. ATI's OpenGL provider reported `RADEON 7000 DDR x86` and returned black after a green clear with no GL error. The desktop resized to 800 × 600 and back. |

## PC device changes

[The PC-only patch](../../emulator/patches/retroboot-win9x-radeon.patch)
applies after the Mac patches. The following changes operate on device
commands from the guest. Tests no longer seed registers through qtest.

* The driver polls the video DMA status at `0x7b0`. Idle GUI and video
  queues report two and eight free entries respectively. The older driver
  checks both. Descriptor DMA execution is unimplemented.
* [Current scanline](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/radeon/radeon_reg.h)
  follows virtual time, the configured refresh rate and the programmed
  vertical total. Scanout and flips continue with the interrupt masked.
  This approximation omits PLL timing and interlace.
* The command processor accepts packed proportional glyphs (`0x93`),
  bands of spans (`0x98`), register-based paint, copy and scissor commands,
  and separate source and destination keys in `0x9c`. The mask comes from
  the compare mask register. Color copies can use a PCI GART surface on
  one side, with bounds checks and translation across physical pages.
* When Windows draws an 8-bit DIB into a 32-bit desktop, it can send
  a 256-color palette in table 2 of `LOAD_PALETTE` (`0x2c`) followed
  by indexed host data (`0x94`). Expanding those indices fixed scrambled
  graphics in Hover! and is covered by an independent GDI test.
* GDI `StretchBlt` can use the 3D engine. The captured `0x25` packets
  use primitive 8 with consecutive top-right, top-left and bottom-left
  vertices. The fourth position and texture coordinates are the sum of
  the first and third minus the second. For these rectangles convert
  `NON_POWER2` texel coordinates to GLES coordinates using image width
  and height, independent of the pitch. Preserve normalized coordinates
  on ordinary power-of-two textures.
* With bit 1 of `PP_CNTL` set and auxiliary scissor control
  `0x26f0 = 0x10000000`, intersect the render bounds with the inclusive
  corners in `0x1cd8` and `0x1cdc`. Keep the original rectangle for texture
  interpolation. Multiple or exclusive auxiliary regions remain untested
  and unsupported.
* FreeCell sends 71 × 96 monochrome cards through `0x94` using source
  selector 4. Nine bytes per row account for all 216 data words. Keep
  the byte padding in both the transfer length and the cursor when
  flushing bands. Selector 3 still packs successive rows together.
  Slot outlines use `0x95` with successive Y_X vertices.
* Draw solid lines through their penultimate pixel, including reversed
  lines. For sloped lines, start at the original vertex and clip each
  pixel. Round halfway coordinates toward the top of the screen, or
  toward the left for a positive slope and the right for a negative
  slope when rounding X. The line test covers all eight octants. This
  path handles solid brushes and source-independent raster operations.
  Sloped segments share a limit of 65,535 pixel steps per packet.
  Stipple and source-dependent lines remain unsupported.
* The observed 8 × 8 monochrome brush uses bit zero for the leftmost
  pixel. The source bit order is independent. For disabled menus the
  driver uses raster operation `0xb8` to paint pattern bits where the
  source bit is zero and retain the other destination bits. The device
  test evaluates all 256 ternary operations on eight input combinations
  using pattern `0xf0`, source `0xcc` and destination `0xaa` per byte.
* The ICD sends the Z mask reset before writing the depth value at
  `0x3230`. RV100 defers the clear until depth use. The observed 312
  units at 256 pixels apiece cover 208 rows at depth pitch 384 for a
  320 × 200 target. See also the [Linux Radeon clear paths](https://android.googlesource.com/kernel/omap/+/efffbeee5bc4168059683714b300d307f5193d69/drivers/char/drm/radeon_state.c).
  Partial Z clears are still approximated as whole rows. The model does
  not implement general compressed depth storage or arbitrary tile masks.
* The older OpenGL driver posts `WAIT_FOR_IDLE` through the ring before
  reading the back buffer directly. Arm the existing readback traps at that
  fence. RV100 CPU reads and writes of the tested macro-tiled render target
  use 256-byte × 8-row tiles when no linearizing surface descriptor covers
  it. The emulator keeps the 2D, GL and scanout copies linear. The raw view
  requires complete tiles and the default lazy readback setting.
* For [S3TC](https://wikis.khronos.org/opengl/S3_Texture_Compression) maps
  the renderer decodes 4 × 4 blocks at upload. Quake II Test selected DXT1
  for some wall and floor textures. Previously those surfaces were black.
  Device tests also cover explicit and interpolated alpha in DXT3 and DXT5.
* With the [X2 microtile flag](https://sources.debian.org/src/mesa/7.7.1-6/src/mesa/drivers/dri/radeon/server/radeon_reg.h)
  set, narrow uncompressed mip levels in the linear CPU view use 16-byte
  row alignment. Each level still begins on a [32-byte boundary](https://sources.debian.org/src/mesa/7.7.1-6/src/mesa/drivers/dri/radeon/radeon_mipmap_tree.c).
  A striped floor in Quake II Test on 95 exposed the issue. A new test
  samples all seven levels from 64 × 64 down to 1 × 1. It caught 15,744
  wrong pixels on 95 and 15,488 on 98 SE before the pitch fix.
* Under KVM, the x86 video BIOS loop at C000:6508 needs a moving PLL test
  counter. Model an 8-bit saturating counter from virtual time at 27 MHz.
  The register is a firmware compatibility approximation.
* For DOS mode changes, a VGA clock write during sequencer reset with the
  six-bit DAC selected releases the extended display. RV100 handles the
  observed matching read and write bank selectors at 0x38 and 0x3c. The two
  halves must describe a contiguous 64 KiB window. Other bank arrangements
  remain unverified. The launcher uses precise VGA retrace only for Radeon.
* The driver can initialize host data with 0x94 and issue 0x19 scanline
  transfers using that state. In Golf 1998 Lite a full 800-pixel RGB565
  row is 402 words including coordinates and dimensions. Validate the
  payload before forwarding it to the regular clipped host-data path.
* The Windows HAL encodes [blend factors](https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dblend)
  such as source alpha / inverse source alpha as 5 / 6. The GL driver uses
  38 / 39. Handling both fixed the white sky and gauges in the first
  3DMark 99 MAX race. Tests exercise transparent, opaque and multiply cases.
* Keep the order of small draws while batching them for the GL thread.
  Cache common shader variants and bound the queued draw data. A repeated
  scanout offset with an unchanged pending generation needs no new fence.
* Within a vertex upload, reuse the viewport, raster state, program and
  uniforms for adjacent draws when their inputs match. Look up a generic
  shader on every use until it specializes. A program change reloads all
  uniforms. Within the batch, remember the last target and bound texture
  for each unit. A target change can allocate a texture, so invalidate
  the bindings on every target lookup. Check sampler state on every draw
  because two units can refer to the same texture. Drop the saved state
  at the end of the batch. The device check `check_batch_state` changes
  scissor, alpha threshold and texture independently. The companion
  `check_batch_bindings` exercises specialization, changing wrap modes,
  a texture shared by two units and a second render target.
* The Win9x guest uses one vCPU. Synchronize KVM writes on the first
  texture lookup of a submission and retire imported VRAM bits in KVM.
  QEMU retains its own dirty bits for display and texture consumers.
  A profile on the X1 showed repeated imports of the same dirty pages
  consuming most of the sampled emulator time on the KVM thread. The
  optimization assumes a single submitter. SMP and migration are untested.

## Windows 95 and 98 SE stress results

The renderer reported `Radeon 7000 SDR x86` on 95 and
`RADEON 7000 DDR x86` on 98 SE. DirectDraw identified `1002:5159` on
both. The counts below are per OS. Captures use QMP on the unscaled display. The Python checker
replays the cases with independent drawing code and checks every RGB byte
inside the specified rectangles, including edges and untouched pixels.
The text case uses the same Windows font on the standard VGA disk as its
reference. The OpenGL test also reads the back buffer before each swap and
reports a 32-bit FNV-1a checksum in RGB order from the top row down.

| Workload | Frames | Pixels compared | Mismatches |
| --- | ---: | ---: | ---: |
| GDI fills, overlapping scrolls, clipped inversions, text, indexed DIB, brush patterns, edges and scaled copies | 8 | 512,000 | 0 |
| DirectDraw fills, copies, zero and nonzero source keys | 4 | 256,000 | 0 |
| OpenGL quads, depth ordering, two clear values, texture, update, DXT1 and mipmaps | 8 | 512,000 | 0 |
| Direct3D 7 primary HAL, two flips, textured tiles and blending | 4 | 1,228,800 | 0 |

Each stress run compares 2,508,800 displayed pixels across 24 frames.
The separate smoke probe compares two more full-screen Direct3D triangles
(614,400 pixels including edges) using pixel centers on Radeon. Only the
legacy Voodoo2 smoke check retains an edge tolerance. The combined
Radeon tests compared 6,246,400 displayed pixels across both releases
with zero mismatches. All 16 OpenGL back-buffer checksums matched.

The scaled copy test draws 32 colored tiles into a 128 × 80 compatible
bitmap. It shrinks the image to 64 × 40, enlarges it to 192 × 120 and
repeats the shrink with a 48 × 31 clip. The reference reconstructs
the tiles and untouched background. Before the rectangle fix the
first two operations alone produced 33,975 wrong pixels on each OS.
The device tests also cover a padded 3 × 2 texture, a normalized
2 × 2 texture and a disabled clip on both RV100 and R100.

Both stress programs check a visible 800 × 600 resize and return to 1024 × 768.
The comparisons cover those scenes only. In particular the 2D and GL
areas are 320 × 200 windows, and the Direct3D targets are 640 × 480 × 16
using colors exactly representable in RGB565. Game frames need separate
validation.

## Game coverage

On each OS, Hover! matched a standard VGA reference at all 196,608
pixels of its 512 × 384 title image. The startup helper moves the mouse
outside the game to avoid including the software pointer. No pixels are
masked. The checker verifies the control's VGA configuration and the
163 colors in the reference rectangle before comparing it. The runner
starts the game with F2 and samples 16 frames each
during forward motion and steering. Those frames check motion only.

Each Quake II Test run used a separate snapshot of the installed game.
The system OpenGL and bundled MiniGL routes produced 16 distinct 640 × 480
gameplay captures apiece on each OS with Radeon as the primary. On 95 the
system route needed an explicit `+set vid_fullscreen 1`. A resize requested
during gameplay took effect after quitting. Windows returned at 800 × 600,
resized to 1024 × 768 and shut down from the Start menu. Device counters
distinguish Radeon draws from Voodoo2 swaps. The two game paths have
different rasterizers and the samples capture different moments. Review
the menu and gameplay images for corruption. Frame uniqueness alone does
not establish correctness or frame rate.

Quake III Arena Demo on 98 SE reached gameplay through both the system
ATI driver and the Voodoo2 driver. The functional runs checked 16 distinct
captures per driver, deferred resize to 800 × 600, return to 1024 × 768 and
shutdown. See the [physical runs and library checks](windows-radeon-games.md)
for the separate display measurements and outstanding game issues.

Earlier exploratory checks on 98 SE showed SkiFree animating, pausing
on F3 and resuming. GTA2 reached an 800 × 600 street scene on Voodoo2.
Some frames had dark wedges near the edges, also visible in the
[earlier game capture](../images/manual/win98-deluxe-gta2.png).
Their cause is unresolved.
Neither game is included in the pixel counts.

## Earlier control runs and diagnostic timings

Tests used separate, verified copies of Windows 95 OSR2.5 Deluxe v4
(Pentium, 64 MiB) and Windows 98 SE Deluxe v6 (Pentium II, 128 MiB).
The shared Linux x86-64 VM used TCG, a 512 MiB translation cache and
software Voodoo2. The release emulator was linux-x86-r5. The Radeon build
used a separate QEMU binary compiled with `-O1` and software GL.

The two numbers in each timing cell are the medians from two runs. Each
run took three guest `GetTickCount` measurements. Each measurement includes
128 alternating 320 × 200 fill/copy pairs and a final pixel read.
Outside the timer the probe checks both sides of an asymmetric inset. DirectDraw uses an offscreen video surface and the primary
surface. The GDI and DirectDraw insets passed in all three rows.

| Guest and primary driver | GDI ms | DirectDraw ms | Direct3D device tested | Double-buffered system GL |
| --- | ---: | ---: | --- | --- |
| 95, standard VGA | 55 / 55 | 151 / 110 | Voodoo2, both triangles correct | Green |
| 98 SE, standard VGA | 51 / 50 | 46 / 26 | Voodoo2, both triangles correct | Green |
| 98 SE, experimental RV100 with both diagnostics | 10 / 6 | 11 / 12 | Radeon HAL, both triangles missing | Black |

The clocks are coarse, host load varied, and the Radeon desktop skipped
drawing visible content. These measurements cannot establish a speedup.
A preliminary single-buffered GL probe faulted in OPENGL32.DLL on 95.
The double-buffered back-buffer check above passed. Single-buffer support
remains unverified.

On each standard VGA guest we checked the red and green triangle interiors
and blue backgrounds at 640 × 480, excluding a narrow rasterization boundary.
Both desktops resized to 800 × 600 and back to 1024 × 768, responded to the
Start menu and shut down through Windows. In separate runs of the PC test
build with standard VGA selected, Quake II Test produced 16 distinct gameplay
captures per OS. A pending resize left the game at 640 × 480, appeared at
800 × 600 after exit and was followed by a successful 1024 × 768 request.
These are functional results. No physical GPU, physical display cadence,
KVM, audio quality or ARM performance was measured here.

## Reproduce

Work in a disposable checkout on Linux. Use the normal PC build dependencies,
Mesa EGL/GLES, Python 3 with Pillow, MinGW-w64 and mtools. Keep all disks,
Windows drivers, firmware and captures outside Git. Set `SUPPORT` to the
PC package's `share/qemu` directory. Run these commands from the repository
root. The staging directory must be fresh.

```sh
t=$PWD/emulator/tests/win9x
w=$PWD/build/win9x-radeon
python3 "$t/prepare_radeon.py"
mkdir "$w/out"
(
  cd "$w/out"
  ../qemu/configure --target-list=i386-softmmu --enable-tcg --enable-slirp \
    --disable-debug-info --disable-docs --disable-gtk --disable-sdl \
    --extra-cflags=-O1 --extra-cxxflags=-O1
  ninja -j2 qemu-system-i386
)
qemu=$w/out/qemu-system-i386
python3 emulator/tests/qtest_x86_radeon.py --qemu "$qemu" --support "$SUPPORT"
```

For development, build the related changes together. Select the device
checks that exercise them before starting another Windows guest. For
example, append `--group portrait --group wide` to the last command
when changing the viewport. Other groups are `modes` for clocks and
double scan, `slots` for display delivery, `flips` for page flips and
`card` for VGA, command queues, GART and drawing on both card models.
Omitting `--group` runs all device groups. The optional `--kvm-flips`
always adds the CPU write checks. None of these checks boots Windows.

Use a stopped **disposable copy** of a Deluxe disk with DirectX 7 or later.
Set `DISK` to that copy and `PRIVATE` to a private working directory.
The FAT offset and Startup folder below are specific to these copies.
The probe writes to QEMU debugcon port `0xe9` and requires an emulated guest.
Build the four graphics probes and the game startup helper. Use one
Startup executable at a time on each copy.

```sh
OUT="$PRIVATE" "$t/build-probes.sh"
probe=::/WINDOWS/STARTM~1/PROGRAMS/STARTUP/ATIQA.EXE
mcopy -o -i "$DISK@@1048576" "$PRIVATE/RBGFX.EXE" "$probe"
python3 "$t/capture_graphics.py" --windows 98 --qemu "$PC_QEMU" --support "$SUPPORT" \
  --disk "$DISK" --output "$PRIVATE/control98"
python3 "$t/check_graphics.py" "$PRIVATE/control98"
```

Use the release binary for `PC_QEMU`. Repeat with `--windows 95`, the 95
copy and a fresh output path. The runner uses a temporary disk overlay,
restricted networking, and a private QMP socket. It captures both frames and
checks that the requested desktop dimensions persist. It quits the emulator
after capture. Test Windows shutdown separately.

For the experimental guest, stage the extracted `C5_30314.INF` and its
`B_30408` files on another private 98 SE copy. Install the Radeon 7000 driver
using Have Disk, restart and finish hardware detection before adding the
probe. Use `-vga none,retrace=precise` and `-device ati-vga,id=rv,model=rv100,vgamem_mb=64,addr=2,romfile=...`.
Keep Voodoo2 in slot 3. Set `ROM` to the private x86 option ROM.
For 95 instead, copy the 9031 Atidrive directory to `C:\ATI`. In Update
Device Driver Wizard select Other Locations, specify that directory and
use it again for the file copy. Confirm the 1024 × 768 True Color mode
and restart as requested. Dismiss the ATI help window and uncheck its
startup option. Verify a cold boot before placing the test in Startup.
Set `ATI_DISK` to the stopped copy with the installed ATI driver. Keep
`DISK` pointed to the same OS and revision with standard VGA for text.
The following commands run the original smoke probe,
a standard VGA text reference and the two stress programs. `ATIQA.EXE` uses
the primary HAL and runs system OpenGL after Direct3D.

```sh
run_probe() {
  disk=$1
  exe=$2
  output=$3
  shift 3
  mcopy -o -i "$disk@@1048576" "$PRIVATE/$exe.EXE" "$probe"
  python3 "$t/capture_graphics.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
    --disk "$disk" --output "$PRIVATE/$output" "$@"
}
run_probe "$ATI_DISK" ATIQA smoke --rom "$ROM"
python3 "$t/check_graphics.py" --radeon "$PRIVATE/smoke"
run_probe "$DISK" RB2D vga2d
run_probe "$ATI_DISK" RB2D rv2d --rom "$ROM"
python3 "$t/check_stress.py" --radeon "$PRIVATE/rv2d" --text-control "$PRIVATE/vga2d"
run_probe "$ATI_DISK" RB3D rv3d --rom "$ROM"
python3 "$t/check_stress.py" --radeon "$PRIVATE/rv3d"
```

Inspect `dbg`, the captures, `rv`, `v2` and `qemu.log`.

For 95, repeat with `--windows 95` and separate inputs and output names.
For the game runs put `READY.EXE` in Startup on each stopped copy.
Run Hover! once on standard VGA, then compare the title on Radeon.
The origin of the 512 × 384 image on the tested 98 SE disk was (62, 74).
On the 95 disk use `--windows 95 --origin 142 134`. Check the complete
title captures when using a different disk revision. Run Quake II Test
through the system OpenGL driver and the bundled MiniGL separately.

```sh
for disk in "$DISK" "$ATI_DISK"
do
  mcopy -o -i "$disk@@1048576" "$PRIVATE/READY.EXE" "$probe"
done
python3 "$t/capture_hover.py" --windows 98 --origin 62 74 --qemu "$qemu" \
  --support "$SUPPORT" --disk "$DISK" --output "$PRIVATE/hover-vga"
python3 "$t/capture_hover.py" --windows 98 --origin 62 74 --qemu "$qemu" \
  --support "$SUPPORT" --disk "$ATI_DISK" --rom "$ROM" \
  --control "$PRIVATE/hover-vga" --output "$PRIVATE/hover-rv"
for driver in opengl32 3dfxgl
do
  python3 "$t/capture_game.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
    --disk "$ATI_DISK" --rom "$ROM" --driver "$driver" --output "$PRIVATE/q2-$driver"
done
for driver in opengl32 3dfxvgl
do
  python3 "$t/capture_game.py" --windows 98 --game quake3 --qemu "$qemu" \
    --support "$SUPPORT" --disk "$ATI_DISK" --rom "$ROM" --driver "$driver" \
    --output "$PRIVATE/q3-$driver"
done
```

For a submission rate sample, add `--rate 20 --voodoo-gl` to each
`capture_game.py` command. On Windows 98 SE with the release x86 r6
package, also add `--irq-poll`. Use the same driver-prepared disk for
each snapshot. Omit `--rom` on the 3dfx run to test the standard VGA
configuration. Keep it to compare drivers with both devices present.
With `--kvm --voodoo-gl` the probe requests the ordered FIFO used on
supported PCs. Inspect the host renderer in `qemu.log` for each run.

The probe saves both device samples, two screenshots outside the timed
window and `rate.json` after game exit, resize and shutdown. It divides
Radeon scanout readbacks, front-buffer copies or Voodoo2 swaps by the
elapsed monotonic time. At 320 × 240 the 9031 OpenGL driver copies the
completed frame to the front buffer. The probe reports `gl_presents` for
this path. It rejects a sample that mixes copies and scanout readbacks.
These counters estimate submission rates. Use the game's own timedemo
to compare identical frame counts. Measure visible changes at the
presenter separately.

Use a disk with the Quake III demo installed. Select a preset with
`--quake3-mode 0` through `--quake3-mode 11`. The probe defaults to 3
(640 × 480). Check the console and screenshots for the requested
fullscreen geometry. A game drawn into a corner of the desktop fails
the size check. For the 125 fps run add
`--maxfps125`. For DOS Quake, copy the installed Quake shortcut to
`C:\RBTEST.PIF` on the stopped disposable disk and run the following.
Add `--timedemo` for the longer console test. Read the game result from
the console capture. Timing the screenshots does not measure frame rate.

```sh
python3 "$t/capture_dos.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
  --disk "$ATI_DISK" --rom "$ROM" --output "$PRIVATE/dos-quake"
```

The DOS probe checks the restored desktop, Start menu, resize to
800 × 600 and back and Windows shutdown. For a separate exit check
add `--windowed-exit` to press Alt+Enter after the fullscreen captures.
Inspect the windowed game, console and finished DOS window. Run
`--timedemo` separately to keep its workload fullscreen.

To isolate the mode change from the game, install this standalone test
on a stopped private copy with READY in Startup. Use GNU binutils on x86.

```sh
as --32 -o "$PRIVATE/vgatext.o" "$t/vgatext.s"
ld -m elf_i386 -Ttext=0x100 --oformat binary \
  -o "$PRIVATE/VGATEXT.COM" "$PRIVATE/vgatext.o"
mcopy -i "$ATI_DISK@@1048576" "$PRIVATE/VGATEXT.COM" ::/VGATEXT.COM
python3 "$t/capture_vga.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
  --disk "$ATI_DISK" --rom "$ROM" --output "$PRIVATE/vga-text"
```

Repeat with the same program on the standard VGA disk, a fresh output
path and no `--rom`. The program waits for input at the color bands and
again at the text prompt. The `dbg` markers G, T and E indicate graphics
drawn, text written and exit requested. Inspect the captured desktop and
the last marker if the transition times out.

Use the separate
[library runner](windows-radeon-games.md#repeat-the-library-checks) for
installed shortcuts, interactive captures and per-device activity.

The probes default to TCG. For a prepared Windows 98 SE copy on a
KVM-capable x86 host add `--kvm`. This selects the single Pentium II
with the Intel vendor ID and retains snapshot mode. The headless probe
measures image content and transitions. Physical timing also needs a
presenter and a monitored display.

For a [Windows clock check](windows-radeon-games.md#windows-clock-check)
repeat the same KVM run with `--kvm-timer split` and then
`--kvm-timer deferred`. Both move the legacy timer and interrupt
controller into QEMU using `kernel-irqchip=split`. Only the latter
enables `isa-i8259.x-rb-defer-ticks=on`. Standard KVM stays available
by omitting the timer option.

On Windows 98 SE Base v5, Deluxe v10 and Mega Deluxe v6, the
[launcher](../../hostd/retroboot/winpc_accel.py) normally selects deferred
delivery when KVM and the Radeon desktop are active and the package
supports desktop resize, ordered FIFO and `x86-defer-ticks-2`. Standard VGA
uses the in-kernel KVM interrupt controller.

On Intel Alder Lake-N (family 6, model 190), including the N100, RetroBoot
7.7.3 also uses the in-kernel interrupt controller with Radeon. To reproduce
this configuration, use `--kvm` without `--kvm-timer`. The graphics cards
and saved processor mode stay the same.

The stored launch command retains TCG. Global device settings survive an
accelerator fallback, so the PIC checks the active accelerator when it
starts. Only split KVM and the deterministic device test can enable the
queue. Earlier packages keep their previous launch options.

The Windows 98 SE lab guest programmed PIT channel zero in mode 2
with a divisor of 1193 during Quake III. Several timer periods can
pass while the CPU waits for a video operation. The optional controller
retains up to 16 extra rising edges on IRQ0. Acknowledging one leaves
the next request pending. The interrupt mask and in-service register
still govern delivery. Reset and state loading drop the local backlog.
Long stalls can still lose ticks.

Run `emulator/tests/qtest_x86_pit.py --qemu "$QEMU" --support "$SUPPORT"`
to advance the virtual timer by fixed intervals and poll the controller.
The checks cover the ordinary and deferred paths, the queue limit,
masking, end of interrupt and reset. They also inspect both PICs with the
option set under TCG. Add `--kvm` on a capable host to check split KVM too.
These checks need no Windows disk. Reserve a physical clock comparison
for a change that affects timing during play.

For a manual game check launch
`C:\GAMES\QUAKE2\Q2TEST.EXE +set vid_ref gl +set gl_driver 3dfxgl +set vid_fullscreen 1 +set s_volume 0.5`
from Run. After gameplay begins, capture 16 QMP screendumps about 450 ms
apart. Before the fifth, set `host-resize-request` on
`/machine/peripheral/rbdisp` to `800x600`. Check the game menu, quit through
the console, verify the deferred mode, request `1024x768` and shut down.

### Check low resolutions

Run `MODEINFO.EXE` to test GDI mode acceptance. On a fresh disposable
copy, run `DDMODES.EXE` after READY to switch exclusive DirectDraw 7
through 320 × 200, 320 × 240, 400 × 300, 512 × 384, 640 × 400 and 640 × 480 at
16 and 32 bits. Each successful mode stays active for 1.4 seconds.
Compare each `request` and returned `mode` in debugcon with a QMP
screen capture. Require twelve exact matches, `mismatches 0`, `end` and a
responsive desktop after the test. If the log stops at `create`, inspect
the guest for a Ddhelp fault before attributing a failure to a size.

For live GDI verification, use `build-probes.sh` to build `GDILIVE.EXE`.
Copy it to the root of a private Windows disk with READY installed and
a 1024 × 768, 32-bit desktop. Run the capture with the same private
QEMU and firmware setup as above.

```sh
python3 emulator/tests/win9x/capture_low.py --windows 98 --rom "$ROM" \
  --qemu "$qemu" --support "$SUPPORT" --disk "$ATI_DISK" \
  --output "$PRIVATE/live-modes"
```

The guest switches into all six sizes at 8, 16 and 32 bits. Each time
it checks the desktop size and depth and draws a red, green, blue and
white test pattern. The host checks the active framebuffer dimensions
and one RGB sample in each quadrant. Require 18 matches in order, a
return to 1024 × 768, a responsive Start menu and a clean shutdown.

On a private Windows 95 OSR2.5 image with the expanded 9031 driver,
all 57 desktop sizes passed live 32-bit switches in the TCG lab. The
test checked each acknowledgment, two visible frames at the requested
size and the settled taskbar. It returned to 1024 × 768, opened Start
and shut down. See the [builder options](../../apps/windows/radeon/README.md).

On that profile the six 32-bit GDI game modes matched their dimensions
and quadrant colors. All 12 switches to 8 or 16 bits returned
`DISP_CHANGE_RESTART`. The 18-switch GDI test therefore failed.
In a separate boot, exclusive DirectDraw 7 passed all 12 switches
at 16 and 32 bits, including the screen captures. This test does
not cover 8-bit DirectDraw.

We tested two more private Windows 98 SE driver combinations from
[Phil's Computer Lab](https://www.philscomputerlab.com/radeon-9x-drivers.html).
On disposable snapshots, the 9109 and 9138 files with added low-mode
registry entries passed all 15 GDI switches. In the first DirectDraw
runs without the entries, Ddhelp faulted at the 640 × 480 switch
after rejecting smaller sizes. These were file substitutions on an
existing ATI installation. Test a complete driver installation separately
before drawing conclusions about the packages.

### Radeon pointers in Windows 95 and 98 SE

The Windows driver uses Radeon cursor mode 1 for a color pointer.
Reading the image as two monochrome bit planes produced a striped
square. Read each 64-pixel row as 32-bit pixels and apply the
horizontal clipping offset in pixels. The driver includes skipped
rows in the base address.

In mode 1, a clear high bit selects an opaque color. A set high bit
applies the low 24 bits as an XOR mask. In particular, `0x80000000`
leaves the background unchanged and `0x80ffffff` inverts it. Windows
95 uses the latter for the I-beam. Treating both values as transparent
can leave an otherwise working mouse without a visible pointer over text.

When the emulator draws into the framebuffer, it applies the XOR mask
directly. A separate host cursor cannot read the background, so it uses
QEMU’s contrasting outline for inverted pixels. The renderer preserves
neighboring colors and clips the outline to the visible cursor area.
The alpha blending rules for modes 2 and 3 still apply.

Run the mouse checks on the PC emulator package. They exercise both
rendering paths, including clipped rows and columns, changes at the
same cursor address, and reads at the end of video memory.

```sh
python3 emulator/tests/qtest_x86_radeon.py --qemu "$QEMU" --support "$SUPPORT" --group mouse
```

For a guest check, move across the desktop, click Start and open
Notepad. Check the arrow and the I-beam over plain and selected
text. Repeat with Radeon alone and with both cards enabled.

### Repeated mode changes on Windows 98 SE

Use the [optional four-file profile](../../apps/windows/radeon/README.md#windows-98-se-low-game-resolutions)
to keep the 9165 OpenGL and Direct3D libraries. The older display files
use a different command queue setup sequence. Preserve the read position
when the driver restores `CP_RB_BASE`. The driver can set the position
explicitly with `CP_RB_RPTR_WR`. Resetting it on every address write
let the GPU execute retired commands after a display change.

During a DOS switch, the PC RV100 keeps the current chain-4 memory
mapping while the sequencer still enables all planes. A bank or window
change updates the address, offset and size together. Selecting a plane
mask or leaving chain 4 removes the mapping. The display controller
applies a combined cursor and mode write once. A cursor-only write
leaves the current flip pending.

The PC RV100 records a legacy VGA clock write made during sequencer
reset with the extended DAC disabled. When the driver next enables
the extended display, the device increments a 16-bit counter. Read
it at `rb-display` port `0x531C`. Reads leave it unchanged. A standard
VGA guest, R100 or older emulator returns zero. The existing resize
serial and acknowledgment keep their original meanings.

The Windows 98 SE Radeon helper remembers the first count. A change
arms one desktop repaint, even if the helper missed the DOS session.
It waits at least 800 ms and defers while Voodoo2 or a fullscreen app
is active or the shell is missing. After ten seconds it discards the
request. This only invalidates the desktop and its child windows.
It cannot restart a stalled driver or confirm a clean DOS exit.

If `RedrawWindow` fails, the next 400 ms poll can retry within the same
ten-second window. A successful request ends the attempts. For a diagnostic
image build the helper with `98 --trace-vga`. In the debugcon log,
`VGA ready` confirms the helper polled the device. `VGA return` means it
observed a changed counter. `VGA repaint requested` means the window
manager accepted the request. Confirm the result with a responsive Start
menu, both requested sizes and shutdown. If the counter advanced but the
helper logged no return, check whether the timer resumed.

Use the VGA handoff and VESA bank checks in `qtest_x86_radeon.py` to
exercise A0000, B0000, B8000, the plane write mask and transitions
between banks. The [Windows 98 SE DOS exit](windows-radeon-games.md#windows-98-se-dos-exit)
test records two successful fullscreen returns on the same boot with
the diagnostic helper. Keep both exits in recovery checks.

For a 9138 image staged with `--expand-modes`, pass
`--radeon-matrix --display-9138 --expand-modes` to `capture_modes.py`.
Expect 57 different desktop sizes followed by a return to 1024 × 768.
Check the serial number, settled framebuffer and Start button on every
switch. A list returned by Windows or a successful `CDS_TEST` request
alone cannot confirm the live mode. Run the low-resolution checks on
another snapshot of the same disk.

For the scaled 9031 and 9138 profiles, substitute `--scaled-modes`
for `--expand-modes` on both the builder and the probe. Omit
`--display-9138` on Windows 95. On December 23, 2026 UTC each system
passed 83 live 32-bit desktop sizes plus the return to 1024 × 768 in
the TCG lab. Both retained Start menu response and shut down. In a
separate test, the drivers ignored the tenth block of custom registry
entries. The scaled profiles use nine blocks. A custom size also needs
a matching timing record.

Fourteen sizes outside the scaled list failed on both systems. We
replaced 14 of the new timings with those sizes using `--replace-mode`
and repeated the full live test on each OS. Both passed 84 changes
again. That gives 97 different 32-bit desktop sizes across the two
images for each OS, with 83 on either image. Use the
[panel planner](../../apps/windows/radeon/README.md) to reserve the
grids required for a particular set of monitors.

### Combined desktop sizes

Use `--combined-modes` with the image builder, the
[panel planner](../../apps/windows/radeon/README.md) and the
`--radeon-matrix` probe. Include `--display-9138` on Windows 98 SE.
Nine registry values hold 93 custom timings, eleven per value except
the final five. The driver supplies two more sizes and Windows supplies
nine. The emulator uses both 12-bit vertical timing fields and advertises
the maximum height of 2560. On either orientation the short side of
the desktop is limited to 1600.

On Windows 95 the 9031 driver keeps the three lists in the same stack
frame. The combined profile reserves eight restrictions, 93 custom
entries and 19 large-desktop entries. The 9138 driver on Windows 98 SE
has only 80 adjacent slots. It keeps the restriction table and uses
752 bytes of zero-initialized memory in the NE automatic data segment
for the custom list. Registry loading, lookup and enumeration share
that list. Use this profile only with one emulated Radeon. Both builds
check the code layout before making changes.

Both guests accepted all 104 sizes in 32-bit `CDS_TEST` calls. For the
live check on each guest we switched through the seven additions
and back to 1024 × 768. We checked acknowledgment, two frame sizes,
the settled taskbar, Start response and shutdown. To repeat this subset
in order, add the following option to the matrix probe.

```sh
--only 720x1080 896x1600 1152x2048 1536x2048 1440x2160 1440x2560 1600x2560
```

#### Portrait OpenGL

Use the combined profile with `--wide-opengl` for a fresh OpenGL
process on a desktop taller than 2048 pixels. Both the 9031 and 9165
drivers rendered a black test frame at 1440 × 2560 before the emulator
change. The game surface had 2560 rows with a 1472-pixel stride.
The inclusive bottom clip was 511. The vertices ranged from 512.375
to 2560, entirely outside that clip.

For a matching pair of full-size 32-bit pages, the emulator recovers
the missing rows and scales the viewport about the bottom edge. It
checks the pitch, origin, clip, page spacing and VRAM extent first.
The host render target grows only for a tall image. Device checks
exercise both flip directions, a shorter clip at the same address,
an unrelated buffer and scanlines on both sides of 2048.

On VM 301 each Windows version passed the full-frame texture check
in a fresh process at 720 × 1080 and 1440 × 2560. Each returned to
Start and shut down. Use `--fresh-process --sizes 720x1080 1440x2560`
with the [OpenGL probe](#fullscreen-opengl-mode-changes). These
results cover settled images. See [X1 scaling](#fitting-portrait-games-to-a-landscape-panel)
for a portrait game on a physical landscape screen.

#### Fullscreen game clipping

The standalone texture check left a gap in coverage. At 1440 × 2560
the Windows 98 SE Quake III demo used an additional scissor on one
page. Its main clip ended at row 511 and the auxiliary clip ended at
row 2559. Decoding both with eleven bits cut the image off at row
512 on that page, including part of a 640-row menu view.

For an extended RV100 display exceeding 2048 pixels, use twelve bits
for both auxiliary clip edges along that axis. Intersect the result
with the primary viewport, including smaller views. The existing target
size and page checks still apply. The PC device test
`check_tall_game_clip` covers both page directions, the menu, the full
height and an inset clip from row 2240 through 2399. The wide-page
check includes the auxiliary clip on the horizontal axis.

After that repair, a Windows 98 SE run showed pixels in all five
512-row bands. Turning still left old scenery behind the status bar.
The driver clears depth with a full-width, constant-Z strip using an
identity transform. The strip ends at 2047.625. Scaling it like the
scene puts its lower edge near row 1919 on a 2560-row page.

The next build extends that depth strip to the bottom of the page.
It checks the four corners, the write masks and the depth function
before changing the vertices. For a bottom inset, both Y clip edges
can wrap. Match the viewport scale and center to the unwrapped edges
and keep projected inset coordinates intact. The associated depth
pass uses an identity transform.

`check_tall_depth` reproduced the stale depth on the earlier build.
The updated device passed the full clear, partial clear and projected
inset checks. On the next Windows 98 SE q3dm7 turn, 682,249 of
737,280 pixels in the lowest 512 rows changed luminance, up from
12,651 in the previous pair. The game then returned to a responsive
desktop. The demo's own menu scales from the window height. At
1440 × 2560 the right side was already clipped in the input draws.

The 3D ammo and player icons were missing in the turn captures.
In a bottom inset, both edges of a depth strip can saturate at the
same Y. The next build reconstructs the strip from its wrapped
primary clip when both pairs of X coordinates match the rectangle,
culling is disabled and the clear passes the depth-only checks.
The new device case places a model behind the prior scene depth.
It failed at row 2304 before this change and now passes. On a later
1440 × 2560 turn, 683,412 of the bottom 737,280 pixels changed luminance.
Part of the player icon was visible behind the weapon in some captures.
The ammo icon was missing and the main menu still clipped on the right.
A moving scene alone cannot verify the status display.

#### Portrait status icons after 7.7.0

The Windows 98 SE OpenGL trace showed one clamped edge on each icon's
depth clear. At 1440 × 2560 the driver sent a bottom of 2047.625 and
a top of 2304 or 2240. The clip contained the low eleven bits of each
edge. The renderer now recovers the top from the bottom-aligned
viewport, checks both horizontal endpoints and the actual top vertices,
and restores only the clamped bottom. A top before row 2048 can stay
intact while the bottom wraps.

The new `check_tall_depth` cases cover tops at 1976, 2047, 2048, 2240
and 2304 and inspect the pixels just outside each rectangle. The earlier
emulator failed at row 2304. Both status icons were visible before and
after a q3dm7 turn on a fresh 98 SE Deluxe v10 copy with the new renderer.
The unmodified demo still clips its main menu in this mode.

#### Portrait menus in Local Play

The Quake III Arena Demo 1.11 menu scales its 640 × 480 coordinates
using display height. At 1440 × 2560 the title viewport was 3413 pixels
wide. ATI clipped the text before the emulator saw the draw. The
[private Windows image builder](../../apps/windows/radeon/README.md)
now selects a small MiniGL driver for fixed Local Play sizes narrower
than 4:3. Add `--fit-menus` for an image using saved resolutions.

The driver forwards OpenGL to Windows. It recognizes the main menu
backdrop and the smaller pause panel in the demo's orthographic pass.
It centers the menu and maps the embedded 3D title viewport and scissor
to the same coordinate system. The pause panel shares a pass with the
status display, so the projection changes only at the panel background.
The console returns to display coordinates. Each swap resets the menu
state. The game uses software gamma when it selects a standalone GL
driver. The ATI renderer, multitexturing and compiled vertex arrays
remained active in the test.

A disposable Windows 98 SE Deluxe v10 copy on VM 301 ran the matching
development emulator and selected `rbq3gl` at 1440 × 2560. All six
main choices fit. Enter opened Choose Level with all four maps visible.
Escape returned to the main screen. In q3dm7 the shotgun and player
icons were visible on both sides of a turn. The ten pause options fit
over the game. Resuming removed the panel. Disconnect returned to a
complete menu. Start responded after quitting and Windows shut down.

These were desktop and game checks with TCG, software host GL and audio
disabled. The native synthetic test covers the 104 standard sizes,
including 23 narrower than 4:3. Five additional cases cover widths
on both sides of the 2048-pixel limit and the 4:3 boundary. The 7.7.0
downloads do not contain this driver.

At 2160 × 3840, clearing the compact back buffer left fragments in
the upper margin. When the main menu needs fitting and the width
exceeds 2048, the driver draws an opaque black rectangle using the
original full-screen projection before fitting the backdrop. It restores
the previous GL state before drawing the UI. Keep the ordinary clear
on smaller widths. The pause panel must leave the game visible.

For the 2160 × 3840 test, capture the main menu, press Enter to show
Choose Level, then press Escape to return. With the pointer at the
initial position, the first 1000 rows and rows 2800 through 3839 must
be black. Exclude the animated pointer and the highlighted choice
when comparing the rest of the image. The corrected Windows 98 SE
driver passed this check on VM 301 with software GL.

#### Local Play mouse input

The demo fell back to the Win32 mouse on Windows 98 SE. At 1280 × 1024
the cursor moved to the lower right when the USB tablet sent repeated
absolute positions offset from center. Clicking missed Single Player.
With the PS/2 mouse selected, both sixteen larger movements and eighty
smaller ones reached Single Player and opened Choose Level.

The new MiniGL driver checks for a foreground game window when swapping
buffers. At most once per 250 ms, it reads the RetroBoot display ID
at 0x5310 and the game mouse ID at 0x531e. If both match it writes
0x4d52 to 0x531e. Only this word request can borrow the active tablet.
The emulator requires one USB tablet and one PS/2 mouse. It releases
the primary buttons on the old device, selects PS/2 and includes
`"game": true` in the relative pointer notification to the presenter.
An ordinary PS/2 notification alone keeps the Windows 98 desktop rules.
The selection expires after 1500 ms of virtual time without a request.
The emulator restores the same tablet if the same mouse is still active.
Earlier emulators return zero at the new register.

The automatic switch passed both input sequences in another Windows
98 SE Deluxe v10 session. The tablet was current before startup and
again after exit. Start opened and closed. This test sent QMP mouse
events and used no physical mouse. The device test checks the display
socket, timeout, renewal and an existing PS/2 selection independently.
The presenter test sends motion past the right edge of a scaled desktop.

```sh
python3 emulator/tests/qtest_x86_radeon.py --qemu "$QEMU" --support "$SUPPORT" --group mouse
```

A separate X1 match used the previous MiniGL build with keyboard input.
At 2560 × 1600 on a 1920 × 1080 panel all 3593 flips changed during
59.836 seconds of q3dm7. In a separate respawn trial 600 of 601 changed.
The first flip in that trial had already been submitted before the
movement keys went down. The comparison still counts the repeat.

The mouse-enabled build was also tested on a physical X1. A private
instrumented presenter sent 16 synthetic movements through its local
mouse callback before a match. The game reported a 42° turn in place.
PS/2 was active for the turn and the USB tablet was active again at
Start. This checks software routing on hardware. The test did not
use a physical mouse.

#### Fitting portrait games to a landscape panel

On the X1 internal display, 1440 × 2560 becomes 608 × 1080. The
original AVX2 filter prepared horizontal sample positions up to 2:1.
The development filter uses a second eight-pixel window to handle
reductions through 4:1. The two windows share a permutation, with
bit three of each index selecting the window. Both reads stay within
the source row. Larger reductions keep the general sampling path.

Above 2:1 through 4:1, the prepared filter now combines the
horizontal and vertical passes in registers. Truncate each
horizontal channel before the vertical blend to preserve the
original bilinear result. A zero weight still selects the
original pixel. Smaller reductions keep the existing default
and the optional paired row setting. Use `test_scale` for
the scalar comparison, clipped areas and padded rows.

Run the [scaling benchmark](../../presenter/tools/scale_bench.c)
to measure the CPU work independently. At 1440 × 2560 the median
time for this step on the X1 fell from 4.51 to 1.69 ms. At
2160 × 3840 it fell from 4.72 to 2.16 ms. The 2560 × 1600 control
took 2.76 and 2.75 ms respectively. All output hashes matched.

In two X1 q3dm7 matches at 1440 × 2560 on the 1080p panel, median
time from ready to submit fell from 7.18 to 3.71 ms. Missed refreshes
went from 22 to 14. The matches had different spawns and deaths.
The updated build averaged 59.815 changed display samples per second
and reached a low of 56 in a rolling second. The separate confirmed
death and respawn trial reached a low of 47. During the two seconds
after the death key the presenter received only 100 guest updates.
Keep the ordinary match and the separate respawn trial in the report.

A third X1 match used mapped page flips. At 1440 × 2560 all 4200
Radeon updates used the mapping, and the display changed on all 3587
completed flips in 59.835 seconds. Six refreshes were missed between
1.65 and 2.22 seconds. The average was 59.95 changes per second and
the lowest rolling second had 54. The separate respawn trial missed
11 refreshes and also reached a low of 54. The bot encounters and
the number of draws per frame varied across matches.

From the death key to the attack key the guest requested 111 flips
in 2.004 seconds. The renderer completed 111 mapped reads and the
presenter received 111 updates. No new flip waited for a previous
transfer. The game sent 2973 draw commands per frame in this interval,
up from 711 just before death. Several commands can share one host
draw. Use the panel trace for the frame rate a player sees.

#### Earlier 97-size profile

Both systems accepted all 97 desktop sizes and the five smaller game
sizes under `CDS_TEST`. Each TCG visit switched the 32-bit desktop
through the 97 sizes and back to 1024 × 768. Every size passed the
acknowledgment, framebuffer and Start button checks. The Start menu
responded afterward and Windows shut down. A separate RetroBoot
visit on each OS switched through ten sizes. The Windows 98 SE KVM
visit saved 2160 × 1350 in Quake III, reopened Local Play at that size,
loaded q3dm7 and returned to the desktop.

### Fullscreen OpenGL mode changes

Build the [Win9x probes](../../emulator/tests/win9x/build-probes.sh)
with `OUT` set to a private absolute directory. Generate the list in
the same order you intend to test.

```sh
probe=emulator/tests/win9x/capture_gl.py
sizes="1024x768 2160x1440 2256x1504 2560x720 2560x1080 2560x1440 2560x1600"
python3 "$probe" --prepare "$OUT/RBGL.INI" --sizes $sizes
```

Copy `GLMODES.EXE` and `RBGL.INI` to the root of C on a disposable
Windows 98 SE scaled-mode disk with the READY startup probe. Start at
1024 × 768 in 32-bit color. Run the host check with Pillow installed.

```sh
python3 "$probe" --windows 98 --disk "$DISK" --rom "$ROM" \
  --qemu "$QEMU" --support "$SUPPORT" --output "$NEW_DIR" --sizes $sizes
```

The probe creates a fresh double-buffered context for each size in one
process. It rejects software formats. The host checks the renderer,
all pixels of four textured quadrants, desktop restoration, Start and
shutdown. Inspect `dbg`, `pixels.json` and the full-size frames.

On the scaled Windows 98 SE image, 77 of 83 sizes passed before the
RV100 correction. The six sizes wider than 2048 in the example had
wrapped or missing pixels. The driver submitted a 2048-column viewport
and back-buffer pitch even when the visible rows were wider. The
driver can place textures directly after the compact rows. Keep that
allocation intact. The emulator extends the host render target, adjusts
the clip and vertex positions and presents to the actual scanout pitch.
The sequential check passed 83 of 83, including padded rows. The initial
comparison used solid colors. The texture check also passed all 83.
Ten first samples failed during the switch and passed on resampling.
This measures the settled image after each change.

The original 9165 OpenGL driver failed its first format query above
2048 pixels even with a second program holding a Radeon context.
Use `--wide-opengl` on the Windows 98 SE image builder with the expanded,
scaled or combined 9138 profile. The tested library checks both dimensions at
format discovery. The builder changes this limit from 2048 to 2560.
Desktop timings still constrain height. Texture sizes and guest
allocation limits stay unchanged.

Repeat the capture command with `--fresh-process`. The parent starts one
child for each entry in the same INI file. Each child checks that its
starting desktop is 1024 × 768, switches to the requested mode and tests
the first hardware pixel format in that process. The verifier rejects
missing launches, missing frames, software rendering and an unexpected
starting size. To test switches without a prior small context, generate
a second INI with 2560 × 1600 first and omit `--fresh-process`.

On the RV100 the Windows driver reserves front buffer rows in groups of
eight. For example, the back buffer at 2160 × 1350 begins after 1352
rows of 8704 bytes. Use the padded height for its address and the
visible height for the copy. The test range of 1345 through 1352 rows
at this width exercises all eight remainders. Test [Quake III](windows-radeon-games.md#starting-above-2048-pixels-wide)
and Direct3D separately.

With the adjusted library and row alignment, all 83 scaled sizes and
14 alternate sizes passed on fresh launches. The 14 replace entries in
a separate profile. Starting at 2560 × 1600 in one process also passed
all 83 scaled sizes. Twelve boundary tests passed, including 2160 × 1350,
which had failed before the row alignment change. These results cover
settled frames. We retried six samples in the fresh runs, three in the
sequential run and one in the boundary tests.

On the combined Windows 98 SE profile with `--wide-opengl`, separate
fresh-process runs checked all 97 desktop sizes and five smaller
game sizes on the same disk configuration. All 102 launches reported
the Radeon renderer and passed the settled pixel checks. Ten desktop
samples needed a retry during the switch. These TCG results cover
fullscreen rendering. Use physical display timing for game performance.

For Windows 95, pass `--windows 95`. Verify the 9031 renderer string
`Radeon 7000 SDR x86` separately from the Windows 98 SE
`RADEON 7000 DDR x86` string. The combined Windows 95 disk passed all
90 desktop sizes up to 2048 pixels wide and the five smaller game sizes.
One sample needed a retry. The seven wider modes worked on the desktop
but rejected the first OpenGL pixel format. A trial increase to the 9031
format limit allowed context creation but failed all seven pixel checks
with the earlier emulator.

Use `--wide-opengl` with the matching emulator. The 9031 driver flips
between two full-stride surfaces spaced by the height rounded up to
eight rows. The inclusive clip edge wraps at 2048 columns. Eight
textured strips on each page showed the viewport ending at 2047.625
with evenly spaced intermediate positions. Restore the clip and
scale X by the visible width divided by 2047.625 only on a matching
pair of full-screen pages. The 9165 compact copy retains its divisor
of 2048. A texture or unrelated surface with the same clip must retain
the original scissor.

The seven 9031 wide launches then passed with the 95 renderer. The
device test draws the right quarter of the first and second pages
at 2160, 2256 and 2560 pixels. It checks both edges, the next pixel
and an unrelated target.

We repeated the full set with this emulator and the combined profile
on each OS. All 102 fresh launches on Windows 95 and all 102 on
Windows 98 SE passed the renderer and settled pixel checks. Seven
samples on 95 and four on 98 SE needed a retry during the switch.
These are TCG tests with software rendering on the host.

### Command buffer transfers

The x86 build reuses storage for indirect buffers of up to 16,384
dwords and ring submissions of up to 1024 dwords. Larger buffers
and nested submissions use separate allocations. Each submission still
has a private snapshot. A failed PCI page lookup or data read aborts the
fetch. A ring fetch failure leaves the read pointer and its writeback
unchanged. Indirect-buffer failure skips that buffer. The memory
controller splits transfers at framebuffer, PCI GART and AGP boundaries.

The fast path for consecutive register writes is limited to two ranges
of 3D state consumed at draw time. MMIO tracing, repeated-register packets
and writes that cross either range retain per-register dispatch. A single
rectangle or quad uses temporary space for six vertices through the
batch copy. In `qtest_x86_radeon.py`, run `check_command_fetch` with the
queue, GART and draw checks to exercise mapping changes, nested buffers,
byte order, read failure, retry and register state on RV100 and R100.

### Draw batches and timing

Small draws share one vertex upload, with up to 32 runs or 384
vertices per batch. Consecutive batches keep the last raster, shader
and texture state. The worker copies the final state before returning
the storage to the producer. A clear, texture upload, readback or
other non-draw command ends that sequence. At most 16 finished
allocations wait in the queue for reuse. The producer can hold one
spare. Larger draws use separate allocations.

On RV100, set `RB_RADEON_REUSE_DRAWS=1` to test reuse of decoded
state for adjacent inline draws (packets 0x25 and 0x29). The
command processor keeps this state within a single buffer. Every
other packet ends the sequence. Each draw still decodes its own
vertices, applies clipping and depth rules and advances the target
generation. Reuse requires an existing GL target and clean hits
on all enabled texture units. The emulator checks the VRAM dirty
bits again on each draw. Texture uploads, render target snapshots,
pending depth clears and texture or raster register tracing keep
the regular decoder in use.

Run `emulator/tests/qtest_x86_radeon.py` with the switch enabled
and unset. Check both card models. The inline test changes one of
two textures between submissions, changes the texture address and
scissor within a submission and reads back the current render
target on eight consecutive draws. R100 keeps the regular decoder.

Read `x-accel-stats` before and after a section of play. The counters
are cumulative. Reading them leaves queued work in flight.

| Counter | What it measures |
|---|---|
| `draws3d` | Guest draws sent to the renderer |
| `state_reuses` | Inline draws using the previous decoded state |
| `draw_runs` | Host draw calls queued after combining compatible triangles |
| `draw_batches` | Queued vertex uploads |
| `reused_batches` | Batches started using returned storage |
| `ring_ns` | Time handling ring submissions, including command fetch, indirect buffers and waits |
| `draw_ns` | Worker time issuing vertex uploads and draws, including time blocked inside GL |
| `land_ns` | Device time copying and merging completed asynchronous reads |
| `previous_hits` | Reuses of the preceding page after a clean VGA write check |
| `compare_count`, `compare_ns` | Count and time for fallback byte comparisons or hashes of render targets |
| `imports`, `import_ns` | Count and time for KVM dirty log synchronization by the 3D device |

Timing counters use elapsed nanoseconds. A ring submission can land a
completed frame while the worker processes other draws. The times
overlap and cannot be added to obtain frame time. A GL call can
return before the GPU finishes. Use the physical display trace for
visible frame timing and the counters to locate expensive stages.

To diagnose a long gap, run the emulator with `RB_RADEON_TRACE=1`
on a disposable PC. Capture its standard error privately. Each
`RBRADEON read` record uses the host monotonic clock in microseconds.

| Field | Observation |
|---|---|
| `request` | CRTC page request before waiting on a previous flip. Zero for other paths |
| `queued` | Renderer submission start |
| `first_draw` | Worker begins its first draw batch since the last asynchronous read |
| `flush` | Worker has submitted an early group of draws to GL |
| `submit` | Worker has flushed the remaining draws before a consecutive direct read, or zero |
| `wait`, `resume` | Device waits for the read and returns with the QEMU global lock |
| `clears` | Cumulative depth clears issued by the device |
| `next` | The next direct copy is ready to request another read when this one lands |
| `lead_rows` | Rows written to VRAM and a display slot before queuing the next read |
| `compute` | A GLES compute shader packed the visible pixels for this read |
| `worker` | Worker starts the read after processing earlier commands |
| `ready` | Worker publishes the pixels after the transfer |
| `land`, `end` | Device starts and finishes updating guest VRAM and tracking the page |

Zero means the corresponding timed event did not occur. The draw
and flush timestamps describe GL calls. GPU completion is observed
later. A draw batch can run before the earlier transfer completes.

`gen` belongs to a surface. `links` counts shader link attempts when
the worker starts the read. The device counters are cumulative at
landing. Use `RBRADEON send` to time the frame-slot copy and socket
send from `start` to `sent`. Join `seq` to the presenter's damage
sequence in the same connection. Reads and sends can be coalesced.
Compare their time ranges and avoid assigning a read to a send by
ordinal position. Check the actual refresh sequence for visible gaps.
Tracing adds overhead and is off by default.

Run `qtest_x86_radeon.py --group card` with the normal QEMU and
support paths. The batch test changes the scissor and texture at
each pixel, inserts a 390-vertex draw between batches and checks
all 129 pixels after each of three passes on RV100 and R100.

### Texture layouts and projected vertices

The PC renderer stores mip offsets and pitches with the upload command.
Each device caches 64 power-of-two layouts by format, dimension exponents,
micro-tile alignment and last mip level. A change of address, residency,
byte order or content still takes the normal texture lookup and dirty
checks. Non-power-of-two images use the programmed pitch directly. The
render thread owns the pixel snapshot and reuses its conversion buffer
after uploading each level.

For the two common float vertex formats, `0x80004087` and `0x80004387`,
the immediate packet decoder selects the one- or two-texture variant before
the vertex loop. Both use the same field conversion as the general path.
The color order and coordinate flags still come from the live device.

Use `check_mip_layouts` and `check_projected_vertices` in
[qtest_x86_radeon.py](../../emulator/tests/qtest_x86_radeon.py) on RV100
and R100. Check the last mip with both row alignments, switching pitch
at one address, a texel rewrite, the two projected texture coordinates
and both color orders. Include the compressed texture and draw batch
checks for changes to upload ownership.

### Ring and game checks

Run `emulator/tests/qtest_x86_radeon.py` to check the ring across
wraparound, incomplete submissions, two PIO queues and a repeated
base write. With `--kvm-flips`, an x86 CPU also writes a pixel at the
right edge of a wide display during a copy. The test checks that the
write survives completion and the next presentation replaces it.

At 1440 × 2560 the same test alternates full pages and writes the
last hidden column on the page that just left the display. Check
that the edit survives a flip and a redraw of the visible page, with
and without an intervening display refresh. A redraw at the current
scanout address can recover the wrapped bottom from a previously
paired portrait allocation with the same dimensions, stride and pixel
format. A 2560-row target otherwise clips to 512 rows.

When two completed pages are disjoint, the RV100 keeps the previous
page's dirty range as well as the current one. Check the generation,
offset and length before trusting either. A 1440 × 2560 page uses a
1472-pixel stride. The display request ends 128 bytes before the end
of the last row. The VGA snapshot clears entire words of the global
bitmap, which can include this padding and part of the other page.

Check each page against just the bits that the snapshot consumed.
Invalidate its watch on a dirty intersection. Any remaining bits stay
live for the next draw. Keep the display request unchanged. Align
addresses relative to global RAM, using the same word size as
`physical_memory_snapshot_and_clear_dirty` in the pinned QEMU source.
Recheck the rounding when updating QEMU. Texture reads that consume
overlapping dirty bits also invalidate the affected watch. If the
check fails, compare the bytes and upload any guest edits.

For a full RV100 copy from a compact 2048-column back buffer to a
32-bit display wider than 2048, the emulator can read the back buffer
directly into the pending frame. It packs visible pixels together
regardless of the guest stride and skips the intermediate GL blit. The
destination has no current OpenGL copy. A later draw that needs the
previous pixels must wait for the transfer and reload them from VRAM.

At 2160 × 1350 the display has 8640 visible bytes per row at a stride
of 8704 bytes. The GPU produces 8640 bytes per row. The device compares
and merges these bytes with the guest snapshot one row at a time and
leaves the remaining 64 bytes untouched. The full guest span remains in
use for address checks, texture invalidation and trapping CPU writes.

On KVM, `padded_reuses` counts copies that reuse the previous compact
frame as the reference for CPU writes. The VGA dirty log must cover
the complete pages with no other clients. If the display ends in a
partial page, preserve its dirty bit and check the last visible row
separately at submission and completion. A change before submission
requires a fresh snapshot at guest pitch. A change during the copy
requires a merge against the saved pixels.

The full repaint already covers the last visible row. Setting its
dirty bit again can trigger a second display update for the same frame.
Check `damage_messages` in the physical display report against the
change in `gl_presents` over the same interval. The presenter can
combine several updates into one flip. Count visible changes separately.

Compare changes in `direct_presents` with `gl_presents` over the same
interval. The first counts submissions that skipped the blit. Both
count guest operations. Use the physical display trace to count visible
changes. The synthetic checks cover 2304 and 2560 packed columns,
2160 columns with padding, and a partial fill after switching away
from the displayed surface.

The Windows driver can copy a frame without changing the scanout
address. At a display poll, the RV100 checks for a finished direct
transfer even if there was no page flip. It never waits for the GPU
at this check. `refresh_presents` counts the frames published this way.
The test pauses the guest after the copy and checks the rightmost
pixel on the display before any further guest command or vblank.

On hosts with [GL_EXT_buffer_storage](https://registry.khronos.org/OpenGL/extensions/EXT/EXT_buffer_storage.txt),
the renderer can keep two coherent pack buffers mapped for direct
copies and full RV100 page flips of at least 1 MiB. It issues the read
before the next draw and waits for a fence before publishing the
pixels. The device copies them straight into guest VRAM. For a direct
copy, the device can keep an unchanged frame as the reference for
merging CPU writes during the next read. It releases the slot after
the merge or when it discards that surface.

For a direct read or full flip the worker tries the mapped buffer
before allocating a replacement CPU image. Busy slots, missing
extensions, failed transfers and other formats retain the CPU path.
When the target is absent or too small the worker clears unread rows.

For a flip the target itself remains available for the next draw.
The renderer reads the entire 32-bit pitch, including any columns
outside the display. Pages up to 32 MiB qualify when the address,
height and pitch match the scanout and no byte swap is needed.
The device keeps the completed frame to check for CPU edits before
reusing the GL target. It releases the mapping before reading that
page again. A direct copy can still use a shorter, visible row.

The same 32 MiB limit applies when retaining the previous front
buffer for a direct copy. The 3840 × 2160 page uses 33,177,600 bytes.
At 2160 × 3840 Windows allocates 2176 pixels per row, or 33,423,360
bytes. Only visible pixels go into the shared frame. The emulator
still checks guest edits before reusing a merge reference and preserves
all 16 padding pixels per row.

For compact Win9x targets above 2048 on both axes, allocate the
GL attachments at the known viewport extent. Keep the guest pitch
and preserve the accessible columns before growing a target. The
depth test covers 2120 × 3840 changing to 2160 × 3840 without
changing the front or back buffer pitch.

After restoring a clipped depth strip, require all four corners,
a shared diagonal, exact page bounds, full scissor coverage and
unconditional depth writes at Z = 1. A qualifying strip uses a GL
depth clear. Color and stencil stay intact. Partial strips, culling,
bias, textures, alpha tests and clipped icons use the draw path.

After a direct read of at least 16 MiB, the renderer submits the
first 768 or more queued vertices with one `glFlush`. This lets
the GPU start before the guest submits the entire frame. Shorter
sequences continue to the next read. The completion fence still
protects the pixel buffer while later draws are in flight.

For an experimental comparison, set `RB_RADEON_DRAW_AHEAD=1`.
When a complete direct copy of at least 16 MiB arrives with the
previous direct read still pending, send the remaining draws to
the worker and issue an asynchronous `glFlush` before the device
finishes the earlier copy. This keeps the preceding fence, the
single outstanding read and the original raster state. The
`submit` timestamp records the return of the GL call. Compare it
to `worker` for the following read. Neither measures GPU completion.

For a direct read of at least 16 MiB, the device can start the next
GPU read while the CPU stores the completed frame. Require a clean
merge reference and a watch covering every byte. Release only the
older mapped reference. Keep the just-completed mapping until the
CPU copy finishes and retain it for the next check. The GPU still
has a single outstanding read. The `early_reads` counter records
these submissions.

With two mapped buffers and a free slot, stream the first three
quarters of the rows before queuing the next read. This reduces
contention for memory bandwidth on the guest thread. Use the
guest pitch in VRAM and the visible width in the slot for both
parts. A busy slot or an incompatible surface leaves the read
schedule unchanged. The entire store holds the QEMU global lock.

A clean direct read can write VRAM and a free display slot in one
pass during a display poll, a vblank or a guest command. This requires
whole, aligned 64-byte lines and a matching XRGB surface. The store
finishes under the QEMU global lock. Only the frame ID survives in
the VGA dirty watch. At the display poll, import guest writes again
and confirm the ID only for a clean, fully watched page range.
A new read may already be in flight on the same track.

Before sending, check the ID, slot ownership, surface address, pitch,
format and dimensions. A reconnect or a new mapping discards the ID.
If the check fails, copy the current VRAM image. The presenter still
owns a sent slot until release. Compare `paired_stores` with
`paired=1` on the send trace to distinguish prepared and used frames.

Use `--group slots` to exercise display changes and delayed releases
in both orientations. Use `--kvm-flips` with
`--expect-wide-readback persistent` and again with
`MESA_EXTENSION_OVERRIDE=-GL_EXT_buffer_storage` and
`--expect-wide-readback fallback` on Mesa. The full-size cases map
128 MiB of emulated VRAM and use the driver's bottom-aligned viewport
to check a visible pixel near the top of the image. With the last
slot free, submit two copies in one command buffer. Check the
pixels immediately above and below the row split and the timing
of the next read relative to the CPU store. A one-pixel
2D fill in the same command buffer must reach both the guest and
the presenter after a slot has been prepared. Hold all three
slots, issue a batch of three copies and release just one slot.
Verify the old frames before release, the latest pixels after release
and the unchanged guest row padding.

#### Experimental GPU packing

On a disposable Windows PC, `RB_RADEON_COMPUTE_PACK=1` enables a
GLES 3.1 compute shader for direct, packed reads of at least
16 MiB with an exact match between the source texture and the
visible dimensions. It needs the persistent mapping path. A
32 × 4 group writes one BGRA word per pixel into the existing
pixel buffer. The group checks both edges. Padded Windows rows
still use the original pitch when the CPU stores the frame.

Use `RB_RADEON_TRACE=1` and check `compute=1` on the read records.
With `--kvm-flips`, pass `--expect-compute-pack active` to require
the shader on both direct 4K tests. Repeat with
`--expect-compute-pack fallback` and the environment variable
unset. Mesa can also exercise the fallback with the shader
requested and either `MESA_GLES_VERSION_OVERRIDE=3.0` or
`MESA_EXTENSION_OVERRIDE=-GL_EXT_buffer_storage`.

The default is `ReadPixels`. If the shader cannot be linked or
dispatched, the renderer retries the transfer from the original
target and disables the shader. Both paths wait for the same
completion fence before exposing any mapped pixels.

#### Packing directly into a display slot

On Linux x86-64 with the tested Intel UHD 620 Mesa renderer, set
`RB_RADEON_COMPUTE_PACK=display` to try direct output to a sealed
display buffer. This experiment requires GLES 3.1, memory object
FD import and access to `/dev/udmabuf` in the emulator process.
Keep the usual process permissions. Check `shared=1` on the read
trace. A compute shader can still run with `shared=0` when using a
private pixel buffer.

The renderer imports one free slot by its offset in the current
display mapping. It holds a separate mapping and waits for its
final fence before allowing CPU access. The device writes visible
pixels to guest VRAM at the guest pitch. Guest writes invalidate
direct publication. The renderer can reuse the slot only after the
presenter releases it and the device drops the merge snapshot.
Changing the display pool retires the old slot identifiers.

Run the two direct 4K checks with `--kvm-flips --expect-compute-pack
display`. Use `--expect-compute-pack private` with
`RB_RADEON_COMPUTE_PACK=1` to run the same pattern with private
buffers. Each sequence holds all three slots, edits a pixel, sends
stale releases during twelve redraws, resizes with a retained
snapshot and draws three more frames at the original size. The
checks require the requested path on the read trace.

#### Splitting large VRAM copies

On an SSE2 host set `RB_RADEON_SPLIT_STORE=1` to let a second CPU
copy the lower half of each available range of at least 4 MiB.
The caller holds the QEMU global lock. The worker receives only
the completed rows, their pitches and the destination pointers.
Both finish their streaming stores before a new read, a display
notification or reuse of the source. Each range preserves the
guest padding. For a private read, both threads also write the
corresponding rows in the reserved display slot. A shared GPU
read needs only the VRAM copy.

Use the two direct 4K checks above. The trace records the number
of rows copied by the worker in `worker_rows`. Run once with the
option unset and once with it enabled. Check the rows on both
sides of the split, the padding and the old slots held by the
presenter. Measure the whole match and return to play on the
physical display before changing the default.

#### Transfer lifetime

There is only one outstanding transfer. A second read or a synchronous
command drains it. If both slots are held or setup fails, the ordinary
pack buffer remains available. If the wait fails after a redraw, the
renderer finishes the original read and disables this path.

`persistent_reads` counts completed reads using the mapping.
`overlapped_reads` counts those for which a later draw reached the
renderer before the fence signaled. This measures queue timing. It
cannot establish that the GPU executed both operations at once.
On Mesa with the extension, run the device tests with
`--expect-wide-readback persistent` to require four mapped copies
on each large target. With `--kvm-flips`, both padded 2160-column
targets require nine mapped copies. The extra copies exercise reuse
and a write to the last visible pixel at heights of 510 and 512 rows.
Repeat with the environment variable
`MESA_EXTENSION_OVERRIDE=-GL_EXT_buffer_storage` and
`--expect-wide-readback fallback` to require both counters to be zero.
The tests check a redraw submitted with the copy, the previous image
on the front buffer and a CPU edit.

Use `--group flips --expect-flip-readback persistent` to require
49 mapped reads on each pair of alternating pages at 1600 × 1200
and 1440 × 2560. The portrait check writes to the last hidden column
of the 1472-pixel row, redraws the page and checks that the edit
survives. With the extension disabled, use
`--group flips --expect-flip-readback fallback` to check the same
pixels without mapped reads. The 64 × 64 control bypasses both paths.

Test the guest as well. Start a Quake III bot match at
1024 × 768, quit to the desktop, open Start, then run the game again
at 320 × 240 and 2048 × 1536 without rebooting. Check the actual
framebuffer each time. Keep the emulator, driver profile and CPU
mode in the test record.

## Integration priorities

1. Keep VGA for existing guests. A new dual-card image needs a driver
   installation for its OS, recoverable migration and the gated x86
   package. Keep the PowerPC and ARM build manifests independent.
2. Combine with the Windows performance work for hardware qualification.
   Recheck the actual launcher, package features, firmware staging,
   KVM fallback, desktop resize, sound and restoration after game exit.
3. Investigate the intermittent Win98 DOS exit fault and game-specific
   issues before changing defaults. Extend coverage to partial depth clears,
   additional cursor modes and untested texture and banking layouts.
