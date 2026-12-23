[Table of Contents](README.md) · [Next →](02-architecture-how-it-works.md)

# Chapter 1: System Requirements & Supported Platforms

RetroBoot turns bare-metal PCs, Intel Macs, single-board computers, handhelds, and virtual machines into dedicated classic Macintosh, **Apple / Bandai Pippin**, and **Windows PC (3.11 / 95 / 98)** appliances. Rather than running an emulator inside a general-purpose desktop window, RetroBoot boots directly into a silent Linux appliance layer (`rb-presenter` + `hostd`) that owns the display, audio, input, and storage, then launches isolated QEMU runtimes for Motorola 68040, PowerPC Classic, PowerPC Mac OS X (Power Mac G4 / G5), Apple Pippin, or x86 Windows PC guests.

Single-core CPU speed matters for Mac and Windows applications. QEMU translates 68040 and PowerPC instructions. For Windows it translates x86 instructions or, on supported physical x86-64 PCs, runs Windows 98 SE directly under KVM. See [Windows performance](14-windows-311-95-98.md#windows-performance) for the requirements. Other cores can handle display, audio, remote screen sharing and printing.

---

## Platform Support Matrix

| Platform | CPU Architecture | Boot Loader & Partitioning | Supported Mac & PC Runtimes | Software Update | Notes |
| --- | --- | --- | --- | --- | --- |
| **x86-64 PC** | `x86_64` | Hybrid GRUB (64-bit & 32-bit UEFI + Legacy BIOS), GPT | 68040 (7.5.5–8.1), PowerPC Classic (8.5–9.2.2), PowerPC Mac OS X G4/G5 (10.2.8–10.4.11), **Apple Pippin**, **Windows 3.11 / 95 / 98** | Signed A/B `.rbu` OTA & USB | Primary platform; supports G4 ATI R100 (GLES 3.0), **G5 ATI Radeon 9800 (OpenGL 3.3 Core)**, and **3dfx Voodoo2** EGL/SW |
| **Intel Mac** | `x86_64` | Hybrid GRUB (64-bit & 32-bit UEFI via Option/Alt boot), GPT | 68040, PowerPC Classic, PowerPC Mac OS X G4/G5, **Apple Pippin**, **Windows 3.11 / 95 / 98** | Signed A/B `.rbu` OTA & USB | Supports 64-bit & 32-bit EFI Macs (`BOOTX64.EFI` + `BOOTIA32.EFI` + `efi_uga` for 2006–2007 Core 2 Duo Macs; **flash the PC `.iso`** with its 36 MB FAT32 ESP rather than Universal `.img.xz`; Core Duo 32-bit CPUs unsupported) |
| **Raspberry Pi 4 / 400 / CM4 / CM4S** | `aarch64` (BCM2711, Cortex-A72) | Pi EEPROM + `kernel8.img` (4 KiB pages), GPT | 68040 (7.5.5–8.1), PowerPC Classic (8.5–9.2.2), **Apple Pippin**, **Windows 3.11 / 95 / 98** | A/B `tryboot` `.rbu` or card migration | Pi 4 requires EEPROM `>= 2020-09-03` for GPT SD/USB boot; 3.5 mm jack on Pi 4B |
| **Raspberry Pi 5 / 500 / CM5** | `aarch64` (BCM2712, Cortex-A76) | Pi EEPROM + `kernel8.img` (4 KiB pages), GPT | 68040 (7.5.5–8.1), PowerPC Classic (8.5–9.2.2), **Apple Pippin**, **Windows 3.11 / 95 / 98** | A/B `tryboot` `.rbu` or card migration | Uses 4 KiB-page `kernel8.img` (not `kernel_2712.img`); hardware power button & RTC |
| **Raspberry Pi Zero 2 W** | `aarch64` (BCM2837, Cortex-A53, 512 MB) | Pi firmware (`dwc_otg` USB) + `kernel8.img`, 4-partition MBR | **68040 Quadra 800** (7.5.5, 8.1) & **Windows 3.11 / 95** (max `128` MB RAM; **no Windows 98**) | A/B `tryboot` `.rbu` (or 3-part card migration) | Excludes PowerPC & Pippin runtimes; includes RetroBoot Idle 1.1 Launcher tuning, active pointer refresh & QFB fix |
| **Planet Computers Gemini PDA** | `aarch64` (MT6797X / Helio X27) | MediaTek LK `boot.img` (`boot` p22), `/retroboot` & `/retroboot-b` + `/retroboot-data` in `linux` p29 | 68040 (7.5.5–8.1), PowerPC Classic (8.5–9.2.2), **Apple Pippin**, **Windows 3.11 / 95 / 98** | Signed A/B `.rbu` OTA (`6.2.0+` initrd) or `gemini-install.sh --keep-data --activate` | Dual-boot alongside Gemian; lid sleep, Hall sensor, speaker/headphone switch |
| **Proxmox / KVM / QEMU / VirtualBox VMs** | `x86_64` (`q35` / `Debian_64`) or `aarch64` (`virt`) | OVMF (`x64`/`ia32`), VirtualBox EFI/BIOS, or SeaBIOS | All 5 runtime architectures (`x86_64`); 68k/PPC/Pippin/Windows (`aarch64`) | Signed A/B `.rbu` (`x86_64` VMs) | Software-path validation; uses built-in mainline `vboxguest`/`vmwgfx`/`vboxvideo` (no `VBoxLinuxAdditions.run` needed); USB boot requires EHCI/xHCI (OHCI off); does not qualify physical display, Wi-Fi, audio, or speed |

> [!NOTE]
> Physical hardware validation (display wiring, touch, battery gauges, Wi-Fi radios, speakers, and real-time clock/speed) is strictly distinct from Proxmox VM and QEMU emulator tests. Always verify hardware-specific claims against physical device reports rather than VM captures.

---

## Detailed Hardware Requirements

A PC needs a battery, a detected lid switch and memory suspend support for the [lid controls](05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays). The Intel Surface Laptop 3 model 1872 has been tested for lid sleep and wake. Wake methods vary by model.

### CPU

- **x86-64 PC & Intel Mac:** Any 64-bit x86-64 processor. Modern high-IPC cores (AMD Ryzen, Intel Core, or recent Intel N-series) deliver faster PowerPC translation and higher frame rates in 3D games; entry-level Celeron N4100/N5105 systems remain fully usable for Classic Mac OS 9 and 68k systems.
- **ARM64 (Raspberry Pi & Gemini PDA):** 64-bit ARMv8 (`aarch64`) running with **4 KiB memory pages**. Raspberry Pi 5 intentionally boots `kernel8.img` (4 KiB pages) rather than `kernel_2712.img` (16 KiB pages) to maintain compatibility with the qualified arm64 emulator packages. On the Gemini PDA, `hostd` pins QEMU's TCG vCPU thread to the Cortex-A72 cluster (`cpu8-9`), while host services and `rb-presenter` run on the Cortex-A53 cluster (`cpu4-7`).

### Memory (RAM)

- **x86-64 PC / Intel Mac:**
  - **4 GiB:** Minimum observed in Proxmox VMs running Classic Mac OS 9 or 68k guests.
  - **8 GiB:** Tested bare-metal baseline (GPD MicroPC, ThinkPad X1 Carbon) for Classic Mac OS and 68k guests.
  - **16–32+ GiB (Recommended):** Recommended when running **Mac OS X 10.4 Tiger Deluxe** (which automatically allocates `2048 MB` guest RAM on hosts with `>= 5.5 GiB` or `>= 3.5 GiB` + ATI Radeon) or running the installer with multiple large images.
- **Raspberry Pi 4 / 5:** 1 GiB to 16 GiB boards are supported; QEMU's translation cache automatically scales to match board RAM.
- **Raspberry Pi Zero 2 W:** Fixed **512 MB** LPDDR2, managed under a dedicated 68040-only memory budget (see below).
- **Planet Gemini PDA:** **3.8 GiB** system RAM (`MT6797X`) with `zram` swap (`min(RAM/4, 1 GiB)`, `lzo-rle`).

### Storage Minimums

- **PC / Intel Mac Internal or External Target Disk:**
  - **8 GiB minimum for a separate install disk:** `install-to-disk` and `list-disks` reject any target drive smaller than **8 GiB** because the fixed system partitions (`RBEFI` 256 MiB + `BIOSBOOT` 1 MiB + `RBROOT_A` 3 GiB + `RBROOT_B` 3 GiB) consume ~6.25 GiB before `RBDATA` and its mandatory 1 GiB free margin.
  - **16–32+ GiB (or 64+ GiB) recommended:** Required for **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7** (`4,254,239,361` B / `3.96 GiB` thin archive inside a 32 GiB sparse disk), **Mac OS X Period & Tiger Deluxe** editions, additional Mac installations, XFS reflink checkpoints, `RetroBoot Share` files, and uploaded CD images in `/var/lib/retroboot/media/`.
- **Raspberry Pi microSD / USB SSD:** **16 GB minimum** microSD card (Class 10 / A1 / U1 or better) or USB SSD/NVMe; `RBDATA` automatically expands to fill the remaining card space on first boot.
- **[Run from USB or save images](03-installation.md#use-the-installer-stick)** requires a writable, directly flashed PC ISO stick with at least 2 GiB unallocated after the ISO. Allow more for downloads, expanded systems and files. Keep at least 2 GiB free for a typical portable update. A 16 GB or larger USB 3 drive is a good starting point. A second drive is optional.
- **Installer USB Stick:** **4 GB+** USB drive for `retroboot-installer-7.6.2-product.iso` or `retroboot-installer-7.6.2-universal-product.img.xz`.

### Firmware Settings

- **x86-64 PC & Intel Mac:**
  - **64-bit UEFI (`BOOTX64.EFI`), 32-bit UEFI (`BOOTIA32.EFI` + `efi_uga`),** and **Legacy BIOS** (`grub-bios-setup` + `BIOSBOOT`) are all supported by the hybrid installer, universal USB/SD image, and installed layout. **On 2006–2007 32-bit EFI Intel Macs (Core 2 Duo), flash the PC Installer `.iso` (`retroboot-installer-7.6.2-product.iso`)**, which builds a GPT layout with a spec-compliant 36 MB FAT32 EFI System Partition (`EF00`) carrying `BOOTIA32.EFI` and `BOOTX64.EFI`; the Universal `.img.xz` keeps a single MBR `0x0c` partition layout for Raspberry Pi 4 compatibility. Early 32-bit-only Core Duo/Core Solo CPUs remain unsupported. Note that 32-bit Apple EFI 1.10 (`uga` framebuffer) fixes cannot be verified physically without a 2007 MacBook and are tested under QEMU `ovmf-ia32` and VirtualBox `efi32`.
  - **Secure Boot must be OFF:** RetroBoot's GRUB bootloader and Debian kernel are not signed for Microsoft Secure Boot.
  - **Fast Boot should be OFF:** Prevents the firmware from skipping USB controller initialization, which can hide USB keyboards or installer sticks at early boot (observed on GPD MicroPC and Ryzen mini PCs).
  - **Windows BitLocker warning:** Save your BitLocker Recovery Key at `https://aka.ms/myrecoverykey` before disabling Secure Boot or wiping any drive.
- **Raspberry Pi 4:** Bootloader EEPROM dated **2020-09-03 or later** is required to boot the GPT SD/USB card layout. Update older Pi 4 EEPROMs using Raspberry Pi Imager before flashing RetroBoot. (The **Universal Installer** image uses MBR so it boots on older Pi 4 EEPROMs as well.)
- **Raspberry Pi 5 & Zero 2 W:** Pi 5 supports GPT from its factory bootloader; Zero 2 W boots from a 4-partition MBR (`bootcode.bin`, `start.elf`, `start_cd.elf`, `fixup.dat`) and uses the BCM2710 `dwc_otg` USB controller for full-speed USB mouse/hub compatibility.

### Display & GPU

**Mac OS X display size.** A 1920 × 1080 or 1920 × 1200 main display allows a 1× startup request. Higher resolutions can use whole-pixel scaling. The available desktop sizes also depend on the guest graphics driver. [See display settings](06-display-and-3d-graphics.md#mac-os-x-startup-resolution).

- **2D Classic & OS X Desktop (`standard` VGA):** Works on any PC/VM graphics adapter supported by Linux KMS (`i915`, `xe`, `amdgpu`, `bochs-drm`, `virtio-gpu`, `qxl`), Raspberry Pi `vc4`/`RP1`, or Gemini `geminipda-drm`.
- **3D Acceleration (`ati-radeon` on Power Mac G4; `ati-radeon9800` & `ati-radeon7000` on Power Mac G5):**
  - **Power Mac G4 (`ati-radeon` R100) & Power Mac G5 (`ati-radeon7000` RV100):** Require a host GPU exposing `/dev/dri/renderD*` with **hardware-accelerated OpenGL ES 3.0 via EGL surfaceless** (`libEGL.so.1` + `libGLESv2.so.2`, non-software Mesa renderer).
  - **Power Mac G5 (`ati-radeon9800` R350):** Requires an `x86_64` host GPU exposing `/dev/dri/renderD*` with **Desktop OpenGL 3.3 Core** via `libOpenGL.so.0` (`libopengl0`) / `EGL_EXT_platform_device` (`EGL_OPENGL_API`, `EGL_KHR_surfaceless_context`, rejecting Mesa software rasterizers). Both `ati-radeon9800` and `ati-radeon7000` also require a verified 128 KB Mac FCode ROM (guided download or USB import). If unavailable, G5 falls back cleanly to **Standard VGA** (`VGA.host-resize=on`).
- **Raspberry Pi Displays:**
  - HDMI up to 1920×1080 (automatically capped at 1080p for software scaling performance unless overridden via `host_mode`).
  - Official Raspberry Pi Touch Display (7-inch 800×480) and Touch Display 2 (5-inch / 7-inch 720×1280) on Pi 4/5 (`CAM/DISP1` for explicit selection on Pi 5; automatic detection works on either port).
  - Pimoroni HyperPixel 4.0 and HyperPixel 4.0 Square (720×720; touch requires a newer **HyperPixel XP** board) via the 40-pin GPIO header. HyperPixel presets disable GPIO serial, I2C, SPI, and analog audio.
  - Pi Zero 2 W has **no DSI connector** (HDMI or GPIO DPI only).

### Audio, Networking, Peripherals & Printers

- **Audio:** Works with standard HDA/SOF/USB/HDMI ALSA outputs, Raspberry Pi `vc4` HDMI and Pi 4B 3.5 mm analog jack (`bcm2835 Headphones`), and Gemini `mt6797-mt6351` speakers/headphones. On mixerless HDMI devices (such as AMD HD Audio), RetroBoot automatically provisions a `-51.00..0.00 dB` `"RetroBoot"` ALSA `softvol` control over shared `dmix`.
- **Wi-Fi & Bluetooth:** Ships Debian 13 `non-free-firmware` for Intel (`iwlwifi`/`btintel`), Realtek (`rtw88`/`rtw89`/`rtl_bt`, including power-saving workarounds for `RTL8821CE`), MediaTek (`mt7921`, Gemini MT6630 CONSYS), Qualcomm Atheros, and Broadcom chipsets. BlueZ supports classic HID and Bluetooth Low Energy HOGP **keyboards, mice, trackpads, and game controllers** (A2DP Bluetooth audio profiles are intentionally excluded).
- **USB, Touchscreens, Tablets & Optical Drives:** USB keyboards, mice, touchscreens (`goodix_ts`, `elants_i2c`, `silead`, `atmel_mxt_ts`, `surface_hid`, `usbtouchscreen`), recognized graphics tablets as pointers ([pressure in Mac OS 9](05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9) requires a separate driver), gamepads, and flash drives work out of the box (Pi Zero 2 W requires a USB OTG adapter/hub). Physical USB or SATA CD-ROM drives are passed directly to Mac OS for disc mounting and **Start Up from CD**.
- The PC image includes Intel Precise Touch and Stylus (IPTS) support for MEI-connected touchscreens. The [Surface Laptop 3 touch fix](11-updates-recovery-and-troubleshooting.md#touch-stops-after-a-few-taps) applies to the Intel model with controller `045E:0984`. Other Surface models can use different controllers.
- **Printers:** Supports **Print-to-PDF** (`Printed PDFs/` in `RetroBoot Share`, enabled by default via `printer.enabled = true` with pre-configured Mac OS 9 **`RetroBoot Printer`** LPR and Windows 98 SE **`RetroBoot Print to PDF`** AppSocket `10.0.2.2:9100`) and physical/network printers via socket-isolated CUPS (`ipp://`, `ipps://`, `socket://`, `lpd://`, `dnssd://`, and `usb://` / `ipp-usb`).

---

## Mac, Console & Windows PC Runtime Memory Budget Matrix

RetroBoot isolates its five Macintosh, Pippin, and Windows PC architectures across dedicated QEMU runtimes under `/usr/lib/retroboot/` so optimizations or hardware profiles for one era never destabilize another.

| Runtime | Package Path | Emulated Hardware | Supported OS / Software | Guest RAM Choices (MiB) | Platform Availability |
| --- | --- | --- | --- | --- | --- |
| **Compact 68k** | `/usr/lib/retroboot/qemu-m68k` | Motorola 68000 (`mac128k`, `mac512k`, `macplus`, `macse-fdhd`, `macclassic`), 400K/800K/1.44M floppies, Classic ROM disk, SCSI HD | System 1.1 – System 7.1 (clean & Deluxe) | Hardware-fixed (`128 KB`–`4 MB`) | x86-64 PC, Intel Mac, Pi 4/5, Gemini PDA, VMs (**not Zero 2 W**); reliable Special-menu Restart/Shut Down, System 6 Mouse Control Panel stability, and working quadrature/ADB mouse across 128K–SE |
| **68040 Quadra 800** | `/usr/lib/retroboot/qemu-m68k` | Motorola 68040 (`q800`), `nubus-qfb`, SONIC Ethernet, Apple Sound Chip, SCSI HD/CD | System 7.1 – Mac OS 8.1 (HFS Standard; max 2 GB for 7.1–7.5.5, 4 GB for 7.6–8.1) | `64`, `128` (default on PC/Pi 4/5 > 1 GB), `256` (max `128` on Zero 2 W; default `64` on Zero 2 W and `<= 1 GB` hosts/VMs) | x86-64 PC, Intel Mac, Pi 4/5, Pi Zero 2 W, Gemini PDA, VMs |
| **Old World PowerPC** | `/usr/lib/retroboot/qemu-oldworld` | Power Mac 7500 (`pmac7500`, PowerPC 604e), Apple 4 MB ROM, MESH/53C94 SCSI, Control/Chaos video (`RaDACal` cursor + multisync `640×480`–`1280×1024`) | System 7.5.5 – Mac OS 8.6 (incl. **Mac OS 8.6 Deluxe**, HFS / HFS+) | `64`, `128` (default), `256`, `512` | x86-64 PC, Intel Mac, Pi 4/5, Gemini PDA, VMs (**not Zero 2 W**); clean Restart/Shut Down & visible hardware cursor |
| **PowerPC Classic** | `/usr/lib/retroboot/qemu` | PowerPC `7400` (G4) or `g3`, `mac99` (Cuda or PMU), std-VGA / ATI R100, Sungem or AirPort, USB/ADB | Mac OS 8.5 – 9.2.2 (HFS+) | `256`, `384`, `512` (default), `768`, `896` | x86-64 PC, Intel Mac, Pi 4/5, Gemini PDA, VMs (**not Zero 2 W**) |
| **Apple / Bandai Pippin** | `/usr/lib/retroboot/qemu` | `pippin` (`-M pippin`, PowerPC 603, Taos NTSC/PAL/VGA, AppleJack ADB, MESH SCSI CD, Flash/NVRAM/PRAM) | Pippin CD games (Archive.org Redump/non-Redump, `.iso`/`.bin`/`.cue`/`.zip`) | `5`, `6`, `8`, `13` (default), `16` | x86-64 PC, Intel Mac, Pi 4/5, Gemini PDA, VMs (**not Zero 2 W**) |
| **PowerPC G4 Mac OS X** | `/usr/lib/retroboot/qemu-osx` | PowerPC `7400` (G4), `mac99` PMU, `openbios-ppc-osx`, 16 KiB `nvram.img`, std-VGA / ATI R100 AGP, Sungem | Mac OS X 10.2.8 Jaguar, 10.3.9 Panther, 10.4.11 Tiger | `128`–`2048` (`"auto"` supported; min `256` for 10.4) | x86-64 PC, Intel Mac, x86-64 VMs |
| **Power Mac G5 (`PowerMac7,3`)** | `/usr/lib/retroboot/qemu-g5` | `qemu-system-ppc64`, PowerPC `970fx` (`1`–`16` CPUs; max `2` if 10.3 is attached), `mac99,via=pmu`, `openbios-ppc64-g5`, built-in USB keyboard and pointer, SATA, ATI Radeon `9800`/`7000` / Std VGA | **Mac OS X 10.4.11 Tiger (Recommended)** & custom G5 OS X disks | `512`, `1024`, `1536`, `2048` (default), `3072`, `4096`, `6144`, `8192`, `12288`, `16384` | x86-64 PC, Intel Mac, x86-64 VMs |
| **Windows PC (`winpc`)** | `/usr/lib/retroboot/qemu-x86` | `qemu-system-i386` (`pc`), `bios-256k.bin`, Cirrus/Std VGA, **3dfx Voodoo2** (`121a:0002`), ORiNOCO `11C1:AB20` Wi-Fi, `rb-battery` (APM/ACPI), SB16 / ES1370 | **Windows 3.11 for Workgroups**, **Windows 95 OSR2.5**, **Windows 98 SE** (Base & Deluxe) | `"auto"` (`16`/`64`/`128`), `16`, `32`, `64`, `128`, `256`, `512` (max `128` on Zero 2 W) | x86-64 PC, Intel Mac, Pi 4/5, Gemini PDA, VMs (**Win 3.11 & 95 on Pi Zero 2 W**; **Win 98 excluded on Zero 2 W**) |

> [!IMPORTANT]
> **External ROM requirements (`roms.py`):** The installer omits proprietary Apple, ATI and Bandai firmware. RetroBoot verifies downloads by SHA-256 and stores ROMs in `/var/lib/retroboot/roms/`.
> - **Quadra 800 ROM (`1 MiB`):** Carried by 68k archives, or added via guided copyright-confirmed HTTPS download / USB import in **New Blank Disk** or **Download ROM…** / **Add ROM File…** on Web `#/storage`.
> - **Compact 68k & Old World Power Mac System 1–9 ROMs (`64 KB–4 MiB`):** Macintosh 128K (`64 KB`), 512K (`64 KB`), Plus v3 (`128 KB`), SE FDHD (`256 KB`), Classic (`512 KB`), Power Mac 7500/8500/9500 v2 (`4 MiB`), and Power Mac G3 Beige v3 (`4 MiB`) via guided copyright-confirmed HTTPS download (`mcchord.net`) or `.rom` upload on Web `#/storage`.
> - **ATI Radeon 9800 / 7000 Mac FCode ROM (`128 KB`):** Guided copyright-confirmed HTTPS download or USB import for Power Mac G5 3D graphics.
> - **ATI Radeon 7000 PC video BIOS (36 KB)** is optional for experimental Windows 95 and 98 SE images prepared with the ATI driver. The [Windows ROM instructions](06-display-and-3d-graphics.md#windows-radeon-7000-pc-video-bios) explain the separate PC download.
> - **Pippin Kinka 1.3 ROM (`4 MiB`):** Guided copyright-confirmed Internet Archive download or USB import for Apple Pippin.

### TCG Translation Cache (`-accel tcg,tb-size=`)

`hostd` (`retroboot/platform.py`) sizes QEMU's JIT translation buffer according to host memory so translated code never starves the Linux kernel or presenter:

| Host Board / Memory Tier | TCG Translation Cache (`tb-size`) |
| --- | --- |
| **Raspberry Pi Zero 2 W** (512 MB profile) | `32 MB` with cache eviction, `64 MB` with older emulator packages |
| **Any non-Zero 2 W host / VM** (`<= 1024 MB` RAM) | `128 MB` |
| **Any non-Zero 2 W host / VM** (`<= 2048 MB` RAM) | `256 MB` |
| **PCs, Intel Macs, Pi 4/5, Gemini PDA & VMs** (`> 2048 MB` or unknown RAM) | `512 MB` |

### Raspberry Pi Zero 2 W 512 MB Memory Budget

On the 512 MB Raspberry Pi Zero 2 W, `/usr/lib/retroboot/rpi-profile.json` and `config.txt` enforce a strict memory budget so 68040 Mac OS runs smoothly without exhausting RAM:

| Budget Component | Allocation / Limit | Purpose |
| --- | --- | --- |
| **Mac OS Guest RAM** (`machine.quadra_ram_mb`) | `64 MB` default (`128 MB` maximum) | 68040 System 7.5.5 / Mac OS 8.1 guest memory |
| **QEMU TCG Translation Cache** | `32 MB` with cache eviction, `64 MB` with older emulator packages | JIT block cache for 68040 emulation |
| **VideoCore GPU Firmware (`gpu_mem`)** | `16 MB` | Minimal firmware allocation (`[pi02] gpu_mem=16`) |
| **KMS Contiguous Memory (`dtparam=cma-64`)** | `64 MB` | `vc4` DRM display buffers |
| **Modern Web Helper (`rbwebproxy`)** | Capped at `64 MB` | Reduced systemd `MemoryMax` (vs `384 MB` on PCs/Pi 4/5) |
| **Remaining Headroom (~240 MB)** | Linux kernel, `rb-presenter`, `hostd`, NetworkManager | Keeps host services responsive without OOM pressure |

---

## Disk Partition Budget Table

RetroBoot uses a 5-partition GPT layout on x86-64 PCs and Raspberry Pi 4/5 (`install-to-disk` / `make-disk.sh`), keeping OS upgrades atomic and user data untouched:

| # | GPT `PARTLABEL` | Filesystem | Size | Partition Type (PC / Pi 4–5) | Contents & Role |
| --- | --- | --- | --- | --- | --- |
| `1` | `RBEFI` | FAT32 | `256 MiB` | `EF00` (PC) / `0700` `RETROBOOT` (Pi) | GRUB EFI/BIOS configs, `slots.env`, checkerboards (PC); firmware, `kernel8.img`, `config.txt`, `retroboot/display.txt` (Pi) |
| `2` | `BIOSBOOT` | Raw (none) | `1 MiB` | `EF02` (both) | GRUB `core.img` for Legacy BIOS boot on PC; placeholder on Pi 4/5 so root/data partition numbers stay 3–5 |
| `3` | `RBROOT_A` | ext4 | `3 GiB` (`3072 MiB`) | `8300` | System slot `a` (Debian 13 root, kernel, initramfs, `rb-presenter`, `hostd`, QEMU packages) |
| `4` | `RBROOT_B` | ext4 | `3 GiB` (`3072 MiB`) | `8300` | System slot `b` (populated in-place by A/B Software Update; untouched fallback target) |
| `5` | `RBDATA` | XFS (`reflink=1`) | Remainder of disk | `8300` | Mounted at `/var/lib/retroboot`: Macs, instant reflink checkpoints, `share/`, `media/`, `roms/`, `network/`, `bluetooth/`, `logs/` |

- **Raspberry Pi Zero 2 W SD layout:** Uses a 4-partition **MBR** table (`256 MiB` FAT32 boot `0x0C`, `2.5 GiB` ext4 `RBROOT_A`, `2.5 GiB` ext4 `RBROOT_B`, initial `1 GiB` expanding XFS `RBDATA`) because the BCM2837/BCM2710 boot ROM requires MBR; total raw size is `6,400 MiB` (fits 8 GB+ cards; 16 GB+ recommended) while enabling full `tryboot.txt` A/B Software Updates. Older 3-partition Zero 2 W cards must be flashed once to gain `RBROOT_B`.
- **Planet Gemini PDA layout:** Uses A/B system directories inside Gemian's existing ext4 `PARTNAME=linux` (p29) partition—`/retroboot` (slot `a`), `/retroboot-b` (slot `b`), shared `/retroboot-data` (bind-mounted onto `/var/lib/retroboot`), and `/.retroboot-slots.env`—alongside `boot` (p22) and `para` (p2), creating no new partitions.

---

## Product vs. Debug Builds

Every RetroBoot release ships in two flavors built from the same source tree. Everyday users should always install **Product** builds.

| Feature | Product Build (`-product`) | Debug Build (`-debug`) |
| --- | --- | --- |
| **Intended Audience** | Everyday home, family, and retro-computing use | Developers, hardware bring-up, and automated lab QA |
| **Linux Visibility** | Completely hidden (`getty@`, `serial-getty@`, `getty.target` masked) | Kernel serial console (`ttyS0` / `ttyAMA10`) auto-logs in as root |
| **SSH Access** | Disabled (`ssh.service` masked) | `openssh-server` enabled (key-only root login with lab key) |
| **VM Guest Agent** | Disabled (`qemu-guest-agent.service` masked) | Enabled for Proxmox lab orchestration & host-key pinning |
| **Diagnostic CLI Tools** | Minimal appliance rootfs | Adds `iproute2`, `less`, `strace`, `pciutils`, `usbutils`, `iw`, `ethtool` |
| **Startup Details (`Esc` at boot)** | Available (`retroboot.diag=1`) | Available (`retroboot.diag=1`) |
| **Recovery (`Ctrl+Alt+Del`) & Web UI** | Full local panel, Diagnostics evidence capture, and HTTPS Web UI | Full local panel, Diagnostics evidence capture, and HTTPS Web UI |
| **OTA Update Channel** | Accepts signed `product` `.rbu` bundles | Accepts signed `debug` `.rbu` bundles |

---

## Verified Hardware vs. VM Performance Reference

RetroBoot strictly separates **physical hardware benchmarks** from **Proxmox VM / QEMU emulator measurements**.

### Physical Hardware Measurements

Measured on bare-metal devices running Mac OS 9.2.2 (October 2026 fleet runs with product bundle `0.3.0`, Speedometer 4.02 where Quadra 605 = `1.0`) and Tiger Deluxe 10.4.11 (November 2026 Ryzen update):

| Physical Machine | CPU / GPU / RAM | Cold Power-On → Finder Menus | Speedometer 4.02 (CPU / Gfx / Disk) | Idle QEMU CPU (% of 1 core / Pkg Power) | Quake III Arena (ATI 3D) |
| --- | --- | --- | --- | --- | --- |
| **Beelink SER9 Mini PC** | AMD Ryzen AI 9 HX 370, Radeon 890M, 32 GB | `22.1–23.4 s` (OS 9, 3D on); `32.4 s` from guest launch (Tiger 10.4.11) | `167.6–169.2` CPU / skipped (3D) / `4.79` Disk (OS 9) | `8.3%` / `3.50 W` (OS 9); `3.50%` (Tiger 10.4.11) | `73.5–88.4 fps` (OS 9 640×480); `57.1–57.3 fps` uncapped / `59.91 fps` 60-fps match (Tiger 1280×800) |
| **Lenovo ThinkPad X1 Carbon (6th Gen)** | Intel Core i5-8350U, UHD 620, 8 GB | `~36.4–37.0 s` (OS 9) | `60.2–60.5` CPU / `32.9` Gfx / `4.79` Disk | `19.7%` / `1.1 W` | `28.6 fps` (OS 9, package r19) |
| **14-inch Celeron N5105 Laptop** | Intel Celeron N5105, UHD, 16 GB, 2160×1440 | `51.4–52.4 s` (OS 9) | `53.8–53.9` CPU / `27.4` Gfx / `4.85` Disk | `24.3%` / `7.73 W` | `19.1 fps` (OS 9) |
| **GPD MicroPC** | Intel Celeron N4100, UHD 600, 8 GB, 6" DSI | `66.3–67.0 s` (OS 9) | `35.3–35.4` CPU / `17.1` Gfx / `4.78` Disk | `28.0%` / `2.66 W` | `7.2 fps` (OS 9) |
| **Raspberry Pi Zero 2 W** (Mac OS 8.1, 68040; lab package `linux-m68k-r7-arm64`, Nov 2026) | BCM2837 (4 × Cortex-A53, 1.0 GHz), VideoCore IV, 512 MB | Mac OS cold start to Finder `20.4–21.5 s`, desktop ready `30.4–31.4 s` | `5.7` CPU / `3.5` Gfx / `83` Math | r6 at idle Finder `~100%` of one core on the guest CPU thread, `7%` on the main thread | — |

### Proxmox VM & QEMU Emulator Measurements (Simulated Hardware)

Measured inside Proxmox VE virtual machines (`q35`, 4 vCPU `x86-64-v3`, OVMF/SeaBIOS on an i7-12700K lab host) and ARM64 QEMU `virt`. **These numbers measure software correctness and relative guest behavior under nested virtualization; they do not represent physical bare-metal or physical Raspberry Pi speed:**

| Virtual Environment | Guest OS & Runtime | Cold Boot / Launch Timing | Observed Simulated Metrics |
| --- | --- | --- | --- |
| **Proxmox VM 164 / 165** (x86-64) | Mac OS 9.2.2 Standard (PowerPC) | `~44.8–46.2 s` power-on → Finder (`~14.4–19.2 s` kernel launch → Finder) | `15.8%` whole-VM idle CPU; 0 display transition glitches across cold boots |
| **Proxmox VM 165 / 169** (x86-64) | System 7.5.5 & Mac OS 8.1 (68040 Quadra 800) | `~8.8–9.1 s` kernel launch → Finder (`~4.7–4.8 s` after QEMU start) | `7.4%` (8.1) / `10.8%` (7.5.5) whole-VM idle CPU (`3.0–3.5%` emulator with `RetroBoot Idle`); Speedometer 4.02 CPU `~34.7`, Gfx `34.0` |
| **Proxmox VM 350 / 351** (x86-64) | RetroBoot `3.4.2` + Mega Deluxe v6 | Fresh ISO install & signed A/B `3.4.1 -> 3.4.2 -> 3.4.1` verified | Confirmed default-off `Enable Mac printing` checkmark + PDF test page + `RetroBoot Printer` on restart, 3-wave Volume OSD, clean download wrap, & serialized startup chime |
| **Proxmox VM 352 / 353** (x86-64) | RetroBoot `3.5.0` (`8.1` 68k & `9.2.2`) | Fresh ISO install & signed A/B `3.4.2 -> 3.5.0 -> 3.4.2` verified | Confirmed 68k `rbplatinum` panel icons on Mac OS 8.1, public feed default URL, and live A/B upgrade commit & rollback |
| **VirtualBox 6.0.24 & 7.1** (`x86_64`) | RetroBoot `3.5.1` (`Debian_64`, EFI64/EFI32/BIOS) | ISO, SATA/IDE raw VMDK, USB EHCI/xHCI (OHCI off) verified | Confirmed `BOOTIA32.EFI` + `efi_uga` mixed-mode UEFI boot; VirtualBox EFI has no `OhciDxe` USB 1.1 driver |
| **ARM64 QEMU `virt`** (`qa-pi45`, `qa-zero2w`) | Pi 4/5 Setup & Zero 2 W System 7.5.5 | Reaches Setup (`pi45`) & System 7.5.5 Finder (`zero2w`) in software QA | Validates rootfs, `rpi-profile.json`, and 68k guest path only; does not test Pi firmware, HDMI/DSI/GPIO wiring, touch, Wi-Fi, or physical speed |

---

## Platform & Mac Runtime Selection Decision Tree

```mermaid
flowchart TD
    Start["Choose Target Computer"] --> Arch{"Which hardware platform?"}

    Arch -->|"x86-64 PC or Intel Mac"| PC["x86-64 Hybrid GPT Layout (UEFI / BIOS)"]
    Arch -->|"Raspberry Pi 4, 5, 400, CM4, CM5"| Pi45["Pi 4/5 GPT Layout (EEPROM >= 2020-09-03 for Pi 4)"]
    Arch -->|"Raspberry Pi Zero 2 W (512 MB)"| Zero["Zero 2 W 4-Partition MBR Layout (A/B tryboot)"]
    Arch -->|"Planet Computers Gemini PDA"| Gem["Gemini /retroboot Tree on Gemian p29"]

    PC --> PCRun["All 4 Runtimes Available"]
    PCRun --> OS9PC["PowerPC Classic (Mac OS 8.5 - 9.2.2)"]
    PCRun --> OSXPC["PowerPC Mac OS X (G5 970FX Recommended for Tiger, or G4)"]
    PCRun --> Q800PC["68040 Quadra 800 (System 7.5.5 - 8.1)"]
    PCRun --> PipPC["Apple / Bandai Pippin (Taos, 13 MB RAM)"]

    OS9PC --> GLCheck{"Host GPU has hardware EGL render node?"}
    OSXPC --> GLCheck
    GLCheck -->|"Yes"| ATI["ATI Radeon 9800 (G5 GL 3.3 Core) or R100 (G4 GLES 3.0)"]
    GLCheck -->|"No"| VGA["Standard VGA (qemu_vga.ndrv / host-resize)"]

    Pi45 --> PiRun["3 Runtimes Available (68040, PowerPC Classic, Pippin)"]
    Gem --> GemRun["3 Runtimes Available (68040, PowerPC Classic, Pippin)"]
    Zero --> ZeroRun["68040 Quadra 800 Only (64 MB default / 128 MB max RAM)"]
```

---

[Table of Contents](README.md) · [Next →](02-architecture-how-it-works.md)
