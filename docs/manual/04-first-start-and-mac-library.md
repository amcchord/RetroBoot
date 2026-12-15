[← Previous](03-installation.md) · [Table of Contents](README.md) · [Next →](05-everyday-use-and-peripherals.md)

# Chapter 4: First Start & The 29-Mac Library

On most installs, turning on the computer plays your startup chime, shows the checkerboard with the Happy Mac progress bar, and hands seamlessly over to your chosen Mac OS desktop. When you install RetroBoot without a pre-staged Mac—such as choosing **Install RetroBoot Only…** on a PC or booting a fresh **Raspberry Pi 4/5** card—first boot opens **RetroBoot Setup** instead.

This chapter covers first-boot setup, every icon in the local **Ctrl+Alt+Delete** Platinum control panel (including the new royal-blue Platinum **Bluetooth** icon), what RetroBoot prepares automatically on Classic Mac disks, the complete **OS-grouped 29-Mac Disk Library** specification, spotlights on **Mac OS 9.2.2 Mega Deluxe v7**, **Mac OS 8.1 Mega Deluxe v1 (68k)**, and **Mac OS 8.6 Deluxe**, and managing multiple Macs with **Startup Disk** and **Fresh Install** checkpoints.

---

## Unified First-Boot Setup (`OobeWelcome` → `TimeZone` → `Set Up Mac, Pippin, or Windows`)

For a PC, select Windows, choose a system and edition, then review the download and license information. Wait for installation to finish before starting Windows. From an existing Windows desktop, open **Ctrl+Alt+Delete** and use the system download control to add another PC. You can return to the original disk through **Startup Disk**.

If no Mac, Pippin console, or Windows PC is installed yet—such as choosing **Install RetroBoot Only…** on a PC or booting a fresh **Raspberry Pi 4/5** card—first boot runs RetroBoot **7.2.3**'s unified onboarding flow (`hostd/retroboot/panel/oobe.py`) using RetroBoot's built-in classic interface—no terminal or secondary computer required:

<table>
  <tr>
    <td align="center">
      <img src="../images/manual/oobe-choose-system.png" width="390" alt="RetroBoot 4.0 Set Up Mac or Pippin screen">
    </td>
    <td align="center">
      <img src="../images/manual/oobe-g5-tiger.png" width="390" alt="Power Mac G5 hardware and ATI Radeon 9800 selector for Mac OS X 10.4 Tiger">
    </td>
  </tr>
</table>

1. **Welcome, Network & Keyboard (`oobe-welcome`):**
   - **Command key:** Choose **Mac-style (Win = Command)** or **PC-style (Alt = Command)** right away (also changeable later).
   - **Wi-Fi… / Network…:** Join a Wi-Fi network (or confirm wired Ethernet) before downloading a Mac or Pippin title.
   - **Bluetooth…:** Shown when a Bluetooth adapter is present so you can pair wireless keyboards, mice, or game controllers during setup.
2. **Time Zone Detection (`TimeZone`):**
   - If your time zone is still `UTC` and a network connection is up, RetroBoot automatically queries HTTPS geolocation (`ipinfo.io`, `ipwho.is`, `ipapi.co`) to suggest your local IANA time zone. Click **Detect**, search by city, filter by region, and verify the live local clock preview before clicking **Continue**.
3. **Choose Mac, Apple Pippin, or Windows PC (`oobe-choose-system`):**
   - **Classic Mac & Mac OS X:** Opens **RetroBoot Setup** (`SetupWelcome`) to install from **The Internet** (RetroBoot's built-in **29-Mac catalog** over HTTPS with SHA-256 verification) or **A USB disk** (`.tar.gz` archive + optional `.sha256`). *(On Raspberry Pi Zero 2 W, onboarding routes straight to the preloaded **System 7.5.5 (v2)** / **Mac OS 8.1 (v3)** / **Windows 3.11 & 95** picker, explaining why G5, Pippin, and Windows 98 require x86-64 / Pi 4–5.)*
   - **Apple / Bandai Pippin:** Launches the 6-step Pippin Console Wizard (Kinka 1.3 ROM, controllers, Archive.org Redump/non-Redump library, Chooser/Direct Boot). See [Chapter 13: Apple / Bandai Pippin Console Mode](13-apple-bandai-pippin.md).
   - **Windows 3.11 / 95 / 98:** Opens the Windows PC flow with mandatory Copyright Notice confirmation and Windows 3.11, Windows 95, or Windows 98 Base & Deluxe selection, automatically switching both the local panel and Web UI to the Windows 98 theme once installed. See [Chapter 14: Windows 3.11, Windows 95 & Windows 98 PC Mode](14-windows-311-95-98.md).
   - **Windows games and Encarta:** On Windows 98 SE Deluxe v5, open **Games → 3dfx 3D Games → LEGO Island** to play with the sound fix installed. Double-click **Encarta 97** on Windows 95 Deluxe v3 or **Encarta 98** on Windows 98 SE Deluxe v5 to [open the encyclopedia](14-windows-311-95-98.md#using-encarta).
4. **Pick Your Mac in `Download a System` & Power Mac G5 Recommendation for Tiger:**
   - When **Mac OS 9.2.2 Mega Deluxe** and **Mac OS 9.2.2** are both available and not yet installed, **Download a System** highlights them as **Recommended Picks** right at the top:
     - **Mac OS 9.2.2 Mega Deluxe — Recommended:** RetroBoot's flagship family edition with 126 curated titles across 8 Launcher tabs, Kid Pix Studio Deluxe, Zoombinis, Oregon Trail, SimCity, and ClarisWorks 5.
     - **Mac OS 9.2.2 — Classic Clean desktop:** A fast, clean Mac OS 9.2.2 desktop ready for your own software.
   - On 68k-only boards such as **Raspberry Pi Zero 2 W**, RetroBoot highlights **Mac OS 8.1 Mega Deluxe** (`99` curated 68k apps, games, and educational titles across an 8-tab Launcher) alongside clean **Mac OS 8.1 (v3)**.
   - Check **Browse all 35 systems** (or choose any OS folder) to explore every Mac organized cleanly by operating system era: **Mac OS 9**, **Mac OS 8**, **System 7**, **System 6**, **Early Macs (System 1–5)**, and **Mac OS X** (plus **Apple / Bandai Pippin**).
   - **Power Mac G5 (`PowerMac7,3`) + ATI Radeon 9800 for 10.4 Tiger:** Selecting **Mac OS X 10.4.11 Tiger** on an `x86_64` PC opens **Power Mac Hardware & Graphics** (`g5_oobe.py`), recommending **Power Mac G5 (`PowerMac7,3`, PowerPC 970FX, 2 CPUs, 2048 MB RAM)** with **ATI Radeon 9800** 3D acceleration, followed by a guided **Copyright & Software License Notice** walkthrough to download the verified 128 KB Mac FCode ROM over HTTPS (`mcchord.net`) or copy it from a USB disk (with **Standard VGA** available anytime). *(10.3.9 Panther · Period Edition runs on Power Mac G4.)*
   - Downloads show live sliding-window transfer speed and ETA, verify SHA-256 checksums, prepare the disk offline, create an automatic **Fresh Install** checkpoint, and prompt you to click **Start Mac OS**.

> [!NOTE]
> If you stop a download partway through, RetroBoot keeps the `.part` file and offers **Resume** next time you open **Download a System**, continuing from where it left off.

---

## The Local `Ctrl+Alt+Delete` Platinum Control Panel

Press **Ctrl+Alt+Delete** at any time—whether Mac OS is starting, running normally, or frozen—to open the **RetroBoot** window over the dimmed Mac screen (`hostd/retroboot/panel/controller.py`). Mac OS continues running underneath, and the recovery key chord is intercepted before Mac OS ever sees it. (You can also pause boot on the checkerboard by pressing **Escape** and then **Return** to open **Startup Options**.)

<img src="../images/manual/panel-main-341.png" width="640" alt="RetroBoot 3.5.1 local Ctrl+Alt+Delete Platinum Control Panel over Mac OS 9.2.2">

### Control Panel Icons

The icon grid adapts automatically to your hardware capabilities (up to 12 items):

| Icon | Availability | What It Controls |
| --- | --- | --- |
| **Startup Disk** | Always | Choose which Mac, Pippin console, or Windows PC starts next, open per-machine **Options…** (RAM, G4/G5 switch, G5 CPUs & Radeon 9800/7000/VGA, Pippin video/RAM/boot mode, or Windows PC RAM & 3dfx Voodoo2 3D), manage **Checkpoints…** (including **Fresh Install**), run **Set Up Mac, Pippin, or Windows…**, create **New Blank Disk…** (Mac OS 2–64 GB or Windows PC FAT disks), **Start Up from CD…**, eject mounted USB Share drives, and toggle **Start automatically** / **Show progress while starting**. |
| **Display & Sound** | Always | Four-tab control panel (`Monitor`, `Sound`, `Keyboard`, plus `Pi Display` on Raspberry Pi) with a live **Main Volume** slider and **Mute** toggle pinned at the bottom. **Apply** keeps the window open; **Close** (or **Cancel** while changes are unsaved) leaves it. |
| **Keyboard & Mouse** | Always (`3.2.0+`) | Promoted to a top-level icon; opens the `Keyboard` tab directly for Command/Option mapping, recovery chord, pointer speed, **Game controller** (`Arrow keys` / `WASD` / `Apple Pippin (AppleJack)` / `Off`), **Legacy mouse tracking**, live **Mouse DPI**, **Natural scrolling**, **Tap to click** (`input.tap_to_click`), **Touch gestures**, and **Touchscreen orientation** (`input.touch_transform` when a touchscreen is connected). |
| **Network & Web Access** | Always | Connect to Wi-Fi (**Wi-Fi…**), view the Web UI address, **QR code**, 6-digit pairing code (with **New Code** regeneration), and TLS certificate SHA-256 fingerprint, toggle **Allow web management**, or jump to **Web Helper…**. |
| **Printers…** | Always (`3.3.0+`) | Enabled by default (`printer.enabled = true`). Configure **Save as PDF** in `RetroBoot Share/Printed PDFs` (auto-configured for Mac OS 9 and pre-configured as **`RetroBoot Print to PDF`** `10.0.2.2:9100` in Windows 98 SE) or Linux CUPS printer queues, toggle **Also save PDF copy**, run **Test Page**, **Find Printers…** (mDNS/IPP/USB discovery), or **Add by IP…**. |
| **Modern Web Helper** | When available (`3.2.0+`) | Live status and translated page count, enable/disable toggle, **Page view** (`Automatic` / `Simplified pages` / `Full pages`), old home pages → System 7 Today, search engine choice, LAN access toggle, and local **Whitelist…** management. |
| **Bluetooth** | When BT adapter exists | Features RetroBoot's new royal-blue Apple Platinum **Bluetooth** icon (`rbplatinum 9`). Turn the Bluetooth radio on/off (**Use Bluetooth**), scan and pair keyboards, mice, trackpads, and game controllers, view battery levels, **Forget…** pairings, and toggle **Offer to pair a keyboard when none is connected**. |
| **Download a System** or **Install Windows** | Always | Browse and download from the **OS-grouped Mac & Windows library** (`Mac OS 9`, `Mac OS 8`, `System 7`, `System 6`, `Early Macs (System 1–5)`, `Mac OS X`, `Windows 98`, `Windows 95`, `Windows 3.11`, plus **Apple / Bandai Pippin**), manage custom HTTPS **Image Servers…**, or import `.tar.gz` archives **From a USB Disk…**. |
| **Software Update** | Always | Check for signed over-the-air `.rbu` updates from RetroBoot's public feed or a custom server (PC, Raspberry Pi 4/5, and 4-part MBR Pi Zero 2 W), install `.rbu` bundles from USB, run **Clean Update** (resetting disks/settings while keeping saved Wi-Fi networks), or roll back on A/B systems. |
| **Date & Time** | Always | Set the Mac OS time zone via region popup, city search, UTC offset, live local clock preview, and network geolocation **Detect**. |
| **Diagnostics** | Always | View RetroBoot & QEMU versions, hardware model, active display mode, Mac OS state & startup timeline, network addresses, last evidence ID, and **Capture Evidence** for troubleshooting bundles. |
| **Start Installer** | Pi cards with installer | Restarts once (`0 tryboot`) into the RetroBoot installer kept on the SD card without overwriting your system. |

### System Facts, Live CPU Meters & Action Buttons

Below the icon grid, the **RetroBoot** window displays an *About This Computer*–style summary and live controls:

- **Hardware Summary:** RetroBoot version, computer model, processor name/core count, and built-in memory.
- **Live CPU Meters (1-second refresh):**
  - **Mac OS bar:** Shows the active Mac's emulator CPU load (or `Paused` / `Not running`).
  - **Host processor bar:** Shows total CPU usage across `All N processors` (or `Processor`).
- **Pending Notices:** Alerts you if a staged Software Update is ready to install or if a newly selected Mac is queued to start on the next restart.
- **Bottom Action Row:**
  - **Shut Down…:** Opens RetroBoot's power dialog (**Restart**, **Cancel**, **Shut Down**) so Mac OS shuts down cleanly before powering off or restarting.
  - **Force Reboot… (`3.2.0+`):** Offers **Force Restart Mac OS** (kills/restarts the stuck emulator) or **Force Reboot Computer** (hard host reboot) with a confirmation warning.
  - **Open:** Opens whichever icon is selected in the grid (clicking an icon once selects it; double-clicking or clicking **Open** launches it).
  - **Return to Mac OS** (or **Start Mac OS** when paused/stopped): Closes the panel and returns immediately to the Mac screen.
- **Unresponsive Mac OS Banner:** If RetroBoot's frozen-guest watchdog detects that Mac OS stopped drawing or answering QMP, a caution banner with **Force Shut Down…** and **Force Restart…** appears automatically above the icon grid.

---

## What `guestprep` Sets Up Automatically on Classic Mac Disks

Whenever a Classic Mac disk is imported—or when a newer RetroBoot update introduces disk-preparation improvements (`PREP_VERSION`)—`rbguestprep` prepares the stopped disk safely on a reflink/sparse copy, verifies every written resource fork, runs `fsck.hfsplus` (or `fsck.hfs` on 68k volumes), and only swaps the updated disk into place once checks pass (`guestprep/rbguestprep/`). On **Mac OS X 10.2 Jaguar** (`macosx-10.2`), `rbguestprep osx apply` also disables Finder's stalling zoom-rectangle animation (`ZoomRects` / `AnimateWindowZoom`) and normalizes tiny or off-screen `.DS_Store` / `com.apple.finder.plist` bounds before launch (`guestprep/rbguestprep/osxprep.py`).

| Automatic Setup | Target OS | What RetroBoot Configures & Why |
| --- | --- | --- |
| **RetroBoot Printer (`Color LaserWriter 12/600 PS`)** | Mac OS 9 | Provisions an LPR Desktop Printer named **`RetroBoot Printer`** (`10.0.2.2`, queue `retroboot`, `LaserWriter 8`, matching `LaserWriter Color 12/600 PS` PPD) with **AppleTalk OFF** (`printer.py`, controlled by `printer.mac_auto_setup`). Preserves any user-created Desktop Printer untouched. |
| **AirPort Software Base Station Disabled on Ethernet** | Mac OS 9 | Moves `System Folder:Extensions:AirPort AP` (1.3) to `Extensions (Disabled)` when using Ethernet (`basestation.py`), avoiding ~0.8–1.6 vCPU seconds of post-Finder startup work; automatically restores it if you switch to the emulated AirPort card. |
| **AppleTalk Inactive** | Mac OS 7.5.5–9.2.2 | Configures AppleTalk Preferences as inactive (`appletalk.py` / `prep68k.py`) unless you customized it, saving ~5 seconds of AARP/ZIP/NBP probing at every startup. |
| **Virtual Memory Off** | Mac OS 7.5.5–9.2.2 | Keeps Virtual Memory off for deterministic emulation performance and clean idle behavior (`prep68k.py` checks `'vm  ' 0` before installing `rbidle`). |
| **Time Synchronizer & City Seeding** | Mac OS 9 | Reads the guest's `loc#` city table (`macloc.py`) and passes `-prom-env retroboot-location=...` at each boot (`macclock.py`) so Mac OS 9.2.2 Time Synchronizer matches your zone without stalling Restart/Shut Down for ~100 s. |
| **USB Overdrive 1.4** | Mac OS 8.5–9.2.2 | Preinstalled and registered on prepared OS 9 disks (`usboverdrive.py`): maps right-click to Control-click, scroll wheel to 3 lines/notch, and middle-click to Command-click when QEMU's `usb-mouse` is attached. |
| **`rbdisplay` (`RetroBoot Display`)** | Mac OS 9 | Installs `RetroBoot Display` and ` RetroBoot Display Startup` in `Extensions` (`ati.py`) so ATI Radeon boots switch automatically from 640×480 to your configured RetroBoot resolution during the extension parade. |
| **`rbidle` (`RetroBoot Idle`)** | 68k (7.5.5–8.1) | Installs `RetroBoot Idle` (`INIT`/`RBid`) in `Extensions` to let the guest CPU sleep between interrupts. If preparation previously ran without the extension bundle, RetroBoot retries the next time the Mac starts with the bundle available. It respects disabled extensions and requires Virtual Memory to be off. |
| **Clean Boot, Awake & DHCP** | Mac OS 7.5.5–9.2.2 | Disables General Controls' improper-shutdown dialog (`'Smrt'` bit `0x40` + removes `Shutdown Check` on 68k), sets Energy Saver desktop (`-300`) and portable (`-360`) sleep timers to **Never**, turns off Software Update's weekly auto-check (`'scpp'` bit `0x8000` so dead Apple servers don't hang Shut Down), and configures TCP/IP for DHCP on `Ethernet` or `AirPort` (preserving custom user configs). |
| **Control Strip Place** | Mac OS 8.1 (Control Strip 1.4.1) & Mac OS 9 | Before each start, moves the Control Strip's saved place to fit the Mac screen Mac OS will start with (`controlstrip.py`), so a strip on the bottom edge stays on the bottom edge after the screen size changed while Mac OS was shut down. Mac OS 8.1 is covered from `5.2.1`, including `512 × 384` screens; System 7.5's Control Strip and Macs without saved Control Strip Preferences are left alone. |
| **HFS Catalog Repair** | 68k (7.5.5–8.1) | Clears catalog flags Mac OS never uses from files RetroBoot writes to the HFS disk (`prep68k.py`), so Disk First Aid reports no catalog errors and Apple's installers don't warn about the startup disk. 68k Macs prepared earlier are repaired once at their next start. |

---

### First start on Power Mac 7500

When HFS tools are available, RetroBoot checks and repairs the disk before registering a new **Mac OS 7.6.1** or **Mac OS 8.1** Power Mac 7500 download. For 8.1, it also clears a stale shutdown notice after the disk check and applies the system’s Energy Saver defaults. Change those settings in **Apple menu → Control Panels → Energy Saver**. This step leaves existing Macs and USB or uploaded archives alone.

**System 7.5.5 v2** for the Power Mac 7500 repairs the disk catalog and sets the Energy Saver defaults. On an older copy, press **Return** to dismiss the recurring Energy Saver reminder. You can keep that installation and download v2 as a separate Mac.

A divide-by-zero alert on System 7.5.5 or Mac OS 8.6 can be a startup timing problem. Choose **Restart** and check for a RetroBoot update. You can keep the same disk. RetroBoot now measures startup delays by the instructions the Mac executes, even when other work slows the host.

### First start on Power Mac G5

Wait for Finder to finish drawing. Click the desktop and press **Command-N**. A new Finder window confirms that the Mac accepts keyboard input. The keyboard and pointer share the Mac’s built-in USB controller.

### Laptop defaults for Mac OS 9.2.2

When RetroBoot detects a battery, the installer, local panel and web catalog start new **Deluxe v11**, **SuperDeluxe v8** and **Mega Deluxe v7** downloads with After Dark off. This applies even when the computer is plugged in. The screen saver and modules stay installed. Desktop downloads, uploaded archives, existing Macs and repairs retain their own settings. See [After Dark and battery use](05-everyday-use-and-peripherals.md#after-dark-and-battery-use).

## Complete 29-Mac Disk Library Reference

All **29 ready-to-run Macs** in RetroBoot's built-in public catalog (`lab/catalogs/retroboot-public.json`) are free to download straight from First-Time Setup, **Download a System**, or Web **`#/storage` → Import from Catalog**—no account, password, or manual server configuration required. Every interface organizes the library by operating system group (`Mac OS 9`, `Mac OS 8`, `System 7`, `System 6`, `Early Macs (System 1–5)`, `Mac OS X`, plus `Apple / Bandai Pippin`) using plain-English hardware labels (`Compact Mac`, `Color 68k`, `Power Mac`, `Power Mac G5`).

- **Compact Mac (`compact68k` — `mac128k`, `mac512k`, `macplus`, `macse`, `macclassic`):** Runs on **x86-64 PCs**, **Raspberry Pi 4/5**, and **Gemini PDA**.
- **Color 68k (`quadra800`):** Runs on **x86-64 PCs**, **Raspberry Pi 4/5**, **Raspberry Pi Zero 2 W**, and **Gemini PDA**.
- **Power Mac (`oldworldPpc` — Power Mac 7500):** Runs on **x86-64 PCs**, **Raspberry Pi 4/5**, and **Gemini PDA**.
- **PowerPC Classic (`powerMacG4`):** Runs on **x86-64 PCs**, **Raspberry Pi 4/5**, and **Gemini PDA**.
- **Mac OS X (`powerMacG5` / `powerMacOSX`):** Runs on **x86-64 PCs** only (**Power Mac G5 `PowerMac7,3`** recommended for **10.4 Tiger**; **Power Mac G4** used for **10.2 Jaguar**, **10.3.9 Panther Period Edition**, and G4-mode 10.4).
- **Apple / Bandai Pippin (`pippin`):** Runs on **x86-64 PCs**, **Raspberry Pi 4/5**, and **Gemini PDA** (see [Chapter 13](13-apple-bandai-pippin.md)).

### 1. Mac OS 9 (5 Editions — `powerMacG4`, 32 GiB HFS+ Disk)

*Recommended · Best all-around Classic Mac experience.*

| Catalog ID | Name & OS | Download Size | Installed / Disk Capacity | Required Free Space | Highlights |
| --- | --- | --- | --- | --- | --- |
| `os922-mega-deluxe-v7` | **Mac OS 9.2.2 Mega Deluxe v7** (`9.2.2`) | Thin: `4,254,239,361` bytes (`3.96 GiB`) · Classic: `4,288,866,001` bytes (`3.99 GiB`) | `34,359,738,771` bytes (`32 GiB` cap) | `6,848,249,856` bytes (`6.38 GiB`) | Flagship Kids & Family edition: 126 curated apps across 8 tabs (focused 13-app `Applications` tab), Color *The Oregon Trail* v1.2, clean ACTION Menus™, GoMac Battery Monitor (2 s delay), 7 on-demand Virtual CDs (0 mounted at boot), host resolution |
| `os922-superdeluxe-v8` | **Mac OS 9.2.2 SuperDeluxe v8** (`9.2.2`) | `1,383,420,401` bytes (`1.29 GiB`) | `34,359,738,743` bytes (`32 GiB` cap) | `2,251,292,672` bytes (`2.10 GiB`) | 59 classic games (*Harry*, *Mighty Mike*, *Wolfenstein 3D*, *Cro-Mag Rally*), Color *The Oregon Trail* v1.2, ClarisWorks 5, Home Page 3, SoundEdit 16, Audion, full After Dark, clean ACTION Menus™, Battery Monitor & 2 s GoMac delay |
| `os922-deluxe-v11` | **Mac OS 9.2.2 Deluxe v11** (`9.2.2`) | `1,014,404,499` bytes (`967.4 MiB`) | `34,359,738,739` bytes (`32 GiB` cap) | `1,655,701,504` bytes (`1.54 GiB`) | 16 classic games, Audion MP3 player & Groove Salad preset, 3 QuickTime movies, After Dark, clean ACTION Menus™, Battery Monitor & 2 s GoMac delay, on-demand Myst CD |
| `os922-full-v6` | **Mac OS 9.2.2** (`9.2.2`) | `207,112,803` bytes (`197.5 MiB`) | `34,359,738,656` bytes (`32 GiB` cap) | `533,725,184` bytes (`509.0 MiB`) | Clean Mac OS 9.2.2, QuickTime 6, AirPort, Classilla & iCab, Acrobat 5, ATI 3D software, crisp RetroBoot Display |
| `os921-full-v5` | **Mac OS 9.2.1 (v5)** (`9.2.1`) | `206,952,753` bytes (`197.4 MiB`) | `34,359,738,656` bytes (`32 GiB` cap) | `523,239,424` bytes (`499.0 MiB`) | Clean Mac OS 9.2.1 with RetroBoot Display, ATI Radeon 3D, Time Synchronizer, QuickTime 5, AirPort 2.0.4, StuffIt, USB Overdrive |

### 2. Mac OS 8 (6 Editions — Color 68k Quadra 800 & Power Mac 7500)

*Platinum desktop · Fast on all hardware including Raspberry Pi Zero 2 W (`quadra800` editions).*

| Catalog ID | Name & OS (Hardware) | Download Size | Installed / Disk Capacity | Required Free Space | Highlights |
| --- | --- | --- | --- | --- | --- |
| `mac-os-8-6-deluxe-v1` | **Mac OS 8.6 Deluxe (Power Mac 7500)** (`8.6`, Power Mac) | `685,946,595` bytes (`654.2 MiB`) | `2,147,492,271` bytes (`2 GiB` cap) | `1,665,138,688` bytes (`1.55 GiB`) | **New in 6.1.0:** 121 verified PowerPC & 68k titles (87 games + 34 apps/utilities) in a 5-tab Apple Launcher, ClarisWorks, SoundEdit 16, Audion, After Dark 4.94, Classilla & iCab, multisync resolutions (`640×480`–`1280×1024`) |
| `mac-os-8-6-ppc-v1` | **Mac OS 8.6 (Power Mac 7500)** (`8.6`, Power Mac) | `63,572,284` bytes (`60.6 MiB`) | `2,147,492,221` bytes (`2 GiB` cap) | `209,715,200` bytes (`200.0 MiB`) | Clean PowerPC Mac OS 8.6 Platinum desktop on Power Mac 7500 (`604e`, `128 MB`) with visible hardware cursor & multisync display |
| `mac-os-8-1-ppc-v1` | **Mac OS 8.1 (Power Mac 7500)** (`8.1`, Power Mac) | `37,485,509` bytes (`35.7 MiB`) | `2,147,576,464` bytes (`2 GiB` cap) | `113,246,208` bytes (`108.0 MiB`) | Clean PowerPC Mac OS 8.1 Platinum desktop on Power Mac 7500 (`604e`, `128 MB`) |
| `mac-os-8-1-mega-deluxe-v1` | **Mac OS 8.1 Mega Deluxe** (`8.1`, Color 68k) | `607,195,578` bytes (`579.1 MiB`) | `2,148,532,748` bytes (`2 GiB` cap) | `1,413,480,448` bytes (`1.32 GiB`) | 68k flagship: **99 curated apps, games & educational titles** across 8-tab Launcher (`640×480` & `800×600`), Oregon Trail v1.2, auto 1/4/8-bit color, tuned for **64 MB RAM / Pi Zero 2 W** |
| `mac-os-8-1-deluxe-v3` | **Mac OS 8.1 Deluxe v3** (`8.1`, Color 68k) | `219,298,341` bytes (`209.1 MiB`) | `2,148,532,748` bytes (`2 GiB` cap) | `687,865,856` bytes (`656.0 MiB`) | 23 classic games with automatic color mode switching, Thousands of colors, ClarisWorks 5, After Dark, cleaned extensions |
| `mac-os-8.1-v3` | **Mac OS 8.1 (v3)** (`8.1`, Color 68k) | `45,661,621` bytes (`43.5 MiB`) | `2,148,532,737` bytes (`2 GiB` cap) | `182,452,224` bytes (`174.0 MiB`) | Streamlined Mac OS 8.1 Platinum desktop with Apple's **Control Strip** (sound volume, color depth, resolution, AppleTalk, CD), cleaned extensions, Ethernet & DHCP |

### 3. System 7 (6 Editions — Color 68k Quadra 800, Power Mac 7500 & Compact Mac)

*Classic 1990s Macs · Color 68k, Power Mac & Compact.*

| Catalog ID | Name & OS (Hardware) | Download Size | Installed / Disk Capacity | Required Free Space | Highlights |
| --- | --- | --- | --- | --- | --- |
| `mac-os-7-6-1-ppc-v1` | **Mac OS 7.6.1 (Power Mac 7500)** (`7.6.1`, Power Mac) | `6,147,404` bytes (`5.9 MiB`) | `2,147,524,342` bytes (`2 GiB` cap) | `23,068,672` bytes (`22.0 MiB`) | Clean PowerPC Mac OS 7.6.1 on Power Mac 7500 (`604e`, `128 MB`) with fast MESH SCSI boot |
| `mac-os-7-5-5-deluxe-v4` | **Mac OS 7.5.5 Deluxe v4** (`7.5.5`, Color 68k) | `331,983,299` bytes (`316.6 MiB`) | `2,148,532,748` bytes (`2 GiB` cap) | `714,080,256` bytes (`681.0 MiB`) | **Updated in 6.1.0:** 5-tab Apple Launcher with **93 verified titles** (72 games + 21 apps/utilities, incl. Color *The Oregon Trail*, *SimCity 2000*, *Prince of Persia*, ClarisWorks 5, Kid Pix 2.5, After Dark), tuned for **64 MB RAM / Pi Zero 2 W** |
| `mac-os-7.5.5-v2` | **Mac OS 7.5.5 (v2)** (`7.5.5`, Color 68k) | `11,025,260` bytes (`10.5 MiB`) | `2,148,532,739` bytes (`2 GiB` cap) | `41,943,040` bytes (`40.0 MiB`) | Streamlined System 7.5.5 on Color 68k Quadra 800, cleaned extensions/PRAM, fast boot with Ethernet & DHCP |
| `mac-os-7-5-5-ppc-v2` | **System 7.5.5 (Power Mac 7500)** (`7.5.5`, Power Mac) | `20,439,325` bytes (`19.5 MiB`) | `2,147,498,319` bytes (`2 GiB` cap) | `69,206,016` bytes (`66.0 MiB`) | Native PowerPC System 7.5.5 on Power Mac 7500 (`604e`, `128 MB`) with Apple Control Strip |
| `system-7-1-deluxe-v1` | **System 7.1 Deluxe (Quadra 800)** (`7.1`, Color 68k) | `227,190,378` bytes (`216.7 MiB`) | `2,148,532,721` bytes (`2 GiB` cap) | `478,150,656` bytes (`456.0 MiB`) | **New in 6.1.0:** 1992–1994 Color 68k desktop with **40+ verified color games** (*SimCity 2000*, *Prince of Persia*, *Lemmings*, *Civilization*), Kid Pix 2.5, ClarisWorks 5, SoundEdit 16, HyperCard, and After Dark Flying Toasters |
| `system-7-1-v2` | **System 7.1 (Macintosh Classic)** (`7.1`, Compact Mac) | `2,790,738` bytes (`2.7 MiB`) | `41,992,675` bytes (`40 MB` SCSI HD) | `9,437,184` bytes (`9.0 MiB`) | **Updated in 6.1.0:** Full 40 MB hard-drive System 7.1 installation on Macintosh Classic (`4 MB` RAM) with TeachText, Disk First Aid, and Apple Desk Accessories |

### 4. System 6 (3 Editions — Compact Mac `macclassic`)

*Fast classic black-and-white Macintosh.*

| Catalog ID | Name & OS (Hardware) | Download Size | Installed / Disk Capacity | Required Free Space | Highlights |
| --- | --- | --- | --- | --- | --- |
| `system-6-0-8-deluxe-v1` | **System 6.0.8 Deluxe (Macintosh Classic)** (`6.0.8`, Compact Mac) | `26,840,709` bytes (`25.6 MiB`) | `104,907,235` bytes (`100 MB` SCSI HD) | `55,574,528` bytes (`53.0 MiB`) | **New in 6.1.0:** 100 MB Macintosh Classic hard drive packed with **35+ verified monochrome games** (*Oregon Trail*, *SimCity*, *Tetris*, *Dark Castle*), MacWrite, MacPaint, MacDraw II, Microsoft Word, HyperCard stacks, and After Dark Flying Toasters |
| `system-6-0-8-v1` | **System 6.0.8 (Macintosh Classic)** (`6.0.8`, Compact Mac) | `10,217,653` bytes (`9.7 MiB`) | `41,995,664` bytes (`40 MB` SCSI HD) | `25,165,824` bytes (`24.0 MiB`) | Final System 6 release (6.0.8) on 40 MB SCSI HD with MultiFinder and classic Desk Accessories |
| `system-6-0-3-classic-v1` | **System 6.0.3 (Classic Built-In)** (`6.0.3`, Compact Mac) | `2,234` bytes (`2.2 KiB`) | `3,683` bytes (ROM disk) | `—` *(ROM disk, ~`3 MiB` metadata)* | Instant-boot System 6.0.3 directly from the Macintosh Classic built-in ROM disk with zero hard-drive setup |

### 5. Early Macs (System 1–5) (5 Editions — Compact Mac `mac512k`, `macplus`, `macse`)

*Original 1984–1987 black-and-white Macs.*

| Catalog ID | Name & OS (Hardware) | Download Size | Installed / Disk Capacity | Required Free Space | Highlights |
| --- | --- | --- | --- | --- | --- |
| `system-5-0-deluxe-v1` | **System 5.0 Deluxe (Macintosh SE)** (`5.0`, Compact Mac) | `6,773,157` bytes (`6.5 MiB`) | `41,992,665` bytes (`40 MB` SCSI HD) | `18,874,368` bytes (`18.0 MiB`) | **New in 6.1.0:** 1987 Macintosh SE desktop with MultiFinder, **verified 1980s games** (*Shufflepuck Cafe*, *Crystal Quest*, *StuntCopter*), HyperCard with stacks, PowerPoint, MacWrite, MacPaint, and classic utilities |
| `system-5-0-v1` | **System 5.0 (Macintosh SE)** (`5.0`, Compact Mac) | `708,667` bytes (`692.1 KiB`) | `5,172,624` bytes (`5 MB` SCSI HD) | `6,291,456` bytes (`6.0 MiB`) | Clean 1987 Macintosh SE desktop with early MultiFinder multitasking |
| `system-3-2-deluxe-v1` | **System 3.2 Deluxe (Macintosh Plus)** (`3.2`, Compact Mac) | `1,311,785` bytes (`1.25 MiB`) | `41,992,669` bytes (`40 MB` SCSI HD) | `6,291,456` bytes (`6.0 MiB`) | **New in 6.1.0:** Ready-to-play 1986 Macintosh Plus 40 MB drive with MacWrite 4.5, MacPaint 1.5, MacDraw, Microsoft Word 1.0, MacProject, and verified early monochrome games (*Dark Castle*, *Lode Runner*) |
| `system-3-2-v1` | **System 3.2 (Macintosh Plus)** (`3.2`, Compact Mac) | `226,570` bytes (`221.3 KiB`) | `416,426` bytes (400K floppy) | `—` *(400K floppy)* | Authentic 1986 Macintosh Plus startup disk with classic Desk Accessories & Control Panel |
| `system-1-1-v2` | **System 1.1 (Macintosh 512K)** (`1.1`, Compact Mac) | `278,296` bytes (`271.8 KiB`) | `819,662` bytes (2 × 400K floppies) | `—` *(2 × 400K floppies)* | **Updated in 6.1.0:** 1984 Macintosh 512K startup floppy with English **MacWrite 4.5** & **MacPaint 1.5**, Desk Accessories, plus a bonus second 400K **Mac Classics** games disk (*Lode Runner*, *Daleks*, *Klondike 4.0*) |

### 6. Mac OS X (4 Editions — `powerMacOSX`, x86-64 PCs Only)

*Aqua desktop & Power Mac G5 3D (PC only).*

| Catalog ID | Name & OS (Build) | Download Size | Installed / Disk Capacity | Required Free Space | Auto-Applied Recommended Settings | Highlights |
| --- | --- | --- | --- | --- | --- | --- |
| `mac-os-x-10-4-11-tiger-deluxe-v1` | **Mac OS X 10.4.11 Tiger Deluxe** (`10.4.11`, `8S165`) | `8,419,440,145` bytes (`7.84 GiB`) | `34,359,755,072` bytes (`32 GiB` cap) | `12,509,511,680` bytes (`11.65 GiB`) | `2048 MB` RAM, `ati-radeon` | Loaded Tiger edition with **iLife ’06**, **Quake III Arena**, period PowerPC games, creative tools & screensavers |
| `mac-os-x-10-4-11-tiger-period-v1` | **Mac OS X 10.4.11 Tiger · Period Edition** (`10.4.11`, `8S165`) | `1,155,121,688` bytes (`1.08 GiB`) | `34,359,755,020` bytes (`32 GiB` cap) | `3,078,619,136` bytes (`2.87 GiB`) | `1024 MB` RAM, `ati-radeon` | Mac OS X 10.4.11 Tiger with Spotlight & Dashboard, Camino 1.0, Audacity 1.2.6a, Smultron 1.2.5, VLC 0.8.4a, GLtron 0.70 |
| `mac-os-x-10-3-9-panther-period-v1` | **Mac OS X 10.3.9 Panther · Period Edition** (`10.3.9`, `7W98`) | `1,275,715,952` bytes (`1.19 GiB`) | `17,179,885,838` bytes (`16 GiB` cap) | `3,510,632,448` bytes (`3.27 GiB`) | `1024 MB` RAM, `ati-radeon` | Brushed-metal Panther with Exposé, Camino 0.8.4, Smultron 1.1, VLC 0.7.2, Fugu 1.1.3, Maelstrom 3.0.6, GLtron 0.70 |
| `mac-os-x-10-2-8-jaguar-period-v1` | **Mac OS X 10.2.8 Jaguar · Period Edition** (`10.2.8`, `6R73`) | `561,636,513` bytes (`535.6 MiB`) | `17,179,885,838` bytes (`16 GiB` cap) | `1,513,095,168` bytes (`1.41 GiB`) | Default | Classic 2002 Aqua Mac OS X 10.2.8, Camino 0.7, VLC 0.6.2, BBEdit Lite 6.1.2, GLtron 0.70, OnyX 1.3.1 |

> [!NOTE]
> `installedBytes` and `diskCapacityBytes` reflect the **logical sparse disk capacity** (2 GiB, 16 GiB, or 32 GiB). Actual disk space consumed on RetroBoot's `RBDATA` XFS partition matches `requiredStorageBytes` and grows only as you save new files inside Mac OS.

---

## Spotlight: Mac OS 9.2.2 Mega Deluxe v7

**Mac OS 9.2.2 Mega Deluxe v7** (`os922-mega-deluxe-v7`) is RetroBoot's flagship Kids & Family edition, bringing together creative studios, classic educational adventures, focused productivity & audio tools, and arcade favorites in one curated desktop (`apps/reports/mega-deluxe-v7-20261125.md`):

<img src="../images/manual/finder-mega-deluxe-v7.png" width="760" alt="Mac OS 9.2.2 Mega Deluxe v7 Finder with focused 4-row 8-tab Apple Launcher and clean ACTION Menus">

- **126 Curated Titles Across 8 Launcher Tabs:** Apple's **Launcher** is pre-sized to **4 full rows × 7 columns** (28 icons per screen) with **8 category tabs** arranged cleanly across two header rows (**126 Launcher buttons / 126 unique targets**). In v7, the default **`Applications`** tab focuses strictly on **13 productivity & audio/media apps** (`Acrobat Reader 5.0`, `AppleCD Audio Player`, `Audion`, `Claris Home Page`, `ClarisWorks`, `Graphing Calculator`, `Note Pad`, `PictureViewer`, `QuickTime Player`, `SimpleSound`, `SimpleText`, `SoundEdit 16`, and `SoundJam MP`), removing standalone utilities, benchmarks, browsers/mail, and duplicate games while preserving underlying tools in `Utilities` / Desktop / ACTION GoMac Start Menu.
- **Color *The Oregon Trail* (v1.2 + Oregon Color v1.1):** v7 upgrades original MECC *The Oregon Trail* to **v1.2** with **Oregon Color v1.1**, pre-personalized natively (`"RetroBoot"` / `"Classic Mac"`) so launching goes directly to the 256-color title screen with no modal registration prompt, wrapped by `Play The Oregon Trail` (`RBcf` 8-bit color mode switching on launch/quit) alongside its Launcher and Start Menu color icons. (*Oregon Trail II* stays alongside it.)
- **Featured Family & Creative Favorites:** **Kid Pix Studio Deluxe**, **Kid Pix Studio**, **Logical Journey of the Zoombinis**, **The Oregon Trail (v1.2 Color)**, **Amazon Trail 3rd Edition**, **Magic School Bus (Human Body & Ocean)**, **The Way Things Work**, **SimCity Classic / SimCity 2000**, **DinoPark Tycoon**, **Marble Drop**, **Myst**, and **ClarisWorks 5**.
- **Clean ACTION Menus™ (Corner Menus Removed):** `dACTION Menus™` remains enabled in `System Folder:Extensions` for hierarchical Apple menu submenus (`Sapl`), Open Windows / Documents (`Snap`), Drives (`Ssys`), and Application switcher (`Sprc`), while the far-left (`Slft`) and far-right (`Srit`) corner dropdown `▼` menus are removed cleanly. Startup tips stay disabled and *Internet Explorer* remains in Compatibility exclusions.
- **ACTION GoMac™ Battery Monitor & 2-Second Hover Delay (`dlay=120`):** Moving the pointer to the bottom edge reveals the ACTION GoMac Start Menu and tray only after a **2.0-second** intentional hover. On laptop/PMU systems (`Battery Monitor` installed in GoMac alongside `Monitor Resolution`, `Monitor BitDepth`, and `Sound Volume`), the tray renders the live AC/battery charge meter (automatically hidden when running on non-PMU desktop hardware; shutting down a non-PMU machine removes `Battery Monitor` from GoMac's module list).
- **7 On-Demand Virtual CDs (0 CDs Mounted at Boot):** All 7 CD-based titles (*Kid Pix Studio*, *The Way Things Work*, *Kid Pix Studio Deluxe*, *Magic School Bus - Human Body*, *Magic School Bus - Ocean*, *Zoombinis Logical Journey*, and *Amazon Trail 3*) plus *Myst* live as standalone `GImg`/`VCDM` `.iso` images on `Macintosh HD` paired with stay-open AppleScript launcher applets. Clicking an app mounts its virtual CD automatically, closes any auto-opened CD Finder window, launches the game, and cleanly unmounts the CD when you quit—leaving **zero CDs cluttering the Desktop at boot**.
- **Host-Governed Boot Resolution:** Mega Deluxe v7 keeps `Display Preferences` absent and ` RetroBoot Display Startup` enabled, booting directly at the host-chosen RetroBoot resolution (`960×540`, `1280×800`, etc.).

> [!IMPORTANT]
> **Zero Kid-Proofing Locks (Decision D087):** By design, RetroBoot includes **no PIN gates, parental lockouts, or Web Helper allowlist filters**. Letting kids explore Classic Mac OS freely—clicking into control panels, moving folders, and trying out apps—is part of the experience. Automatic **Fresh Install** checkpoints let you restore a clean system in seconds whenever needed.

---

## Overview of the Other Editions

- **Clean Mac OS 9.2.2 (v6) & Mac OS 9.2.1 (v5):** Fast, minimal bases with QuickTime 6 (`9.2.2 v6`) or QuickTime 5 (`9.2.1 v5`), AirPort 2.0.4, Classilla, iCab, Internet Explorer, Netscape, Acrobat Reader 5, ATI 3D software, Time Synchronizer, and crisp RetroBoot Display.
- **Mac OS 9.2.2 Deluxe v11:** Includes **16 classic games** (including *Shanghai II*, *Snood*, *Glider PRO*, *Crystal Quest*, *SimCity Classic/2000*, *Bolo*, *Escape Velocity*, *Myst*, *Marathon 2*, *Quake*, *Quake III Arena Demo*), **Audion 3** with 6 extra faces, 6 visualizers, and a ready SomaFM **Groove Salad** playlist, 3 original Apple QuickTime sample movies, **After Dark 4.94** (*2.0 Flying Toasters*), clean ACTION Menus™, ACTION GoMac Battery Monitor & 2-second bar delay, and a clean Desktop.
- **Mac OS 9.2.2 SuperDeluxe v8:** Expands the game library to **59 classic games** across Arcade, Puzzle & Cards, Strategy & Simulation, Adventure, and Action & 3D (including *Harry the Handsome Executive*, *Mighty Mike*, *Bub & Bob*, *Wolfenstein 3D*, *Angband*, *King's Quest VI*, *Nanosaur*, and *Cro-Mag Rally*), upgrades *The Oregon Trail* to **Color v1.2 + Oregon Color v1.1**, adds **ClarisWorks 5**, **Claris Home Page 3**, **SoundEdit 16**, and the **complete After Dark collection**, with clean ACTION Menus™, ACTION GoMac Battery Monitor & 2-second bar delay, clean SimpleText printing (`TeachText 1.2` removed), and a clean Desktop.
- **Mac OS 8.6 Deluxe (Power Mac 7500, `mac-os-8-6-deluxe-v1`):** **121 verified PowerPC & 68k titles** (`87` classic games across *Action & Arcade*, *Strategy & Sim*, and *Puzzles & Learn* plus `34` productivity, creative, internet, and utility apps including ClarisWorks, SoundEdit 16, Audion, After Dark 4.94, Classilla, and iCab) in a single-row 5-tab Apple Launcher, with a visible RaDACal hardware cursor and crisp multisync resolutions (`640×480` through `1280×1024`) in **Monitors & Sound**.
- **Mac OS 8.1 Mega Deluxe v1 (68k Kids & Family):** Flagship 68k family edition packing **99 curated apps, games, and educational titles across an 8-tab Apple Launcher** (`Action & 3D`, `Applications`, `Arcade`, `Build`, `Create`, `Explore`, `Learn`, `Puzzles`), pre-sized to fit cleanly inside both `640×480` and `800×600`, pre-personalized *The Oregon Trail* v1.2, automatic 1-bit/16-color/256-color switching, and streamlined extensions tuned to run smoothly even in **64 MB RAM** on a **Raspberry Pi Zero 2 W**.
- **Classic & Deluxe System 1.1–7.5.5 Editions:** New and updated ready-to-play editions for **System 1.1 (`v2`)**, **System 3.2 Deluxe**, **System 5.0 Deluxe**, **System 6.0.8 Deluxe**, **System 7.1 (`v2`)**, **System 7.1 Deluxe (Quadra 800)**, and **Mac OS 7.5.5 Deluxe v4** (`93` verified games & apps, tuned for `64 MB` RAM / Pi Zero 2 W)—alongside clean **System 7.5.5 (v2)** and **Mac OS 8.1 (v3)** with Apple's **Control Strip** (sound volume, color depth, resolution, AppleTalk, and CD). On 68k Macs, `rbplatinum` extracts authentic Mac icons directly from your Mac OS 8.1 or 7.5.5 disk for the local **Ctrl+Alt+Delete** panel and Web UI.

<img src="../images/manual/zero2w-system755.png" width="640" alt="System 7.5.5 running on Raspberry Pi Zero 2 W">

- **Mac OS X 10.2.8 Jaguar, 10.3.9 Panther & 10.4.11 Tiger (Period & Tiger Deluxe):** For x86-64 PCs wanting PowerPC Aqua nostalgia. The Period editions bundle period-authentic apps (Camino, VLC, Smultron, Audacity, Fugu, Maelstrom, GLtron), while **Tiger Deluxe** adds **iLife ’06**, **Quake III Arena**, and period PowerPC games. On `x86_64` PCs, **RetroBoot 6.2.0 recommends running Mac OS X 10.4 Tiger as a Power Mac G5 (`PowerMac7,3`, 2 CPUs, 2048 MB RAM) with ATI Radeon 9800 3D acceleration** (**Full GL**, `gl=on`), and provides a guided ROM download/USB setup if the 128 KB Mac FCode ROM is not installed yet (**10.3.9 Panther · Period Edition** and **10.2.8 Jaguar** run on **Power Mac G4**, and you can switch Tiger or custom blank OS X disks between Power Mac G5 and Power Mac G4 anytime in **Startup Disk → Options…** or Web `#/machine`).

*(Also in **Startup Disk → Options…** and Web **`#/storage` / `#/machine`**, per-machine memory choices for **Old World PowerPC** [`64`, `128`, `256`, `512 MB`] and **Compact 68k** [`512 KB`–`4 MB`] stay isolated per machine without affecting New World PowerPC Mac OS 9 memory settings.)*

---

## Switching Macs, Downloading & Checkpoints (`Startup Disk`)

You can keep multiple Macs installed side by side—for example, Mega Deluxe v7 for family gaming, Clean 9.2.2 for software tinkering, System 7.5.5 for 68k nostalgia, and Tiger Deluxe on an x86 PC.

<table>
  <tr>
    <td align="center">
      <img src="../images/manual/panel-startup-disk.png" width="390" alt="Startup Disk window listing installed Macs, Options, Checkpoints, and New Blank Disk">
    </td>
    <td align="center">
      <img src="../images/download-a-mac.png" width="390" alt="Download a System catalog selector">
    </td>
  </tr>
</table>

### Switching Macs & Per-Mac Options

1. Press **Ctrl+Alt+Delete** and open **Startup Disk**.
2. Select any installed Mac in the list and click **Use This Mac**.
   - If Mac OS is currently stopped, the new Mac becomes active immediately.
   - If another Mac is currently running, **Startup Disk** marks your selection **Starts next** alongside the **Running** Mac and offers **Restart Now** (or you can finish saving your work and restart later).
3. Click **Options…** on any selected machine to configure per-machine hardware and graphics:
   - **Compact 68k & Old World Power Mac (`compact68k`, `oldworld-ppc`):** Select **Memory (RAM)** on Power Mac 7500 (`64–512 MB`); Compact 68k models (`mac128k` through `macclassic`) use hardware-accurate fixed memory, optional floppy/ROM-disk images, and optional SCSI hard disks.
   - **68040 Quadra / PowerPC Classic:** **Memory (RAM)** (`64–256 MB` on Quadra 800, `256–896 MB` on PowerPC OS 9) and **Graphics** (`Standard VGA` vs `ATI Radeon (3D)` on PowerPC).
   - **Mac OS X (`10.4` Tiger / G5-compatible disks on `x86_64`):** Switch between **Power Mac G5 (`PowerMac7,3`)** and **Power Mac G4**, adjust **Processors** (`1` / `2` / `4`; schema supports `1–16` and caps `10.3` at `2` if manually selected), **Memory (RAM)** (`1024–4096 MB` in panel, `512–16384 MB` via schema), **Graphics** (`ATI Radeon 9800`, `ATI Radeon 7000`, `Standard VGA`), and **3D Acceleration** (`Fast`, `Full`, `Software`), or launch **Download / Upload Radeon ROM…**.
   - **Apple / Bandai Pippin:** Configure **Video Output** (`NTSC` / `PAL` / `VGA`), **Memory** (`5–16 MB`), **Startup Mode** (`Chooser` vs `Direct`), and **Controller Mapping…**.
   - **Windows PC (`winpc` — Windows 3.11 / 95 / 98):** Configure **Memory** (`auto`, `16–512 MB`; capped at `128` MB on Pi Zero 2 W) and **3dfx Voodoo2 3D** (`auto`, `on`, `off` for Windows 95 and Windows 98). See [Chapter 14](14-windows-311-95-98.md).
   These per-machine overrides are shared directly with the Web UI.
4. You can also create a **New Blank Disk…** (`2–64 GB` sparse disk for installing from a physical CD or ISO, plus **Compact 68k** `mac128k`–`macclassic` models and **Old World Power Mac 7500**; whenever a required Quadra 800, Compact 68k, or Power Mac 7500 ROM is missing, RetroBoot guides you straight into the copyright-confirmed HTTPS download or USB copy step and continues automatically), boot once from an optical disc or ISO via **Start Up from CD…** (or **Start Up from Disc…** for OS X), **Eject** attached USB Share flash drives, or **Delete…** unused Macs (RetroBoot protects the currently running, active startup, and sole remaining Mac from accidental deletion).

### Downloading Additional Macs or Adding Apple Pippin

Open **Ctrl+Alt+Delete → Download a System** (or click **Download a System…** inside **Startup Disk**) to browse the catalog grouped by OS folder (*Mac OS 9*, *Mac OS 8*, *System 7*, *System 6*, *Early Macs (System 1–5)*, *Mac OS X*, plus *Apple / Bandai Pippin*), download ready-to-run editions (with automatic copyright-confirmed ROM setup if a selected Mac needs one), add **Apple / Bandai Pippin** alongside your existing Mac OS installations, add third-party HTTPS catalogs via **Image Servers…**, or import `.tar.gz` archives **From a USB Disk…**. (In the Web UI, **`#/storage` → Import from Catalog** uses the exact same OS-grouped folder layout with quick-filter pills and plain-English hardware badges.)

- **Switching to Apple Pippin after installing Mac OS:** On PCs, Raspberry Pi 4/5, and Gemini PDA builds with the Pippin runtime, **Download a System** lists **Apple / Bandai Pippin** at the bottom of the catalog (click **Browse all … Library Macs** if the featured hero picks are shown). Selecting it and clicking **Set Up…** launches the guided 6-step Pippin console wizard without removing your existing Macs; you can switch freely between Mac OS (for example **Mac OS 9.2.2**) and **Apple Pippin** anytime in **Startup Disk** or Web **`#/storage`** / **`#/machine`**.
- When a Mac download completes while another Mac is running, RetroBoot asks whether to restart into your new Mac right away or keep it ready in **Startup Disk**:

<img src="../images/download-finished.png" width="440" alt="Download complete prompt offering to restart into the newly imported Mac">

### Automatic **Fresh Install** & Manual Checkpoints

Every time you download or import a Mac, RetroBoot automatically creates an instant XFS reflink snapshot named **Fresh Install** (`kind="fresh-install"` in `hostd.py`). RetroBoot also takes an automatic pre-repair snapshot before running offline `fsck.hfsplus` / `fsck.hfs` after an unclean shutdown.

- **Save a checkpoint anytime:** Open **Startup Disk → Checkpoints… → Save Checkpoint**. If that Mac is currently running, RetroBoot shuts it down cleanly first so the snapshot is always consistent.
- **Restore a checkpoint:** Select **Fresh Install** (or any saved checkpoint) in **Checkpoints…** and click **Restore…** to return that Mac's disk (and startup memory/NVRAM on Mac OS X) to its exact earlier state in seconds.

[← Previous](03-installation.md) · [Table of Contents](README.md) · [Next →](05-everyday-use-and-peripherals.md)
