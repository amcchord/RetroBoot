# RetroBoot

RetroBoot turns a spare PC, Intel Mac, Raspberry Pi, or Planet Computers Gemini PDA into a dedicated classic Mac or **Apple / Bandai Pippin** console for kids, families, and retro enthusiasts—no collector hardware required. Power on, hear a genuine classic Mac startup chime, and the selected Mac or Pippin Game Chooser takes over the screen. Press **Ctrl+Alt+Delete** on a PC keyboard (or **Home** / **Select+Start** on a game controller) at any time to open the local **RetroBoot** panel, or manage everything from a phone or browser on your local network.

[User Manual](docs/manual/README.md) · [Download RetroBoot 6.0.2](https://mcchord.net/retroboot-downloads/#devices) · [Install](docs/guide/installing.md) · [Apple Pippin](docs/manual/13-apple-bandai-pippin.md) · [Families & kids](docs/guide/families-and-kids.md) · [Upgrade to 6.0.2](docs/guide/upgrading.md) · [Mac disk library](docs/guide/disk-library.md) · [Web management](docs/guide/web-management.md) · [How it works](docs/dev/how-it-works.md)

![A cold boot in Proxmox shows the RetroBoot checkerboard, Mac OS 9 startup and Finder](docs/images/retroboot-proxmox-boot.gif)

*RetroBoot cold-booting straight to the Mac OS 9 Finder in Proxmox. Playback is shortened.*

## Related project: ClassicMac

RetroBoot is a sister project to **[ClassicMac](https://github.com/amcchord/ClassicMac)**—the two are very similar and share much of the same custom QEMU classic Mac emulation stack, guest drivers, Apple Platinum UI, and ready-to-run Mac OS image library.

- **Choose RetroBoot** if you want to turn a **spare PC, Intel Mac, Raspberry Pi, or Planet Computers Gemini PDA** into a dedicated, boot-straight-to-Mac-OS appliance with a startup chime and no host desktop—ideal for kids, families, or a standalone retro machine with gamepad support, plug-and-play USB drives, and phone/browser management over your local network.
- **Choose ClassicMac** if you want to run classic Mac OS in a window on your everyday **Apple Silicon Mac, Windows 11 PC, or Linux desktop** (or **iPad** via the beta) alongside modern apps without dedicating a machine, keep portable `.classic` machine files, or try experimental **Copland** on macOS.

## 3-step quick start

1. **Download:** Pick the image for your PC, Intel Mac, or Raspberry Pi on the [downloads portal](https://mcchord.net/retroboot-downloads/#devices) (or add `https://mcchord.net/retroboot-downloads/rpi-imager.json` in **Raspberry Pi Imager**).
2. **Flash to USB or SD:** Write it with **balenaEtcher**, **Raspberry Pi Imager**, **Fedora Media Writer**, or **Rufus** in **DD Image** mode.
3. **Boot & pick a Mac:** Choose **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7** (126 unique titles across 8 tabs in a 4-row Launcher with a focused 13-app `Applications` tab, pre-personalized color *The Oregon Trail* v1.2, clean ACTION Menus™ with corner menus removed, ACTION GoMac Battery Monitor & 2-second bar delay, and on-demand Virtual CDs with 0 mounted at boot—featuring Kid Pix Studio Deluxe & Logical Journey of the Zoombinis) or **Mac OS 9.2.2 (Classic Clean desktop)**—or expand **Browse all 24 Library Macs** (from Compact 68k System 1.1 and 68k **Mac OS 8.1 Mega Deluxe v1** up to Power Mac G5 Mac OS X 10.4 Tiger).

## What's in RetroBoot 6.0.2

RetroBoot 6.0.2 upgrades the look, out-of-box setup, emulator runtimes (`linux-ppc-r26`, `linux-m68k-r11`), and built-in Mac library across every platform (including the `71`-key settings schema with `4` hidden Developer Tools keys):

- **Diagnostics GPU telemetry, VirtualBox SVGA3D, Jaguar Finder fix & Developer Tools (`6.0.2`).** Enumerates multi-GPU adapters, VRAM, and hardware 3D support cleanly ([#19](https://github.com/amcchord/RetroBoot/issues/19)), adds VirtualBox `VMSVGA` + SVGA3D acceleration and `VBoxSVGA`/`VBoxVGA` guidance ([#20](https://github.com/amcchord/RetroBoot/issues/20)), fixes tiny Mac OS X 10.2 Jaguar Finder windows ([#17](https://github.com/amcchord/RetroBoot/issues/17)), adds hidden `#/developer` key-only SSH & custom QEMU arguments ([#22](https://github.com/amcchord/RetroBoot/issues/22)), and refines all 72 UI icon slots with Mac OS 9 and Iconfactory Copland artwork.
- **Authentic Apple Platinum everywhere.** Embeds the Apple Platinum theme across preboot startup artwork, local `Ctrl+Alt+Delete` panels, and Web Management, alongside streamlined OOBE defaults (one-click New Blank Disk and family-safe RAM sizing).
- **24-Mac Library covering Systems 1 through 9 (`linux-m68k-r11`, `linux-ppc-r26`).** Expands the built-in catalog from 14 to 24 editions—adding Compact 68k System 1.1 (`mac512k`/`mac128k`, with 64K ROM PWM motor-speed emulation fixing Sad Mac `0F0004`), System 3.2, System 5.0, System 6.0.3, System 6.0.8, and System 7.1, plus Old World PowerPC System 7.5.5, Mac OS 7.6.1, Mac OS 8.1, and Mac OS 8.6 (fixing `pmac7500` error type 41 via GrandCentral SWIM3 emulation), paired with guided copyright ROM downloads for Compact 68k, Quadra 800, Power Mac 7500, and Power Mac G5.
- **Mac OS X 10.2 Jaguar shuts down and restarts cleanly (`5.2.2`).** RetroBoot's **Shut Down**, **Restart** and **Restart to Update** with **Mac OS X 10.2.8 Jaguar · Period Edition** running no longer stop with *"Mac OS X's Shut Down controls could not be verified"* (Jaguar ships with Full Keyboard Access off, so the Control-F2 shortcut RetroBoot used to open the Apple menu did nothing). RetroBoot now presses the keyboard's power key, waits for Jaguar's own **Restart / Sleep / Cancel / Shut Down** alert, checks it against a measured reference and chooses **Shut Down**. The computer's power button brings up the same alert for you to answer. See [Chapter 5](docs/manual/05-everyday-use-and-peripherals.md#clean-shut-down-restart-power-button--screensaver-wake). Updating a `5.2.1` computer whose startup Mac is Jaguar? Install with Mac OS stopped ([Upgrade guide](docs/guide/upgrading.md#updating-from-521-or-earlier-with-mac-os-x-102-jaguar)).
- **Fixes from 5.2.1.** Panel text from older Mac OS fonts ([#8](https://github.com/amcchord/RetroBoot/issues/8)), pixel sizes and `512 × 384` for 68k Macs ([#10](https://github.com/amcchord/RetroBoot/issues/10)), Display & Sound **Apply** and **Close** ([#11](https://github.com/amcchord/RetroBoot/issues/11)), recovery keys without Control-Alt ([#12](https://github.com/amcchord/RetroBoot/issues/12)), numbered-button controllers and Pippin AppleJack buttons ([#14](https://github.com/amcchord/RetroBoot/issues/14)), Jaguar's cursor with absolute pointers ([#15](https://github.com/amcchord/RetroBoot/issues/15)) and Mac OS 8.1 (v3) with Apple's Control Strip ([#9](https://github.com/amcchord/RetroBoot/issues/9)) are listed in the manual's [What's New in RetroBoot 5.2.1](docs/manual/README.md#whats-new-in-retroboot-521).

## What's in RetroBoot 5.2.0

- **Live CPU Speed Limit (`5.2.0`).** Adds a **Speed Limit** window in the **Ctrl+Alt+Delete** panel and **CPU speed limit** (`machine.cpu_limit`: **Full speed**, `75%`, `50%`, `25%`, `10%`) on Web **Machine & Startup**, enforced via systemd cgroup v2 `CPUQuota` (`20 ms` period, scaled by G5 vCPUs) after startup finishes so booting stays at full speed while reducing laptop heat, fan noise, and battery drain.
- **68k `640×480` & low-RAM VM startup fixes (`5.2.0`).** Fixes `nubus-qfb` leaving `640×480` Quadra 800 / Mac OS 8.1 guests on QEMU's placeholder `DisplaySurface` (`linux-m68k-r9`), scales TCG `tb-size` (`128 MB` / `256 MB`) and `64 MB` default Quadra RAM for `<= 1 GB` / `<= 2 GB` hosts and VMs, and makes `retroboot-bootmark.service` tolerate missing `/dev/ttyS0` UARTs.
- **Hardware-accelerated ATI Radeon 9800 & 7000 3D on Power Mac G5 (`5.1.0`).** Adds X11-free `libopengl0` Desktop OpenGL 3.3 Core acceleration for ATI Radeon 9800 (`ati-radeon9800`) and EGL/GLES 3.0 hardware acceleration for ATI Radeon 7000 (`ati-radeon7000`) in Mac OS X 10.4 Tiger, defaults `display.g5_gl_mode` to `on` (**Full GL**), preserves EDID 1.3 digital flat-panel modes including `1280×800`, and adds 16bpp color-buffer hardware GL offload on Radeon 9800.
- **Switch to Apple / Bandai Pippin anytime (`4.0.1`).** **Apple / Bandai Pippin** now appears directly inside both local panel **Download a Mac** and Web **`#/storage` → Import from Catalog** (with **Set Up Pippin…** / **Use at Startup** / **Open Pippin Library**), fixes Direct Boot switching from an already-running Mac (such as Mac OS 9.2.2), enforces Pi Zero 2 W Pippin API capability gating, and credits **Howard Spoelstra (`@cat7`)** for Power Mac G5 QEMU/OpenBIOS work.
- **Apple / Bandai Pippin console mode (`4.0.0`).** Adds full Pippin emulation (`-M pippin`, Taos 640×480/512 NTSC/PAL/VGA, PowerPC 603, 13 MB RAM, Save Flash/NVRAM/PRAM) on PCs, Raspberry Pi 4/5, and Gemini PDA—complete with a 6-step setup wizard, copyright-confirmed Archive.org Kinka 1.3 ROM download or USB import, searchable Redump/non-Redump Archive.org game catalog with streaming ZIP/BIN+CUE-to-ISO extraction, controller-navigable **Pippin Game Chooser** vs Direct Boot, in-game **Home / Select+Start / Ctrl+Alt+Del** overlay, and Web `#/storage` Pippin Game Library. See [Chapter 13](docs/manual/13-apple-bandai-pippin.md).
- **Power Mac G5 (`PowerMac7,3`) & ATI Radeon 9800 3D (`4.0.0`).** Adds an isolated `qemu-g5` (`qemu-system-ppc64`, PowerPC 970FX, 1–16 CPUs, up to 16 GB RAM, `VGA.host-resize=on`) runtime on `x86_64` PCs built on **Howard Spoelstra (`@cat7`)**'s [`cat7/qemu`](https://github.com/cat7/qemu/tree/G5-openbios) and [`cat7/openbios`](https://github.com/cat7/openbios/tree/G5-openbios) `G5-openbios` work with RetroBoot's headless Linux EGL OpenGL 3.3 Core backend—recommending **Power Mac G5 + ATI Radeon 9800** (**Full GL**, `on`/`fast`/`off`) for **Mac OS X 10.4 Tiger**, with a guided Copyright & 128 KB Mac FCode ROM download or USB import walkthrough (**10.3.9 Panther Period Edition** runs on **Power Mac G4**).
- **Unified 4.0 OOBE & hardware cursor compositing (`4.0.0`).** Unifies first-boot onboarding (`OobeWelcome` → `TimeZone` → `Set Up Mac or Pippin`), adds direct guest hardware cursor compositing (`rb_cursor_compose`) in `rb-presenter`, and integrates **Pi Zero 2 W Finder idle & mouse responsiveness fixes** (`RetroBoot Idle 1.1` Launcher tuning, active relative pointer refresh, narrowed cursor damage, incremental panel repaints, and Quadra framebuffer dirty-page race fix).
- **Bluetooth & USB game controllers with AppleJack & panel navigation (`4.0.0`).** Pairs Xbox, PlayStation, Switch Pro, and 8BitDo controllers via BlueZ `UserspaceHID` (`ClassicBondedOnly=false`) and USB `evdev`, supporting `Arrow keys`, `WASD`, and **Apple Pippin AppleJack** 18-bit + dual-stick trackball modes, custom Web `#/display` button remapping, and full controller navigation of RetroBoot menus.
- **32-bit UEFI (`BOOTIA32.EFI` + `efi_uga`) & VirtualBox documentation (`3.5.1`).** Supports 64-bit (`BOOTX64.EFI`) and 32-bit (`BOOTIA32.EFI` + `efi_uga`) UEFI Macs and PCs alongside legacy BIOS and VirtualBox EHCI/xHCI/SATA/ISO installs.
- **Pi Zero 2 W USB mouse fix, RPi OOBE & Pi Zero 2 W OTA updates (`3.5.0`).** Native host-mode USB on Zero 2 W, 4-partition MBR `tryboot` OTA updates, public unauthenticated `feed.json`, and 68k `rbplatinum` v8 icons.
- **Seamless CUPS printing, auto time zone & ALSA `softvol` (`3.3.0`–`3.4.2`).** Print-to-PDF (`RetroBoot Share/Printed PDFs/`) or CUPS printers (with default-off `Enable Mac printing` toggle and auto-configured Mac OS 9 `RetroBoot Printer`), HTTPS time zone detection with live MB/s + ETA transfer meters, Clean Update, and ALSA `softvol` over shared `dmix`.
- **Simple first-boot choice & all 24 ready-to-run Macs built in.** Start straight into **Mac OS 9.2.2 Mega Deluxe v7** (126 unique titles across 8 tabs in a 4-row Launcher, Color *The Oregon Trail* v1.2, clean ACTION Menus™, GoMac Battery Monitor, 7 on-demand Virtual CDs) or **Mac OS 9.2.2 (Classic Clean desktop)**, browse all 24 Macs from System 1.1 through **Mac OS 8.1 Mega Deluxe v1** and Mac OS 8.6 up to Mac OS X Tiger, or add custom HTTPS image servers.
- **Genuine classic Mac startup chimes, USB drives & Web Files previews.** Play model-matched chimes, plug FAT32/exFAT/HFS+ USB flash drives into `RetroBoot Share/USB Drives/`, preview `PICT`/PDF/images in browser, and download `.zip` folders.
- **Safety checkpoints, BitLocker warnings & privacy masking.** Automatic **Fresh Install** XFS reflink checkpoints, pre-repair snapshots, `Windows (encrypted)` drive detection, and automatic `PAIRING CODE HIDDEN` masking on Remote Screen.
- **A/B Software Updates & Raspberry Pi Imager JSON.** x86-64 PCs, Raspberry Pi 4/5, and Raspberry Pi Zero 2 W update live via signed A/B slots (`https://mcchord.net/retroboot-downloads/feed.json`) or offline `.rbu` bundles alongside [Release `v6.0.2`](https://github.com/amcchord/RetroBoot/releases/tag/v6.0.2).

## Choose your hardware

| Hardware | Install media | Mac & Console runtimes |
| --- | --- | --- |
| **x86-64 PC or Intel Mac** | Hybrid USB/DVD ISO or **Universal Raw USB Image** (`.img.xz`). 64-bit & 32-bit UEFI + legacy BIOS. | Classic PowerPC, Quadra 800, **Power Mac G5 / G4 OS X**, & **Apple Pippin** |
| **Raspberry Pi 4, Pi 5 & Pi 400** | Ready-to-flash `.img.xz` via [Pi Imager JSON](https://mcchord.net/retroboot-downloads/rpi-imager.json) or direct download | Classic PowerPC, Quadra 800, & **Apple Pippin** |
| **Raspberry Pi Zero 2 W** | Dedicated microSD image preloaded with System 7.5.5 & Mac OS 8.1 (USB OTG hub required) | 68040 Macs |
| **Planet Computers Gemini PDA** | Installer bundle run from Gemian | Classic PowerPC, Quadra 800, & **Apple Pippin** |

Consult the [installation guide](docs/guide/installing.md) and [verify checksums (`SHA256SUMS`)](https://github.com/amcchord/RetroBoot/releases/tag/v6.0.2) before flashing or erasing a disk. [Open RetroBoot downloads](https://mcchord.net/retroboot-downloads/#devices)

## Screenshots

| Unified 4.0 OOBE (Mac vs Pippin) | G5 Tiger + Radeon 9800 | Pippin Game Chooser | Mega Deluxe v7 Finder | Web Storage (Pippin + Macs) |
| --- | --- | --- | --- | --- |
| [<img src="docs/images/manual/oobe-choose-system.png" width="160" alt="RetroBoot 4.0 Set Up Mac or Pippin OOBE screen">](docs/manual/04-first-start-and-mac-library.md) | [<img src="docs/images/manual/oobe-g5-tiger.png" width="160" alt="Power Mac G5 hardware and ATI Radeon 9800 selector for Mac OS X 10.4 Tiger">](docs/manual/06-display-and-3d-graphics.md) | [<img src="docs/images/manual/pippin-game-chooser.png" width="160" alt="Controller-navigable Apple Pippin Game Chooser">](docs/manual/13-apple-bandai-pippin.md) | [<img src="docs/images/manual/finder-mega-deluxe-v7.png" width="160" alt="Mac OS 9.2.2 Mega Deluxe v7 Finder with focused 4-row 8-tab Launcher and clean ACTION Menus">](docs/manual/04-first-start-and-mac-library.md) | [<img src="docs/images/manual/web-storage.png" width="160" alt="Web Storage and Media page with Machines, Checkpoints, and Apple Pippin Game Library">](docs/manual/09-web-management-and-remote-screen.md) |

*Boot GIF and Mega Deluxe v7 Finder captured live on Proxmox; 4.0 OOBE, Pippin Game Chooser, and Web UI screens rendered/captured in RetroBoot 6.0.2's Platinum theme.*

## Under the hood

The Debian 13 host handles your hardware quietly behind the scenes—Linux stays hidden during normal boot, setup, and recovery. Four isolated QEMU runtimes (`qemu` for Power Mac G4 & `-M pippin`, `qemu-osx` for G4 OS X, `qemu-m68k` for Quadra 800, and `qemu-g5` `qemu-system-ppc64` for Power Mac G5) run the guest while RetroBoot's presenter draws the checkerboard, integer-scaled guest display with hardware cursor compositing, startup chimes, USB/Bluetooth gamepads, and Platinum recovery panel. The local panel and paired web app share the same `hostd` service for settings, checkpoints, Print-to-PDF, USB sharing, ROM/Pippin catalogs, and lifecycle control. System updates swap A/B slots while preserving your Macs, Pippin games, and settings on `RBDATA`. [Architecture and boot sequence](docs/dev/how-it-works.md)

## Documentation

| Guide | Covers |
| --- | --- |
| [User Manual](docs/manual/README.md) | Complete 13-chapter RetroBoot 6.0.2 manual, 4-engine architecture, Power Mac G5, Apple Pippin, printing, Web UI, and full `71`-key settings reference |
| [Apple / Bandai Pippin](docs/manual/13-apple-bandai-pippin.md) | 6-step Pippin wizard, Kinka 1.3 ROM, Archive.org Redump/non-Redump library, AppleJack + trackball mapping & Game Chooser |
| [Install](docs/guide/installing.md) | PC, Raspberry Pi, Universal USB/SD, BitLocker & flashing safety |
| [Families & kids](docs/guide/families-and-kids.md) | Mega Deluxe (Kid Pix, Zoombinis), Print-to-PDF, gamepads & Fresh Install checkpoints |
| [Upgrade to 6.0.2](docs/guide/upgrading.md) | A/B Software Updates (PC, Pi 4/5 & Zero 2 W) and Gemini upgrades |
| [Mac disk library](docs/guide/disk-library.md) | All 24 included Mac systems and Power Mac G5 / Pippin options |
| [Image servers](docs/guide/image-servers.md) | Custom HTTPS catalogs and packaging `retroboot-thin-1` disk archives |
| [Web management](docs/guide/web-management.md) | Browser pairing, Overview, Files (PICT/ZIP/Move), Pippin library & remote Screen audio |
| [Developer & hardware docs](docs/dev/README.md) | Architecture, builds, bring-up checklists and verification |
| [Appliance notices](image/NOTICES.md) | Third-party packages and firmware |

The repository publishes source and component tests. Guest software, ROMs, normalized startup chimes (`RB_CHIMES_DIR`), extracted artwork, and guest disk images remain external. Existing component licenses are documented with the code. A repository-wide license is pending.

## Credits & Acknowledgements

- **Howard Spoelstra (`@cat7` / `Cat_7`)** — Special thanks to Howard Spoelstra for authoring and maintaining the [`cat7/qemu` (`G5-openbios`)](https://github.com/cat7/qemu/tree/G5-openbios) and [`cat7/openbios` (`G5-openbios`)](https://github.com/cat7/openbios/tree/G5-openbios) forks that bring 64-bit **Power Mac G5 (`PowerMac7,3`)** and **ATI Radeon 9800 (`ati-radeon9800`)** emulation with free OpenBIOS firmware to QEMU, making RetroBoot's Power Mac G5 support for Mac OS X 10.4 Tiger possible (with additional PPC970 decrementer and BQL improvements in that branch by Blake Garner `@trodemaster`).
- **Upstream Emulation & Retro-Computing Contributors** — Upstream QEMU and OpenBIOS maintainers and contributors, Mark Cave-Ayland (Quadra 800, mac99/PMU, and Screamer audio), SolraBizna (`nubus-qfb`), and Elliot Nunn (`classicvirtio`).
