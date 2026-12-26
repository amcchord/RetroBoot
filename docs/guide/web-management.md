# Web management

For a Windows startup disk, use **Start** to open a settings window. Use the arrow keys and Enter to select a command, or Esc to dismiss the menu. On compatible Windows 3.11 disks, choose **Display & Input → Windows 3.11 desktop** and restart Windows. See [Windows controls](../manual/14-windows-311-95-98.md) for display and sound settings.

Use **Display & Input** to choose the main connector and the resolution of each monitor. On a Quadra 800 with System 7.5.5 or Mac OS 8.1, **Extend** gives Finder two screens after a Mac restart. **Screen** shows both in one view. See [Two displays](../manual/06-display-and-3d-graphics.md#two-displays).

On supported laptops, use **Display & Input → Current Display → Built-in display brightness** to adjust the backlight without the laptop's keyboard.

On supported PC laptops, open **Machine & Startup → Battery** to choose [what closing the lid does](../manual/05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) on battery and when plugged in. Web access pauses while the computer sleeps.

If the laptop reports 0% while it still has charge, open **Machine & Startup → Battery**. Read [Faulty battery gauges](../manual/05-everyday-use-and-peripherals.md#faulty-battery-gauges) before turning off automatic shutdown.

For Mac OS X, **Guest screen** shows the desktop size. **RetroBoot scale** describes the local controls. [Check the startup resolution](../manual/06-display-and-3d-graphics.md#mac-os-x-startup-resolution).

When **Screen** changes size, wait for the new picture before tapping. If you mute the sound, playback resumes with current audio when you turn it back on. [Remote Screen controls](../manual/09-web-management-and-remote-screen.md#94-remote-screen-kvm).

For a slow trackpad, open **Display & Input**, move **Pointer speed** to **1.5×** and choose **Apply**. This adjusts the local pointer in both the RetroBoot panel and the guest.

To [scroll in Windows](../manual/14-windows-311-95-98.md#mouse-wheel), click inside the guest picture first. Click outside it to scroll the browser page.

Every RetroBoot serves its own management page. Open it from a phone or another computer on the same network. You don't need a cloud account, an internet connection or even a working Mac OS: the page keeps working while Mac OS is frozen, because it doesn't run inside the emulator.

<img src="../images/manual/web-overview.png" width="760" alt="The paired RetroBoot Overview shows the running Mac, startup timeline and system status">

<sub>Platinum Overview rendered with sample data. Choosing a Windows startup disk switches the browser to the Windows 98 theme.</sub>

The Platinum theme uses Mac-style controls. The Windows 98 theme has a **Start** button. Both show the system RetroBoot is running. **Signed in as Mac (Safari)** identifies the browser you paired.

## Pairing a browser

1. On the computer, press **Ctrl+Alt+Delete** and open **Network & Web Access**. In first-time setup, **Network…** in the RetroBoot Setup window opens it too, and the installer's Network step shows the same address and code.
2. The window shows the address, a 6-digit pairing code, a QR code of the address and the fingerprint of RetroBoot's certificate:

   <img src="../images/manual/panel-network-web-access.png" width="588" alt="Network & Web Access: On your phone or computer, open https://192.168.1.40/ or https://retroboot.local/. Example pairing code, certificate SHA-256 fingerprint, QR code, Allow web management, Wi-Fi…, Web Helper…, New Code, Done">

   <sub>Rendered from RetroBoot's own window with example values.</sub>

3. Open the address in a browser, or scan the QR code. Each RetroBoot makes its own certificate, so the browser warns that it doesn't recognize it. Compare the fingerprint the browser shows with the one on the computer, then continue.
4. Enter the code and give the browser a name:

   <img src="../images/manual/web-pairing.png" width="512" alt="Pair with RetroBoot: enter the 6-digit code shown on the computer, name this device, Pair">

A code works once and expires after 5 minutes. After too many wrong codes it's retired, and **New Code** makes another. Paired browsers are listed under **Paired Devices**, where you can sign them out one by one:

<img src="../images/manual/web-devices.png" width="760" alt="Paired Devices with Direct USB, connected Bluetooth and USB game controllers plus paired browsers with Remove and Sign Out buttons">

 Unticking **Allow web management** turns the web page off entirely; the panel on the computer always keeps working.

The name `retroboot.local` works on most phones and computers. When two RetroBoots share a network, the second one gives itself a unique name such as `retroboot-1a2b.local`, and the panel shows the name it really has.

> **Running in VirtualBox?** VirtualBox's default **NAT** network gives the VM an isolated `10.0.2.15` address, which blocks incoming browser connections and `retroboot.local` from your host. Switch the VM's **Network → Attached to** setting from **NAT** to **Bridged Adapter**, or add a NAT **Port Forwarding** rule (such as Host Port `8443` → Guest Port `443`) and open `https://localhost:8443/`.

### Using Screen without a monitor

Pair the browser before disconnecting the display. On the next startup, open **Screen** to use the guest. Choose **Recovery…** to open the control panel at 800×600. To pair another browser, reconnect a display for the local code.

## Finding your way around

The window on the left (or the **Go** menu on a phone) lists the pages:

| Page | What it's for |
| --- | --- |
| **Overview** | Which guest is running, its startup timeline, a live picture, the address and version |
| **[Screen](../manual/09-web-management-and-remote-screen.md)** | View or control the active guest. Click **Sound: Off** to listen, or **Sound: Retry** if the connection failed. |
| **[Files](../manual/08-files-usb-and-printing.md)** | Copying files, viewing Print-to-PDF drawings, previewing PICT/images, moving items, downloading `.zip` folders, and safe-ejecting USB drives |
| **Machine & Startup** | Default Mac, Pippin, or Windows PC, per-machine memory & G4/G5 switch (`PowerMac7,3` + Radeon ROMs), processor, **CPU speed limit**, **Send Ctrl+Alt+Delete to Windows**, time zone, battery display, automatic start and startup indicator |
| **Display & Input** | [Drawing tablet pressure in Mac OS 9](../manual/05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9), display scaling, pixel size, G4/G5 graphics settings, active Windows graphics cards, rotation, resolution, keyboard swaps, gamepad preset (`Arrows` / `WASD` / `AppleJack` / `Off`), button mapping, natural scrolling and mouse DPI |
| **Sound** | Volume, mute, startup chime style (**Automatic**, **Mac OS 9**, **Quadra**, **Power Mac**, **Mac II**, **Macintosh SE**, **Off**), output selector & **Test Sound** |
| **Printers** | Configure physical/network/USB **CUPS** printers, switch print output between **Save as PDF** and a printer queue, optional PDF copy, and test pages (Mac OS 9 automatically configures **RetroBoot Printer** as an **Apple Color LaserWriter 12/600 PS** over TCP/IP LPR `10.0.2.2` with AppleTalk kept off) |
| **Storage & Media** | Your Macs & Windows PCs, automatic **Fresh Install** & manual checkpoints, 29-Mac catalog + **Windows 98 / 95 / 3.11** groups, **Apple Pippin Console & Archive.org Game Library**, **New Blank Windows PC Disk**, USB drive sharing, and CD-ROM disc |
| **Network** | Quick-jump sections, **Modern Web Helper** with **Sites not to help (whitelist)** passthrough, Wi-Fi, Mac OS AirPort networking, and the remote screen |
| **Diagnostics** | Versions, host graphics card(s) / VRAM / 3D acceleration status, screenshots, the startup timeline, logs and evidence bundles |
| **Recovery** | Clean and forced restarts and shutdowns, the last settings that worked, and hidden **Developer Tools** unlock (5-tap version badge) |
| **[Software Update](software-update.md)** | Installing a newer RetroBoot, or going back |
| **Paired Devices** | [Attach and release a USB device](../manual/08-files-usb-and-printing.md#direct-usb) for the running guest. Connected USB & Bluetooth game controllers (`AppleJack` link) and the browsers paired to manage this RetroBoot |

Use the guest menu in Platinum or **Start** in the Windows theme for restart, shutdown and force actions. **Restart RetroBoot…** and **Turn Off RetroBoot…** affect the whole computer. **View → Browser Pixel Size** sets the size of guest pixels in this browser.

On a phone, the pages stack into one column, and the list of pages moves into the **Go** menu:

<img src="../images/manual/web-phone-overview.png" width="260" alt="The Overview on a phone-sized screen">

## Overview and Needs attention

**Overview** and **Diagnostics** show the [startup timeline](../manual/09-web-management-and-remote-screen.md#92-complete-13-page-tour). Emulator launch, first video and idle time are separate events. To check that Windows responds, open **Screen** and try **File** in Program Manager on Windows 3.11 or **Start** in Windows 95 or 98 SE. Mac sessions can also report Finder detection.

Changing the startup disk affects the next launch. The last session keeps its timeline after shutdown. Drop files on the live picture to copy them to RetroBoot Share. On a **Power Mac 7500**, those files stay on the host. Use [Mount as CD](../manual/08-files-usb-and-printing.md#copy-files-to-a-power-mac-7500) to transfer files into the Mac.

If the guest stops responding, the page says **Needs attention** and suggests collecting evidence before you try a clean **Restart** or a **Force Restart** on the **Recovery** page.

## Storage & Media

<img src="../images/manual/web-storage.png" width="760" alt="Storage & Media lists both installed Macs and the available catalog images">

For Windows 95 or 98 SE, choose **Options…** next to the disk, select a [Graphics card](../manual/14-windows-311-95-98.md#choosing-a-windows-graphics-card) and choose **Save**. The change takes effect the next time you start that PC. If **Graphics card** is missing after an update, reload the browser page and reopen **Options…**.

If Windows 98 SE repeatedly [times out during startup](../manual/11-updates-recovery-and-troubleshooting.md#windows-98-se-times-out-before-the-desktop-appears), use the separate **Processor mode** menu to choose **Compatibility**.

To add the video BIOS for a Radeon disk, use **Mac & Hardware ROMs → Windows PC (95 and 98 SE)**. See [Windows Radeon 7000 PC video BIOS](../manual/06-display-and-3d-graphics.md#windows-radeon-7000-pc-video-bios) for the download notice and file requirements.

## Settings, and Apply and Restart

<img src="../images/manual/web-machine.png" width="760" alt="Machine & Startup: Startup machine, Memory, Processor, CPU speed limit, Startup speed, Date & Time with Time zone and Show the battery in Mac OS, Startup with Start Mac OS automatically and Show startup progress">

Each setting says when it takes effect:

| Kind | Examples | When it takes effect |
| --- | --- | --- |
| Live | CPU speed limit, **CD-ROM disc (live hot-swap/eject)**, pixel size, Mac screen size, scaling, main display, rotation, swap Command/Option, recovery keys, pointer speed, volume, automatic start, startup indicator, web helper, remote screen | At once |
| Mac OS / Guest restart | Startup machine, memory, processor, time zone, the battery in Mac OS, Mac OS keys, the graphics card, sound on or off, Mac OS networking and adapter, **port forwarding (`network.port_forwards`)**, the shared folder | At the next start |
| Timed | Display resolution | At once, and goes back after 15 s unless you keep it |

Edits stay a local draft (marked *Edited*) until you click **Apply**. A saved change that needs a restart is marked *Pending*, with *In use now: …* beside it. **Apply and Restart** requests a clean restart with the saved settings. If you'd rather wait, **Apply Without Restarting** saves the change for the next start.

A display resolution change shows a 15-second countdown at the top of the page. If the computer's screen goes blank or looks wrong, do nothing, and RetroBoot puts the previous mode back automatically.

Settings are checked as a whole before they're saved. If someone changed the same settings elsewhere (on the computer or in another browser), the page tells you what changed and lets you keep or drop your edits. RetroBoot also remembers the last settings that started the guest successfully. **Restore Known Working Settings** goes back to them, and a damaged settings file is recovered automatically.

<img src="../images/manual/web-display.png" width="760" alt="Display & Input: Pixel size, Mac screen size, Scaling, Main display, Rotation, Graphics card, Display resolution, and Keyboard & Pointer controls">

## Starting, stopping and forcing

| Action | What happens |
| --- | --- |
| Start | Starts the selected disk |
| Restart / Shut Down | Requests a clean shutdown or restart. Answer any save prompts inside the guest. Shut Down leaves RetroBoot on unless you select **Also turn off RetroBoot**. |
| Restart RetroBoot / Turn Off RetroBoot | Shuts the guest down cleanly first (waking it if it's asleep), then restarts or turns off the whole computer |
| Force Restart / Force Shut Down | Only after you confirm that unsaved work will be lost. Evidence is saved first |

If the guest doesn't respond to a clean request, the page says so and offers the matching force action. It never forces anything by itself.

<img src="../images/manual/web-recovery.png" width="760" alt="Recovery page: Restart or Shut Down, Turn Off or Restart RetroBoot, Force Mac OS to Stop, Known Working Settings, Recovery on the Computer, Before You Force">

## Machines, checkpoints and media

*Storage & Media* lists your Macs, Windows PCs, Pippin consoles, and their checkpoints. It imports machines from the RetroBoot library (checked by SHA-256), from RetroBoot downloads when installed with a sign-in (earlier versions appear under **Show older versions**), or from an archive file you choose (**Import from a File**), manages **Additional Hard Drives** (up to 4 extra `.img`/`.dsk`/`.raw`/`.qcow2` drives on supported machine families while stopped), swaps or ejects **CD-ROM** discs live without rebooting, and turns the shared folder on or off. A checkpoint can only be taken while the guest is shut down, so the copy is never half-written.

**Remove…** deletes a machine, its disk, its checkpoints and any [saved game state](../manual/05-everyday-use-and-peripherals.md#save-and-restore-a-game). Check the name and size in the warning before confirming. RetroBoot keeps the shared folder and prevents removal of the running, default or only machine. In the local **Startup Disk** window, choose **Delete…**.

**New Blank Disk…** (under the list) makes a Mac with an empty disk, and **Start Up from CD…** on a Mac starts it once from a disc in a CD-ROM drive connected to the RetroBoot computer or from a CD image, the way Mac OS is installed on a blank disk. Both are the same actions as in the computer's [Startup Disk window](../manual/04-first-start-and-mac-library.md#switching-macs-downloading--checkpoints-startup-disk).

## Diagnostics

*Diagnostics* shows versions, a **Graphics Hardware** section listing every detected host graphics card, its Graphics RAM (VRAM), and hardware 3D acceleration status (with plain-language VirtualBox/GPU guidance when unavailable), the startup timeline, two screenshots (what the computer's screen shows, and the guest screen), and the logs. **Collect Evidence** builds a bundle you can download. It contains logs, settings, status (including `host_graphics`) and both screenshots. Wi-Fi passwords, session tokens and pairing codes are removed from logs, pages and bundles.

<img src="../images/manual/web-diagnostics.png" width="760" alt="Diagnostics: Evidence Bundle with Collect Evidence, Graphics Hardware, Screenshots of the outer screen and of Mac OS, Versions, Startup Timeline">

### Hidden Developer Tools (`#/developer`)

On Product builds, RetroBoot keeps Linux invisible and keeps SSH disabled (`ssh.service` masked). If you intentionally need shell diagnostics or custom QEMU flags, open **Recovery** (`#/recovery`) and tap the subtle version/build badge **5 times** (confirming the prompt) to unlock **Developer Tools (`#/developer`)** for key-only OpenSSH (`retroboot-dev-ssh.service`) and custom QEMU arguments, or click **Turn Off Developer Access & Clear Keys** to disable it and remove authorized keys at any time.

## Security

- The page is served over HTTPS with a certificate the device makes itself. It's available only on the local network and on the device itself, and never published to the internet.
- Only a paired browser can change anything. Sessions use secure, strict cookies, and every change also needs a matching origin and a per-session token.
- The page can only ask for specific, checked actions. It can't run commands, reach the emulator's internals or read arbitrary files.
- Wi-Fi passwords go to the computer's network manager and are never shown, logged or given to Mac OS.
- Mac OS itself can't reach this page or any other service on the computer.

<sub>Screenshots on this page are rendered with RetroBoot’s Platinum and Windows 98 themes. See [Conventions and Screenshot Provenance](../manual/README.md#conventions-and-screenshot-provenance) for details.</sub>
