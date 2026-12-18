# Windows for Workgroups 3.11

Use a private working directory on a Linux x86-64 builder. The tools require licensed, original RetroBoot thin archives. They create new machines. No installed disk is an input.

## Build the display driver

The original Cirrus GD5446 and VBESVGA combination could not set a 1920 × 1080 test desktop. [WINVBE 1.3](https://github.com/ages2001/WINVBE/tree/aca0a2c602f393c73e80c328ceea1a1f67ceda41) already implements Win16 GDI drawing, a software cursor and QEMU standard VGA with a linear framebuffer. This build adds a startup request in `mode.h`. It uses WINVBE’s open artwork. The source archive includes the upstream GPLv3 license and x86emu notice. Keep the corresponding source, notices, build scripts and changes with the driver.

Use Python 3.11 or later, Git, tar, Open Watcom 2 (Linux x64), NASM, i686-w64-mingw32 GCC and binutils, pefile, Pillow, mtools 4.0.48 and libfaketime. The tested toolchain used NASM 2.16.03, GCC 14.2, pefile 2024.8.26 and the December 15, 2026 Watcom archive with SHA-256 `1330325beca72fb3a013dff137bfa160c4e7ded0880dc6508b7757db14a96ead`. Set `WATCOM` to an absolute directory with `binl64`, `h` and `lib286`. Use a full local checkout containing the pinned WINVBE revision.

```sh
umask 077
export WATCOM=/opt/watcom
export PATH="$WATCOM/binl64:$PATH"
export INCLUDE="$WATCOM/h:$WATCOM/h/win"
export FAKETIME_LIB=/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1
src=/path/to/RetroBoot
tools="$src/apps/windows/win311"
sh "$tools/build-driver.sh" /path/to/WINVBE driver
```

The script extracts a fresh source tree, installs the mode hook and builds both components. It normalizes the version resource timestamp. The disk builder fixes FAT write times in UTC.

## Build and verify the machines

The commands below build display-only images. To include scrolling as in 7.3, build the [wheel helpers](../wheel/README.md) and run the Win16 staging step on a copy of each finished disk before packaging. For new images, apply the [idle driver](../idle/README.md) to the wheel-enabled copy. Use the result as `disk.img` in the corresponding package directory. Test a disposable copy for idle CPU use, scrolling and clean shutdown before creating the archive.

Supply the original Base v1 or Deluxe v2 archive. The builder pins the original hashes independently of the current catalog. The builder checks the archive SHA-256 before extraction, reads the FAT partition offset from the MBR and checks each write. Output directories must be new. Leave room for the original archives, a 1 GiB disk per edition and a temporary verification copy.

```sh
python3 "$tools/build.py" base-v1.tgz driver base
python3 "$tools/build.py" deluxe-v2.tgz driver deluxe --deluxe
for edition in base deluxe
do
    python3 "$src/guest/build/catalog_archive.py" "$edition" "$edition.thin.tar.gz" --verify .
done
```

For a repeatability check, rebuild in fresh directories and compare `WINVBE.DRV`, `WINVBE.386`, `disk.img` and `config.json` with `cmp`. Keep all archives, installed files, binaries, screen recordings and hashes of private inputs outside Git. Import a new machine with the matching host and presenter. Existing installations continue using their original adapter.

The Deluxe v2 disk already contains all 28 [Entertainment Pack games](https://en.wikipedia.org/wiki/Microsoft_Entertainment_Pack#List_of_games), IdleWild and the required game data. Its original Entertainment Pack group contains 27 entries. The builder creates four groups with explicit Win16 paths and working directories, including the two previously unlisted pack editions of Minesweeper and FreeCell. It retains the separate Windows and Win32s shortcuts, old unregistered group file, application files and saves. Other groups are minimized and placed below Pack 1 for VGA.

## Display contract

* Only a `win311` template with `"win311Display": "rb-vbe-1"` selects standard VGA and 32 MiB VRAM. The guest uses 16 MiB system RAM by default. `SYSTEM.INI` is backed up to `RBOLD.INI` before installing WINVBE and its enhanced-mode helper.
* The panel and web UI share `display.win311_size`. A fixed choice is literal and allows live scale changes. Match display divides the startup monitor dimensions by the effective pixel scale, so a change to `display.pixel_scale` needs a Windows restart. The desktop is limited to 3840 × 2160 or its transpose, with the width rounded down to eight pixels. The presenter receives `win311_boot` with a fixed target and suppresses its usual connection-time resize. The Windows 95/98 live resize protocol is unchanged.
* QEMU supplies the initial width and height on the existing `rb-display-1` device. The driver checks the signature and stable nonzero serial at ports 0x5310–0x5316 before GDI creates the display device. Invalid or absent requests leave the 640 × 480 INI default. No monitor INF or additional QEMU device is needed.
* At 8 bits per pixel a 3840 × 2160 surface needs 8,294,400 bytes at a 3840-byte pitch. Shadow buffering is disabled to conserve guest RAM. The tested desktop uses 96 dpi and 16-pixel system text. Higher resolutions add working area. They do not enlarge menus.
* Changing the framebuffer pitch underneath Win16 device contexts would invalidate drawing and cursor coordinates. Desktop changes use a clean restart. The host can still fit, scale or rotate the running surface. A requested non-VGA size stays pending in machine state until the presenter reports that surface. If still pending at the next ordinary start with the same request, hostd sends VGA once. This guard checks geometry only. It cannot detect a hung program after a successful switch.

## Reproduce the guest probes

Put a matching RetroBoot x86 package with `bin/qemu-system-i386` and `share/qemu` under `qemu/` in the private working directory. Build the diagnostic in that directory. It is installed only on disposable copies.

```sh
wcc -q -ml -zW -bt=windows -2 -ox -fo=probe.obj "$tools/probe.c"
wlink system windows option quiet name RBPROBE.EXE option stack=8k file probe.obj
python3 "$tools/qa.py" base-v1 original-base 800x600
python3 "$tools/qa.py" deluxe-v2 original-deluxe 800x600
sizes=$(PYTHONPATH="$src/hostd" python3 -c 'from retroboot.display import WIN311_SIZES as s; print(*s[1:])')
python3 "$tools/qa.py" base base-check $sizes 1000x731 640x480
python3 "$tools/qa.py" deluxe deluxe-check 640x480 1000x731 $(printf '%s\n' $sizes | tac)
python3 -m unittest discover -s "$src/apps/tests" -p test_win311.py
```

The original directories contain an extracted `disk.img` and `config.json`. Each run reuses its disposable disk across clean power cycles. The probe measures GDI, draws, records clicks, receives X and exits. QMP checks the output pixel and surface. The harness logs PCM range and process exit. See [validation results](validation.md) for scope and limits.
