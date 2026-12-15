# RetroBoot

RetroBoot turns a spare PC, Intel Mac, Raspberry Pi, or Planet Computers Gemini PDA into a dedicated classic Mac, **Apple / Bandai Pippin**, or **Windows 3.11 / 95 / 98 PC** appliance for kids, families, and retro enthusiasts—no collector hardware required. Power on, hear a genuine classic Mac startup chime or see the RetroBoot BIOS POST screen, and the selected Mac OS desktop, Pippin Game Chooser, or Windows desktop takes over the screen. Press **Ctrl+Alt+Delete** on a PC keyboard (or **Home** / **Select+Start** on a game controller) at any time to open the local **RetroBoot** panel (automatically styled in **Apple Platinum** or **Windows 98**), or manage everything from a phone or browser on your local network.

[User Manual](docs/manual/README.md) · [Download RetroBoot 7.2.3](https://mcchord.net/retroboot-downloads/#devices) · [Install](docs/guide/installing.md) · [Windows 3.11/95/98](docs/manual/14-windows-311-95-98.md) · [Apple Pippin](docs/manual/13-apple-bandai-pippin.md) · [Families & kids](docs/guide/families-and-kids.md) · [Upgrade to 7.2.3](docs/guide/upgrading.md) · [Disk library](docs/guide/disk-library.md) · [Web management](docs/guide/web-management.md) · [How it works](docs/dev/how-it-works.md)

![A cold boot in Proxmox shows the RetroBoot checkerboard, Mac OS 9 startup and Finder](docs/images/retroboot-proxmox-boot.gif)

*RetroBoot cold-booting straight to the Mac OS 9 Finder in Proxmox. Playback is shortened.*

## Related project: ClassicMac

RetroBoot is a sister project to **[ClassicMac](https://github.com/amcchord/ClassicMac)**—the two are very similar and share much of the same custom QEMU classic Mac emulation stack, guest drivers, Apple Platinum UI, and ready-to-run Mac OS image library.

- **Choose RetroBoot** if you want to turn a **spare PC, Intel Mac, Raspberry Pi, or Planet Computers Gemini PDA** into a dedicated, boot-straight-to-Mac-OS appliance with a startup chime and no host desktop—ideal for kids, families, or a standalone retro machine with gamepad support, plug-and-play USB drives, and phone/browser management over your local network.
- **Choose ClassicMac** if you want to run classic Mac OS in a window on your everyday **Apple Silicon Mac, Windows 11 PC, or Linux desktop** (or **iPad** via the beta) alongside modern apps without dedicating a machine, keep portable `.classic` machine files, or try experimental **Copland** on macOS.

## 3-step quick start

1. **Download:** Pick the image for your PC, Intel Mac, or Raspberry Pi on the [downloads portal](https://mcchord.net/retroboot-downloads/#devices) (or add `https://mcchord.net/retroboot-downloads/rpi-imager.json` in **Raspberry Pi Imager**).
2. **Flash to USB or SD:** Write it with **balenaEtcher**, **Raspberry Pi Imager**, **Fedora Media Writer**, or **Rufus** in **DD Image** mode.
3. **Boot & pick a system:** Choose **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7** (126 unique titles across 8 tabs in a 4-row Launcher with a focused 13-app `Applications` tab, pre-personalized color *The Oregon Trail* v1.2, clean ACTION Menus™ with corner menus removed, ACTION GoMac Battery Monitor & 2-second bar delay, and on-demand Virtual CDs with 0 mounted at boot—featuring Kid Pix Studio Deluxe & Logical Journey of the Zoombinis), **Mac OS 9.2.2 (Classic Clean desktop)**, **Windows 3.11 / 95 / 98 SE** ([Chapter 14](docs/manual/14-windows-311-95-98.md)), or browse the **OS-grouped Mac & Windows library** (*Mac OS 9*, *Mac OS 8*, *System 7*, *System 6*, *Early Macs (System 1–5)*, *Mac OS X*, *Windows 98*, *Windows 95*, *Windows 3.11*, plus *Apple / Bandai Pippin*).

## Changes in RetroBoot 7.2.3

[Release notes and checksums](https://github.com/amcchord/RetroBoot/releases/tag/v7.2.3) · [Upgrade guide](docs/guide/upgrading.md) · [Test results and known issues](docs/dev/7.2.3-testing.md)

- **Classic Mac OS** keeps keyboard releases during busy startup periods. Power Macs wait for Startup Items and check the shutdown dialog before answering it. A menu left open in Finder no longer blocks the queued Power key.
- **Compact Macs and Power Mac 7500** use more consistent startup timing under load. System 1.1 ejects its floppy disks before exit so Finder can finish writing changes.
- **Mac OS X** detects the G4 startup disk after an IDE reset and verifies the native shutdown question. Tiger on the G5 uses the built-in USB controller for keyboard and pointer input.
- **Web management** removes stray text from the Mac desktop.

## Changes in RetroBoot 7.2.2

[GitHub release and checksums](https://github.com/amcchord/RetroBoot/releases/tag/v7.2.2). Check the version on the downloads portal before choosing an installer or update.

- **Windows 95 and 98** restart after shutting down. Large monitors can still use their full resolution. RetroBoot chooses a smaller Windows desktop when the display driver cannot handle the requested size.
- **Remote Screen** discards clicks from a previous resolution and queued audio from before a mute or disconnect. **Mount as CD** inserts the uploaded disc in the running guest.
- **New Power Mac 7500 downloads** of Mac OS 7.6.1 and 8.1 get a disk check before first start where HFS tools are available. System 7.5.5 v2 for the same Mac fixes a recurring Energy Saver reminder. Existing machines keep their disks and settings.
- **Mac shutdown** finds the Special menu on Quadra systems running Mac OS 8.1 and recognizes Panther’s Shut Down button as it pulses.

## Windows Deluxe downloads

- **Windows 95 Deluxe v3** includes **Encarta 97**. **Windows 98 SE Deluxe v5** includes **Encarta 98**. Double-click Encarta on the desktop to read articles, play media or use MindMaze offline. [Using Encarta](docs/manual/14-windows-311-95-98.md#using-encarta).
- **LEGO Island** on Windows 98 SE Deluxe v5 includes the sound fix. Open **Games → 3dfx 3D Games → LEGO Island**. If sound skips on an older disk, [install the sound update in Windows](docs/manual/14-windows-311-95-98.md#lego-island-sound).

These are new disk downloads. A RetroBoot update keeps installed disks and saved games.

## Changes in RetroBoot 7.2.0

- **Mac OS 9 idle power.** New downloads of Deluxe v11, SuperDeluxe v8 and Mega Deluxe v7 on computers with batteries start with After Dark off. A normal update preserves existing disks. [Change an installed Mac’s screen saver](docs/manual/05-everyday-use-and-peripherals.md#after-dark-and-battery-use).
- **Display and input.** With Standard graphics, Macs using the direct framebuffer check a still desktop less often. A key, click or pointer movement restores the active refresh rate. G4 Macs with the Cuda controller skip redundant wakeups when other interrupts are already arriving.
- **Radeon graphics.** On Mac OS 9 the emulated Radeon now preserves recently drawn textures that could appear black or stale. [How the fix works](docs/manual/06-display-and-3d-graphics.md#mac-os-9-rendered-textures).

The idle and graphics changes were informed by [Ptolemy](https://github.com/dadanobel/ptolemy/tree/5ea4546e0e30402347d1285cb80b48ad757b9242). [Review the options and test results](docs/dev/mac-os-9-performance.md). Physical battery life remains unmeasured.

## Changes in RetroBoot 7.1.3

Windows 98 SE could stop responding after a period of inactivity. RetroBoot now hides the guest’s unsupported Stand by option. Shut Down, Restart, battery status and monitor power settings remain available. The fix applies to existing Windows 98 disks.

**Windows 3.11 Deluxe v2** fixes pause and resume in SkiFree and starts Prince of Persia with EGA graphics and AdLib sound. Install it separately from **Download a System**. See [Windows games](docs/manual/14-windows-311-95-98.md) for the DOS power setting.

**Raspberry Pi** guests start with HDMI unplugged. You can listen in the paired browser’s **Screen** view. Updates also use less memory when writing Pi boot files.

## Changes in RetroBoot 7.1.2

- **ThinkPad TrackPoint** and other pointing sticks keep their acceleration when Legacy mouse tracking is on. Mouse DPI still applies to a separate mouse.
- **Raspberry Pi Zero 2 W** recognizes its single HDMI audio port. Connect a display that advertises audio support and choose **Automatic** in Sound.
- **Browser sound** stays connected on silent desktops. Start a game or play a sound after a long pause without reconnecting.
- **Remote Screen** shows the guest and Recovery when RetroBoot starts without a monitor. Pair a browser before disconnecting the display.
- **Guest shutdown** closes the control connection before the next machine starts.

## Changes in RetroBoot 7.1.1

- **Windows 95** uses the PCI slots expected by the Base and Deluxe disks. New v2 downloads use Windows Logon and can change desktop resolution while running. Updating RetroBoot leaves existing disks in place.
- **Windows 98** plays AudioPCI sound at the intended sample rate. Deluxe v4 adds game audio fixes for LEGO Island, Quake II Test and Need for Speed II SE, plus eight Entertainment Pack shortcuts.
- The earlier **Windows 95 Deluxe v2** and **Windows 98 SE Deluxe v4** disks include **Start → Programs → Install Encarta** for a separate CD.
- **Windows 3.11 and 95** now have AdLib FM music alongside Sound Blaster 16 effects. Muting the host keeps the guest sound devices connected. The pointer follows changes between relative and absolute input. Display settings report the current game or desktop resolution.
- **Mac and PC display** scaling uses less CPU when enlarging whole pixels. Fit mode maps clicks to the pixels on screen, including at the edges.
- **Remote Screen** streams guest audio directly to paired browsers. The player shows whether sound started and offers a retry if it failed.
- **Control Panel and browser** use matching Windows dialog lettering, focus indicators and button sizes. The browser Start menu supports arrow keys and Escape.

[Windows setup and games](docs/manual/14-windows-311-95-98.md) · [Upgrade instructions](docs/guide/upgrading.md)

## What's in RetroBoot 7.1.0

RetroBoot 7.1.0 upgrades all PowerPC Classic, Pippin, OS X G4, and Power Mac G5 emulators (`linux-ppc-r28`, `canonical-c18`, `linux-ppc64-g5-r4`), brings live optical disc hot-swap/eject, multi-disk storage, and SLIRP port forwarding (`76`-key settings schema), and adds WebProxy redirect-loop protection:

- **Live CD-ROM Hot-Swap & Eject (`7.1.0`, `media.cd` Live).** Always attaches an empty `cd0` drive at launch so `.iso`/`.toast` images and physical optical drives (`drive:<id>`) insert, swap, and eject **without rebooting** across Web **`#/storage`**, **`#/files`**, and the local **CD-ROM Drive** panel, with inline **Force Eject / Force Replace** when the guest OS locks the tray (`409 tray-locked`).
- **Additional Hard Drives & SLIRP Port Forwarding (`7.1.0`).** Attach up to **4 extra `.img`/`.dsk`/`.raw`/`.qcow2` drives** per machine on Power Mac G4/OS X, Quadra 800, Power Mac G5, and Windows PC (`#/storage` → **Additional Hard Drives** and `#/files` → **Attach as Extra Drive…**), forward up to `16` `TCP`/`UDP` ports (`network.port_forwards`, host `1024–65535` excluding `631`/`5353`/`8443` → guest `1–65535`) under **`#/network` → Advanced: Port Forwarding**, and guard `rbwebproxy` against `<noscript><meta http-equiv="refresh">` redirect traps.
- **ATI R100/R350 Fixes, Fast PPC FPU + ARM64 NEON, & Pippin Red Book CD-DA (`7.1.0`).** Fixes `>1,024` ATI R100/RV100 texture eviction, brings `@jm2` ATI texture-alpha & readback optimizations + fast FPU + ARM64 NEON SIMD (`5072/5072` `fpconf` bit parity, informed by `dadanobel/ptolemy`), adds G5 Radeon 9800 `RB3D_BLENDCNTL` discard gating & DXT1 1-bit transparent alpha preservation, and syncs ClassicMac 5.5.0 Pippin VBL/GrandCentral/AppleJack/Red Book CD-DA audio (`pippin-cdda-1`, `-rtc base=localtime`).
- **Windows 98 SE Live Resize, Plus! 98 & Out-of-the-Box Printing (`7.1.0`).** Updates `qemu-x86` (`linux-x86-r3`) and the Windows 98 images (`win-98-base-v2`, `win-98-deluxe-v3`) with live display resizing (`-device rb-display` `0x5310`..`0x531F` + `RBDISP9X.EXE` + `vmdisp9x` 19 modes tracking host **Pixel Size** without rebooting), authentic 23px Win98 push buttons & Property Sheet tabs in the local panel (`rbui`), zero-prompt silent `Windows Logon` with non-blocking `Z:` share auto-mount, full Microsoft Plus! 98 theme + decluttered 7-icon desktop, and default-enabled guest printing (`printer.enabled = true`, pre-configured `RetroBoot Print to PDF` at `10.0.2.2:9100`).

## What's in RetroBoot 7.0.1

RetroBoot 7.0.1 updates `qemu-x86` (`linux-x86-r2`) with full **3dfx Voodoo2** sky, mipmap, palette, blending, and W-buffer fixes for **Need for Speed II SE**, **Quake II**, and **LEGO Island**, building on RetroBoot 7.0.0's **Windows 3.11 for Workgroups**, **Windows 95 OSR2.5**, and **Windows 98 SE** PC emulation (`winpc` family) alongside Classic Macintosh, Mac OS X, and Apple / Bandai Pippin (`75`-key settings schema):

- **Windows 3.11, Windows 95 & Windows 98 SE (`7.0.x`, Base & Deluxe).** Boots quietly through `rb-presenter`'s **RetroBoot Modular BIOS v7.00PG** POST splash into SeaBIOS (`bios-256k.bin` with APM 1.2 + `acpi-rb-battery.aml`), verifies FAT16/FAT32 disks offline with `fsck.fat -a`, supports per-machine RAM selection (`machine.winpc_ram_mb`: `auto`, `16`–`512` MB; capped at `128` MB on Pi Zero 2 W for Windows 3.11 and Windows 95), and includes **New Blank Windows PC Disk** creation in `#/storage`.
- **8 Integrated Windows Drivers & 3dfx Voodoo2 3D (`7.0.1`).** Ships **3dfx Voodoo2** 3D acceleration (`display.winpc_3d`, `gl=on` EGL / `gl=off` software on Win95/Win98; `linux-x86-r2` fixes hardware EGL & software skybox/mipmap/W-buffer rendering), **ORiNOCO PCI Wi-Fi** (`11C1:AB20` via `/run/retroboot/airport.sock`), **`rb-battery`** host battery & AC passthrough (APM 1.2 + ACPI SSDT), loopback-only **SMB1 `Z:` drive** (`\\10.0.2.4\RETROBOOT` -> `/var/lib/retroboot/share/`), **Sound Blaster 16** / **Ensoniq ES1370** audio, `vmmouse`/`usb-tablet`, CUPS/PDF printing, Modern Web Helper proxy, and **Send `Ctrl+Alt+Delete` to Windows** (`POST /api/v1/guest/send-cad`).
- **Automatic Windows 98 & Apple Platinum Themes (`7.0.x`).** Automatically switches both the local `rb-presenter` panel (`RBUI_THEME_WIN98`) and Web UI (`html.win98` with `#008080` teal desktop, Start Menu, sunken tray, gradient title bars, original MIT-licensed Win98 pixel-art icons, and Windows-aware controls) whenever a Windows startup disk is active, while keeping Apple Platinum 100% intact for Mac and Pippin guests.

## What's in RetroBoot 6.2.0

RetroBoot 6.2.0 adds full x86 touchscreen and graphics tablet polish, 32-bit EFI ISO and VirtualBox mainline driver diagnostics, Old World PowerPC memory isolation, Raspberry Pi Wi-Fi tuning, and Planet Gemini PDA A/B Software Updates (`73`-key settings schema):

- **x86 Touchscreens & Graphics Tablets (`6.2.0`).** Reliable 50 ms tap click timing across Classic Mac OS and Mac OS X, **three-finger tap** to open the RetroBoot Control Panel on keyboardless tablets, full-screen indirect stylus mapping (Wacom, Huion, XP-Pen) across the active Mac display, live **Touchscreen orientation** (`input.touch_transform`), and bundled x86 touchscreen/tablet drivers (`libwacom-common`, Wacom, Goodix, Elan, Silead, Surface HID).
- **2006–2007 32-bit EFI Intel Macs, VirtualBox Mainline Drivers & Old World RAM (`6.2.0`).** Updates the PC `.iso` installer to a spec-compliant 36 MB FAT32 EFI System Partition with `BOOTIA32.EFI` and `BOOTX64.EFI` (flash the PC `.iso` on 2006–2007 32-bit EFI Intel Macs; Universal `.img.xz` keeps MBR `0x0c` for Pi 4 compatibility), surfaces built-in mainline VirtualBox integration (`vboxguest`, `vmwgfx`/`vboxvideo`) in **Diagnostics** (no `VBoxLinuxAdditions.run` needed; use **RetroBoot Share** / **Web Files**), and keeps Old World PowerPC (`64`/`128`/`256`/`512 MB`) and Compact 68k RAM settings isolated per machine.
- **Raspberry Pi Wi-Fi Tuning (`6.2.0`).** Disables Broadcom `brcmfmac` power saving (`iw`, NetworkManager `wifi.powersave=2`, `roamoff=1`), sets the Wi-Fi regulatory domain automatically from `WIFI_COUNTRY` or your system time zone (`zone1970.tab`), and enforces a 15-second scan cooldown on Pi Zero 2 W and Pi 4/5.
- **Planet Gemini PDA A/B Software Updates (`6.2.0`).** Adds `/retroboot` + `/retroboot-b` system slots, shared `/retroboot-data`, `/.retroboot-slots.env` atomic trial fallback, and signed `arm64` `.rbu` OTA updates (`gemini-install.sh --keep-data --activate` upgrades existing installs).

## What's in RetroBoot 6.1.0

RetroBoot 6.1.0 reorganizes the Mac library around operating systems, expands to **29 ready-to-run Macs** with Deluxe editions spanning System 3.2 through Mac OS 8.6, refines laptop trackpad usability, and updates Compact 68k and Old World PowerPC runtimes (`linux-m68k-r12`, `linux-ppc-r27`; `72`-key settings schema):

- **OS-grouped Mac browser & 29-Mac Library (`6.1.0`).** Browse Macs cleanly by OS era (**Mac OS 9**, **Mac OS 8**, **System 7**, **System 6**, **Early Macs (System 1–5)**, **Mac OS X**, plus **Apple / Bandai Pippin**) across First-Time Setup, local **Download a Mac**, Web **Import from Catalog**, and the online downloads portal—with 8 new/updated Classic & Deluxe images: **System 1.1 (`v2`, English MacWrite & MacPaint + games)**, **System 3.2 Deluxe**, **System 5.0 Deluxe**, **System 6.0.8 Deluxe**, **System 7.1 (`v2`, 40 MB HD)**, **System 7.1 Deluxe**, **Mac OS 7.5.5 Deluxe v4** (93 titles), and **Mac OS 8.6 Deluxe (Power Mac 7500)** (121 titles).
- **New Platinum Bluetooth icon (`rbplatinum 9`) & Laptop Trackpad support (`6.1.0`).** Adds a crisp royal-blue Apple Platinum Bluetooth icon across the local panel and Web UI, plus smooth accelerated trackpad cursor tracking, a live **Tap to click** toggle (`input.tap_to_click`), two-finger scrolling, two-finger right-click, disable-while-typing palm rejection, and seamless relative-pointer translation across all classic Macs.
- **Compact 68k & Power Mac 7500 fixes (`6.1.0`).** Adds shutdown controls for compact Macs and Old World PowerPC, System 6 Mouse Control Panel stability, accurate mouse tracking across Macintosh `128K`–`SE`, and a visible hardware cursor plus multisync resolutions (`640×480` through `1280×1024`) on Power Mac 7500 (including Mac OS 8.6).
- **Diagnostics GPU telemetry, VirtualBox SVGA3D, Jaguar Finder fix & Developer Tools (`6.0.2`).** Enumerates multi-GPU adapters, VRAM, and hardware 3D support cleanly, adds VirtualBox `VMSVGA` + SVGA3D acceleration and `VBoxSVGA`/`VBoxVGA` guidance, fixes tiny Mac OS X 10.2 Jaguar Finder windows, adds hidden `#/developer` key-only SSH & custom QEMU arguments, and refines all 72 UI icon slots with Mac OS 9 and Iconfactory Copland artwork.
- **Authentic Apple Platinum everywhere (`6.0.1`).** Embeds the Apple Platinum theme across preboot startup artwork, local `Ctrl+Alt+Delete` panels, and Web Management, alongside streamlined OOBE defaults (one-click New Blank Disk and family-safe RAM sizing) and guided copyright ROM downloads for Compact 68k, Quadra 800, Power Mac 7500, and Power Mac G5.
- **Mac OS X 10.2 Jaguar shuts down and restarts cleanly (`5.2.2`).** RetroBoot's **Shut Down**, **Restart** and **Restart to Update** with **Mac OS X 10.2.8 Jaguar · Period Edition** running press the keyboard's power key, wait for Jaguar's own **Restart / Sleep / Cancel / Shut Down** alert, check it against a measured reference and choose **Shut Down**. See [Chapter 5](docs/manual/05-everyday-use-and-peripherals.md#clean-shut-down-restart-power-button--screensaver-wake). Updating a `5.2.1` computer whose startup Mac is Jaguar? Install with Mac OS stopped ([Upgrade guide](docs/guide/upgrading.md#updating-from-521-or-earlier-with-mac-os-x-102-jaguar)).
- **Fixes from 5.2.1.** Panel text from older Mac OS fonts, pixel sizes and `512 × 384` for 68k Macs, Display & Sound **Apply** and **Close**, recovery keys without Control-Alt, numbered-button controllers and Pippin AppleJack buttons, Jaguar's cursor with absolute pointers, and Mac OS 8.1 (v3) with Apple's Control Strip are listed in the manual's [What's New in RetroBoot 5.2.1](docs/manual/README.md#whats-new-in-retroboot-521).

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
- **Simple first-boot choice & all 29 ready-to-run Macs built in.** Start straight into **Mac OS 9.2.2 Mega Deluxe v7** (126 unique titles across 8 tabs in a 4-row Launcher, Color *The Oregon Trail* v1.2, clean ACTION Menus™, GoMac Battery Monitor, 7 on-demand Virtual CDs) or **Mac OS 9.2.2 (Classic Clean desktop)**, browse all 29 OS-grouped Macs from System 1.1 (`v2`) through **Mac OS 8.1 Mega Deluxe v1**, **Mac OS 7.5.5 Deluxe v4**, and **Mac OS 8.6 Deluxe** up to Mac OS X Tiger, or add custom HTTPS image servers.
- **Genuine classic Mac startup chimes, USB drives & Web Files previews.** Play model-matched chimes, plug FAT32/exFAT/HFS+ USB flash drives into `RetroBoot Share/USB Drives/`, preview `PICT`/PDF/images in browser, and download `.zip` folders.
- **Safety checkpoints, BitLocker warnings & privacy masking.** Automatic **Fresh Install** XFS reflink checkpoints, pre-repair snapshots, `Windows (encrypted)` drive detection, and automatic `PAIRING CODE HIDDEN` masking on Remote Screen.
- **A/B Software Updates & Raspberry Pi Imager JSON.** x86-64 PCs, Raspberry Pi 4/5, Raspberry Pi Zero 2 W, and Planet Gemini PDA (6.2.0+ A/B layout) update live via signed A/B slots (`https://mcchord.net/retroboot-downloads/feed.json`) or offline `.rbu` bundles alongside [Release `v6.2.0`](https://github.com/amcchord/RetroBoot/releases/tag/v6.2.0).

## Choose your hardware

| Hardware | Install media | Mac, Console & PC runtimes |
| --- | --- | --- |
| **x86-64 PC or Intel Mac** | Hybrid USB/DVD ISO (`BOOTIA32.EFI` FAT32 ESP for 2006–2007 32-bit EFI Intel Macs) or **Universal Raw USB Image** (`.img.xz`, MBR for Pi 4 compatibility). 64-bit & 32-bit UEFI + legacy BIOS. | Classic PowerPC, Quadra 800, Compact 68k, Power Mac 7500, **Power Mac G5 / G4 OS X**, **Apple Pippin**, & **Windows 3.11 / 95 / 98** |
| **Raspberry Pi 4, Pi 5 & Pi 400** | Ready-to-flash `.img.xz` via [Pi Imager JSON](https://mcchord.net/retroboot-downloads/rpi-imager.json) or direct download | Classic PowerPC, Quadra 800, Compact 68k, Power Mac 7500, **Apple Pippin**, & **Windows 3.11 / 95 / 98** |
| **Raspberry Pi Zero 2 W** | Dedicated microSD image preloaded with System 7.5.5 & Mac OS 8.1 (USB OTG hub required) | 68040 Macs & **Windows 3.11 / 95** (max `128` MB RAM; **no Win98**) |
| **Planet Computers Gemini PDA** | Installer bundle run from Gemian (plus signed `.rbu` A/B OTA updates) | Classic PowerPC, Quadra 800, Compact 68k, Power Mac 7500, **Apple Pippin**, & **Windows 3.11 / 95 / 98** |

Consult the [installation guide](docs/guide/installing.md) and [verify checksums (`SHA256SUMS`)](https://github.com/amcchord/RetroBoot/releases/tag/v7.2.3) before flashing or erasing a disk. [Open RetroBoot downloads](https://mcchord.net/retroboot-downloads/#devices)

## Screenshots

| BIOS POST Boot (Windows PC) | Win98 Panel & Web UI | Win98 Deluxe (LEGO Island) | Mega Deluxe v7 Finder | Web Storage (Win98 & Mac Groups) |
| --- | --- | --- | --- | --- |
| [<img src="docs/images/manual/bios-post-100pct.png" width="160" alt="RetroBoot Modular BIOS v7.00PG POST screen">](docs/manual/14-windows-311-95-98.md) | [<img src="docs/images/manual/web-win98-overview.png" width="160" alt="RetroBoot Web UI Overview in Windows 98 theme">](docs/manual/14-windows-311-95-98.md) | [<img src="docs/images/manual/win98-deluxe-lego-island.png" width="160" alt="LEGO Island running in Windows 98 SE Deluxe">](docs/manual/14-windows-311-95-98.md) | [<img src="docs/images/manual/finder-mega-deluxe-v7.png" width="160" alt="Mac OS 9.2.2 Mega Deluxe v7 Finder with focused 4-row 8-tab Launcher and clean ACTION Menus">](docs/manual/04-first-start-and-mac-library.md) | [<img src="docs/images/manual/web-win98-storage.png" width="160" alt="Web Storage and Media page with Windows 98, 95, 3.11 and Mac groups">](docs/manual/09-web-management-and-remote-screen.md) |

*Boot GIF, Mega Deluxe v7 Finder, Windows 98 SE Deluxe (LEGO Island), and 3dfx EGL shots captured live on Proxmox; BIOS POST, Windows 98 local panel, and Platinum / Windows 98 Web UI screens rendered/captured in RetroBoot 7.0.1.*

## Under the hood

The Debian 13 host handles your hardware quietly behind the scenes—Linux stays hidden during normal boot, setup, and recovery. Five isolated QEMU runtimes (`qemu` for Power Mac G4 & `-M pippin`, `qemu-osx` for G4 OS X, `qemu-m68k` for Quadra 800, `qemu-g5` `qemu-system-ppc64` for Power Mac G5, and `qemu-x86` `qemu-system-i386` for Windows 3.11 / 95 / 98) run the guest while RetroBoot's presenter draws the checkerboard or BIOS POST splash, integer-scaled guest display with hardware cursor compositing, startup chimes, USB/Bluetooth gamepads, and Platinum / Windows 98 control panel. The local panel and paired web app share the same `hostd` service for settings, checkpoints, Print-to-PDF, USB sharing (`RetroBoot Share` / SMB1 `Z:`), ROM/Pippin/Windows catalogs, and lifecycle control. System updates swap A/B slots while preserving your Macs, Pippin games, Windows PCs, and settings on `RBDATA`. [Architecture and boot sequence](docs/dev/how-it-works.md)

## Documentation

| Guide | Covers |
| --- | --- |
| [User Manual](docs/manual/README.md) | Complete 14-chapter RetroBoot 7.2.3 manual, 5-engine architecture, Power Mac G5, Apple Pippin, Windows 3.11/95/98, printing, Web UI, and full `76`-key settings reference |
| [Windows 3.11, 95 & 98 PC Mode](docs/manual/14-windows-311-95-98.md) | `qemu-x86`, BIOS POST splash, 3dfx Voodoo2 3D, ORiNOCO `11C1:AB20` Wi-Fi, `rb-battery`, `Z:` SMB1 share, Pi Zero 2 W rules & Windows 98 UI |
| [Apple / Bandai Pippin](docs/manual/13-apple-bandai-pippin.md) | 6-step Pippin wizard, Kinka 1.3 ROM, Archive.org Redump/non-Redump library, AppleJack + trackball mapping & Game Chooser |
| [Install](docs/guide/installing.md) | PC, Raspberry Pi, Universal USB/SD, BitLocker & flashing safety |
| [Families & kids](docs/guide/families-and-kids.md) | Mega Deluxe (Kid Pix, Zoombinis), Print-to-PDF, gamepads & Fresh Install checkpoints |
| [Upgrade to 7.2.3](docs/guide/upgrading.md) | A/B Software Updates (PC, Pi 4/5, Zero 2 W & Gemini PDA) |
| [Mac & Windows disk library](docs/guide/disk-library.md) | All 29 OS-grouped Mac systems, Windows 3.11/95/98 editions, and Power Mac G5 / Pippin options |
| [Image servers](docs/guide/image-servers.md) | Custom HTTPS catalogs and packaging `retroboot-thin-1` disk archives |
| [Web management](docs/guide/web-management.md) | Browser pairing, Overview, Files (`PICT`/ZIP/Move & `Z:`), Win98/Platinum switching & remote Screen audio |
| [Architecture](docs/dev/how-it-works.md) and [source builds](docs/dev/source-builds.md) | Components, build instructions and tests |
| [Appliance notices](image/NOTICES.md) | Third-party packages and firmware |

The repository publishes source and component tests. Guest software, ROMs, normalized startup chimes (`RB_CHIMES_DIR`), extracted artwork, and guest disk images remain external. Existing component licenses are documented with the code. A repository-wide license is pending.

## Credits & Acknowledgements

- **Howard Spoelstra (`@cat7` / `Cat_7`)** — Special thanks to Howard Spoelstra for authoring and maintaining the [`cat7/qemu` (`G5-openbios`)](https://github.com/cat7/qemu/tree/G5-openbios) and [`cat7/openbios` (`G5-openbios`)](https://github.com/cat7/openbios/tree/G5-openbios) forks that bring 64-bit **Power Mac G5 (`PowerMac7,3`)** and **ATI Radeon 9800 (`ati-radeon9800`)** emulation with free OpenBIOS firmware to QEMU, making RetroBoot's Power Mac G5 support for Mac OS X 10.4 Tiger possible (with additional PPC970 decrementer and BQL improvements in that branch by Blake Garner `@trodemaster`).
- **Upstream Emulation & Retro-Computing Contributors** — Upstream QEMU and OpenBIOS maintainers and contributors, Mark Cave-Ayland (Quadra 800, mac99/PMU, and Screamer audio), SolraBizna (`nubus-qfb`), and Elliot Nunn (`classicvirtio`).
