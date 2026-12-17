# Windows 95 and 98 SE graphics experiments

The experimental Radeon 7000 PCI primary passes the Windows 98 SE pixel
workloads below with the real ATI driver. Keep Voodoo2 for Glide and retain
the standard VGA configuration for existing guests. This is an opt-in
developer build against the public 7.4.0 tree (`db49318`). Production PC,
PowerPC and ARM packages, launcher defaults, templates and firmware downloads
are unchanged. These results cover a software-rendered VM.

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
[The staging script](../../emulator/tests/win9x/prepare_radeon.py) verifies
the patch digests and applies the display hunks of 11 patches in manifest
order. It leaves UniNorth out of the PC build. This reuses the R100-family
2D engine, PCI address translation, command processor, texture cache, GL
renderer and readback logic. The separate G5 Radeon 9800 implementation
was outside this test.

The two [Mac ROM downloads](../../hostd/retroboot/roms.py) matched their
pinned digests. Each has a single Open Firmware image (PCI code type 1).
Two PC option ROMs tested privately on the emulated
64 MiB Radeon 7000 PCI (`1002:5159`)
had x86 code type 0 and valid image checksums. Both booted through SeaBIOS.
The PC build ordinarily packages standard and Cirrus VGA firmware.
For the initial stock QEMU check we supplied its separate `vgabios-ati.bin`.
Windows fell back to 640 × 480 at 16 colors after driver installation.

[AMD's Catalyst 6.2 package for Windows 98/Me](https://www.amd.com/en/support/downloads/drivers.html/graphics/legacy-graphics/radeon-7xxx-series/ati-radeon-7000-series.html)
contains a generic `PCI\VEN_1002&DEV_5159` match in `C5_30314.INF` under
`RV100_ENU`. The driver version was 4.15.1.9165. The package includes
`ATI2DRAG.DRV`, `ATI2VXAG.VXD`, Direct3D components and `ATIO9XXX.DLL`.
The running DirectDraw driver identified itself as `ati3duag.dll`. Windows
95 needs separate driver qualification.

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
  queues report eight free entries. Descriptor DMA execution is unimplemented.
* [Current scanline](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/radeon/radeon_reg.h)
  follows virtual time, the configured refresh rate and the programmed
  vertical total. Scanout and flips continue with the interrupt masked.
  This approximation omits PLL timing and interlace.
* The command processor accepts packed proportional glyphs (`0x93`),
  bands of spans (`0x98`), register-based paint, copy and scissor commands,
  and separate source and destination keys in `0x9c`. The mask comes from
  the compare mask register. Color copies can use a PCI GART surface on
  one side, with bounds checks and translation across physical pages.
* The ICD sends the Z mask reset before writing the depth value at
  `0x3230`. RV100 defers the clear until depth use. The observed 312
  units at 256 pixels apiece cover 208 rows at depth pitch 384 for a
  320 × 200 target. See also the [Linux Radeon clear paths](https://android.googlesource.com/kernel/omap/+/efffbeee5bc4168059683714b300d307f5193d69/drivers/char/drm/radeon_state.c).
  Partial Z clears are still approximated as whole rows. The model does
  not implement general compressed depth storage or arbitrary tile masks.

## Windows 98 SE stress results

The renderer reported `RADEON 7000 DDR x86` and DirectDraw identified
`1002:5159`. Captures use QMP on the unscaled display. The Python checker
replays the cases with independent drawing code and checks every RGB byte
inside the specified rectangles, including edges and untouched pixels.
The text case uses the same Windows font on the standard VGA disk as its
reference. The OpenGL test also reads the back buffer before each swap and
reports a 32-bit FNV-1a checksum in RGB order from the top row down.

| Workload | Frames | Pixels compared | Mismatches |
| --- | ---: | ---: | ---: |
| GDI fills, overlapping scrolls, clipped inversions and text | 4 | 256,000 | 0 |
| DirectDraw fills, copies, zero and nonzero source keys | 4 | 256,000 | 0 |
| OpenGL quads, depth ordering, two clear values, texture and update | 6 | 384,000 | 0 |
| Direct3D 7 primary HAL, two full-screen flips and textured tiles | 3 | 921,600 | 0 |

Both tests also check a visible 800 × 600 resize and return to 1024 × 768.
The comparisons cover those scenes only. In particular the 2D and GL
areas are 320 × 200 windows, and the Direct3D targets are 640 × 480 × 16
using colors exactly representable in RGB565. Game frames need separate
validation.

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

Use a stopped **disposable copy** of a Deluxe disk with DirectX 7 or later.
Set `DISK` to that copy and `PRIVATE` to a private working directory.
The FAT offset and Startup folder below are specific to these copies.
The probe writes to QEMU debugcon port `0xe9` and requires an emulated guest.
Build all four probes. Use one Startup executable at a time on each copy.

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
probe. Use `-vga none` and `-device ati-vga,id=rv,model=rv100,vgamem_mb=64,addr=2,romfile=...`.
Keep Voodoo2 in slot 3. Set `ROM` to the private x86 option ROM. Set `ATI_DISK`
to that stopped copy. The following commands run the original smoke probe,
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

For the separate game check launch
`C:\GAMES\QUAKE2\Q2TEST.EXE +set vid_ref gl +set gl_driver 3dfxgl +set s_volume 0.5`
from Run. After gameplay begins, capture 16 QMP screendumps about 450 ms
apart. Before the fifth, set `host-resize-request` on
`/machine/peripheral/rbdisp` to `800x600`. Check the game menu, quit through
the console, verify the deferred mode, request `1024x768` and shut down.

## Integration priorities

1. Profile the existing primary blit and presentation paths on both Windows
   versions. Start with Windows 95 video-memory copies and separate guest
   CPU time, emulator work and visible frame delivery. Retain Voodoo2 for
   Glide games and applications that explicitly select its Direct3D HAL.
2. Test additional formats, cursor composition, arbitrary clipping,
   partial depth clears and full-screen transitions across games.
3. Require separate driver and mode coverage on each OS, live resize and
   fullscreen restoration, a recoverable driver migration, representative
   games, and physical timing and sound checks. Preserve ARM software paths.
   If PC firmware is distributed later, use a separate PC identity, digest,
   upload and copyright confirmation. Keep the Mac ROM entries unchanged.
