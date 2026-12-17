# Windows 95 and 98 SE graphics experiments

Keep standard VGA with the existing Windows display driver and the separate
Voodoo2. The Radeon experiment shows that some of the Mac 2D work transfers to
the PC. It also shows why installing a PC ROM and getting the driver to
initialize is insufficient. The Windows 98 SE desktop lost text and icon
detail. Both 3D APIs returned incorrect pixels. No Windows 95 Radeon driver
was validated.

These are developer tests against the 7.4.0 public tree at `db49318`. They
change no package, launcher, disk template, firmware download or default.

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

| Experiment | Observation |
| --- | --- |
| PC bus test without Windows or an option ROM | RV100 and R100 each passed explicit-pitch 32-bit fill, copy and guard-pixel checks. Two textured triangles submitted through a PM4 indirect buffer returned the expected colors on Mesa llvmpipe. |
| Mac display patches and either PC ROM | The Windows 98 SE driver programmed the PCI GART (`0x1d0`–`0x1e0`), ring base/control (`0x700`, `0x704`), read pointer address (`0x70c`) and scratch writeback (`0x770`, `0x774`). It then polled BAR2 + `0x7b0` for low bits equal to 8. Reads returned zero. No 2D or 3D work followed. |
| Seed that emulated register once through qtest, VGA-only PC ROM | 1024 × 768 × 32 desktop, GDI and DirectDraw copies. Missing text and black icons. Windows submitted opcode `0x93`, unimplemented in `ati_2d_packet`. Its exact contribution to the corruption remains unproven. Direct3D reached 640 × 480 and polled `0x210` at zero. |
| Also simulate a moving scanline | The HAL created a device. QEMU counted two draws, six vertices and two readbacks. Both captured frames were solid blue, missing both triangles. ATI's OpenGL provider reported `RADEON 7000 DDR x86` and returned black after a green clear with no GL error. The desktop resized to 800 × 600 and back. |

The seed is a diagnostic input. Its hardware semantics remain unknown.
[The optional patch](../../emulator/tests/win9x/scanline.patch) estimates
[the current line in bits 26–16](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/radeon/radeon_reg.h)
from virtual time, refresh rate and programmed vertical total. It omits PLL
timing, interrupt phase and interlace. Neither experiment is suitable for
the product. In particular, two successful draw submissions can produce
two incorrect pictures.

## Guest results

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
For the ATI run only, add `-DTEST_RADEON -DGL_LAST` to target the primary
HAL and run OpenGL after Direct3D.

```sh
i686-w64-mingw32-gcc -march=i586 -Os -Wall -Wextra -Werror -ffreestanding \
  -mwindows -nostdlib -Wl,-e,_start,--major-subsystem-version,4,--minor-subsystem-version,0,--no-insert-timestamp \
  -o "$PRIVATE/RBGFX.EXE" "$t/graphics.c" \
  -lddraw -ldxguid -lopengl32 -lgdi32 -luser32 -lkernel32 -lgcc
mcopy -i "$DISK@@1048576" "$PRIVATE/RBGFX.EXE" ::/WINDOWS/STARTM~1/PROGRAMS/STARTUP/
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
Keep Voodoo2 in slot 3. Set `ROM` to the private x86 option ROM. Run the
capture command with `--qemu "$qemu" --rom "$ROM"`, first without and then
with `--seed`. Timeouts are expected at the two waits described above.
For the final diagnostic, rebuild only the isolated tree and repeat with
`--seed` and a fresh output path.

```sh
git -C "$w/qemu" apply "$t/scanline.patch"
ninja -C "$w/out" -j2 qemu-system-i386
python3 "$t/capture_graphics.py" --windows 98 --qemu "$qemu" --support "$SUPPORT" \
  --disk "$DISK" --rom "$ROM" --seed --output "$PRIVATE/rv100"
python3 "$t/check_graphics.py" --radeon "$PRIVATE/rv100"
```

Inspect `dbg`, both triangle images, `desktop.png`, `rv` and `qemu.log`.
The Radeon check currently fails on both triangle images and OpenGL.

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
2. Before considering Radeon, model the initialization wait and scanout
   timing, decode the missing 2D commands, and check glyphs, clipping,
   overlaps and cursor composition. Trace vertex conversion, render-target
   writes, flips and ICD readback until the real driver passes pixel tests.
3. Require separate driver and mode coverage on each OS, live resize and
   fullscreen restoration, a recoverable driver migration, representative
   games, and physical timing and sound checks. Preserve ARM software paths.
   If PC firmware is distributed later, use a separate PC identity, digest,
   upload and copyright confirmation. Keep the Mac ROM entries unchanged.
