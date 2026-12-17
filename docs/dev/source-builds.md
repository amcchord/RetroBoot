# Build and test RetroBoot source

RetroBoot runs on Linux. Debian 13 x86-64 is the development target for the host tools and PC image. Component tests use generated fixtures and can run without a Mac OS installation. A complete appliance build also needs a compatible QEMU package, firmware and any guest media you are authorized to use.

## Components

| Path | Purpose |
| --- | --- |
| `hostd/` | Settings, storage, network, installer, recovery and guest lifecycle |
| `presenter/` | Boot display, local controls, guest display and input |
| `web/` and `webproxy/` | Device management and the guest's web helper |
| `emulator/` | QEMU patches, firmware build scripts and pinned inputs |
| `image/` | Linux root filesystem, installer and board image builders |
| `guest/`, `guestprep/`, `apps/rbapps/` and `platinum/` | Guest helpers, disk and media tools, and on-device artwork generation |

## Run host tests

From the repository root on Debian 13:

```sh
sudo apt-get install python3-aiohttp python3-cryptography python3-pytest python3-qrcode
python3 -m pytest -q hostd/tests/test_catalogs.py hostd/tests/test_image_picker.py
python3 -m unittest discover -s guestprep/tests
python3 -m pytest -q apps/tests
```

The catalog and installer tests use local HTTPS fixtures. Guest preparation tests skip cases that require a private disk image when none is configured. The application tests use synthetic HFS and AppleDouble data to check file contents, resource forks and Finder metadata.

### Direct USB checks

Run `python3 -m pytest -q hostd/tests/test_usbguest.py hostd/tests/test_web_api.py hostd/tests/test_compact68k_oldworld.py hostd/tests/test_winpc.py`. These tests use synthetic device trees, monitors and HTTP requests. The catalog test checks the [controller matrix](../manual/08-files-usb-and-printing.md#controller-and-driver-compatibility) against the checked-in catalog fixture. Recheck the matrix when adding a guest profile.

For a runtime check, use a disposable VM with an emulated USB keyboard and a USB mass-storage device backed by a scratch FAT disk. Use separate disposable copies of the guest disks. The rebuilt classic PowerPC, OS X, G5 and Windows binaries each need `hostdevice` in `-device usb-host,help`. Run the emulator under the guest account without granting it USB bus permissions.

1. Check that the keyboard is reserved and a mounted disk is busy. Unmount the disk. Confirm that a fresh guest starts without the disk.
2. Attach the selected drive through Direct USB. Check the named device in the guest monitor and check that the host disk disappears. Verify the guest driver independently by opening the volume, creating a folder, ejecting every volume and releasing the device. Check the folder on the backing image after shutdown.
3. With a disposable idle fixture, simulate unplug. Check that the USB object disappears. Reconnect an identical device on the same port, reject the stale selection, then attach explicitly. Check that restarting and switching systems restore host ownership.
4. Stop all fixture processes before removing the disk copies. Keep guest images and guest screenshots outside the source tree.

Hostd sends one open USB device descriptor over the local QMP socket. The emulator duplicates it from a temporary descriptor set. The `usb-host-fdset.patch` change releases the duplicate on device removal and on failed attachment. Avoid USB address filters, automatic device matching, controller assignment or persistent guest access to USB device nodes.

## Build the presenter

```sh
sudo apt-get install build-essential meson ninja-build pkg-config \
  libdrm-dev libinput-dev libudev-dev libxkbcommon-dev xkb-data
meson setup build/presenter presenter
meson compile -C build/presenter
meson test -C build/presenter --print-errorlogs
```

This builds `rb-presenter`, `rb-splash`, the classic UI library and their tests. Real output and input testing requires an appropriate Linux display and input devices.

## Build the emulator

The lockfiles in `emulator/manifests/` pin QEMU, ClassicMac, OpenBIOS and the patch inputs. `emulator/scripts/build-linux.sh` builds the Classic PowerPC package on Linux x86-64; the Power Mac G5 runtime (`emulator/manifests/g5.lock.json`) builds on **Howard Spoelstra (`@cat7`)**'s [`cat7/qemu`](https://github.com/cat7/qemu/tree/G5-openbios) and [`cat7/openbios`](https://github.com/cat7/openbios/tree/G5-openbios) `G5-openbios` forks, and the 68k and PowerPC Mac OS X runtimes use separate builders and manifests. Prepare each package in its own build directory and verify its package manifest before staging it for an appliance build.

For a Classic PowerPC package, install the QEMU build prerequisites on the builder:

```sh
sudo apt-get install git build-essential ninja-build pkg-config python3-venv \
  libglib2.0-dev libpixman-1-dev libslirp-dev libusb-1.0-0-dev libsdl2-dev libasound2-dev libpng-dev
```

The source firmware route runs the pinned OpenBIOS toolchain in a chroot. Use a disposable Linux builder for the firmware and image steps that require root.

To check an existing Power Mac package, set `PORT_PACKAGE` to the directory containing `bin/qemu-system-ppc` and `share/qemu`. Run the following from the repository root.

```sh
python3 emulator/scripts/verify_package.py "$PORT_PACKAGE"
python3 emulator/tests/qtest_cuda_adb.py --qemu "$PORT_PACKAGE/bin/qemu-system-ppc" --support "$PORT_PACKAGE/share/qemu"
python3 emulator/tests/qtest_oldworld_via.py --qemu "$PORT_PACKAGE/bin/qemu-system-ppc" --support "$PORT_PACKAGE/share/qemu"
```

To test the optional [PenPartner bridge](drawing-tablet.md) on a package with `penpartner-1`, run the diskless USB test.

```sh
python3 emulator/tests/qtest_penpartner.py --qemu "$PORT_PACKAGE/bin/qemu-system-ppc" --support "$PORT_PACKAGE/share/qemu"
```

The two startup tests check delayed keyboard reads and startup timing across reset. Both run as part of verification on the new package. See the [7.2.3 test results](7.2.3-testing.md) for the corresponding guest checks.

The Mac OS X package verifier also uses NumPy and Mesa EGL, GLES and DRI. On Debian install `python3-numpy libegl1 libgles2 libgl1-mesa-dri`. Run the verifier from a disposable directory with absolute paths to the script and package. It writes device test logs to the current directory. Use a short temporary directory such as `/tmp` for the emulator sockets.

### Check Mac OS X graphics

Use the [7.2.3 guest matrix](7.2.3-testing.md#mac-os-x) as the starting point. The G4 package verifier includes the R100 copy regression test. Run it separately on a built package with the following commands.

```sh
pkg="$PWD/output/canonical-c20"
python3 research/gfx/tests/qtest_r100_copy.py \
  --qemu "$pkg/bin/qemu-system-ppc" --support "$pkg/share/qemu"
python3 research/gfx/tests/qtest_r100_copy.py --benchmark \
  --qemu "$pkg/bin/qemu-system-ppc" --support "$pkg/share/qemu"
```

The first command checks clipped HOST_DATA uploads across 32 rows, aliased offsets, different row pitches and unchanged padding. The second times 64 staged 1024 × 768 uploads after four warmups. It includes the qtest register round trip. Alternate runs with the 7.2.3 G4 package on the same builder. This measures one 2D operation. Measure guest frame rate separately.

For each guest, start with a disposable disk and fresh copy of its startup memory. Record the emulator revision, card, driver build, CPU count, active mode, host renderer and concurrent load.

1. Wait for Finder. Open a window with Command-N, check its contents, close with Command-W and repeat. Measure from sending N to the first changed window pixels. Exclude automatic startup windows. Record timeouts.
2. On Panther and both Tiger editions, check the guest renderer, accelerated pixel format and Quartz Extreme independently. Confirm host hardware rendering and increasing draw counters. Compare Tiger on Standard VGA. Check texture, blend and depth pixels, then open Chess and check the board, all pieces and a move.
3. Use Displays to change resolution and return. Check the active framebuffer dimensions, redraw and pointer alignment after each switch. Exercise both 800 × 600 and 1024 × 768 where available.
4. In QuickTime Player, inspect a paused frame before playing a known 30 fps clip with numbered frames, reference colors and stereo audio. Report the number of distinct frames observed, invalid samples, frame intervals, emulator CPU seconds per elapsed second and audio gaps. Count display event sequence gaps separately. Sampling can miss frames and a guest gamma table can change output colors.
5. Shut down from the guest. Require a guest-requested shutdown event and emulator exit. A dialog alone does not establish a clean shutdown.

## Test Windows 98 game audio

Run the simulated WinMM driver with a native C compiler. The test plays a known ramp through the production mixer and checks stereo samples and cursor positions across 180 single and double AudioPCI buffer completions.

```sh
mkdir -p build
cc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined \
  apps/windows/win98/test_lego_dsound.c -o build/test_lego
build/test_lego
```

Use disposable copies of Windows 98 SE Deluxe for the guest test. Compare the same LEGO Island intro on an original v4 disk and a fresh v6 download. The v6 game already includes the update. Use the RetroBoot x86 emulator with `-audiodev wav,id=snd0,path=capture.wav` and `-device ES1370,audiodev=snd0,addr=0x4`. Use a different filename for each run. Let the game play for at least a minute.

```sh
python3 apps/windows/win98/check_audio.py capture.wav
```

The check looks for 895 silent stereo frames at a spacing of 5,504 frames in 44.1 kHz PCM. It fails on repeated gaps or less than 20 seconds of active sound. In two comparable 65-second captures on a Ryzen AI 9 HX PRO 370, Deluxe v4 produced 433 matching gaps before the update and zero afterward. This test covers that specific digital signal. Check interactive sound timing and speaker output separately.

## Appliance image inputs

`image/build.sh` assembles the PC system. Set `RB_WORK_ROOT` to a local build directory and `RB_ARTIFACTS` to the staged package directory. Place emulator packages in `$RB_ARTIFACTS/qemu/<package-name>` and use `RB_QEMU_PACKAGE` to select the Classic PowerPC package.

For the Windows 98 LEGO Island sound update, install the i686 MinGW-w64 GCC and windres tools. From the repository root, run the following before building the image.

```sh
python3 apps/windows/win98/build_audio.py build/win98-sound
export RB_WIN98_AUDIO_UPDATE="$PWD/build/win98-sound/RBFIX.EXE"
```

The updater embeds the game-local DLL. Neither build step requires a Windows disk or game files. [Installation instructions](../manual/14-windows-311-95-98.md#lego-island-sound).

The builder reads component checkouts under `$RB_WORK_ROOT/src/components`. Each directory holds a `component.json` recording the source revision, plus the source paths below. The installer stage reads the same layout for both x86 and Pi builds.

| Staging directory | Source paths |
| --- | --- |
| `presenter` | `presenter/` |
| `classic-ui` | `presenter/ui/` |
| `hostd` | `hostd/` and `webproxy/` |
| `guestprep`, `apps`, `platinum` | The source directory of the same name |
| `web-ui` | `web/` |

See `image/scripts/fetch-components.sh` for package selection and optional helper stages. Board builders live in `image/rpi/` and `image/gemini/`. Add guest media only to private local builds and keep signing keys and download credentials outside Git.

Use `image/NOTICES.md` and the actual package manifest when reviewing redistribution terms. Source inspection, component tests, a bootable image build and physical validation establish different results.


## Windows 3.11 display and mouse wheel

The [WINVBE build](../../apps/windows/win311/README.md) supplies the Windows 3.11 display driver. The [wheel helper build](../../apps/windows/wheel/README.md) targets 3.11, 95 and 98 SE. The archive builder expects your own licensed media. Build the wheel helpers and install them on copies after Windows setup.

Test a long text file at VGA and 3840 × 2160. Scroll one notch down, five down, five up, one up and one more up. With three lines per notch the first rows should be 1, 4, 19, 4, 1, 1. Repeat while the machine is busy. For Windows 95 and 98, repeat after a live resize.
