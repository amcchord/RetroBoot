# First start and setup

If you chose a system in the installer, let it start. At a Mac desktop, open **File** and press **Escape**. On Windows 95 or 98, open **Start**. On Pippin, move the selection in the game list.

## First start without a system

After **Install RetroBoot Only…**, choose a system. The current installer saves your time zone, including UTC. With an older installer or a fresh Raspberry Pi card, you may see **Welcome to RetroBoot** first.

1. If Welcome appears, join Wi-Fi or use Ethernet for downloads. With a USB archive or a preloaded system, choose **Continue Offline**. You can change the Command key and pair Bluetooth devices later.
2. Check the clock if prompted. Select your city or search for a nearby city in the same time zone. On a Zero 2 W with preloaded Macs, select a disk and choose **Start Mac OS**.
3. Select a system. Use **Tab** to move between controls, arrow keys to change the selection and **Space** to press the focused button. **Back** lets you change your mind.

<img src="../images/manual/oobe-choose-system.png" width="540" alt="Set Up Mac, PC or Pippin with local network and USB options">

- **Classic Mac & Mac OS X** opens the download list. Pick a smaller clean edition or a Deluxe edition with apps. For a local archive, choose **USB Disk…** with Mac highlighted. If you see a source screen on an older release, choose **The Internet** or **A USB disk**.
- [Classic Windows PC](../manual/14-windows-311-95-98.md) offers Base and Deluxe editions after the software notice. Use a blank disk only if you have your own installation media. The [Windows Radeon BIOS](../manual/06-display-and-3d-graphics.md#windows-radeon-7000-pc-video-bios) is for prepared test images only.
- [Apple / Bandai Pippin](../manual/13-apple-bandai-pippin.md) guides you through the startup ROM, controls and games.

If setup lists several startup disks, highlight the one you want. Choose **Start Windows** or **Start Mac OS** to start that disk. On the installation confirmation, **More Setup…** opens the RetroBoot panel without starting the system.

If the catalog fails, use **Network…** and **Try Again**. After **Stop Download**, select the same edition and choose **Resume** when available. Wait for verification and disk preparation to finish before starting the system.

New Mac OS 9 downloads start with **ATI Radeon** when the computer and disk support it. To use Standard VGA, clear **3D acceleration (ATI Radeon)** in **Display & Sound → Monitor** and restart Mac OS.

For Mac OS X, leave pixel size on **Automatic** to request 1× where supported. After a download or import, check the actual size in **System Preferences → Displays**. [Mac OS X startup resolution](../manual/06-display-and-3d-graphics.md#mac-os-x-startup-resolution)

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
| **Save States** | On a Quadra 800, [save a game and resume it later](../manual/05-everyday-use-and-peripherals.md#save-and-restore-a-game) |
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
