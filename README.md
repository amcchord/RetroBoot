# RetroBoot

RetroBoot turns an old laptop into an even older laptop.

Press the power button on a ThinkPad and watch Mac OS 9 boot straight to the Finder. Write a letter in ClarisWorks, [print it to a PDF](docs/manual/08-files-usb-and-printing.md#print-to-pdf-printed-pdfs) and open it on your phone. Choose **Special → Shut Down** and the ThinkPad turns off.

[Download RetroBoot](https://mcchord.net/retroboot-downloads/#devices) · [Installation guide](docs/guide/installing.md) · [User manual](docs/manual/README.md) · [Release notes](https://github.com/amcchord/RetroBoot/releases/latest)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/manual/finder-mega-deluxe-v7.png">
  <img src="docs/images/boot-mac-os-9.gif" width="832" alt="Mac OS 9.2.2 starts at the Happy Mac, loads extensions and opens the Launcher in Finder">
</picture>

*Mac OS 9.2.2 Mega Deluxe. Both boot sequences are time-lapses from Proxmox virtual machines.*

## One laptop, several startup disks

On PCs, RetroBoot 7.7.4 fixes a [striped mouse pointer in Windows 95 and 98 SE](docs/manual/11-updates-recovery-and-troubleshooting.md#the-windows-pointer-looks-like-a-striped-square) and includes the fix for [Windows startup on 7.7.1](docs/manual/11-updates-recovery-and-troubleshooting.md#windows-stops-at-startup-on-retroboot-771). A normal update keeps your Windows disks and graphics settings.

You can keep Mac OS 9 and Windows 98 on the same laptop. Press **Ctrl+Alt+Delete** to open RetroBoot, choose **Startup Disk** and pick what boots next. Each system keeps its own files and saved games. On x86-64 PCs, new [Windows 95 and 98 SE downloads](docs/manual/14-windows-311-95-98.md#radeon-7000-pci) use Radeon 7000 graphics and retain Voodoo2 for Glide games. You can [choose a graphics card](docs/manual/14-windows-311-95-98.md#choosing-a-windows-graphics-card) for each Windows PC in **Startup Disk → Options**.

The [disk library](docs/guide/disk-library.md) spans System 1.1 through Mac OS X Tiger. You can also run [Windows 3.11, 95 and 98 SE](docs/manual/14-windows-311-95-98.md) or set up an [Apple/Bandai Pippin](docs/manual/13-apple-bandai-pippin.md). [Windows 3.11 Mega Deluxe](docs/manual/14-windows-311-95-98.md#windows-311-mega-deluxe-v3) includes offline games, drawing, music and school activities.

With automatic sizing, [Mac OS X requests 1×](docs/manual/06-display-and-3d-graphics.md#mac-os-x-startup-resolution) on common displays up to 1920 × 1200.

The [Windows 98 SE Mega Deluxe disk](https://mcchord.net/retroboot-downloads/#win-98-mega-deluxe) has 38 offline activities in **Kids**, including seven demos. Both Deluxe editions include [LucasArts, MECC and Maxis games](docs/manual/14-windows-311-95-98.md#windows-98-game-folders).

This source build supports [two displays](docs/manual/06-display-and-3d-graphics.md#two-displays). You can mirror the desktop or extend Finder on a Quadra 800 running System 7.5.5 or Mac OS 8.1.

On a Quadra 800 with one display, this source build can [save a running game and restore it after shutdown](docs/manual/05-everyday-use-and-peripherals.md#save-and-restore-a-game). Open **Ctrl+Alt+Delete → Save States** before starting the game to check your setup.

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/manual/win98-deluxe-desktop.png">
    <img src="docs/images/boot-windows-98.gif" width="432" alt="RetroBoot’s PC BIOS counts up the memory, then Windows 98 SE boots to the desktop">
  </picture>
  <img src="docs/images/manual/win98-deluxe-nfs2se-egl.png" width="360" alt="Racing along the coast in Need for Speed II SE on Windows 98 SE">
</p>

*Windows 98 SE Deluxe starting up and running Need for Speed II SE.*

## Install it on a laptop

The [PC installer](docs/manual/01-system-requirements.md) works on 64-bit Intel and AMD computers, including Intel Macs. You’ll need a spare USB stick of at least 4 GB.

To try it without changing your internal disk, write the **PC ISO** to a spare USB stick, start from it and choose **Run from USB**. Use **Save Images to USB** for offline setup. On UEFI, hold Shift as the RetroBoot box appears over the checkerboard to open the installer again. **Software Update** keeps portable systems and settings on the stick. [USB setup and space requirements](docs/manual/03-installation.md#use-the-installer-stick)

**Writing the ISO erases the USB stick. Installing on another disk erases that disk.** Back up your files first. If Windows uses BitLocker, save your recovery key before turning off Secure Boot. You can also [try RetroBoot in VirtualBox](docs/guide/installing.md#running-in-virtualbox).

1. [Download the PC or Intel Mac installer](https://mcchord.net/retroboot-downloads/#devices) and write it to the USB stick with balenaEtcher. If you use Rufus, choose **DD Image mode**.
2. Boot from the USB stick with Secure Boot off. Choose **Wi-Fi…** at the welcome screen or connect Ethernet. To install on another disk, check its model, size and serial number before confirming.
3. Choose **Clean Mac OS 9.2.2** for a smaller download, **Mega Deluxe** for Kid Pix and The Oregon Trail, or browse other systems. To choose later, use **Install RetroBoot Only…**. [Review the disk and finish setup](docs/guide/installing.md) before removing the stick.

On a supported PC laptop, choose [what closing the lid does](docs/manual/05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) in **Ctrl+Alt+Delete → Battery**.

Using a Raspberry Pi or Gemini PDA? [Choose the download for your device](https://mcchord.net/retroboot-downloads/#devices). The available systems depend on your hardware.

## About the project

RetroBoot uses QEMU to emulate the original hardware. It shares much of its Mac emulation with [ClassicMac](https://github.com/amcchord/ClassicMac), which runs in a window on your everyday computer.

[Pair a browser](docs/guide/web-management.md#pairing-a-browser) · [Upgrade guide](docs/guide/upgrading.md) · [How it works](docs/dev/how-it-works.md) · [Build from source](docs/dev/source-builds.md)

<details>
<summary>Credits and licenses</summary>

Thanks to the QEMU and OpenBIOS contributors, including Mark Cave-Ayland, SolraBizna and Elliot Nunn. Power Mac G5 support builds on Howard Spoelstra’s [QEMU](https://github.com/cat7/qemu/tree/G5-openbios) and [OpenBIOS](https://github.com/cat7/openbios/tree/G5-openbios) forks, with contributions from Blake Garner.

This repository contains source and tests. Operating systems, ROMs and applications are separate downloads. Individual components have their own licenses. There’s no repository-wide license yet. See the [third-party notices](image/NOTICES.md).

</details>
