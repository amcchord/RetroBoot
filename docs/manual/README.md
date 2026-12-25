# RetroBoot 7.7.4 User Manual

RetroBoot starts a classic Macintosh, Apple / Bandai Pippin or Windows PC on an x86-64 PC, Intel Mac, Raspberry Pi or Planet Computers Gemini PDA. Use **Ctrl+Alt+Delete** to open the local panel or connect from a paired browser.

<table>
  <tr>
    <td align="center">
      <img src="../images/retroboot-proxmox-boot.gif" width="390" alt="Cold boot in Proxmox showing the RetroBoot checkerboard, Mac OS 9 startup, and Finder">
      <br><sub>Live Proxmox 3.0.0 cold boot to the Mac OS 9 Finder (playback shortened).</sub>
    </td>
    <td align="center">
      <img src="../images/manual/panel-main-341.png" width="390" alt="RetroBoot 3.5.0 local Ctrl+Alt+Delete Platinum panel over Mac OS 9.2.2">
      <br><sub>Live Proxmox 3.5.1 local <strong>Ctrl+Alt+Delete</strong> Platinum panel.</sub>
    </td>
  </tr>
</table>

---

## RetroBoot at a Glance

```mermaid
flowchart LR
    HW["Hardware (x86-64 PC, Intel Mac, Raspberry Pi 4/5/400/Zero 2 W, Gemini PDA)"]
    HOST["Invisible Host (Debian 13 + A/B Slots + hostd + Presenter)"]
    MAC["Emulated Systems (68k / PowerPC Mac OS 1.1-10.4.11, Pippin, Windows 3.11/95/98)"]
    PANEL["Local Panel (Apple Platinum or Windows 98 Theme)"]
    WEB["Browser Web Management (HTTPS + QR Pairing on LAN)"]

    HW --> HOST
    HOST --> MAC
    HOST --> PANEL
    HOST --> WEB
```

---

## Table of Contents

| Chapter | Title | What It Covers |
| --- | --- | --- |
| 1 | [System Requirements & Supported Hardware](01-system-requirements.md) | Supported PCs, Intel Macs, Raspberry Pi 4/5/400/Zero 2 W, Gemini PDA, 5 runtime architectures (68k, G4, G5, Pippin, x86 Windows PC), and hardware compatibility |
| 2 | [Architecture & How RetroBoot Works](02-architecture-how-it-works.md) | Invisible Debian 13 host, 5-engine QEMU architecture (`qemu`, `qemu-osx`, `qemu-m68k`, `qemu-g5`, `qemu-x86`), hardware cursor compositing, EGL GL 3.3 Core, A/B slots, and `RBDATA` |
| 3 | [Installation & First Boot](03-installation.md) | Flashing ISO/USB/SD images (Etcher, Pi Imager JSON, Rufus DD), BitLocker recovery keys, disk review, offline installation, download retry, and G5 Tiger ROM setup |
| 4 | [First Start & The Disk Library](04-first-start-and-mac-library.md) | Local setup, time zone, USB import, OS-grouped **Mac & Windows Library** (`Mac OS 9` through `Early Macs (System 1–5)`, `Mac OS X`, `Windows 98/95/3.11`), **Mega Deluxe v7**, **Mac OS 8.6 Deluxe**, Classic Deluxe editions, Power Mac G5 Tiger, and **Fresh Install** checkpoints |
| 5 | [Everyday Use, Input & Peripherals](05-everyday-use-and-peripherals.md) | [Save and restore a game](05-everyday-use-and-peripherals.md#save-and-restore-a-game), startup chimes & BIOS POST, clean Shut Down and Restart, laptop trackpads (**Tap to click**), keyboard/mouse DPI, [drawing tablet pressure](05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9), `Ctrl+Alt+Delete` forwarding to Windows, Bluetooth & USB controllers, **Speed Limit**, and Pi Zero 2 W controls |
| 6 | [Display Scaling & 3D Graphics](06-display-and-3d-graphics.md) | Two displays, integer scaling (`1×`–`4×`, `512 × 384` for 68k), G5 ATI Radeon 9800/7000 3D, Windows Radeon and Voodoo2 graphics, VirtualBox `VMSVGA` + SVGA3D, Standard VGA live resize, and Pi DSI/DPI presets |
| 7 | [Networking, AirPort & Modern Web Helper](07-networking-airport-and-web-helper.md) | Wi-Fi, NAT Ethernet, native Apple AirPort 2.0.4 & Windows ORiNOCO `11C1:AB20` Wi-Fi bridging, HTTPS translation, search redirects, and whitelist passthrough |
| 8 | [File Sharing, USB Drives & Printing](08-files-usb-and-printing.md) | [Direct USB and controller compatibility](08-files-usb-and-printing.md#direct-usb), `RetroBoot Share` & Windows `Z:` SMB1 share (`\\10.0.2.4\RETROBOOT`), Web Files (`PICT`/PDF/ZIP/Move), USB drives, Print-to-PDF, and CUPS printing |
| 9 | [Web Management & Remote Screen](09-web-management-and-remote-screen.md) | Automatic **Apple Platinum / Windows 98** theme switching, QR/6-digit pairing, `#/machine` (`winpc_ram_mb`, `Send Ctrl+Alt+Delete`), `#/display` (graphics status, AppleJack), `#/storage` Windows PC options and Pippin groups, `#/devices`, `#/diagnostics`, hidden `#/developer`, and live Screen KVM |
| 10 | [Creating & Serving Custom Mac & PC Images](10-creating-and-serving-images.md) | Custom HTTPS image catalogs, `retroboot-thin-1` archive packaging (`catalog_archive.py`), Quadra/G5/OS X/Pippin/`windowsPC` metadata |
| 11 | [Updates, Checkpoints & Recovery](11-updates-recovery-and-troubleshooting.md) | Signed A/B OTA updates, Pi `tryboot`, Clean Update, Fresh Install checkpoints, `fsck.hfsplus` & `fsck.fat` repair, Diagnostics GPU reporting, VirtualBox `VMSVGA`/SVGA3D FAQ, and release fixes |
| 12 | [Complete Settings Reference](12-settings-reference.md) | Every setting in `hostd/retroboot/schema.py` (`88/88` keys, `84` standard + `4` hidden Developer Tools keys) with types, defaults, apply policies, and capability gates |
| 13 | [Apple / Bandai Pippin Console Mode](13-apple-bandai-pippin.md) | `-M pippin` Taos hardware, 6-step OOBE wizard, Kinka 1.3 ROM, Archive.org Redump/non-Redump catalog, AppleJack + trackball mapping and button chart, Game Chooser vs Direct Boot |
| 14 | [Windows 3.11, Windows 95 & Windows 98 PC Mode](14-windows-311-95-98.md) | `qemu-x86` (`win311`/`win95`/`win98`), Windows 3.11 desktop sizes and Entertainment Packs, Windows 98 SE game folders and Mega Deluxe for kids, BIOS POST splash, [Radeon, Voodoo2 and VGA options](14-windows-311-95-98.md#choosing-a-windows-graphics-card), ORiNOCO `11C1:AB20` Wi-Fi, `rb-battery` APM/ACPI, `Z:` SMB1 share, SB16/ES1370 audio, Pi Zero 2 W rules, and local/Web Windows 98 theme |

*For contributors and AI agents:* see the **[Manual Maintenance Guide](MAINTENANCE.md)** for the code-to-manual impact matrix, screenshot regeneration scripts, and verification checks.

---

## Changes in RetroBoot 7.7.4

- On PCs, the [Radeon pointer in Windows 95 and 98 SE](11-updates-recovery-and-troubleshooting.md#the-windows-pointer-looks-like-a-striped-square) now shows the correct shape instead of a large striped square. Use **Software Update** to keep your Windows disks and graphics settings.

## Changes in RetroBoot 7.7.3

- Choose a [graphics card](14-windows-311-95-98.md#choosing-a-windows-graphics-card) for each Windows 95 or 98 SE disk. Open **Startup Disk → Options…** on the computer or **Storage & Media → Options…** in a paired browser. **Automatic** keeps Radeon and Voodoo2 together on supported disks.
- On affected [Windows 95 Base disks](11-updates-recovery-and-troubleshooting.md#the-mouse-does-not-move-in-windows-95-base), RetroBoot restores the mouse driver setting the next time you start Windows.
- On Intel Alder Lake-N PCs such as the N100, Windows 98 SE now uses the standard KVM interrupt controller when Radeon and hardware virtualization are active. If you saved **Compatibility** earlier, [choose Automatic](14-windows-311-95-98.md#choosing-the-windows-98-se-processor-mode) to try hardware virtualization again.
- If Windows 98 SE [times out before showing graphics](11-updates-recovery-and-troubleshooting.md#windows-98-se-times-out-before-the-desktop-appears) with hardware virtualization active, RetroBoot retries once in **Compatibility** mode. Your saved settings stay the same.

## Changes in RetroBoot 7.7.2

- [The 7.7.2 update](11-updates-recovery-and-troubleshooting.md#windows-stops-at-startup-on-retroboot-771) fixes a 7.7.1 startup failure affecting Windows 3.11, 95 and 98 SE on x86-64 PCs and Intel Macs. A normal update keeps your Windows disks, files and settings.

## Changes in RetroBoot 7.7.1

- On x86-64 PCs, connect your monitor before installing a [Windows 95 or 98 SE Radeon edition](14-windows-311-95-98.md#radeon-7000-pci). The installer can add up to eight desktop sizes for that display, including portrait sizes. Updating keeps your existing disks and their display modes.
- For Quake III on Windows 98 SE Deluxe v10 or Mega Deluxe v6, the optional [Local Play helper](14-windows-311-95-98.md#local-play-on-narrow-screens) fits menus on narrow screens and enables relative mouse movement during play.

## Changes in RetroBoot 7.7.0

- On an x86-64 PC, install a new [Windows 95 or 98 SE edition](14-windows-311-95-98.md#radeon-7000-pci) for Radeon 7000 graphics. The ATI driver is installed. Online setup downloads the [PC video BIOS](06-display-and-3d-graphics.md#windows-radeon-7000-pc-video-bios) after license confirmation.
- Use system OpenGL for Radeon and Voodoo2 for Glide. The Windows 98 SE Deluxe editions include [Quake III Radeon shortcuts](14-windows-311-95-98.md#quake-iii-arena-demo).
- A normal update preserves existing Windows disks. Raspberry Pi and Gemini keep their previous Windows editions.

## Changes in RetroBoot 7.6.2

- In **Keyboard & Mouse**, try a pointer speed as you move the slider. **Apply** saves it and changes the guest speed. **Cancel** restores the saved speed.
- On supported PC laptops, choose [what happens when you close the lid](05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) in **Battery**. The Intel Surface Laptop 3 model 1872 sleeps by default. Other PC laptops keep running by default.
- On that Surface model, [single-finger taps and drags](05-everyday-use-and-peripherals.md#touchpad-touchscreens--stylus-pens) continue when the touchscreen switches to short reports. Touch can still stop after waking the computer.

## Changes in RetroBoot 7.6.1

[Run from USB](03-installation.md#use-the-installer-stick) supports signed [Software Updates](11-updates-recovery-and-troubleshooting.md) on the stick. On UEFI computers, press and hold Shift as the RetroBoot box appears over the checkerboard to return to the installer.

[Keyboard & Mouse](05-everyday-use-and-peripherals.md) now shows a pointer speed slider in the local panel. The same speed applies there and in the guest. This release also improves trackpad game input and initial display sizing with classic Radeon drivers. [Intel IPTS touch support](05-everyday-use-and-peripherals.md#touchpad-touchscreens--stylus-pens) is experimental. The test Surface sometimes stopped reporting touch input.

## Changes in RetroBoot 7.6.0

The PC installer lets you join Wi-Fi at the welcome screen. With the [PC ISO on a writable USB stick](03-installation.md#use-the-installer-stick), save images for offline setup or run RetroBoot directly from the stick. Both options leave the internal disk alone.

## Changes in RetroBoot 7.5.1

- New [Mac OS 9](06-display-and-3d-graphics.md) downloads use ATI Radeon when both the host and the Mac support it. Existing graphics choices are preserved.
- [Windows 3.11](14-windows-311-95-98.md) now accounts for pixel size when matching the desktop to the display.
- Scorched Earth uses a 4:3 picture and mouse controls on supported Windows collections.

## Changes in RetroBoot 7.5.0

- [Windows](14-windows-311-95-98.md) shows the running system in setup, startup messages and web controls. The new 95 and 98 disks enable faster disk transfers. The 98 Deluxe and Mega Deluxe games include LucasArts, MECC and Maxis titles.
- [Save States](05-everyday-use-and-peripherals.md) stores one position per Quadra 800. Use one internal disk, one display, no mounted disc and Shared Volume off.
- [Pen input](05-everyday-use-and-peripherals.md) supports pressure on Mac OS 9 with a compatible Wacom driver that you supply.
- [Laptop controls](05-everyday-use-and-peripherals.md) include browser brightness adjustment and an option for faulty battery gauges. Automatic shutdown stays on by default.
- The [upgrade guide](../guide/upgrading.md) explains how to keep existing machines. Install new Windows disks separately.

## Changes in RetroBoot 7.4.0

- [Software Update](11-updates-recovery-and-troubleshooting.md) lets you retry a stalled shutdown or confirm **Force Shut Down** for that machine. Forcing a shutdown can lose recent saves and unsaved work.
- [Mac OS X startup resolution](06-display-and-3d-graphics.md#mac-os-x-startup-resolution) uses the main display independently of the scale of RetroBoot’s controls.
- [Windows 3.11](14-windows-311-95-98.md#windows-311-cpu-use) uses less CPU while idle on new disks. You can also install the driver on an older disk.
- [Windows 3.11 and 98 SE Mega Deluxe](../guide/families-and-kids.md) include offline activities for children.

## Changes in RetroBoot 7.3.0

- [Installation](03-installation.md) lets you review the target disk, retry a download or install RetroBoot alone and choose a machine later.
- [Direct USB](08-files-usb-and-printing.md#direct-usb) connects a supported peripheral to one guest. Check the guest driver requirements before connecting it.
- [Displays](06-display-and-3d-graphics.md) covers mirroring, an extended desktop on compatible Quadra disks and Mac OS X graphics settings.
- [Windows](14-windows-311-95-98.md) covers wheel scrolling, desktop sizes on Windows 3.11 and installing the wheel helper on an existing disk.

## Changes in RetroBoot 7.2.3

- [First start](04-first-start-and-mac-library.md#first-start-on-power-mac-7500) covers Power Mac startup timing and checking Tiger G5 input.
- [Shut Down and Restart](05-everyday-use-and-peripherals.md#clean-shut-down-restart-power-button--screensaver-wake) explains System 1.1 floppy ejection and what to expect while Finder opens Startup Items.

## Changes in RetroBoot 7.2.2

- [Windows](14-windows-311-95-98.md) waits for its shutdown controls to open and completes a restart after the guest exits. [Display](06-display-and-3d-graphics.md) limits the Windows desktop on large monitors.
- [Remote Screen](09-web-management-and-remote-screen.md) retains the last complete picture across resolution changes and clears queued sound when muted. [Files](08-files-usb-and-printing.md) can mount an uploaded CD in a running guest.
- [First start](04-first-start-and-mac-library.md#first-start-on-power-mac-7500) checks new Power Mac 7.6.1 and 8.1 downloads. Power Mac 7500 System 7.5.5 v2 fixes the recurring Energy Saver reminder. RetroBoot waits for the System 1.1 desktop and recognizes the Mac OS 8.1 Special menu and Panther’s pulsing buttons during shutdown.

## Windows Deluxe downloads

- [Windows 3.11 Mega Deluxe v3](14-windows-311-95-98.md#windows-311-mega-deluxe-v3) opens **Start Here** in Program Manager. Choose **Read Me** for six activities and DOS exit keys.
- **Windows 95 Deluxe v3** includes **Encarta 97**. **Windows 98 SE Deluxe v5** includes **Encarta 98**. Double-click Encarta on the desktop to read articles, play media or use MindMaze offline. [Using Encarta](14-windows-311-95-98.md#using-encarta).
- **LEGO Island** on Windows 98 SE Deluxe v5 includes the sound fix. Open **Games → 3dfx 3D Games → LEGO Island**. If sound skips on an older disk, [install the sound update in Windows](14-windows-311-95-98.md#lego-island-sound).

These are new disk downloads. A RetroBoot update keeps installed disks and saved games.

## Changes in RetroBoot 7.2.0

- **Mac OS 9 idle power.** New downloads of Deluxe v11, SuperDeluxe v8 and Mega Deluxe v7 on computers with batteries start with After Dark off. A normal update preserves existing disks. [Change an installed Mac’s screen saver](05-everyday-use-and-peripherals.md#after-dark-and-battery-use).
- **Display and input.** With Standard graphics, Macs using the direct framebuffer check a still desktop less often. A key, click or pointer movement restores the active refresh rate. G4 Macs with the Cuda controller skip redundant wakeups when other interrupts are already arriving.
- **Radeon graphics.** On Mac OS 9 the emulated Radeon now preserves recently drawn textures that could appear black or stale. [How the fix works](06-display-and-3d-graphics.md#mac-os-9-rendered-textures).

The idle and graphics changes were informed by [Ptolemy](https://github.com/dadanobel/ptolemy/tree/5ea4546e0e30402347d1285cb80b48ad757b9242). [Review the measurements and limitations](../dev/mac-os-9-performance.md).

## Changes in RetroBoot 7.1.3

Windows 98 SE could stop responding after a period of inactivity. RetroBoot now hides the guest’s unsupported Stand by option. Shut Down, Restart, battery status and monitor power settings remain available. The fix applies to existing Windows 98 disks.

**Windows 3.11 Deluxe v2** fixes pause and resume in SkiFree and starts Prince of Persia with EGA graphics and AdLib sound. Install it separately from **Download a System**. See [Windows games](14-windows-311-95-98.md) for the DOS power setting.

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

See [Windows setup and games](14-windows-311-95-98.md) for the upgrade requirements and controls.

## What's New in RetroBoot 7.1.0

RetroBoot **7.1.0** upgrades the PowerPC Classic, Pippin, OS X G4, and Power Mac G5 emulators (`linux-ppc-r28`, `canonical-c18`, `linux-ppc64-g5-r4`), brings live optical disc hot-swap/eject, multi-disk storage, and SLIRP port forwarding (`76`-key settings schema), and adds WebProxy redirect-loop protection:

- **Live Optical Disc Eject & Hot-Swap (`media.cd` Live):** Always attaches an empty removable optical drive (`cd0`) at startup so CD/DVD images and physical optical drives (`drive:<id>`) can be inserted, swapped, or ejected live without rebooting via Web **`#/storage`** (**Swap Disc…**, **Eject**), **`#/files`** (**Mount as CD**), and the local classic **CD-ROM Drive** panel, complete with inline **Force Eject / Force Replace** when the guest OS locks the tray (`409 tray-locked`) ([Chapter 8](08-files-usb-and-printing.md#84-cd-rom-drives--disc-images)).
- **Additional Hard Drives (`extra_disks`, Up to 4 Extra Disks):** Attach up to **4 additional `.img`/`.dsk`/`.raw`/`.qcow2` hard drives** per machine on **Power Mac G4 / OS X**, **Quadra 800**, **Power Mac G5**, and **Windows PC** while stopped—create sparse blank disks or attach copies from **Web Files (`#/files` → Attach as Extra Drive…)** and the Media Library ([Chapter 8](08-files-usb-and-printing.md#87-additional-hard-drives-extra_disks)).
- **SLIRP Port Forwarding (`network.port_forwards`) & WebProxy `<noscript>` Guard:** Configure up to `16` `TCP`/`UDP` port forwards (`1024–65535` excluding `631`/`5353`/`8443` → guest `1–65535`) under **`#/network` → Advanced: Port Forwarding**, and prevent infinite refresh loops on `<noscript><meta http-equiv="refresh">` JavaScript-trap pages in `rbwebproxy` ([Chapter 7](07-networking-airport-and-web-helper.md)).
- **ATI R100 & R350 3D Fixes, Fast PPC FPU + ARM64 NEON, & Pippin Red Book CD-DA:** Fixes `>1,024` ATI R100/RV100 texture cache eviction across Power Mac G4 OS 9/OS X and G5 Radeon 7000, adds `@jm2` ATI alpha/readback speedups + fast FPU + ARM64 NEON SIMD (`5072/5072` `fpconf` bit parity, informed by `dadanobel/ptolemy`), adds G5 Radeon 9800 `RB3D_BLENDCNTL` discard gating & DXT1 1-bit transparent alpha preservation, and syncs ClassicMac 5.5.0 Pippin VBL/GrandCentral/AppleJack/Red Book CD-DA audio (`pippin-cdda-1`, `-rtc base=localtime`) ([Chapter 6](06-display-and-3d-graphics.md), [Chapter 13](13-apple-bandai-pippin.md)).
- **Windows 98 SE Live Resize, Plus! 98 & Default Printing (`win-98-base-v2`, `win-98-deluxe-v3`, `linux-x86-r3`):** Adds ISA `-device rb-display` (`0x5310`..`0x531F`) + silent `RBDISP9X.EXE` / `vmdisp9x` 19-mode live display resizing, authentic `23px` Win98 push buttons & Property Sheet tabs in `rb-presenter`, `rb_pointer_router` mouse fix, zero-prompt `Windows Logon` + non-blocking `Z:` share auto-mount, Plus! 98 visual theme & clean 7-icon desktop, and out-of-the-box guest printing (`printer.enabled = true`, pre-configured `RetroBoot Print to PDF` at `10.0.2.2:9100`) ([Chapter 8](08-files-usb-and-printing.md), [Chapter 14](14-windows-311-95-98.md)).

---

## What's New in RetroBoot 7.0.1

RetroBoot 7.0.1 updates `qemu-x86` (`linux-x86-r2`) with full **3dfx Voodoo2** sky, mipmap, palette, blending, and W-buffer fixes for **Need for Speed II SE**, **Quake II**, and **LEGO Island**, building on RetroBoot 7.0.0's **Windows 3.11 for Workgroups**, **Windows 95 OSR2.5**, and **Windows 98 SE** PC emulation (`winpc` family) alongside Classic Macintosh, Mac OS X, and Apple / Bandai Pippin (`qemu-x86` runtime, `75`-key settings schema):

- **Windows 3.11, Windows 95 & Windows 98 SE (`qemu-x86`, Base & Deluxe):** Isolated `/usr/lib/retroboot/qemu-x86/` (`qemu-system-i386`, quiet SeaBIOS with APM 1.2 + `acpi-rb-battery.aml`), **RetroBoot Modular BIOS v7.00PG** POST splash in `rb-presenter`, offline `fsck.fat -a` disk integrity verification, per-machine RAM selection (`machine.winpc_ram_mb`), and **Raspberry Pi Zero 2 W** support for Windows 3.11 and Windows 95 (capped at `128` MB RAM) ([Chapter 14](14-windows-311-95-98.md)).
- **8 Integrated Windows Hardware & Driver Subsystems:** **3dfx Voodoo2** 3D acceleration (`display.winpc_3d`, `gl=on` EGL / `gl=off` software on Win95/Win98), **ORiNOCO PCI Wi-Fi** (`11C1:AB20` via `/run/retroboot/airport.sock`), **`rb-battery`** real host battery & AC power reporting (APM 1.2 + ACPI SSDT), loopback-only **SMB1 `Z:` drive** (`\\10.0.2.4\RETROBOOT`), **Sound Blaster 16** / **Ensoniq ES1370** audio, `vmmouse`/`usb-tablet`, CUPS/PDF printing, Modern Web Helper proxy, and **Send `Ctrl+Alt+Delete` to Windows** (`POST /api/v1/guest/send-cad`) ([Chapter 14](14-windows-311-95-98.md)).
- **Automatic Windows 98 Local Panel & Web UI Themes:** Switches dynamically between **Apple Platinum** (for Mac/Pippin/OOBE) and **Windows 98** (`RBUI_THEME_WIN98` local panel + `html.win98` Web UI with teal desktop, interactive Start Menu, sunken system tray, gradient title bars, original Win98 icons, and Windows-aware controls) based on the active startup disk ([Chapter 9](09-web-management-and-remote-screen.md), [Chapter 14](14-windows-311-95-98.md)).
- **Copyright-Confirmed Windows Library & Blank Windows PC Disks:** Adds collapsible `Windows 98`, `Windows 95`, and `Windows 3.11` groups with mandatory copyright notices in OOBE, local **Download a Mac / System**, and Web `#/storage`, plus **New Blank Windows PC Disk** creation ([Chapter 4](04-first-start-and-mac-library.md), [Chapter 14](14-windows-311-95-98.md)).

---

## What's New in RetroBoot 6.2.0

RetroBoot 6.2.0 brings first-class x86 touchscreen and graphics tablet support, 2006–2007 32-bit EFI Intel Mac & VirtualBox polish, Old World PowerPC memory isolation, Raspberry Pi Wi-Fi tuning, and full A/B Software Updates for the Planet Gemini PDA (`73`-key settings schema):

- **x86 Touchscreens & Graphics Tablets (`input.touch_transform`, 3-Finger Menu):** Touch taps now hold for 50 ms (and relative mouse transitions space cleanly) so Classic Mac OS (`1.1`–`8.6`) and Mac OS X (`10.2`–`10.4`) register every tap reliably; **tapping with three fingers** opens the **RetroBoot** control panel on keyboardless tablets; indirect graphics tablets (Wacom, Huion, XP-Pen) map cleanly across the active Mac display without letterbox dead zones; **Touchscreen orientation** (`input.touch_transform`) rotates or flips touch axes live; and built-in touch/tablet drivers (`libwacom-common`, Wacom, Goodix, Elan, Silead, Surface HID) ship out of the box ([Chapter 5](05-everyday-use-and-peripherals.md#touchpad-touchscreens--stylus-pens), [Chapter 12](12-settings-reference.md)).
- **2006–2007 32-Bit EFI Intel Macs, VirtualBox Mainline Integration & Old World RAM:** The PC Installer `.iso` now formats a spec-compliant 36 MB FAT32 EFI System Partition carrying `BOOTIA32.EFI` and `BOOTX64.EFI` (use the PC `.iso` on 2006–2007 32-bit EFI Intel Macs while keeping the Universal `.img.xz` MBR layout for Raspberry Pi 4 compatibility); VirtualBox guests use built-in mainline kernel drivers (`vboxguest`, `vmwgfx`/`vboxvideo`) surfaced clearly in **Diagnostics** with no `VBoxLinuxAdditions.run` needed; and **Old World PowerPC** (`64`/`128`/`256`/`512 MB`) and **Compact 68k** per-machine RAM settings stay cleanly isolated in **Startup Disk → Options…**, Web **`#/storage`**, and **`#/machine`** ([Chapter 1](01-system-requirements.md), [Chapter 4](04-first-start-and-mac-library.md), [Chapter 11](11-updates-recovery-and-troubleshooting.md)).
- **Raspberry Pi Wi-Fi Tuning (`brcmfmac` & `WIFI_COUNTRY`):** Disables Broadcom `brcmfmac` power saving via `iw`, NetworkManager (`wifi.powersave=2`, scan MAC randomization off), and `roamoff=1`, sets the Wi-Fi regulatory domain automatically from `WIFI_COUNTRY` in `retroboot/network.conf` or your system time zone, and adds a 15-second Wi-Fi scan cooldown so idle desktops and downloads never stutter ([Chapter 7](07-networking-airport-and-web-helper.md)).
- **Planet Gemini PDA A/B Software Updates:** Adds dual system directories (`/retroboot` for slot `a`, `/retroboot-b` for slot `b`), shared persistent data (`/retroboot-data`), `/.retroboot-slots.env` atomic trial fallback, and signed `arm64` Gemini `.rbu` bundles (`gemini-install.sh --keep-data --activate` upgrades existing installs into A/B mode) ([Chapter 11](11-updates-recovery-and-troubleshooting.md#software-updates)).

---

## What's New in RetroBoot 6.1.0

RetroBoot 6.1.0 makes browsing classic Macs easier for everyone, expands the built-in library to **29 ready-to-run Macs** with Deluxe editions spanning System 3.2 through Mac OS 8.6, refines laptop trackpads, and brings major polish to Compact 68k and Old World PowerPC Macs (`linux-m68k-r12`, `linux-ppc-r27`; `72`-key settings schema):

- **OS-Grouped Mac Library (First-Time Setup, Local Panel, Web UI & Downloads Portal):** Instead of one long flat list, Macs are now organized cleanly by operating system era—**Mac OS 9**, **Mac OS 8**, **System 7**, **System 6**, **Early Macs (System 1–5)**, **Mac OS X**, and **Apple / Bandai Pippin**—across First-Time Setup, **Ctrl+Alt+Delete → Download a Mac**, Web **`#/storage` → Import from Catalog**, and the online Downloads Portal ([Chapter 4](04-first-start-and-mac-library.md)).
- **29-Mac Library with 8 New & Updated Classic & Deluxe Editions:** Adds **System 1.1 (`v2`, English MacWrite & MacPaint + classic games)**, **System 3.2 Deluxe**, **System 5.0 Deluxe**, **System 6.0.8 Deluxe**, **System 7.1 (`v2`, full 40 MB HD)**, **System 7.1 Deluxe (Quadra 800)**, **Mac OS 7.5.5 Deluxe v4** (93 verified games & apps), and **Mac OS 8.6 Deluxe (Power Mac 7500)** (121 verified games, ClarisWorks, After Dark, Classilla & iCab) ([Chapter 4](04-first-start-and-mac-library.md#complete-29-mac-disk-library-reference)).
- **New Platinum Bluetooth Icon (`rbplatinum 9`):** Replaces the legacy intellilink badge with a crisp royal-blue Apple Platinum / Copland Bluetooth icon across the local **Ctrl+Alt+Delete** control panel and Web Management UI ([Chapter 5](05-everyday-use-and-peripherals.md#bluetooth-bluetooth)).
- **Laptop Trackpad Support (`input.tap_to_click`):** Built-in laptop trackpads now use smooth accelerated cursor tracking, a live **Tap to click** toggle (`input.tap_to_click`, on by default), two-finger vertical and horizontal scrolling, two-finger right-click, disable-while-typing palm rejection, and automatic relative-pointer compatibility on every classic Mac ([Chapter 5](05-everyday-use-and-peripherals.md#touchpad-touchscreens--stylus-pens)).
- **Compact 68k & Power Mac 7500 Improvements:** Finder disk ejection on System 1.1, **Special → Restart** and **Shut Down** on later compact Macs and the Power Mac 7500, System 6 **Mouse** Control Panel stability, accurate Compact 68k mouse movement across Macintosh 128K–SE (`linux-m68k-r12`), and a visible hardware cursor plus multisync display resolutions (`640×480` through `1280×1024`) on Power Mac 7500, including Mac OS 8.6 (`linux-ppc-r27`) ([Chapter 5](05-everyday-use-and-peripherals.md#clean-shut-down-restart-power-button--screensaver-wake), [Chapter 11](11-updates-recovery-and-troubleshooting.md#frequently-asked-questions)).

---

## What's New in RetroBoot 6.0.2

RetroBoot 6.0.2 introduces authentic Apple Platinum theming, streamlined OOBE, expanded Systems 1–9 catalog coverage, guided ROM downloads, and updated QEMU runtimes (`linux-ppc-r26`, `linux-m68k-r11`):

- **Apple Platinum UI & OOBE Polish:** Embeds the Apple Platinum bundle across preboot splash artwork, local `Ctrl+Alt+Delete` panels, and Web Management, alongside cleaner OOBE defaults (one-click New Blank Disk and family-safe RAM defaults).
- **Compact 68k System 1.1 (`mac512k`/`mac128k` via `linux-m68k-r11`):** Implements 64K ROM PWM motor-speed modulation of `SONY_TACHO`, resolving Sad Mac `0F0004` (`0x401ec0`) so System 1.1–7.1 boot cleanly across Compact 68k targets alongside guided copyright ROM downloads ([Chapter 4](04-first-start-and-mac-library.md)).
- **Old World PowerPC Mac OS 8.6 (`pmac7500` via `linux-ppc-r26`):** Adds GrandCentral SWIM3 probe stubbing (`swim3-stub`), resolving Mac OS 8.6 `error type 41` (`dsFinderErr`) across System 7.5.5, 7.6.1, 8.1, and 8.6 on Power Mac 7500.
- **Diagnostics GPU Hardware & VRAM Status:** Local **Diagnostics** and Web **`#/diagnostics`** enumerate single and multi-GPU host graphics cards (via `pci.ids` and DRM sysfs), graphics RAM (VRAM), and hardware 3D acceleration readiness (`OpenGL 3.3 Core` / `OpenGL ES 3.0`) in plain, jargon-free Platinum language ([Chapter 9](09-web-management-and-remote-screen.md#92-complete-13-page-tour), [Chapter 11](11-updates-recovery-and-troubleshooting.md#recovery--diagnostics)).
- **VirtualBox `VMSVGA` + SVGA3D Graphics Support:** Enables `vmwgfx` / `vboxvideo` kernel modules, render-node udev permissions (`73-retroboot-drm.rules`), `pci.ids`, and Mesa **SVGA3D** acceleration on VirtualBox `7.0+` (`VMSVGA` + 3D Acceleration + `128 MB` VRAM), while rejecting software rasterizers (`llvmpipe`/`softpipe`) and explaining `VBoxVGA` vs `VMSVGA` clearly ([Chapter 3](03-installation.md#virtualbox-vm-setup-60--71), [Chapter 6](06-display-and-3d-graphics.md#host-gpu-requirement-egl--gles-3-virtualbox-vmsvga--svga3d--diagnostics)).
- **Hidden Developer Tools (`#/developer`):** Keeps Product builds clean and Linux-free by default (`ssh.service` masked), while allowing developers and power users to unlock **Developer Tools** via a 5-tap on the version badge in **`#/recovery`** for key-only OpenSSH (`retroboot-dev-ssh.service`) and custom QEMU arguments—with one-click reset ([Chapter 9](09-web-management-and-remote-screen.md#92-complete-13-page-tour), [Chapter 12](12-settings-reference.md#developer-tools-developer--hidden-settings)).
- **Mac OS X 10.2 Jaguar Finder Windows:** Automatically prepares Jaguar HFS+ volumes in place (`rbguestprep osx apply`) to turn off stalled `ZoomRects` / `AnimateWindowZoom` Finder zoom animations and repair tiny/off-screen `com.apple.finder.plist` and `.DS_Store` window bounds (`615×405`), ensuring both existing and newly imported `10.2` installs open full-size Aqua Finder windows ([Chapter 4](04-first-start-and-mac-library.md#what-guestprep-sets-up-automatically-on-classic-mac-disks), [Chapter 11](11-updates-recovery-and-troubleshooting.md#frequently-asked-questions)).

---

## What's New in RetroBoot 5.2.2

RetroBoot 5.2.2 is a one-fix release on top of 5.2.1. The settings schema (`67` keys), the emulator packages (`linux-ppc-r24`, `linux-m68k-r9`, `linux-ppc64-g5-r3`) and the catalogs are unchanged:

- **Mac OS X 10.2 Jaguar Shut Down and Restart:** RetroBoot's **Shut Down**, **Restart** and **Restart to Update** now finish cleanly with **Mac OS X 10.2.8 Jaguar · Period Edition**. Before, each of them stopped with *"Mac OS X's Shut Down controls could not be verified"* because Jaguar ships with Full Keyboard Access off. RetroBoot now presses the keyboard's power key, waits for Jaguar's own **Restart / Sleep / Cancel / Shut Down** alert, checks it against a measured reference and chooses **Shut Down**; the computer's power button brings up the same alert for you to answer ([Chapter 5](05-everyday-use-and-peripherals.md#clean-shut-down-restart-power-button--screensaver-wake), [Chapter 11](11-updates-recovery-and-troubleshooting.md#frequently-asked-questions)).

---

## What's New in RetroBoot 5.2.1

RetroBoot 5.2.1 is a bug-fix release on top of 5.2.0 (the settings schema is unchanged at `67` keys):

- **Panel fonts:** characters missing from a font taken from your Mac OS disk (such as `·`, `⌘` or `→` with Mac OS 7.5.5 or 8.1 fonts) are drawn from RetroBoot's built-in font instead of a box ([Chapter 11](11-updates-recovery-and-troubleshooting.md#frequently-asked-questions)).
- **Pixel sizes:** the panel and the Web UI say why a pixel size is dimmed; 68k Macs get a `512 × 384` Mac screen and use it as the pixel-size minimum ([Chapter 6](06-display-and-3d-graphics.md#pixel-size-14-and-automatic)).
- **Display & Sound:** **Apply** keeps the window open; the left button is **Close**, or **Cancel** while changes are pending ([Chapter 6](06-display-and-3d-graphics.md#integer-pixel-scaling-vs-smooth-fill-the-screen)).
- **Recovery keys:** **Control-Shift-Delete**, **F12**, **F13** (also Print Screen) and **Pause/Break** for VM windows that keep Ctrl+Alt ([Chapter 5](05-everyday-use-and-peripherals.md#pc-to-mac-key-mapping--recovery-chords)).
- **Mac OS X 10.2 Jaguar:** the cursor follows absolute pointers such as VirtualBox **Mouse Integration**, Proxmox/QEMU USB tablets and KVM consoles ([Chapter 5](05-everyday-use-and-peripherals.md#legacy-classic-mac-mouse-tracking-default-on-since-320)).
- **Game controllers:** numbered-button pads such as the Logitech Dual Action work, the panel and the Web UI show an AppleJack button chart, and Pippin games receive the AppleJack D-pad and buttons ([Chapter 5](05-everyday-use-and-peripherals.md#supported-controllers), [Chapter 13](13-apple-bandai-pippin.md#applejack-button-chart)).
- **Mac OS 8.1 (v3):** v2 plus Apple's Control Strip 1.4.1, replacing v2 in **Download a Mac** and on Raspberry Pi Zero 2 W cards; 68k Macs get a one-time HFS catalog repair at their next start, and the Control Strip is placed to fit the start screen size ([Chapter 4](04-first-start-and-mac-library.md#what-guestprep-sets-up-automatically-on-classic-mac-disks)).

---

## Start Here by Goal

| Your Goal | Jump Straight To |
| --- | --- |
| **Brand New User** | [Chapter 3: Installation & First Boot](03-installation.md) → [Chapter 4: First Start & The Disk Library](04-first-start-and-mac-library.md) |
| **Windows 3.11 / 95 / 98 PC** | [Chapter 14: Windows 3.11, Windows 95 & Windows 98 PC Mode](14-windows-311-95-98.md) · [Choosing a Windows graphics card](14-windows-311-95-98.md#choosing-a-windows-graphics-card) |
| **Apple / Bandai Pippin** | [Chapter 13: Apple / Bandai Pippin Console Mode](13-apple-bandai-pippin.md) · [Chapter 5: Game Controllers](05-everyday-use-and-peripherals.md#game-controllers-arrow-keys-wasd-applejack-or-off) |
| **Families & Kids** | [Families & Kids Guide](../guide/families-and-kids.md) · [Chapter 4: Mega Deluxe v7](04-first-start-and-mac-library.md) · [Chapter 8: Print-to-PDF & USB](08-files-usb-and-printing.md) |
| **Raspberry Pi / Zero 2 W** | [Chapter 1: Hardware Support](01-system-requirements.md) · [Chapter 3: Pi Imager & Zero 2 W](03-installation.md) · [Chapter 6: Pi Displays](06-display-and-3d-graphics.md) |
| **3D Gaming / Mac OS X G5** | [Chapter 4: Power Mac G5 & Tiger Deluxe](04-first-start-and-mac-library.md) · [Chapter 6: 3D Acceleration (G4 & G5 ATI Radeon)](06-display-and-3d-graphics.md) |
| **Printing & Files** | [Chapter 8: File Sharing, USB Drives & Printing](08-files-usb-and-printing.md) · [Chapter 9: Web Files & Overview](09-web-management-and-remote-screen.md) |
| **Hosting Your Own Mac Images** | [Chapter 10: Creating & Serving Custom Mac Images](10-creating-and-serving-images.md) · [Image Servers Guide](../guide/image-servers.md) |
| **Troubleshooting & Recovery** | [Chapter 11: Updates, Checkpoints & Recovery](11-updates-recovery-and-troubleshooting.md) · [Chapter 12: Settings Reference](12-settings-reference.md) |

---

## Conventions and Screenshot Provenance

### Keyboard Mapping (PC to Classic Mac)

Manual instructions use PC key labels unless noted otherwise:

| PC Key | Classic Mac Key | Notes |
| --- | --- | --- |
| **Windows** (or Super) | **Command** (`⌘`) | Swappable with **Alt** via `input.swap_command_option` |
| **Alt** | **Option** (`⌥`) | Swappable with **Windows** in **Display & Sound** or **Web Display & Input** |
| **Ctrl+Alt+Delete** *(or Controller **Home** / **Select+Start**)* | Opens **RetroBoot** panel | Configurable via `input.recovery_chord`: **Ctrl+Alt+Backspace** (Gemini PDA default), **Ctrl+Alt+Escape**, **Ctrl+Shift+Delete**, or a single **F12** / **F13** (Print Screen) / **Pause** key that Mac OS then never receives |
| **Escape** (on checkerboard) | Startup options | Pauses automatic boot to choose a Mac, checkpoint, or CD |

### Screenshot Provenance & Privacy Rules

RetroBoot separates local Platinum UI renders from live guest captures (decision D079):

- **Platinum & Windows 98 UI renders:** Installer screens, local panel dialogs, and browser Web UI pages under `docs/images/manual/` are rendered using RetroBoot's Apple Platinum + Iconfactory Copland theme (`docs/manual/scripts/capture_manual_shots.py`) and original MIT-licensed RetroBoot Windows 98 pixel art (refreshed for RetroBoot `7.0.x`, with updated `7.0.1` 3dfx EGL gameplay captures).
- **Live Proxmox captures:** `../images/retroboot-proxmox-boot.gif` (captured on Proxmox in 3.0.0) and live Mac OS / local panel shots (`panel-main-341.png`, `panel-printers-341.png`, `macos9-print-dialog.png`, `macos9-volume-osd.png`, `finder-mega-deluxe-v7.png`, `zero2w-system755.png`) are captured from running RetroBoot systems (`3.5.1` for main panel, `3.4.2` for Printers/Volume OSD, `mega-deluxe-v7` for Finder) and clearly labeled as virtual-machine or board captures.
- **Redacted & synthetic examples:** Live pairing codes, session cookies, SSH keys, and home Wi-Fi credentials are never published; pairing screens show temporary/synthetic example values.
- **Public guides:** Topic-focused quick guides remain available for [Installing](../guide/installing.md), [Families & Kids](../guide/families-and-kids.md), [Mac Disk Library](../guide/disk-library.md), [Web Management](../guide/web-management.md), [Image Servers](../guide/image-servers.md), and [Upgrading](../guide/upgrading.md).
