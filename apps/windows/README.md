# Windows image tools

For Windows 3.11, 95 and 98 SE, see [wheel helper builds and image staging](wheel/README.md). Run that step on each completed Base and Deluxe image before packaging it.

See [Windows 3.11](win311/README.md) for the display driver, Base and Deluxe image builder, and Entertainment Packs. Stage the [3.11 idle driver](idle/README.md) on a fresh copy after the wheel helper. Windows 95 and 98 SE need no idle driver.

The [Windows 98 game builder](win98/period/README.md) creates Deluxe v7 and Mega Deluxe v3 from separate, unbooted imports.

The [Windows 98 SE Mega Deluxe builder](win98/mega/README.md) starts with the released Deluxe v6 disk, including its wheel helper. Skip the separate wheel staging step for this edition.

## Windows 95 and 98 Deluxe builders

These tools stage software on an existing RetroBoot Windows base image, automate installers and audit launches. They also create the Quake II Test shortcuts with the 3dfx OpenGL driver and volume set to 0.5. Each builder runs as a separate script with its own QEMU helper.

## Inputs

Use an isolated Linux worker with private work directories, trusted software and disposable disk copies. The tools mount disk partitions, change guest files, run installers and save screenshots. Some phases delete guest files. Keep work directories and logs private. Use a restrictive file creation mask such as `umask 077`.

- Install Python 3.10 or later with Pillow, Bash, util-linux, udev, dosfstools, Tesseract with English data, 7-Zip, genisoimage, icoutils and the i686 MinGW-w64 GCC toolchain. Disk operations require permission to use loop devices and mount FAT and ISO filesystems.
- Set `RB_WIN_QEMU` to the RetroBoot x86 emulator package directory containing `bin/qemu-system-i386`, `share/qemu/bios-256k.bin` and `share/qemu/acpi-rb-battery.aml`. The default is `./qemu-x86`.
- Set `RB_WIN_SOURCES` to your own licensed media tree, default `./sources`. Match the case-sensitive filenames in each builder, including `games/q2_test.zip`, application installers under `apps/` and Plus! media under `plus/`. The optional LEGO Island ISO goes under `sources/` inside the Windows 98 work directory.
- Supply authorized product keys privately in the process environment when running the corresponding installers. Use `RB_PLUS95_KEY`, `RB_PLUS98_KEY` and `RB_OFF97_KEY` for the two Plus! editions and Office 97 respectively. The tools have no built-in keys. Do not save credentials in this tree.
- Provide raw, bootable images with RetroBoot guest drivers installed. Windows 95 expects `work-95/win-95-base-v1/disk.img` with a FAT partition starting at sector 2048. Windows 98 expects `work-98/disk.img` with FAT on the first partition. Override these work directories with `RB_WIN95_WORK` and `RB_WIN98_WORK`. Use short absolute paths without spaces or shell characters.

## Windows 98 guest helpers

Build the guest executables with a Windows 9x compatible i686 toolchain. Run these commands from `win98/` and keep the outputs there.

```sh
i686-w64-mingw32-gcc -Os -static-libgcc -o rbqa98.exe rbqa98.c -lwinmm -lwsock32 -lwinspool -lgdi32 -lole32 -luuid -ladvapi32
i686-w64-mingw32-gcc -Os -static-libgcc -o rbaudit.exe rbaudit.c
i686-w64-mingw32-gcc -Os -static-libgcc -mwindows -o RBDISP9X.EXE rbdisp9x.c -lmpr -lwsock32 -lgdi32
```

Windows 98 staging builds the DirectSound helper from the included C and module definition files.

## Usage

From this directory, inspect each command before selecting a phase.

```sh
python3 win95/deluxe_builder.py --help
python3 win98/build_win98_deluxe.py --help
```

Windows 95 uses `stage --fresh`, `install` and `audit` with the `--phase` option. Windows 98 uses `stage-games`, `install-apps` and `audit`. The default Windows 98 audit removes failed portable titles and recreates shortcuts. Use `--no-prune` to skip those steps. To regenerate shortcuts and desktop settings on an existing Windows 98 Deluxe copy, use `--phase polish-v3 --base-disk INPUT --deluxe-disk OUTPUT` with distinct disk paths.

The source includes no guest media, product keys, firmware, drivers or prebuilt binaries. The local test addresses in the code refer to the QEMU guest network and loopback services.
