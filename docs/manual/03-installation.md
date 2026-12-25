[← Previous](02-architecture-how-it-works.md) · [Table of Contents](README.md) · [Next →](04-first-start-and-mac-library.md)

# Chapter 3: Installing RetroBoot

You can install RetroBoot onto an x86-64 PC, an Intel Mac, a Raspberry Pi 4/5/400/CM4/CM5, a Raspberry Pi Zero 2 W, or a Planet Computers Gemini PDA. All **29 ready-to-run Mac editions**—including **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7**, **Clean Mac OS 9.2.2**, 68k System 7.5.5/8.1 (with **Mac OS 8.1 Mega Deluxe**), **Mac OS 8.6 Deluxe (Power Mac 7500)**, Compact 68k Deluxe editions, and Mac OS X Jaguar/Panther (G4) plus **Mac OS X 10.4 Tiger (Power Mac G5 + ATI Radeon 9800)**—alongside **Apple / Bandai Pippin** and **Windows 3.11 / 95 / 98 PC** setup are built straight into RetroBoot's unified OOBE wizard and HTTPS catalogs.

---

## Step 1: Download & Verify RetroBoot

Match the version in each command to the file you downloaded. Verify the image against the [7.7.4 checksums](https://github.com/amcchord/RetroBoot/releases/tag/v7.7.4).

Download the release image and its `.sha256` checksum file from the [RetroBoot 7.7.4 downloads portal](https://mcchord.net/retroboot-downloads/). Choose **Product** (`-product`) builds for everyday use; **Debug** (`-debug`) builds are only for developer SSH and serial-console bring-up.

| Target Platform | File / URL | Medium & Notes |
| --- | --- | --- |
| **x86-64 PC & Intel Mac** | `retroboot-installer-7.7.4-product.iso` | Hybrid 64-bit/32-bit UEFI (36 MB FAT32 ESP with `BOOTIA32.EFI` + `BOOTX64.EFI`) + Legacy BIOS installer ISO; **required on 2006–2007 32-bit EFI Intel Macs** |
| **Universal (x86-64 PC + Raspberry Pi 4/5)** | `retroboot-installer-7.7.4-universal-product.img.xz` | Single MBR raw image (`0x0c` for Pi 4 compatibility) booting 64-bit/32-bit UEFI & BIOS PCs plus Pi 4/5 from USB or microSD |
| **Raspberry Pi 4 / 5 / 400 / CM4 / CM5** | `retroboot-7.7.4-rpi-product.img.xz` | Ready-to-flash GPT SD/SSD image (or use Raspberry Pi Imager feed below) |
| **Raspberry Pi Imager Feed** | `https://mcchord.net/retroboot-downloads/rpi-imager.json` | Custom OS list URL for Raspberry Pi Imager (`"init_format": ""` disables OS customization) |
| **Raspberry Pi Zero 2 W (512 MB)** | `retroboot-7.7.4-rpi-zero2w-product.img.xz` | Ready-to-flash 4-partition MBR SD image tuned for 68040 System 7.5.5 & Mac OS 8.1 plus Windows 3.11 / 95 (with A/B `tryboot` updates, OTG mouse fix, `brcmfmac` Wi-Fi tuning & RetroBoot Idle 1.1) |
| **Planet Computers Gemini PDA** | `retroboot-7.7.4-gemini.tar` | Tarball extracted under Gemian; installs A/B slots (`/retroboot`, `/retroboot-b`, `/retroboot-data`) + `boot.img` via `gemini-install.sh` |

### Verify SHA-256 Checksums

Always verify your download before flashing:

**macOS (Terminal):**

```sh
shasum -a 256 -c retroboot-installer-7.7.4-product.iso.sha256
```

**Linux (Terminal):**

```sh
sha256sum -c retroboot-installer-7.7.4-product.iso.sha256
```

**Windows (PowerShell):**

```powershell
Get-FileHash .\retroboot-installer-7.7.4-product.iso -Algorithm SHA256
Get-Content .\retroboot-installer-7.7.4-product.iso.sha256
```

Confirm the printed 64-character hexadecimal digest matches the `.sha256` file identically.

---

## Step 2: Flash Your USB Stick or microSD Card

RetroBoot installation media use hybrid partition tables (`RBINSTEFI` FAT32 + `RETROBOOT` ISO 9660/GPT/MBR). You **must** use a raw block-writing tool—file-copy tools such as Ventoy or Rufus ISO mode break hybrid boot and hide `RBINSTEFI`.

> [!WARNING]
> **macOS popup warning:** Immediately after flashing finishes, macOS often displays *"The disk you inserted was not readable by this computer."* Always click **Ignore** (or **Eject**). **Never click Initialize**, or macOS will overwrite the freshly flashed partition table.

### Option A: balenaEtcher (Windows, macOS, Linux)

1. Open **balenaEtcher** and click **Flash from file**.
2. Select `retroboot-installer-7.7.4-product.iso`, `retroboot-installer-7.7.4-universal-product.img.xz`, or the Raspberry Pi `.img.xz` directly (Etcher decompresses `.xz` automatically).
3. Click **Select target**, choose your USB stick or microSD card, and click **Flash!**.

### Option B: Raspberry Pi Imager (Recommended for Raspberry Pi)

1. Open **Raspberry Pi Imager**.
2. To load RetroBoot's curated feed directly, pass `--repo https://mcchord.net/retroboot-downloads/rpi-imager.json` when launching Imager (or add it under custom repositories), then pick **RetroBoot 7.7.4**.
   - Alternatively, click **Choose OS → Use custom** and select your downloaded `.img.xz` file manually.
3. Choose your microSD card under **Choose Storage** (16 GB or larger).
4. **Leave OS Customisation OFF.** The `rpi-imager.json` feed disables Imager's customization dialog automatically (`"init_format": ""`); if flashing manually, click **No** when prompted to apply OS customisation so Imager does not alter `cmdline.txt`.

### Option C: Fedora Media Writer (Windows, macOS, Linux)

1. Open **Fedora Media Writer** and select **Select .iso file** (also works with decompressed `.img` files).
2. Choose your downloaded RetroBoot image and target USB/SD drive, then click **Write**.

### Option D: Rufus on Windows (DD Image Mode Required)

1. Open **Rufus**, select your USB drive under **Device**, and click **SELECT** to pick `retroboot-installer-7.7.4-product.iso` (or an extracted `.img`).
2. Click **START**.
3. When Rufus displays the *ISOHybrid image detected* prompt, **always choose `Write in DD Image mode`** and click **OK**. (Choosing *ISO Image mode* breaks hybrid UEFI/BIOS boot and `RBINSTEFI`.)

### Option E: Terminal `dd` (macOS & Linux)

**macOS:**

```sh
diskutil list
diskutil unmountDisk /dev/diskN
# For .iso:
sudo dd if=retroboot-installer-7.7.4-product.iso of=/dev/rdiskN bs=4m
# Or for .img.xz (requires xz installed):
xz -dc retroboot-installer-7.7.4-universal-product.img.xz | sudo dd of=/dev/rdiskN bs=4m
diskutil eject /dev/diskN
```

**Linux:**

```sh
lsblk -o NAME,SIZE,MODEL,TRAN
# For .iso:
sudo dd if=retroboot-installer-7.7.4-product.iso of=/dev/sdX bs=4M conv=fsync status=progress
# Or for .img.xz:
xzcat retroboot-7.7.4-rpi-product.img.xz | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
sync
```

---

## Step 3: Firmware Prep & Windows BitLocker Warning

> [!CAUTION]
> **Windows BitLocker Recovery Key (`aka.ms/myrecoverykey`):** Before changing firmware settings or erasing any internal drive on a Windows PC, sign in to **`https://aka.ms/myrecoverykey`** from your phone or another computer and save your **BitLocker Recovery Key**. Turning off Secure Boot triggers BitLocker recovery if you ever switch back to Windows on another drive. RetroBoot also labels BitLocker-protected partitions as **`Windows (encrypted)`** in the disk picker.

Before booting the installer on an x86-64 PC or Intel Mac:

- **PC BIOS / UEFI Setup:**
  - Set **Secure Boot = Disabled / Off** (RetroBoot's GRUB bootloader and kernel are not Secure Boot signed).
  - Set **Fast Boot = Disabled / Off** (ensures USB keyboards, mice, and flash drives initialize reliably at power-on).
  - Open the one-time boot menu at startup (`F12`, `F11`, `F10`, `F8`, or `Esc` depending on motherboard/laptop vendor) and select your flashed USB stick (UEFI or Legacy BIOS).
- **Intel Mac:** Hold the **Option (`⌥`)** key immediately after powering on, then select **EFI Boot** from the Mac Startup Manager. RetroBoot's PC `.iso` includes both 64-bit (`BOOTX64.EFI`) and 32-bit (`BOOTIA32.EFI` + `efi_uga`) UEFI loaders inside a spec-compliant 36 MB FAT32 EFI System Partition (`EF00`), so **2006–2007 Core 2 Duo Macs with 32-bit EFI should flash `retroboot-installer-7.7.4-product.iso`** rather than the Universal `.img.xz` (which uses MBR `0x0c` for Raspberry Pi 4 compatibility); earlier 32-bit-only Core Duo / Core Solo CPUs cannot run RetroBoot's `x86_64` kernel.
- **Raspberry Pi 4:** Verify your Pi 4 bootloader EEPROM is dated **2020-09-03 or newer** before booting the GPT SD card (`retroboot-7.7.4-rpi-product.img.xz`). If you have an older EEPROM, run Raspberry Pi Imager's *Misc utility images → Bootloader* update first. (The Universal `.img.xz` uses MBR and boots on any Pi 4 EEPROM.)

### VirtualBox VM Setup (6.0 & 7.1+)

When testing RetroBoot inside Oracle VirtualBox on an `x86_64` host:

- **Use a 64-bit Linux profile & `VMSVGA` graphics:** Pick **Debian (64-bit)** or **Other Linux (64-bit)** with `>= 1024 MiB` RAM (`2048 MiB+` recommended), **I/O APIC enabled**, **VMSVGA** graphics controller with **128 MB Video Memory** (avoid **VBoxVGA** and **VBoxSVGA**, which are 2D-only for RetroBoot and can flash on mouse movement), and an `>= 8 GiB` target VDI/VMDK. Do **not** pick 32-bit templates such as **Mac OS X (32-bit)**.
  - **VirtualBox 3D Acceleration (`SVGA3D`):** On **VirtualBox 7.0 or newer**, selecting **VMSVGA** + **Enable 3D Acceleration** + **128 MB Video Memory** exposes a real Mesa **SVGA3D** render node (`vmwgfx`), enabling hardware 3D acceleration for ATI Radeon emulation. VirtualBox **6.0** `VMSVGA` lacks full Linux SVGA3D render-node support, so RetroBoot safely uses built-in software graphics and explains why in **Diagnostics** and **Display & Sound**.
  - **Built-in mainline drivers (no Guest Additions ISO needed):** Debian 13 dropped `virtualbox-guest-utils` and RetroBoot runs without X11 or Wayland, relying on mainline kernel drivers (`vboxguest`, `vmwgfx`, `vboxvideo`) surfaced in **Diagnostics**. Never run `VBoxLinuxAdditions.run`; transfer files with **RetroBoot Share** or **Web Files**.
- **Attach ISO or SATA/IDE disk:** `retroboot-installer-7.7.4-product.iso` or a raw VMDK wrapping the extracted `.img` (`VBoxManage internalcommands createrawvmdk`) on SATA or IDE boots cleanly in both UEFI and Legacy BIOS modes.
- **USB stick / Universal `.img` caveat:** VirtualBox's UEFI firmware loads USB 2.0 (`EhciDxe`) and USB 3.0 (`XhciDxe`) drivers, **not** USB 1.1 (`OhciDxe`). If you attach the `.img` via VirtualBox virtual USB with OHCI left enabled, VirtualBox UEFI stops at `No bootable option` / `UEFI Interactive Shell` (`Error. No mapping found`). Enable **USB 2.0 (EHCI)** or **USB 3.0 (xHCI)** *with OHCI disabled*, or attach via ISO/SATA instead.
- **Recovery keys in a VM window:** VirtualBox does not pass **Ctrl+Alt+Delete** from the keyboard. Use **Input → Keyboard → Insert Ctrl-Alt-Del** (or **Host+Delete**; Host is Right Ctrl by default) to open the RetroBoot window, then optionally pick **Control-Shift-Delete**, **F12**, **F13**, or **Pause/Break** under **Display & Sound → Keyboard → Recovery keys** (see [Chapter 11](11-updates-recovery-and-troubleshooting.md#recovery-key-chord-ctrlaltdelete)).
- **Mac OS X 10.2 Jaguar and Mouse Integration:** RetroBoot `5.2.1` and later move Jaguar's cursor with VirtualBox's **Mouse Integration** pointer. RetroBoot `5.2.0` and earlier cannot; untick **Input → Mouse Integration** there (see the FAQ in [Chapter 11](11-updates-recovery-and-troubleshooting.md#frequently-asked-questions)).
- **Web Access networking (Bridged Adapter or NAT port forwarding):** VirtualBox defaults to **NAT**, which assigns an isolated `10.0.2.15` address that blocks incoming browser connections and `retroboot.local` from the host. Switch the VM's **Network → Attached to** setting from **NAT** to **Bridged Adapter**, or keep **NAT** and add a **Port Forwarding** rule (such as Host Port `8443` → Guest Port `443`) and open `https://localhost:8443/`.

---

## Optional: Headless Wi-Fi Pre-Provisioning (`retroboot/network.conf`)

If you want RetroBoot to join your Wi-Fi network automatically without typing a password on the target machine, plug the flashed USB stick or SD card back into your desktop computer. Look for the FAT32 partition named **`RBINSTEFI`** (on installer USB/Universal sticks) or **`RETROBOOT`** (on Raspberry Pi SD cards).

Inside the `retroboot/` folder, rename `network.conf.example` to **`network.conf`** and edit it with a plain text editor:

```ini
WIFI_SSID=Your-Network-Name
WIFI_PASSWORD=your-wifi-passphrase
# WIFI_SECURITY=wpa-psk
# WIFI_HIDDEN=no
# WIFI_COUNTRY=US
```

| Key | Accepted Values | Notes |
| --- | --- | --- |
| `WIFI_SSID` | `1–32` UTF-8 bytes | **Required.** Exact wireless network name |
| `WIFI_PASSWORD` | `8–63` characters (or 64 hex chars) | Required for `wpa-psk` and `sae`; omit for `open` networks |
| `WIFI_SECURITY` | `wpa-psk` (default), `sae` (WPA3-only), `open` | Defaults to `wpa-psk` when a password is set |
| `WIFI_HIDDEN` | `no` (default), `yes` | Set `yes` if the access point does not broadcast its SSID |
| `WIFI_COUNTRY` | Two-letter ISO 3166-1 code (e.g., `US`, `GB`, `DE`) | Optional Wi-Fi regulatory country (`iw reg set`); otherwise derived automatically from your time zone |

RetroBoot imports `network.conf` automatically into root-only `0600` NetworkManager storage (`/var/lib/retroboot/network/connections/`), carries the profile onto the installed system, and never logs or displays the password. Delete `retroboot/network.conf` from your USB installer stick after installation completes so the plaintext passphrase does not remain on removable media.

---

## Installation Path & Provisioning Flow

```mermaid
flowchart TD
    DL["Download & Verify RetroBoot 7.7.4 (SHA-256)"] --> Target{"Select Hardware Target"}

    Target -->|"x86-64 PC or Intel Mac"| ISO["Flash product.iso (Etcher / Rufus DD / Fedora Media Writer / dd)"]
    Target -->|"Dual-Arch Stick or Pi 4/5 Free Space"| Univ["Flash universal-product.img.xz"]
    Target -->|"Raspberry Pi 4/5 or Zero 2 W SD Card"| PiSD["Flash rpi-product or zero2w-product (Pi Imager / Etcher / dd)"]
    Target -->|"Planet Computers Gemini PDA"| Gem["Extract retroboot-7.7.4-gemini.tar under Gemian"]

    ISO --> OptWifi["Optional: Add retroboot/network.conf to RBINSTEFI"]
    Univ --> OptWifi
    PiSD --> OptWifiPi["Optional: Add retroboot/network.conf & display.txt to RETROBOOT"]

    OptWifi --> BootPC["Boot with Secure Boot OFF & Fast Boot OFF"]
    BootPC --> Walk["Walk Through Installer (Hardware -> Disk -> Systems -> Time Zone -> Review)"]
    Walk --> InstallDisk["install-to-disk Formats GPT & Copies Macs to RBDATA"]
    InstallDisk --> FinderPC["Remove Media & Restart -> Mac OS / Pippin / Windows / OOBE"]

    OptWifiPi --> BootPi["Insert Card & Power On Pi (RBDATA Expands Automatically)"]
    BootPi --> PiReady["Setup (Welcome -> Time Zone -> Choose a system)"]

    Gem --> GemCmd["Run gemini-install.sh (--verify, --keep-data --activate)"]
    GemCmd --> GemBoot["Reboot Directly into RetroBoot on Gemini PDA"]
```

---

## PC & Intel Mac Installer Walkthrough

Boot from the USB stick. The setup examples from Hardware Check through Restart are panel renders with sample data from the current source tree. After your computer's firmware logo, the RetroBoot checkerboard appears with the Mac OS 9.2-style *Welcome to RetroBoot* startup box while the live environment loads silently underneath.

### 1. Welcome to RetroBoot

Choose **Wi-Fi…** to scan for networks before selecting a disk. Select a network, enter its password if requested, choose **Join**, then **Done**. If the adapter is still starting, choose **Scan Again**. You can also use Ethernet or continue offline.

<img src="../images/manual/installer-welcome.png" width="508" alt="Installer welcome screen with Wi-Fi, Shut Down and Continue">

### 2. Hardware Check & Wi-Fi

You can continue as soon as RetroBoot finds a usable disk. To download a system, connect Ethernet or use **Wi-Fi…** if available. RetroBoot carries the network over to a disk installation or **Run from USB**. You can also use a USB archive or choose a system later. If no disk qualifies, connect a writable drive with at least 8 GiB and choose **Check Again**. Leave extra room for your systems.

<img src="../images/manual/installer-hardware.png" width="548" alt="Hardware Check screen showing the disk count and optional Wi-Fi setup">

### Use the installer stick

Write the **PC or Intel Mac ISO** directly to a spare USB stick. Flashing erases the stick. Use DD Image mode with Rufus. This feature needs a writable stick with at least 2 GiB free after the installer. A DVD, virtual CD, copied ISO file or universal PC/Pi image does not offer these PC USB options.

At **Choose a Disk**, select one of the first two rows. Neither option changes your internal disk. If the rows are missing, go back and choose **Check Again**. Do not select the internal drive to try RetroBoot.

- **Save Images to USB** keeps the installer as the default. Choose one or more systems, then **Save Images**. After the download finishes, restart. For offline setup select **Run from USB** or a separate destination and choose the saved systems labeled **USB disk “RBUSB”**. RetroBoot checks each saved archive again before unpacking it.
- **Run from USB** makes the stick start RetroBoot on subsequent boots. Choose downloaded or saved systems, or **Install RetroBoot Only…** to decide later. Set the time zone and confirm **Set Up USB**. Restart with the stick connected and use your computer’s boot menu to select it again if necessary.

<img src="../images/manual/installer-usb.png" width="540" alt="Choose a Disk with Run from USB and Save Images to USB above a separate SSD">

The picker shows how much space is available. To run a saved image you need room for both the archive and the expanded system. Running systems, files, settings and saved Wi-Fi profiles stay on the stick. Keep it private and connected until shutdown. **Save Images to USB** alone does not store your Wi-Fi password.

**Return to the installer.** On UEFI, press and hold either Shift key as the RetroBoot startup box appears over the gray checkerboard. Keep holding until the installer opens. If you held Shift at power-on, release it and press it again as the box appears. The installer opens for this startup only. If you see the startup menu instead, choose **Open the RetroBoot Installer**. On legacy BIOS, hold Shift at power-on to open that menu. Let the first restart after an update finish before using this shortcut.

**Update the stick.** Choose **Ctrl+Alt+Delete → Software Update → Check for Updates**. Leave the stick connected through the restart. See [portable updates and 7.6.0 sticks](../guide/upgrading.md). Reflashing erases your systems and files.

To start your usual operating system, shut down RetroBoot, remove the stick and power on.

### 3. Install on a separate disk

Select the target drive (`>= 8 GiB`). Only a separate writable drive can be selected for a whole-disk installation. Existing operating systems are labeled (`Windows`, **`Windows (encrypted)`** for BitLocker/Device Encryption, `Mac OS`, `Linux`, or `RetroBoot`).

- If the selected drive already has RetroBoot installed, the installer offers **Update** (default) to upgrade the inactive OS slot while preserving all Macs, checkpoints, Wi-Fi profiles, and settings.
- Check model, size, contents and the serial number ending if available. Disconnect any drive you cannot distinguish and rescan. **Cancel** is the default. **Erase and Continue** opens system selection. A final review follows before any erase.

<img src="../images/manual/installer-disk.png" width="544" alt="Choose a Disk window listing eligible storage drives and partition summaries">

<img src="../images/manual/installer-erase.png" width="428" alt="Erase Disk confirmation alert with Cancel as the default button">

### 4. Choose Systems to Install

**Mac OS 9.2.2 (Clean)** starts with a basic desktop. **Mega Deluxe** adds apps and games including Kid Pix Studio Deluxe. Compare the download size and the total space needed. The installer allows room for the largest transfer and the installed systems.

- Open **Browse all** and use **OS Version** to see more choices. The first different system you select replaces the untouched suggestion. Further selections add systems. Choose **Starts first** if you select more than one.
- Connect a USB disk with a RetroBoot `.tar.gz` archive, or use **Image Servers…** for an additional catalog. If the catalog cannot load, check the connection and choose **Check Again**.
- If the selection includes a Windows download, review the software license notice and confirm you have the right to use the selected software. **Back** returns to the list and keeps the selection. The Windows editions in the installer use built-in VGA firmware. They need no Radeon ROM.
- **Mac OS X 10.4 Tiger (`Power Mac G5` + `ATI Radeon 9800`):** Selecting a Mac OS X **10.4 Tiger** edition in the installer opens RetroBoot's **Power Mac Hardware & Graphics** selector (`g5_oobe.py`), recommending **Power Mac G5 (`PowerMac7,3`, 2 CPUs, 2048 MB RAM)** and **ATI Radeon 9800** 3D acceleration, followed by the guided Copyright & 128 KB Mac FCode ROM download or USB import walkthrough (or **Standard VGA** fallback). *(Mac OS X 10.3.9 Panther · Period Edition is built for and runs on **Power Mac G4**.)*
- Choose **Install RetroBoot Only…** if you want to install the base appliance now and run RetroBoot OOBE on first boot (to set up **Classic Mac / Mac OS X**, **Apple / Bandai Pippin**, or **Windows 3.11 / 95 / 98**).

<img src="../images/manual/installer-macs.png" width="586" alt="Choose Systems to Install window showing Mega Deluxe, Clean Mac OS 9.2.2, and additional catalog options">

<img src="../images/manual/oobe-g5-tiger.png" width="540" alt="Power Mac Hardware and Graphics selector recommending Power Mac G5 and ATI Radeon 9800 for Mac OS X 10.4 Tiger">

### 5. Time zone, display and network

Check the clock preview. **Detect** uses the network to suggest a time zone. Offline, search by city or select a region and city. Clear **Search** if there are no matches. The highlighted city is the one that **Continue** saves.

<img src="../images/manual/installer-timezone.png" width="548" alt="Time Zone with city search and optional Display and Network buttons">

- **Display…** lets you change the automatic settings. Use **Try Resolution** and keep the new mode only if it is readable. An unconfirmed preview reverts automatically.
- **Network…** lets you join Wi-Fi and see web access details. Pairing another device is optional.

<img src="../images/manual/installer-display.png" width="528" alt="Optional display settings and resolution preview">

### 6. Review and confirm

Read the selected systems and destination. **Back** is the default. Choose **Erase and Install** only when you are ready to lose everything on the named disk. If the destination changes before writing, select and confirm the disk again. On a universal card, **Install** in the free space keeps the installer on the card.

<img src="../images/manual/installer-review.png" width="480" alt="Final disk review with Back selected">

### 7. Installation and restart

Keep the lid open during installation. After startup, check **Ctrl+Alt+Delete → Battery** for [lid settings](05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) on supported laptops.

Keep the computer on. The progress window shows the current task and elapsed time. During a download, transfer speed and time remaining appear as data arrives. **Stop Download** stops the transfer only. It cannot undo an erase. If a transfer stops or fails, check the network and choose **Try Again**. The installer keeps systems that finished. **Skip** finishes without the failed systems.

<img src="../images/manual/installer-progress.png" width="480" alt="Download progress with Stop Download">

Follow the final prompt. Remove the USB stick or disc when instructed. If the button says **Shut Down**, wait for power-off before removing it. Leave a card in place when RetroBoot is installed on that same card.

<img src="../images/manual/installer-done.png" width="428" alt="Restart prompt naming the installed system">

The chosen system starts after restart. If no systems installed, [choose one on the device](04-first-start-and-mac-library.md). A working Finder responds when you open **File** and press **Escape** to close the menu.

<img src="../images/manual/finder-mega-deluxe-v7.png" width="720" alt="Mac OS 9.2.2 Mega Deluxe v7 Finder desktop after first boot">

---

## Universal Raw USB / SD Installer

`retroboot-installer-7.7.4-universal-product.img.xz` combines an MBR partition table with a `512 MiB` FAT32 partition (`RBINSTEFI`) containing Raspberry Pi boot firmware/kernel plus both `EFI/BOOT/BOOTX64.EFI` (64-bit UEFI) and `EFI/BOOT/BOOTIA32.EFI` (32-bit UEFI with `efi_uga`) for PCs, followed by an ISO 9660 payload partition (`RETROBOOT`) holding both `x86_64` and `aarch64` squashfs roots. *(2006–2007 32-bit EFI Intel Macs should use `retroboot-installer-7.7.4-product.iso`, whose GPT 36 MB FAT32 ESP is compatible with Apple's 32-bit EFI firmware while keeping Universal MBR `0x0c` intact for Raspberry Pi 4.)*

- **On an x86-64 PC or Intel Mac:** Installs on a separate internal or external disk (`>= 8 GiB`).
- **On a Raspberry Pi 4 / 5:** Lets you install either onto **another disk** (such as a USB SSD or second SD card via `--mode disk`), or directly into the **free space at the end of the same SD card/USB stick** (`--mode free-space`). In free-space mode, RetroBoot keeps the installer's partitions intact and saves its configuration as `tryboot.txt`, allowing you to re-enter the installer once at any time via **Recovery → Start Installer…**.

---

## Raspberry Pi 4/5 & Pi Zero 2 W SD Installation

When flashing the dedicated Raspberry Pi SD images (`retroboot-7.7.4-rpi-product.img.xz` or `retroboot-7.7.4-rpi-zero2w-product.img.xz`), no separate PC-style installation step is required:

1. Flash the `.img.xz` to a **16 GB+** microSD card using Raspberry Pi Imager (with OS Customisation **OFF**), balenaEtcher, or `dd`.
2. *(Optional)* Before inserting the card into the Pi, edit `retroboot/network.conf` for Wi-Fi or copy a display preset from `retroboot/displays/` to `retroboot/display.txt` (see `DISPLAY-SETUP.txt` on the `RETROBOOT` FAT partition).
3. Insert the microSD card, connect keyboard/mouse/display (or a USB/Bluetooth game controller), and power on. On first boot, `retroboot-growdata` automatically expands `RBDATA` to fill the rest of the SD card while preserving existing files, and RetroBoot opens **RetroBoot Setup**:
   - **Step 1 — Welcome, Network & Keyboard (`OobeWelcome`):** Confirm Ethernet or join a network via **Wi-Fi…**, optionally pair **Bluetooth…** keyboards, mice, or game controllers, and choose **Mac-style** vs **PC-style** Command key.
   - **Step 2 — Time Zone (`TimeZone`):** Automatically detects your city when online (with **Detect**, search, and region filter) so the clock matches your local time.

- **Raspberry Pi 4 / 5 / 400 / CM4 / CM5:** Advances to **Set Up Mac, Pippin, or Windows (`oobe-choose-system`)**, letting you choose between **Classic Mac & Mac OS X** (System 1–9 and Mac OS X 10.2–10.4, with guided copyright-confirmed ROM setup automatically shown whenever a selected Compact 68k, Quadra 800, or Old World Power Mac needs an Apple ROM), **Apple / Bandai Pippin** (launching the 6-step Pippin wizard in [Chapter 13](13-apple-bandai-pippin.md)), or **Windows 3.11 / 95 / 98** ([Chapter 14](14-windows-311-95-98.md)):

  <img src="../images/manual/oobe-choose-system.png" width="540" alt="Mac, PC and Pippin choices">

- **Raspberry Pi Zero 2 W:** Connect your keyboard and mouse through a **USB OTG adapter or powered USB hub** (and HDMI or a compatible GPIO DPI display—the Zero 2 W has no DSI port). After setting the time zone, select **System 7.5.5 (v2)** or **Mac OS 8.1 (v3)** and choose **Start Mac OS**. Use **Download a System…** to browse other editions. If you select an installed Windows disk, the button changes to **Start Windows**. *(On the Zero 2 W, PowerPC and Pippin options are disabled with a clear hardware explanation, and authentic Mac OS icons are extracted locally from your 68k disk by `rbplatinum v8`.)*

  <img src="../images/manual/zero2w-system755.png" width="640" alt="System 7.5.5 Finder running on the Raspberry Pi Zero 2 W image profile">

  <sub>Captured on the Raspberry Pi Zero 2 W software profile (`ARM64 QEMU virt` validation); physical Raspberry Pi Zero 2 W hardware testing remains separate.</sub>

---

## Planet Computers Gemini PDA Installation

RetroBoot runs on the Gemini PDA as an A/B dual-boot layout (`/retroboot` for slot `a`, `/retroboot-b` for slot `b`, and shared persistent `/retroboot-data` bind-mounted onto `/var/lib/retroboot`) inside Gemian's `PARTNAME=linux` (p29) partition, leaving Gemian intact and keeping a hardware-safe 3-boot fallback (`/.retroboot-boot-attempts` -> `para=boot-recovery` -> Gemian).

1. Boot into **Gemian**, download or copy `retroboot-7.7.4-gemini.tar` onto the device, verify its SHA-256 checksum, and extract it:

   ```sh
   sha256sum -c retroboot-7.7.4-gemini.tar.sha256
   tar -xf retroboot-7.7.4-gemini.tar
   cd retroboot-7.7.4-gemini
   ```

2. Verify payload hashes before modifying any partitions:

   ```sh
   sudo sh gemini-install.sh --verify
   ```

3. Install RetroBoot and activate it for the next boot. For a **fresh install**, run `--activate`; when **upgrading** an existing RetroBoot installation while migrating `/var/lib/retroboot` into `/retroboot-data` and keeping your Macs, settings, and Wi-Fi profiles (required once from pre-6.2.0 installs to enable A/B OTA updates), include `--keep-data`:

   ```sh
   # Fresh install and boot into RetroBoot on next restart:
   sudo sh gemini-install.sh --activate

   # Upgrade existing RetroBoot while keeping /var/lib/retroboot data:
   sudo sh gemini-install.sh --keep-data --activate
   ```

   `gemini-install.sh` backs up Gemian's original boot image once to `/retroboot-boot-backup/boot-before-retroboot.img`, unpacks the tree into `/retroboot.new`, swaps `/retroboot` (keeping `/retroboot.old` for rollback), initializes `/.retroboot-slots.env` (`rb_active=a`), preserves `/retroboot-data`, writes `boot.img` to `PARTNAME=boot` with readback verification, and clears `para` so the next reboot starts RetroBoot. Once running `6.2.0`, future updates install directly via signed Gemini `.rbu` bundles in **Software Update**.

4. **Rollback options:**
   - Return to **Gemian** at any time: `sudo sh gemini-install.sh --rollback` (writes `boot-recovery` into `para`).
   - Restore the **previous RetroBoot slot or tree** (`rb_other_ok=1` slot swap or `/retroboot.old` and its matching `boot.img`) from Gemian: `sudo sh gemini-install.sh --rollback previous` (or use **Go Back to …** inside RetroBoot **Software Update**).

---

[← Previous](02-architecture-how-it-works.md) · [Table of Contents](README.md) · [Next →](04-first-start-and-mac-library.md)
