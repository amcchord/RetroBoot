[← Previous](07-networking-airport-and-web-helper.md) · [Table of Contents](README.md) · [Next →](09-web-management-and-remote-screen.md)

# Chapter 8: Files, USB Drives, CD-ROMs, and Printing

RetroBoot gives Classic Mac OS seamless ways to move documents in and out, mount optical media and USB thumb drives, and print cleanly to PDFs or real printers—without needing AppleTalk file sharing or external file servers.

---

## 8.1 RetroBoot Share (`classicvirtio` 9P Volume & Windows `Z:` SMB1 Share)

**Files** in the paired browser shows the folder `/var/lib/retroboot/share/` on RetroBoot’s `RBDATA` partition. A successful upload confirms that the file reached RetroBoot. Whether Finder can see it depends on the emulated Mac.

On **Quadra 800** and **classic Power Mac G3/G4 (Mac99)**, a normal hard disk start with **Shared volume** enabled presents the folder as a disk through the `classicvirtio` 9P driver. This connection works independently of guest Ethernet, TCP/IP and AppleTalk. Check the configured volume name if you renamed it. Starting from CD skips the share on these machines.

### Copy files to a Power Mac 7500

The **Power Mac 7500** (Old World PowerPC) has no RetroBoot Share disk, including under Mac OS 8.1 and 8.6. Turning sharing on or restarting cannot add it. The Quadra 800 edition of 8.1 uses different hardware. Check the machine in **Storage & Media** if you are unsure which edition you have.

1. On your other computer, put the files in a Mac-readable CD image, such as an ISO 9660 `.iso`. If the only copy is in **Files**, download it first. Keep classic applications in a StuffIt or MacBinary archive to preserve resource forks.
2. Drop the image onto **Files** and choose **Mount as CD**. Eject any previous disc in Finder first. If the Mac is off, start it normally from its hard disk.
3. Open the CD in Finder and drag the files to **Macintosh HD**. Expand archives there with a compatible utility. The CD is read-only and cannot copy changes back to the browser.

On **Windows 3.11, Windows 95, and Windows 98** guests (`winpc`), the exact same `/var/lib/retroboot/share/` folder is exposed automatically as network drive **`Z:`** (`\\10.0.2.4\RETROBOOT`) over a loopback-only SMB1 server (`win_share.py`) bridged through SLIRP `guestfwd` (`10.0.2.4:445` / `10.0.2.4:139`).

RetroBoot 7.2.1 corrects filenames that lost their first two letters in Windows 98 Explorer. Windows can open a shared filename using different capitalization. If two names differ only in capitalization, use the exact name or rename one of the files in the paired browser.

For the [LEGO Island sound update](14-windows-311-95-98.md#lego-island-sound), choose **Sound → Copy Sound Update to Z:** in the paired browser. Run the file from Windows after the copy finishes.

### Preserving Resource Forks and Finder Metadata

Classic Mac files carry two forks (data and resource) plus Finder type/creator codes and flags. Because Linux filesystems do not natively store classic Mac forks, `classicvirtio` keeps them transparently alongside each file in hidden sidecar files:

- **`NAME`** — the data fork.
- **`NAME.rdump`** — the resource fork (stored as Rez/DeRez source when non-empty).
- **`NAME.idump`** — Finder info (4-byte type, 4-byte creator, and Finder flags such as `kHasBundle` or `kIsInvisible`; folders also support `FOLDER.idump`).

Sidecar files, dot-prefixed staging files (`.retroboot-incoming`), and Mac OS's internal top-level folders (`TheVolumeSettingsFolder`, `TheFindByContentFolder`, `Temporary Items`, `Network Trash Folder`) stay invisible inside Mac OS and Web Files.

### Names, Limits, and Volume Settings

- **Mac names & long names:** Mac OS filenames use Mac OS Roman up to 31 bytes (`/` maps to host `:`). Files added on the host with names longer than 31 bytes or non-Mac-Roman characters remain accessible in Mac OS using shortened `Name#CNID.ext` names (matching HFS+ behavior) and can be opened, renamed, and deleted from either side.
- **Size & space limits:** Individual files support up to **2 GB** (Mac OS 9's signed 32-bit file-size limit). RetroBoot always reserves at least **256 MB** of free space on `RBDATA`.
- **Renaming or toggling the share:** Under **Storage & Media ▸ Shared Volume** (requires a **Mac OS restart**), you can turn **Shared volume** (`share.enabled`) on or off or change **Shared volume name** (`share.volume_name`, 1–27 characters).

---

Quadra [Save States](05-everyday-use-and-peripherals.md#save-and-restore-a-game) require **Shared volume** to be off. To use the share again, enable it in **Storage & Media** and restart Mac OS. Turn it off and restart before restoring a state.

## 8.2 Web Files Manager

The **Files** page in the paired Web UI mirrors RetroBoot Share as a Finder-style list view (showing **Name**, **Date Modified**, **Size**, and **Kind**).

<img src="../images/manual/web-files.png" width="760" alt="Web Files manager showing RetroBoot Share in a Finder-style list view with toolbar actions, folders, and Mac files">

### Copying Files to Mac OS or Windows

Open **Files** to copy files and folders into RetroBoot Share. On Windows, look for them on the shared drive, normally `Z:`. The option to convert text for classic Mac OS appears when copying to a Mac.

1. **Drag and drop onto Files:** Drop files or folders anywhere on the **Files** page to copy them into the currently open folder.
2. **Drag and drop onto the live screen:** Drop files or folders directly onto the live guest picture on **Overview** or **Screen** to place them at the top level of RetroBoot Share.
3. **Toolbar buttons:** Click **Copy to Windows…**, **Copy to Mac…** or **Copy Folder…** to choose items using your browser's file picker.

Transfers appear in a classic Finder-style copy progress window with per-file progress and a **Stop** button. When Mac OS already has a RetroBoot Share window open, new items appear within about five seconds (or when closing and reopening the folder).

### Automatic Classic Format Handling

RetroBoot automatically inspects uploaded files and converts them cleanly before placing sidecars and data forks into the share:

- **MacBinary (`.bin`), BinHex (`.hqx`), and AppleSingle:** Decoded directly into native Mac files with intact resource forks, icons, types, and creators so classic applications launch straight from RetroBoot Share.
- **AppleDouble (`._Name`):** Automatically merged with the matching `Name` file—useful when copying folders originally created on modern macOS.
- **StuffIt archives (`.sit`, `.sea`):** RetroBoot prompts whether to **Expand now** (unpacking directly into the share) or **Copy as it is** (for StuffIt Expander inside Mac OS).
- **Plain files & text conversion:** Plain files receive Mac type/creator codes based on their extension (`.txt` → SimpleText, `.jpg`/`.gif` → PictureViewer, `.pdf` → Acrobat Reader, `.mp3`/`.mov` → QuickTime Player, `.html` → Internet Explorer). For text files, an optional **Convert … for Mac OS** checkbox converts line endings and accented characters to Mac OS Roman.

### Previewing, Organizing & Downloading

- **In-browser previews (up to 32 MB):** Select a file and click **Preview** (or double-click it) to inspect **Apple `PICT`** (`.pict`, `.pct`, `PICT` type—decoded server-side for modern browsers), **JPEG**, **PNG**, **GIF**, **PDF**, and **plain text** (UTF-8 or Mac OS Roman) directly in the browser.
- **Organizing files:** Use **New Folder**, **Move…** (or drag items onto the parent-folder drop target), **Rename…**, and **Delete…**. Files currently held open by QEMU/Mac OS are detected and protected from being moved, renamed, or deleted while in use.
- **Downloading files & `.zip` folders:** Click **Download** on a file (files with resource forks download as `.bin` MacBinary by default, with a link to download the data fork alone). Selecting a folder downloads the entire folder as a **`.zip` archive** (up to **512 MB** / **10,000 items**).
- **Mount as CD** adds a compatible disc image (`.iso`, `.toast`, `.cdr`, `.dmg`, or `.img`) to the Media Library and inserts it in the running guest. If the drive is locked, eject the current disc in Mac OS or Windows first. If the guest is off, the disc appears at the next start.

---

## 8.3 Plug-and-Play USB Flash Drives

For [first start](04-first-start-and-mac-library.md), put a RetroBoot system archive (`.tar.gz`) on a separate USB disk. Highlight **Classic Mac & Mac OS X** and choose **USB Disk…**, then **Look Again** if you just plugged it in. On Windows, select the archive in the edition list. Keep the USB disk connected while the system installs.

Plug a USB thumb drive into the RetroBoot computer to browse and exchange files without moving them over the network. `hostd` (`UsbShare`) scans removable block devices every 5 seconds and mounts supported partitions automatically under:

`RetroBoot Share/USB Drives/<drive-name>/`

- **Supported filesystems:** `FAT32` (`vfat`/`msdos`), `exFAT`, `HFS+`, `HFS`, and `NTFS` (`ntfs`/`ntfs3`), mounted with `nosuid,nodev,noexec` (falling back to read-only if a dirty or locked filesystem refuses read-write).
- **Protected partition exclusions:** RetroBoot strictly refuses to mount or touch any partition or disk bearing RetroBoot's system/data labels (`RBEFI`, `BIOSBOOT`, `RBROOT_A`, `RBROOT_B`, `RBDATA`, `RBINSTEFI`, `RETROBOOT`) or system mount points (`/`, `/boot`, `/boot/efi`, `/boot/firmware`, `/var/lib/retroboot`, `/usr`, `/etc`).
- **Safe eject:** Mounted drives appear in a dedicated banner at the top of Web **Files** with **Open** and **Eject USB** buttons. Always click **Eject USB** (which flushes buffers, unmounts, and keeps the device ignored until physically unplugged) before pulling the drive. If Mac OS has a file open on the drive, RetroBoot warns that the drive is busy.
- **Toggle:** USB sharing can be turned on or off live under **Storage & Media ▸ USB flash drives in Share** (`usb_share.enabled`).

### Direct USB

Use **Direct USB** when a program needs to communicate with the device itself. The running guest gets exclusive access to the whole device and can change or erase its contents. For file transfers, use **RetroBoot Share** above. Keyboard, pointer and game controller mapping also work independently of Direct USB.

1. Start the guest. Press **Ctrl+Alt+Delete** and open **Direct USB…**, or open **Paired Devices → Direct USB** in web management. Check the system name and driver requirements.
2. On Mac OS 8.6 or Windows 95, choose **Enable Controller** and restart that guest once. Install the required guest drivers. Wait for the desktop.
3. If a drive appears in Share, close its files and eject it in **Startup Disk** or web **Files**. If eject takes the drive offline, turn off **USB flash drives in Share** under **Storage & Media** before reconnecting it.
4. Choose **Refresh**, identify the device by name and port, then choose **Attach…** and confirm. **Attached** means the controller accepted the connection. Check the guest for a volume, a driver prompt or a device in its system information.
5. Before unplugging, restarting or switching systems, stop the program using the device. For storage, **eject every volume in the guest** and wait for writes to finish. Choose **Release…**, confirm and wait for the attachment to clear. RetroBoot cannot check whether the guest finished writing.
6. After a restart, disconnect or system switch, choose **Refresh** and attach again. There is no automatic capture. If a crash leaves a device unavailable, disconnect and reconnect it after the guest has stopped.

<img src="../images/manual/panel-direct-usb.png" width="594" alt="Direct USB with a flash drive selected and the host keyboard reserved">

**Reserved** protects startup, installer and recovery storage, mounted or busy drives, optical drives, hubs, internal devices marked fixed, network and Bluetooth adapters, audio and host controls. Select a reserved entry to see the reason. Never unplug a startup drive. If a device is busy, close other programs using it and refresh. The supported device classes are idle USB disks, printers, non-input HID devices and unclaimed vendor-specific devices. Mixed functions and multiple configurations are excluded. A device must also work at the speed of the emulated controller.

#### Controller and driver compatibility

The table groups all 37 catalog entries by machine and OS, including Base, Full, Deluxe and Mega Deluxe editions. It also covers the Macintosh 128K, Power Mac G5 and Pippin. Live attachment requires a running guest, a free port and an emulator built with Direct USB. The guest must provide both the controller driver and a driver for the device. Driver installers are separate.

| Machine and guest | Controller and live attachment | Guest requirements and verification |
| --- | --- | --- |
| Macintosh 128K, 512K, Plus, SE, Classic · System 1.1 through 7.1 | None | No USB stack. Use mapped input. |
| Quadra 800 · System 7.1, 7.5.5, Mac OS 8.1 | None | No supported 68k USB stack. |
| Power Mac 7500 · System 7.5.5, Mac OS 7.6.1, 8.1 | Disabled | No supported USB card driver on these systems. |
| Power Mac 7500 · Mac OS 8.6 | Optional PCI OHCI, USB 1.1, live after restart | Requires USB Adapter Card Support and a compatible device extension. Controller attachment tested. |
| Power Mac G4 · Mac OS 9.2.1 and 9.2.2 | OHCI, USB 1.1, live | Enable the USB extensions and device driver. Tested mounting, writing and ejecting a virtual FAT drive in 9.2.1. Other editions remain unverified. |
| Power Mac G4 · Mac OS X 10.2.8, 10.3.9, 10.4.11 | OHCI, USB 1.1, live | Built-in USB support. Check for a PowerPC device driver. Tested opening, writing and ejecting a virtual FAT drive in Jaguar. Panther and Tiger remain unverified. |
| Power Mac G5 · Tiger and Leopard | NEC EHCI with OHCI companions, up to USB 2.0, live | Requires the Mac OS X controller and device drivers. Virtual controller attachment tested at full speed only. |
| Windows 3.11 | None | No native USB stack. Use shared files and emulated input. |
| Windows 95 OSR2.5 | Optional PIIX UHCI, USB 1.1, live after restart | Requires the OSR2 USB Supplement and a Windows 95 device driver. Controller attachment tested. |
| Windows 98 SE | PIIX UHCI, USB 1.1, live | Built-in USB support. Flash drives usually require a Windows 98 driver. Controller attachment tested. |
| Apple / Bandai Pippin | None | Use AppleJack mapping for gamepads and import disc images from USB. |

Virtual controller tests establish that the emulator accepted and released the selected device. They do not establish guest file access or compatibility with a physical peripheral.

---

## 8.4 CD-ROM Drives & Disc Images

RetroBoot supports **live hot-swap and eject** for both physical optical drives and Media Library ISOs (`media.cd`), as well as inside-Mac OS virtual CD utilities:

### Live CD-ROM Drive (`Swap Disc…`, `Eject`, `Force Eject / Force Replace`)

RetroBoot always attaches an empty removable optical drive (`cd0`) at startup even when `media.cd` is `"none"`, so you can insert, swap, or eject CD-ROM images and physical drives **without rebooting**:

1. Open **Storage & Media (`#/storage`) → CD-ROM** in the Web UI (or **Ctrl+Alt+Delete ▸ CD-ROM Drive** in the local classic panel) or use **Mount as CD** in **Web Files (`#/files`)**.
2. Click **Swap Disc…** / **Insert Disc…** (`POST /api/v1/media/cd/change`) and pick any uploaded `.iso`/`.toast` image or connected physical optical drive (`drive:<id>`), or click **Eject** (`POST /api/v1/media/cd/eject`) to empty the tray immediately (`media.cd` apply policy is **`live`**).
3. **Tray Locked (`409 tray-locked`):** While Mac OS or Windows has a disc mounted, the guest locks the virtual tray. Drag the disc to the **Trash** (or choose **Special ▸ Put Away** / Windows **Eject**) first—or click **Force Eject** / **Force Replace** inline if you want RetroBoot to release the tray immediately anyway.

### Physical USB or Built-In CD-ROM Drives

1. Insert a disc into a USB CD/DVD drive or built-in optical drive connected to the RetroBoot computer.
2. Select the physical drive (`drive:<id>`) in **Swap Disc…** (no reboot required), or choose **Start Up from CD…** on a blank or existing machine to boot directly from the disc (for example, to install Mac OS or Windows).
3. While the guest has the disc mounted, drag it to the **Trash** (or choose **Special ▸ Put Away**) to unlock and eject cleanly, or use **Force Eject**.

### Media Library ISO & Toast Mounting

Disc images uploaded via **Mount as CD** or the media API live in `/var/lib/retroboot/media/` and are identified by content (Apple Partition Map, HFS/HFS+, or ISO 9660 larger than 4 MiB). Choose or swap the active disc anytime under **Storage & Media ▸ CD-ROM** (`media.cd`).

### Virtual CD/DVD-ROM Utility (`GImg` / `VCDM`) in Deluxe Editions

**Deluxe**, **SuperDeluxe**, and **Mega Deluxe** Mac OS 9 editions include **Virtual CD/DVD-ROM Utility 1.0d3** in `Applications (Mac OS 9):Virtual CD` (**Start → Utilities → Mount Disc Image**):

- **Manual mounting:** Copy `.iso`, `.toast`, or `.cdr` images onto **Macintosh HD** first—mounting directly from `RetroBoot Share` fails with an insufficient-resources error. Plain disc uploads through RetroBoot Share receive `GImg`/`VCDM` metadata automatically; for files downloaded inside Mac OS, drop them onto **Virtual CD Typer** (**Start → Utilities → Prepare Disc Image**) once.
- **Eject before restart:** Always select manually mounted Virtual CD desktop volumes and press **Command-E** before restarting or shutting down Mac OS 9 (mounted Virtual CD volumes block Restart until ejected).
- **On-demand discs in Mega Deluxe v7:** In **Mac OS 9.2.2 Mega Deluxe v7**, all 7 game CDs sit on `Macintosh HD` as standalone APM-wrapped `.iso` images paired with stay-open AppleScript launchers (`0` CDs mounted at boot). Launching a game mounts its disc automatically and puts it away cleanly when you quit.

---

## 8.5 Printing in RetroBoot (Print-to-PDF & Physical/Network/USB CUPS)

Check the printer list in Windows before printing. If **RetroBoot Print to PDF** is missing, open **Printers** in the paired browser. Use the listed address and port with a compatible PostScript driver and network print client. Windows 3.11 and 95 may need manual setup.

RetroBoot includes an integrated PostScript/PDF print server in `hostd` paired with socket-isolated Linux **CUPS** so classic Mac OS and Windows guests can print straight to PDFs or real network and USB printers without enabling AppleTalk.

Guest printing is **enabled by default** (`printer.enabled` = `true`). To turn it off or inspect queues, toggle **Enable printing** at the top of **Ctrl+Alt+Delete ▸ Printers…** or **Printers** in the Web UI.

### Automatic Guest Setup (`RetroBoot Printer` / `RetroBoot Print to PDF`)

- **Mac OS 9:** When **Enable printing** (`printer.enabled`) and **Auto-configure Mac OS 9 Desktop Printer** (`printer.mac_auto_setup`, `guest_restart`) are enabled, `rbguestprep` inspects the stopped HFS+ disk before Mac OS 9 starts and automatically provisions:
  - **Desktop Printer:** **`RetroBoot Printer`** using **Apple Color LaserWriter 12/600 PS** (`LaserWriter 8` with the built-in `LaserWriter Color 12/600 PS` PPD) over TCP/IP LPR to `10.0.2.2` (queue `retroboot`), keeping **AppleTalk OFF** for fast boot and leaving any user-created Desktop Printers untouched.
- **Windows 98 SE (`win-98-base-v2`, `win-98-deluxe-v3`):** Ships pre-configured with **`RetroBoot Print to PDF`** (`10.0.2.2:9100`, port `RBTCP:`) set as the default Windows printer—just choose **File → Print** (supported across Notepad, WordPad, Word 97, etc.). Windows 95 and Windows 3.11 users can add a PostScript / AppSocket printer pointing to `10.0.2.2:9100`.

### Printing from Mac OS 9, 68k, and Mac OS X

In any Mac OS 9 application, choose **File → Print…** (`Command-P`) and click **Print** with **RetroBoot Printer** selected:

<img src="../images/manual/macos9-print-dialog.png" width="640" alt="Mac OS 9 Print dialog targeting RetroBoot Printer (Color LaserWriter 12/600 PS)">

If you configure a printer manually on a **68k Mac** (**Desktop Printer Utility → Printer (LPR)**), **Mac OS X** (**Printer Setup Utility → Add → IP Printer**), or **Windows PC** (TCP/IP LPR / IPP / Raw TCP port), use RetroBoot's virtual printer endpoints (up to `64 MB` per job):

| Protocol | Endpoint | Notes |
| --- | --- | --- |
| **LPD / LPR** | Host `10.0.2.2`, port `515`, queue `retroboot` | Used automatically by Mac OS 9 `RetroBoot Printer`; supports `Desktop PrintMonitor` framing |
| **IPP** | `http://10.0.2.2:631/printers/retroboot` | Recommended for Mac OS X IPP printing (or target a named CUPS queue at `/printers/<queue>`) |
| **AppSocket / JetDirect** | `10.0.2.2:9100` | Raw PostScript / PDF stream (Mac OS X `HP JetDirect - Socket`) |

### Print-to-PDF (`Printed PDFs/`)

When **Active destination** is set to **Save as PDF** (the default), `hostd` strips LaserWriter EOT framing, converts incoming PostScript to PDF via Ghostscript (`gs -dSAFER -sDEVICE=pdfwrite`, or `ps2pdf`), and writes the file atomically to:

`RetroBoot Share/Printed PDFs/<YYYY-MM-DD HH.MM.SS> - <job>.pdf`

The Web UI displays a toast notification when a PDF finishes, and **Recent Print Jobs** on the **Printers** page provides a one-click **Open PDF** preview link.

### Physical, Network & USB CUPS Printers

RetroBoot ships `cups`, `cups-client`, `cups-filters`, `ipp-usb`, and `avahi-utils` with `cupsd` bound **strictly to the Unix socket `/run/cups/cups.sock`** (keeping TCP `127.0.0.1:631` reserved for Mac OS IPP, and storing mutable CUPS configuration on `/var/lib/retroboot/cups`). You can manage printers from either **Ctrl+Alt+Delete ▸ Printers…** on the local computer or **Printers** in the Web UI:

<img src="../images/manual/panel-printers-341.png" width="540" alt="Local panel Printers window showing Color LaserWriter 12/600 PS status, output list, Also save PDF copy, Enable printing, Find Printers, and Add by IP">

<img src="../images/manual/web-printers.png" width="760" alt="Web Printers page showing Mac Printer Output, Configured Printers, Add a Printer discovery/manual tools, and Recent Print Jobs">

- **Automatic discovery (`Find Printers…` / `Find Nearby & USB Printers`):** Runs `avahi-browse` (`_ipp._tcp`, `_ipps._tcp`, `_pdl-datastream._tcp`, `_printer._tcp`), `lpinfo -v` (direct USB and `ipp-usb`), and `driverless` in parallel (`8.0 s` panel scan timeout, preserving partial results on timeout). Duplicate network advertisements for the same physical printer are collapsed by transport priority: `ipp > ipps > socket > lpd > dnssd` (preferring IPv4 and concrete IPs over `.local`).
- **Add by IP / Address (`Add by IP…` / `Add Printer by Address…`):** Supports `ipp://`, `ipps://`, `socket://`, and `lpd://` (or full custom URIs). RetroBoot blocks loopback addresses on its own virtual printer ports (`515`, `631`, `9100`) while allowing `ipp-usb` local bridges on ports `>= 60000`.
- **Automatic driver selection (`driver="auto"`):** For IPP/IPPS/IPP-dnssd URIs, RetroBoot tries **IPP Everywhere** (`-m everywhere`) → **Generic PDF** (`Generic-PDF_Printer-PDF.ppd`) → **Generic PostScript** (`drv:///sample.drv/generic.ppd`). Non-IPP queues (`socket://`, `lpd://`, `usb://`) bypass `-m everywhere` and use Generic PostScript automatically (with `Generic PCL` and `Raw Queue` available in manual setup).
- **Routing & options:**
  - Click **Use for Mac** (or choose the printer in **Active destination**) to send Mac OS print jobs to that physical/network printer.
  - Enable **Also save a PDF copy in RetroBoot Share** (`printer.keep_pdf`) to archive a PDF alongside every physical printout.
  - Click **Test Page** / **Test Mac Printer** to send a RetroBoot PostScript Level 2/3 checkerboard and grayscale test sheet.
  - Watch **Recent Print Jobs** in the Web UI and click **Cancel** on active CUPS jobs if needed.

---

## 8.6 Classic Mac Printing Pipeline

```mermaid
flowchart LR
  subgraph Guest["Mac OS 9 / 68k / OS X"]
    APP["Mac App (File → Print)"]
    DPR["RetroBoot Printer (Color LaserWriter 12/600 PS, AppleTalk OFF)"]
  end

  subgraph HostPrint["hostd PrintServer (10.0.2.2)"]
    IN["LPD :515 / IPP :631 / JetDirect :9100"]
    GS["Ghostscript (gs -dSAFER pdfwrite)"]
  end

  subgraph Outputs["Destinations"]
    PDF["RetroBoot Share/Printed PDFs/"]
    CUPS["Socket-Isolated cupsd (/run/cups/cups.sock)"]
    HW["USB / ipp-usb / IPP / Socket / LPD Printer"]
  end

  APP --> DPR
  DPR -->|"PostScript or PDF"| IN
  IN --> GS
  GS -->|"Save as PDF or Also save PDF copy"| PDF
  GS -->|"lp -h /run/cups/cups.sock"| CUPS
  CUPS --> HW
```

---

## 8.7 Additional Hard Drives (`extra_disks`)

RetroBoot **7.1.0** lets you attach up to **4 additional hard drives** per machine on supported hardware families (**Power Mac G4 / OS X**, **Quadra 800**, **Power Mac G5**, and **Windows PC**; excluded on **Apple Pippin**, **Old World PowerPC**, and **Compact 68k**):

1. Shut down the target machine first (additional hard drives can only be added or removed when the machine is stopped, preventing half-written filesystem corruption).
2. In **Web Storage & Media (`#/storage`) → Additional Hard Drives** (or click **Extra Drives** on any machine card):
   - **Create blank disk:** Allocates a new sparse `.img`, `.dsk`, or `.raw` image inside that machine's directory (family size presets: `2–64 GB` on Power Mac G4/G5, `1–4 GB` on Quadra 800, `1–32 GB` on Windows PC).
   - **Copy from Files or Media Library:** Copies a `.img`, `.dsk`, `.raw`, or `.qcow2` image into the machine's directory without touching the original file (or click **Attach as Extra Drive…** directly on `.img`/`.dsk`/`.raw`/`.qcow2` files inside **Web Files `#/files`**).
3. RetroBoot isolates all extra disks strictly inside `/var/lib/retroboot/machines/<id>/` (never arbitrary host paths), prevents collisions with the primary `disk.img` startup drive, and exposes **Remove** with an explicit confirmation checkbox when you want to detach and delete an extra drive.

---

[← Previous](07-networking-airport-and-web-helper.md) · [Table of Contents](README.md) · [Next →](09-web-management-and-remote-screen.md)
