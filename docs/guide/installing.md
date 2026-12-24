# Installing RetroBoot

You can finish setup on the computer itself. Connect to the Internet for downloads, plug in a USB disk with a RetroBoot archive, or install RetroBoot and add a system later. A dedicated Raspberry Pi image starts directly from its card.

## Quick 3-step overview

1. **Download:** Pick your installer from the [RetroBoot 7.7.1 downloads portal](https://mcchord.net/retroboot-downloads/):
   - **x86-64 PC or Intel Mac:** download `retroboot-installer-7.7.1-product.iso` (USB/DVD; **required for 2006–2007 32-bit EFI Intel Macs** via its 36 MB FAT32 `BOOTIA32.EFI` ESP) or `retroboot-installer-7.7.1-universal-product.img.xz` (universal MBR USB/SD image for 64-bit UEFI/BIOS PCs plus Raspberry Pi 4/5).
   - **Raspberry Pi 4, Pi 5, Pi 400, CM4:** open **Raspberry Pi Imager**, add custom repository URL `https://mcchord.net/retroboot-downloads/rpi-imager.json` (or download `retroboot-7.7.1-rpi-product.img.xz` directly).
   - **Raspberry Pi Zero 2 W:** download `retroboot-7.7.1-rpi-zero2w-product.img.xz` (tuned for 512 MB boards with System 7.5.5, Mac OS 8.1, Windows 3.11 / 95, `brcmfmac` Wi-Fi tuning, and RetroBoot Idle 1.1; requires a USB OTG adapter/hub for keyboard & mouse).
2. **Flash to USB or SD:** Use **balenaEtcher**, **Raspberry Pi Imager**, `dd` ([terminal examples](../manual/03-installation.md#option-e-terminal-dd-macos--linux)), or **Rufus in DD Image mode**.
   - **Windows Rufus tip:** When Rufus prompts for image mode, always select **Write in DD Image mode** (ISO mode breaks dual UEFI/BIOS boot and the `RBINSTEFI` setup folder).
   - **macOS popup warning:** Right after flashing finishes, macOS may say *"The disk you inserted was not readable by this computer."* Always click **Ignore** (or **Eject**) — **never click Initialize**, or it will erase the card/USB stick.
   - **Raspberry Pi Imager OS Customisation:** Our `rpi-imager.json` feed disables Imager's OS customisation prompts automatically (`"init_format": ""`). If flashing a custom `.img.xz` manually, decline OS customisation so `cmdline.txt` isn't modified.
3. **Boot & choose a system:** Start the computer from your flashed USB stick/SD card (F12/F11/F8/Esc on PCs; Option/Alt on Intel Macs; insert SD and power on for Raspberry Pi).

> **Important for Windows PCs (BitLocker Recovery Key):** Before turning off **Secure Boot** in your PC's BIOS/UEFI setup or wiping an internal drive, sign in at `https://aka.ms/myrecoverykey` on your phone or another device and save your **BitLocker Recovery Key**. Disabling Secure Boot triggers BitLocker recovery if you ever switch back to Windows. RetroBoot also flags encrypted drives as **`Windows (encrypted)`** before erasing.

## Installing on a PC or Intel Mac

After installation, open **Ctrl+Alt+Delete → Battery** to check [lid behavior](../manual/05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) on a supported laptop.

### What you need

- An x86-64 PC or Intel Mac with 64-bit UEFI (`BOOTX64.EFI`), 32-bit UEFI (`BOOTIA32.EFI` + UGA framebuffer for 2006–2007 Core 2 Duo Macs — flash `retroboot-installer-7.7.1-product.iso`), or legacy BIOS firmware (**Secure Boot must be turned off**; turning off *Fast Boot* also helps USB devices initialize cleanly). Pure 32-bit x86 CPUs (such as early Core Duo / Core Solo Macs) are not supported.
- For a separate disk installation, a writable disk of at least **8 GiB** that RetroBoot may **erase completely**. You can also run from the installer stick. (Note: use **Product** builds for everyday family use; **Debug** is only for developer logs.)
- Optional: Ethernet or Wi-Fi to download Macs from the built-in catalog during installation.

### 1. Start from the stick

Start the computer from your USB stick (or DVD). You will see the checkerboard and then the classic welcome window—no Linux console or text prompts appear.

<img src="../images/manual/installer-welcome.png" width="508" alt="Welcome to RetroBoot with Wi-Fi, Shut Down and Continue">

Choose **Wi-Fi…** to scan and join a network. If the adapter is still starting, choose **Scan Again**. Choose **Done** to return to setup. Ethernet and offline setup are also available.

### 2. Hardware check & Wi-Fi

RetroBoot checks the display, keyboard, disks, and network, naming your Wi-Fi adapter if present. Use **Wi-Fi…** if available. A network you join carries over after installation. If no writable disk appears, connect one with at least 8 GiB and choose **Check Again**.

<img src="../images/manual/installer-hardware.png" width="548" alt="Hardware Check: This computer is ready. Back / Check Again / Continue">

### 3. Choose a destination

With a writable [PC ISO stick](../manual/03-installation.md#use-the-installer-stick), **Run from USB** saves systems, settings and files on the same stick. Choose **Set Up USB**, leave the stick connected and boot from it again. On UEFI, hold Shift as the RetroBoot box appears over the checkerboard to open the installer again. Use [Software Update](software-update.md) to update the stick. Shut down before removing it. Your internal disk stays unchanged.

**Save Images to USB** downloads verified archives for later installations. Restart the installer and choose the saved **RBUSB** images to install offline. These options need at least 2 GiB free after the ISO plus space for your systems.

<img src="../images/manual/installer-usb.png" width="540" alt="USB startup and download choices above a separate disk">

### Install on another disk

Choose your destination drive. Whole-disk installation requires a separate writable disk of at least 8 GiB. Existing OS partitions are labeled (`Windows`, **`Windows (encrypted)`** for BitLocker/Device Encryption, `Mac OS`, `Linux`, or `RetroBoot`).

<img src="../images/manual/installer-disk.png" width="544" alt="Choose a Disk with an available hard disk selected in the PC installer">

If the chosen disk already holds RetroBoot, the installer offers **Update** instead, preserving your Macs, documents, checkpoints, and settings ([Software Update](software-update.md#updating-with-the-installer-usb-disk)).

Check the model, capacity, contents and serial number ending when shown. If two disks look alike, disconnect the one you want to keep and rescan. **Cancel** is the default. **Erase and Continue** takes you to system selection. The installer waits for a second confirmation before writing.

<img src="../images/manual/installer-erase.png" width="428" alt="Erase confirmation with the disk model, capacity and serial number ending">

### 4. Choose the systems to install

- **Mac OS 9.2.2 (Clean)** has a smaller download and a basic desktop. **Mega Deluxe** includes apps and games. Check the download size and space needed before continuing.
- **Browse all** opens the full list. Choose a different system to replace the initial suggestion. Check more than one to install several and choose which **Starts first**. Review the selected systems before continuing. For Windows, read the license notice. For [Windows 3.11 Mega Deluxe](../manual/14-windows-311-95-98.md#windows-311-mega-deluxe-v3), allow 924 MB of free space for a new download and installation. On supported computers, allow 6.31 GB free for **Windows 98 SE Deluxe v7** or 6.64 GB for **Mega Deluxe v3** with the [Kids folder](families-and-kids.md#use-the-kids-folder-on-windows-98). The Windows editions in this list need no separate video ROM.
- **Install RetroBoot Only…** lets you choose after restart. Use this for Pippin or when no download or USB archive is available.

<img src="../images/manual/installer-macs.png" width="586" alt="Mac editions with download sizes and the option to install RetroBoot alone">

### 5. Check the clock and review the disk

Check the local time. Search for a city or select a region. Use **Display…** to preview another resolution or **Network…** to change connections. These are optional. Choose **Continue**, read the disk details again, then choose **Erase and Install** only if everything on that disk can be lost. **Back** is the default.

<img src="../images/manual/installer-timezone.png" width="548" alt="Time Zone with city search, Display and Network">

### 6. Finish installation

Leave the computer on while RetroBoot copies files. **Stop Download** interrupts only the current transfer. For a whole-disk installation the destination has already been erased. Reconnect and choose **Try Again** or **Skip** to finish without the failed system. Follow the instruction to remove or keep the installer media, then [start your system](first-start.md).

<img src="../images/manual/installer-done.png" width="428" alt="Restart instructions and the system that will start">

### Running in VirtualBox

Verified on VirtualBox 6.0 and 7.1 (`x86_64` host):

1. Create a **64-bit Linux** VM (for example **Debian (64-bit)** or **Other Linux (64-bit)**) with at least **1024 MiB RAM** (**2048 MiB+** recommended), **I/O APIC enabled**, **VMSVGA** graphics with **128 MB Video Memory** (avoid **VBoxVGA** and **VBoxSVGA**, which are 2D-only and can flash on mouse movement), and at least an **8 GiB** target disk. Do not pick 32-bit or **Mac OS X (32-bit)** guest profiles (`x86_64` CPU required). On **VirtualBox 7.0+**, enabling **3D Acceleration** with **VMSVGA** exposes Mesa **SVGA3D** (`vmwgfx`) hardware 3D; VirtualBox **6.0** `VMSVGA` lacks Linux SVGA3D render-node support and uses built-in software graphics cleanly. Mainline `vboxguest` and `vmwgfx`/`vboxvideo` are already built into RetroBoot (`VBoxLinuxAdditions.run` is not needed; use **RetroBoot Share** or **Web Files** for file transfer).
2. **Preferred boot media:** Attach `retroboot-installer-7.7.1-product.iso` to the IDE/SATA optical drive, or convert the extracted `.img` to a raw VMDK (`VBoxManage internalcommands createrawvmdk`) on SATA/IDE — both boot in UEFI and BIOS modes.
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
