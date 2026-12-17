# RetroBoot for families and kids

RetroBoot **6.0.2** is built to turn any spare laptop, mini PC, or Raspberry Pi into an approachable, joyful classic Macintosh or **Apple / Bandai Pippin** console that kids and families can explore right away.

## Recommended first pick: Mega Deluxe v7 vs. Clean Mac OS 9.2.2

When setting up a PC or choosing a system in **Download a System** (`Ctrl+Alt+Delete`), RetroBoot highlights two great starting points right at the top:

- **Kids & Family: Mac OS 9.2.2 Mega Deluxe v7** — Packed with **126 unique titles across 8 tabs in a 4-row Launcher** (with a focused 13-app productivity & audio `Applications` tab), **Color *The Oregon Trail* (v1.2 + Oregon Color v1.1)**, **clean ACTION Menus™** (far-left/far-right corner menus removed), on-demand Virtual CDs (0 mounted at boot), and the **ACTION GoMac** bar with **Battery Monitor** (2-second bottom-edge delay). Favorites include **Kid Pix Studio Deluxe**, **Logical Journey of the Zoombinis**, **The Oregon Trail**, **SimCity 2000**, **DinoPark Tycoon**, **Marble Drop**, and **ClarisWorks 5**.
- **Clean Mac OS 9.2.2** — A fast, minimal system with classic browsers, QuickTime 6, AirPort, and plenty of room to install your own favorite discs.

If you have a **Raspberry Pi Zero 2 W**, choose **Mac OS 8.1 Mega Deluxe** (`99` curated 68k apps, games, and educational titles across an 8-tab Launcher tuned for `64 MB` RAM), **Mac OS 7.5.5 Deluxe v4**, or **Mac OS 8.1 Deluxe v3** (23 classic 68k games including After Dark Flying Toasters and ClarisWorks 5).

## Windows 3.11 activities

Choose [Windows 3.11 Mega Deluxe v3](../manual/14-windows-311-95-98.md#windows-311-mega-deluxe-v3) and open **Start Here → Read Me**. Try coloring the barn, finding the plank in the Freddi Fish demo or playing a tune on Piano. Select **Window → Start Here** to return to the group. All activities work offline.

Other Deluxe games remain accessible. Supervise browsing and ignore the old order forms. **Studio and Lab → Notes** explains the demo and shareware limits.

## Use the Kids folder on Windows 98

Choose [Windows 98 SE Mega Deluxe](https://mcchord.net/retroboot-downloads/#win-98-mega-deluxe) in the disk library. After [installation](../manual/14-windows-311-95-98.md#windows-98-se-mega-deluxe-for-kids), double-click **Start Here**. Try drawing a postcard in Paint, then type a note in WordPad. Both are under **Kids → Make Things**. The folder includes offline activities and demos. It does not limit access to the other programs on the PC.

## Explore Encarta

**Windows 95 Deluxe** includes Encarta 97. **Windows 98 SE Deluxe** and **Mega Deluxe** include Encarta 98. Double-click Encarta on the Windows desktop. Pick a subject in **Encyclopedia articles** and compare it to a current reference. Try the videos in **Media features** or play **MindMaze**.

## Play LEGO Island on Windows 98

On **Windows 98 SE Mega Deluxe v2**, double-click **LEGO Island** on the desktop. On **Windows 98 SE Deluxe v6**, open **Games → 3dfx 3D Games → LEGO Island**. Both include the sound fix. Wait for Windows to return to the desktop before closing the PC.

## Automatic "Fresh Install" safety checkpoints

Kids love experimenting—moving system folders, trying control panels, or switching off the power strip. RetroBoot protects your setup automatically:

1. **Instant golden backup:** Whenever you download or import a Mac through RetroBoot's catalog or importer, RetroBoot automatically saves an instant reflink checkpoint named **Fresh Install**.
2. **Pre-repair safety snapshot:** After an unclean shutdown or power cut, RetroBoot snapshots the disk before repairing it (`fsck.hfsplus`). If a disk ever fails offline repair, RetroBoot pauses with a clear recovery dialog letting you choose **Restore Last Clean Checkpoint** or **Reset to Fresh Install** rather than booting a damaged disk.
3. **Manual checkpoints anytime:** Shut down Mac OS, press **Ctrl+Alt+Delete → Startup Disk → Checkpoints…**, and save or restore checkpoints in seconds.

## Print to PDF from Kid Pix & ClarisWorks

Made a drawing in **Kid Pix Studio Deluxe** or typed a story in **ClarisWorks**? Just choose **File → Print** inside Mac OS:

- RetroBoot's built-in **Virtual Print-to-PDF** printer converts PostScript print jobs straight into crisp `.pdf` files inside **`RetroBoot Share/Printed PDFs/`**.
- Open the paired web page (**Files**) on your phone or tablet to preview or download the finished PDF—and even print it on a modern home printer!
- Web **Files** also previews Apple **`PICT`**, JPEG, PNG, and GIF artwork right in the browser.

## Plug-and-play USB thumb drives

Plug a FAT32 or exFAT USB flash drive into the computer and RetroBoot automatically mounts it inside **`RetroBoot Share/USB Drives/<drive-name>/`** (read/write by default, or safe-eject via **Web Files** or **RetroBoot window**). Copying saved Kid Pix art, ClarisWorks stories, or classic `.sit` downloads back and forth takes seconds without touching a browser.

## Macintosh startup chimes & sound

Turn on your RetroBoot and hear an authentic Macintosh power-on chord right when the boot checkerboard appears (when external `.wav` chime assets are staged in the image or `/usr/share/retroboot/chimes/`).

- Open **Ctrl+Alt+Delete → Display & Sound** (or Web **Sound**) to pick a chime style (**Automatic**, **Mac OS 9**, **Quadra**, **Power Mac**, **Mac II**, **Macintosh SE**, or **Off**).
- Use **Test Sound** to check speakers, HDMI monitors, USB audio adapters, or Bluetooth speakers, and switch **Audio Output** without guessing.

## Playing with USB & Bluetooth game controllers

Most USB gamepads and modern Bluetooth controllers (Xbox, PlayStation, Switch Pro, 8BitDo) work right away in classic Mac games, **Apple Pippin** titles, and RetroBoot's menus! Pair a Bluetooth controller in **Ctrl+Alt+Delete → Bluetooth…**, or plug in a USB gamepad, then pick **Arrow keys**, **WASD**, **Apple Pippin (AppleJack)**, or **Off** under **Keyboard & Mouse → Game controller** (or Web **Display & Input**).
