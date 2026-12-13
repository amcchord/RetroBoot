# First start and setup

On most installs, power-on plays your startup chime (when staged) and boots straight through the checkerboard to the Mac Finder using the Mac, display scale, and time zone you chose in the installer. This page covers setting up a fresh install with no Mac yet, how RetroBoot prepares disks, and changing controls later.

## Unified OOBE: Choosing Mac, Apple Pippin, or Windows PC

If you chose **Install RetroBoot Only…** or booted a fresh Raspberry Pi 4/5 card, first start opens RetroBoot **7.1.3**'s unified onboarding (`OobeWelcome` → `TimeZone` → `Set Up Mac, Pippin, or Windows`):

<img src="../images/manual/oobe-choose-system.png" width="540" alt="RetroBoot Set Up Mac, Pippin, or Windows screen">

1. Configure **Wi-Fi / Network…**, **Bluetooth…** (including wireless game controllers), and your **Command key**, then confirm your auto-detected **Time Zone**.
2. On the system chooser, select **Classic Mac & Mac OS X**, **Apple / Bandai Pippin**, or **Windows 3.11 / 95 / 98**:
   - **Apple / Bandai Pippin:** Launches the 6-step Pippin wizard (Kinka 1.3 ROM, controllers, Archive.org Redump/non-Redump games). See [Chapter 13](../manual/13-apple-bandai-pippin.md).
   - **Windows 3.11 / 95 / 98:** Confirms the copyright notice, installs your chosen Windows Base or Deluxe edition, and automatically switches the local panel and Web UI into the Windows 98 theme. See [Chapter 14](../manual/14-windows-311-95-98.md).
   - **Classic Mac & Mac OS X:** Choose **The Internet** (built-in **29-Mac library**—free, HTTPS SHA-256 verified) or **A USB disk** (to import `.tar.gz` archives).
3. In **Download a System**, pick right from the featured choices at the top:
   - **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7** (*Kid Pix Studio Deluxe*, *Zoombinis*, Color *The Oregon Trail* v1.2, and 126 curated titles).
   - **Clean Mac OS 9.2.2** (fast, clean Mac OS 9.2.2 ready for your own software).
   - Or browse all **29 Mac editions** (68k System 7.5.5 / 8.1 including **8.1 Mega Deluxe**, Deluxe, SuperDeluxe, and Mac OS X Jaguar/Panther on Power Mac G4 plus **10.4 Tiger** on PCs—recommending **Power Mac G5 `PowerMac7,3` + ATI Radeon 9800** with a guided Copyright & ROM walkthrough for Tiger).
4. RetroBoot downloads, verifies SHA-256, prepares the disk, creates an automatic **"Fresh Install"** checkpoint, and offers **Start Mac OS**.

<img src="../images/manual/oobe-g5-tiger.png" width="540" alt="Power Mac G5 and ATI Radeon 9800 recommendation for Mac OS X 10.4 Tiger">

<img src="../images/manual/installer-timezone.png" width="548" alt="Time Zone selector with region popup and city search">

<img src="../images/manual/installer-done.png" width="428" alt="Setup complete dialog offering Start Mac OS">

## What RetroBoot does to a new Mac disk

Whenever a Mac disk is imported, RetroBoot prepares it safely offline and saves a golden **"Fresh Install"** reflink checkpoint automatically:

- **Golden "Fresh Install" & pre-repair protection:** Instant XFS reflink snapshots let you reset back to a brand-new state anytime, and RetroBoot takes a pre-repair snapshot before running `fsck.hfsplus` after unclean shutdowns.
- **No stuck Disk First Aid dialogs:** Offline repair runs automatically before boot if needed.
- **Energy Saver stays awake:** Prevents the emulated Mac from falling asleep on its own (you can still choose Sleep manually on laptops).
- **DHCP Ethernet & AirPort handoff:** Keeps Mac networking effortless and syncs host Wi-Fi network names automatically when AirPort is enabled (passwords stay private on the host).
- **Real-time clock & low idle CPU:** Syncs Mac OS Time Synchronizer to your timezone and turns off background Speech Recognition listening.

## Changing setup later

Everything you chose in the installer or in RetroBoot Setup can be changed later in the **RetroBoot** window. Press **Ctrl+Alt+Delete** at any time—even while Mac OS is running—to open it over the dimmed screen:

<img src="../images/manual/panel-main-341.png" width="720" alt="The RetroBoot window over the dimmed Finder">

| Icon | What it controls |
| --- | --- |
| **Startup Disk** | Pick the default Mac or Pippin console, manage [checkpoints](../manual/11-updates-recovery-and-troubleshooting.md#checkpoints--disk-safety) (including **Fresh Install**), configure G5 / Pippin **Options…**, create blank disks, or boot from a CD/ISO |
| **Download a System** | Download any of the 24 Macs, add custom [image servers](image-servers.md), or import from USB |
| **Software Update** | Check for signed over-the-air updates (PC, Raspberry Pi 4/5, and 4-part MBR Pi Zero 2 W) or install `.rbu` bundles from USB |
| **Network & Web Access** | Wi-Fi, QR code & pairing code, certificate SHA-256 fingerprint, AirPort adapter, Modern Web Helper |
| **Display & Sound** | Pixel size, resolution, scaling, rotation, **Startup Chime**, **Test Sound**, **Audio Output**, **Gamepad mode**, mouse DPI & key swaps |
| **Bluetooth** | Pair Bluetooth keyboards, mice, trackpads, speakers, and game controllers |
| **Date & Time** | Change timezone |
| **Diagnostics** | Hardware identity, board thermal/power status, screenshots and evidence bundles |

Everything changed in the **RetroBoot** window shares the exact same validated configuration as the [web management portal](web-management.md).

See [Everyday use](../manual/05-everyday-use-and-peripherals.md) or [Families & kids guide](families-and-kids.md).
