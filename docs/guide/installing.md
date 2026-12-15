# Installing RetroBoot

Turn a spare x86-64 PC, Intel Mac, or Raspberry Pi into a classic Macintosh, Apple Pippin, or Windows PC appliance in three simple steps: download, flash to USB or microSD, and choose **Kids & Family Mega Deluxe v7**, **Clean Mac OS 9.2.2**, or **Windows 3.11 / 95 / 98**.

All **29 ready-to-run Macs** plus **Windows 3.11 / 95 / 98** editions are built into RetroBoot's catalog—no extra setup is required.

> **Hardware notes.** Verified in Proxmox VMs (UEFI and legacy BIOS) and tested on physical mini PCs, laptops, and Raspberry Pi 4/5/Zero 2 W boards.

## Quick 3-step overview

1. **Download:** Pick your installer from the [RetroBoot 7.2.3 downloads portal](https://mcchord.net/retroboot-downloads/):
   - **x86-64 PC or Intel Mac:** download `retroboot-installer-7.2.3-product.iso` (USB/DVD; **required for 2006–2007 32-bit EFI Intel Macs** via its 36 MB FAT32 `BOOTIA32.EFI` ESP) or `retroboot-installer-7.2.3-universal-product.img.xz` (universal MBR USB/SD image for 64-bit UEFI/BIOS PCs plus Raspberry Pi 4/5).
   - **Raspberry Pi 4, Pi 5, Pi 400, CM4:** open **Raspberry Pi Imager**, add custom repository URL `https://mcchord.net/retroboot-downloads/rpi-imager.json` (or download `retroboot-7.2.3-rpi-product.img.xz` directly).
   - **Raspberry Pi Zero 2 W:** download `retroboot-7.2.3-rpi-zero2w-product.img.xz` (tuned for 512 MB boards with System 7.5.5, Mac OS 8.1, Windows 3.11 / 95, `brcmfmac` Wi-Fi tuning, and RetroBoot Idle 1.1; requires a USB OTG adapter/hub for keyboard & mouse).
2. **Flash to USB or SD:** Use **balenaEtcher**, **Raspberry Pi Imager**, `dd` ([terminal examples](../manual/03-installation.md#option-e-terminal-dd-macos--linux)), or **Rufus in DD Image mode**.
   - **Windows Rufus tip:** When Rufus prompts for image mode, always select **Write in DD Image mode** (ISO mode breaks dual UEFI/BIOS boot and the `RBINSTEFI` setup folder).
   - **macOS popup warning:** Right after flashing finishes, macOS may say *"The disk you inserted was not readable by this computer."* Always click **Ignore** (or **Eject**) — **never click Initialize**, or it will erase the card/USB stick.
   - **Raspberry Pi Imager OS Customisation:** Our `rpi-imager.json` feed disables Imager's OS customisation prompts automatically (`"init_format": ""`). If flashing a custom `.img.xz` manually, decline OS customisation so `cmdline.txt` isn't modified.
3. **Boot & pick your Mac:** Start the computer from your flashed USB stick/SD card (F12/F11/F8/Esc on PCs; Option/Alt on Intel Macs; insert SD and power on for Raspberry Pi).

> **Important for Windows PCs (BitLocker Recovery Key):** Before turning off **Secure Boot** in your PC's BIOS/UEFI setup or wiping an internal drive, sign in at `https://aka.ms/myrecoverykey` on your phone or another device and save your **BitLocker Recovery Key**. Disabling Secure Boot triggers BitLocker recovery if you ever switch back to Windows. RetroBoot also flags encrypted drives as **`Windows (encrypted)`** before erasing.

## Installing on a PC or Intel Mac

### What you need

- An x86-64 PC or Intel Mac with 64-bit UEFI (`BOOTX64.EFI`), 32-bit UEFI (`BOOTIA32.EFI` + UGA framebuffer for 2006–2007 Core 2 Duo Macs — flash `retroboot-installer-7.2.3-product.iso`), or legacy BIOS firmware (**Secure Boot must be turned off**; turning off *Fast Boot* also helps USB devices initialize cleanly). Pure 32-bit x86 CPUs (such as early Core Duo / Core Solo Macs) are not supported.
- A target disk of at least **8 GiB** that RetroBoot may **erase completely**. (Note: use **Product** builds for everyday family use; **Debug** is only for developer logs.)
- Optional: Ethernet or Wi-Fi to download Macs from the built-in catalog during installation.

### 1. Start from the stick

Start the computer from your USB stick (or DVD). You will see the checkerboard and then the classic welcome window—no Linux console or text prompts appear.

<img src="../images/manual/installer-welcome.png" width="508" alt="RetroBoot Installer: Welcome to RetroBoot. This installer sets up RetroBoot and Mac OS on this computer, or updates RetroBoot on a disk that already has it. You choose the disk; nothing is erased until you confirm. Shut Down / Continue">

Nothing is erased until you explicitly confirm. **Shut Down** turns the computer off safely.

### 2. Hardware check & Wi-Fi

RetroBoot checks the display, keyboard, disks, and network, naming your Wi-Fi adapter if present. While offline, click the **Wi-Fi…** button right in the installer to join your wireless network (any network joined during install carries over automatically to the installed system).

<img src="../images/manual/installer-hardware.png" width="548" alt="Hardware Check: This computer is ready. Back / Check Again / Continue">

### 3. Choose a disk, and confirm the erase

Choose your destination drive. The installer's own USB stick, read-only media, and disks under 8 GiB are excluded. Existing OS partitions are labeled (`Windows`, **`Windows (encrypted)`** for BitLocker/Device Encryption, `Mac OS`, `Linux`, or `RetroBoot`).

<img src="../images/manual/installer-disk.png" width="544" alt="Choose a Disk with an available hard disk selected in the PC installer">

If the chosen disk already holds RetroBoot, the installer offers **Update** instead, preserving your Macs, documents, checkpoints, and settings ([Software Update](software-update.md#updating-with-the-installer-usb-disk)).

On erase confirmation, **Cancel** is always the default safe button:

<img src="../images/manual/installer-erase.png" width="428" alt="Erase disk confirmation alert with Cancel as the default button">

### 4. Choose the systems to install

**Choose Systems to Install** lists compatible Macs and Windows PCs by operating system from the built-in RetroBoot catalog (plus any **Image Servers…** or **USB disk** archives you add). Right near the top you can choose between **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7** (126 unique titles across 8 tabs in a 4-row Launcher with focused productivity/audio apps, Color Oregon Trail, Kid Pix Studio Deluxe, Zoombinis, clean ACTION Menus™, GoMac Battery Monitor & 2-second bar delay, and on-demand Virtual CDs with 0 mounted at boot) or **Clean Mac OS 9.2.2**, or check multiple Macs and set **Starts first**.

For Encarta 97 or 98, choose Windows 95 Deluxe or Windows 98 SE Deluxe respectively. Both editions include the encyclopedia on disk. To play LEGO Island, select **Windows 98 SE Deluxe** from the Internet catalog. The v5 download includes the sound fix. After Windows starts, open **Games → 3dfx 3D Games → LEGO Island**.

| Source | Where the system comes from |
| --- | --- |
| On this disc | Pre-bundled Macs in private custom installer images |
| Internet | The built-in RetroBoot 29-Mac library (free, public HTTPS, SHA-256 verified) |
| Image Servers… | Additional custom HTTPS catalogs (such as ClassicMac) |
| USB disk | `.tar.gz` machine archives on an attached USB stick |

<img src="../images/manual/installer-macs.png" width="586" alt="Choose Systems to Install lists available Macs, Image Servers and Install RetroBoot Only">

If you want to set up the computer first and choose between **Classic Mac & Mac OS X**, **Apple / Bandai Pippin**, or **Windows 3.11 / 95 / 98** on first boot, choose **Install RetroBoot Only…**. Selecting **Mac OS X 10.4 Tiger** in the installer recommends **Power Mac G5 (`PowerMac7,3`) + ATI Radeon 9800** with a guided Copyright & ROM download walkthrough (**10.3.9 Panther** runs on Power Mac G4).

### 5. Display & Time Zone

RetroBoot picks the largest integer pixel scale (`1×`–`4×`) that keeps the Mac screen at least 720 × 540. You can test another resolution with **Try Resolution** (auto-reverts in 14 seconds if not kept), then confirm your auto-detected city or pick another region in **Time Zone** (with a **Detect** button and live local time preview).

<img src="../images/manual/installer-display.png" width="528" alt="Display check showing current resolution and pixel scale">

<img src="../images/manual/installer-timezone.png" width="548" alt="Time Zone selector with region filter and city search">

### 6. Network & Web Access (optional)

When connected, the installer's **Network** screen (matching **Network & Web Access** shown below) displays a local HTTPS URL, a 6-digit pairing code, a **QR code**, and the certificate SHA-256 fingerprint so you can monitor progress from a phone camera.

<img src="../images/manual/panel-network-web-access.png" width="588" alt="Network and web access window showing local HTTPS URL, example pairing code, QR code, and certificate SHA-256 fingerprint">

### 7. Install & Restart

RetroBoot formats five partitions (`RBEFI` 256 MiB, `BIOSBOOT` 1 MiB, `RBROOT_A` 3 GiB, `RBROOT_B` 3 GiB for seamless OTA updates, and `RBDATA` XFS reflink for Macs, checkpoints, and `RetroBoot Share`) and shows live transfer speed and remaining time while copying and unpacking Macs. Every imported Mac automatically gets a golden **Fresh Install** checkpoint.

<img src="../images/manual/installer-progress.png" width="520" alt="RetroBoot Installer progress showing partition setup, download speed, and remaining time">

When installation completes, pull the USB stick out and click **Restart** to boot directly into your Mac Finder!

<img src="../images/manual/installer-done.png" width="428" alt="RetroBoot is installed: remove installation media and restart">

<img src="../images/manual/finder-mega-deluxe-v7.png" width="640" alt="Mac OS 9.2.2 Mega Deluxe v7 Finder with focused 4-row 8-tab Launcher and clean ACTION Menus">

### Running in VirtualBox

Verified on VirtualBox 6.0 and 7.1 (`x86_64` host):

1. Create a **64-bit Linux** VM (for example **Debian (64-bit)** or **Other Linux (64-bit)**) with at least **1024 MiB RAM** (**2048 MiB+** recommended), **I/O APIC enabled**, **VMSVGA** graphics with **128 MB Video Memory** (avoid **VBoxVGA** and **VBoxSVGA**, which are 2D-only and can flash on mouse movement), and at least an **8 GiB** target disk. Do not pick 32-bit or **Mac OS X (32-bit)** guest profiles (`x86_64` CPU required). On **VirtualBox 7.0+**, enabling **3D Acceleration** with **VMSVGA** exposes Mesa **SVGA3D** (`vmwgfx`) hardware 3D; VirtualBox **6.0** `VMSVGA` lacks Linux SVGA3D render-node support and uses built-in software graphics cleanly. Mainline `vboxguest` and `vmwgfx`/`vboxvideo` are already built into RetroBoot (`VBoxLinuxAdditions.run` is not needed; use **RetroBoot Share** or **Web Files** for file transfer).
2. **Preferred boot media:** Attach `retroboot-installer-7.2.3-product.iso` to the IDE/SATA optical drive, or convert the extracted `.img` to a raw VMDK (`VBoxManage internalcommands createrawvmdk`) on SATA/IDE — both boot in UEFI and BIOS modes.
3. **If booting the Universal `.img` over VirtualBox USB:** VirtualBox's UEFI firmware loads EHCI (USB 2.0) and xHCI (USB 3.0) drivers, **not** USB 1.1 OHCI. Leaving USB 1.1 (OHCI) active prevents VirtualBox UEFI from seeing the USB stick (`No bootable option` / `No mapping found` in the EFI shell). Either enable **USB 2.0 (EHCI)** or **USB 3.0 (xHCI)** *and* disable OHCI, or boot from the `.iso` / SATA raw VMDK instead.
4. **Opening RetroBoot:** VirtualBox does not pass **Ctrl+Alt+Delete** from the keyboard. Choose **Input → Keyboard → Insert Ctrl-Alt-Del** (or press **Host+Delete**; Host is Right Ctrl by default). In the window that opens you can set **Display & Sound → Keyboard → Recovery keys** to **Control-Shift-Delete**, **F12**, **F13** or **Pause/Break** instead.
5. **Mac OS X 10.2 Jaguar:** RetroBoot `5.2.1` and later move Jaguar's cursor with VirtualBox's **Mouse Integration** pointer. On `5.2.0` and earlier the cursor does not follow it; untick **Input → Mouse Integration** there (release the captured mouse with the Host key).
6. **Web Access networking:** VirtualBox defaults to **NAT**, which gives the VM an isolated `10.0.2.15` address that blocks incoming browser connections and `retroboot.local` from your host computer. To open Web Access, switch the VM's **Network → Attached to** setting from **NAT** to **Bridged Adapter**, or keep **NAT** and add a **Port Forwarding** rule such as Host Port `8443` → Guest Port `443` and open `https://localhost:8443/`.

## Installing on Raspberry Pi

On a Raspberry Pi 4, Pi 5, Pi 400, CM4, or Zero 2 W, flashing the SD image creates a ready-to-boot card—just insert it and power on (`SETUP.txt` on the card explains display presets and Wi-Fi). RetroBoot grows `RBDATA` automatically on first boot. For detailed display presets (DSI/DPI), see [Raspberry Pi displays](../manual/06-display-and-3d-graphics.md#raspberry-pi-displays-pi-display).

- Note on the **Universal `.img.xz`**: a single universal stick/SD card can boot both an x86-64 PC and a Raspberry Pi 4/5, and supports installing onto the card's own free space or a second disk.

## Wi-Fi without typing on the computer (`network.conf`)

Both the PC installer's **RBINSTEFI** FAT partition and the Raspberry Pi's **RETROBOOT** FAT boot partition contain `retroboot/network.conf.example` and `SETUP.txt`—visible when plugged into any Windows, Mac, or Linux computer. Rename `network.conf.example` to `retroboot/network.conf` and edit with plain text:

```
WIFI_SSID=My Network
WIFI_PASSWORD=my wifi password
```

| Setting | Meaning |
| --- | --- |
| `WIFI_SSID` | Network name (1–32 bytes). Required |
| `WIFI_PASSWORD` | Password (8–63 characters). Omit for open networks |
| `WIFI_SECURITY` | `wpa-psk` (WPA/WPA2/WPA2-3 mixed; default), `sae` (WPA3-only) or `open` |
| `WIFI_HIDDEN` | `yes` for hidden SSIDs |

RetroBoot imports the profile automatically once, carries it onto the installed system, and never logs or displays the password.

## If something goes wrong

If installation fails, RetroBoot shows an evidence ID (see [Troubleshooting](../manual/11-updates-recovery-and-troubleshooting.md)). Nothing half-installed is left bootable—you can adjust settings or restart the installer cleanly.

Next: [First start and setup](first-start.md) or [Families & kids guide](families-and-kids.md).
