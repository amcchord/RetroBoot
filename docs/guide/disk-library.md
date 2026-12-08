# Mac disk library

RetroBoot **6.0.1** includes **24 ready-to-run Macs** right out of the box—built into both the installer and **Ctrl+Alt+Delete → Download a Mac** with no account, password, or server configuration needed (plus an Archive.org **Apple / Bandai Pippin** game library covered in [Chapter 13](../manual/13-apple-bandai-pippin.md)). You can also download archives manually with SHA-256 verification from the [RetroBoot downloads portal](https://mcchord.net/retroboot-downloads/#advanced).

![Download a Mac catalog selector](../images/download-a-mac.png)

RetroBoot filters the list to the Mac runtimes supported by your hardware and groups them cleanly across **Compact 68k**, **Kids & Family**, **Clean Classic**, **68k**, **Old World PPC**, **Deluxe**, and **Mac OS X**:

| Runtime | Editions available | Hardware support |
| --- | --- | --- |
| **Compact 68k (`mac128k`, `mac512k`, `macplus`, `macse`, `macclassic`)** | System 1.1 (`mac512k`, `mac128k`), System 3.2, System 5.0, System 6.0.3 (Classic ROM Disk), System 6.0.8 (40 MB HD), System 7.1 | x86-64 PCs, Raspberry Pi 4/5, Raspberry Pi Zero 2 W & Gemini PDA |
| **68k (Quadra 800)** | System 7.5.5 (v2), System 7.5.5 Deluxe v3, Mac OS 8.1 (v3), Mac OS 8.1 Deluxe v3, **Mac OS 8.1 Mega Deluxe** | x86-64 PCs, Raspberry Pi 4/5, Raspberry Pi Zero 2 W & Gemini PDA |
| **Old World PowerPC (Power Mac 7500)** | System 7.5.5 (Power Mac 7500), Mac OS 7.6.1 (Power Mac 7500), Mac OS 8.1 (Power Mac 7500), Mac OS 8.6 (Power Mac 7500) | x86-64 PCs, Raspberry Pi 4/5 & Gemini PDA |
| **PowerPC Classic** | Mac OS 9.2.1 (v5), Mac OS 9.2.2 (v6), Deluxe v11, SuperDeluxe v8, **Mega Deluxe v7** | x86-64 PCs, Raspberry Pi 4/5 & Gemini PDA |
| **PowerPC Mac OS X (G5 / G4)** | Jaguar 10.2.8 (G4), Panther 10.3.9 (G4), Tiger 10.4.11 Period Edition & **Tiger Deluxe** (**Power Mac G5 + ATI Radeon 9800** recommended for Tiger) | x86-64 PCs |
| **Apple / Bandai Pippin** | Searchable Archive.org Redump & non-Redump CD game library + USB `.iso`/`.bin`/`.cue`/`.zip` import | x86-64 PCs, Raspberry Pi 4/5 & Gemini PDA |

## Featured & curated editions

- **Kids & Family — Mac OS 9.2.2 Mega Deluxe v7 (`thinArchive`):** Our flagship family edition packed with **126 unique titles across 8 tabs in a 4-row Launcher** (focused 13-app productivity & audio `Applications` tab), **Color *The Oregon Trail* (v1.2 + Oregon Color v1.1)**, **clean ACTION Menus™** (far-left/far-right corner menus removed), **ACTION GoMac Battery Monitor** (2-second hover delay), on-demand Virtual CDs (0 mounted at boot), and host RetroBoot display resolution—highlighted by **Kid Pix Studio Deluxe**, **Zoombinis**, **The Oregon Trail**, **SimCity**, and **ClarisWorks 5**.
- **68k Kids & Family — Mac OS 8.1 Mega Deluxe (`mac-os-8-1-mega-deluxe-v1`):** Flagship 68k edition bringing **99 curated apps, games, and educational titles across an 8-tab Apple Launcher** (pre-sized to fit both `640×480` and `800×600`, pre-personalized *Oregon Trail* v1.2, automatic 1-bit/16-color/256-color switching, and streamlined extensions)—tuned to run smoothly even on **64 MB RAM / Raspberry Pi Zero 2 W**.
- **Clean Mac OS 9.2.2 (v6) & Mac OS 9.2.1 (v5):** Clean, snappy Mac OS 9 bases with AirPort, Classilla/iCab, Acrobat 5, Time Synchronizer, ATI 3D software, and crisp RetroBoot Display (`9.2.2 v6` with QuickTime 6; `9.2.1 v5` with QuickTime 5).
- **SuperDeluxe v8:** 59 classic games (*Harry the Handsome Executive*, *Mighty Mike*, *Bub & Bob*, *Wolfenstein 3D*, *Angband*), Color *The Oregon Trail* v1.2, full After Dark collection, ClarisWorks 5, Home Page 3, Audion, SoundEdit 16, clean ACTION Menus™, ACTION GoMac Battery Monitor & 2-second bar delay, SimpleText printing, and clean desktop ([SuperDeluxe guide](superdeluxe-image.md)).
- **Deluxe v11:** 16 classic games, Audion with SomaFM Groove Salad, After Dark screensavers, sample QuickTime movies, clean ACTION Menus™, ACTION GoMac Battery Monitor & 2-second delay, clean desktop, and automatic on-demand Myst disc mounting ([Deluxe guide](deluxe-image.md)).
- **Mac OS 7.5.5 (v2) / 8.1 (v3) & Deluxe v3:** Streamlined 68k clean bases (`7.5.5 v2`, `8.1 v3` with Apple's Control Strip for sound volume, color depth, resolution, AppleTalk and CD) and 23-game Deluxe editions (`7.5.5 Deluxe v3`, `8.1 Deluxe v3`) with ClarisWorks 5 and After Dark—ideal for Raspberry Pi Zero 2 W and 68k nostalgia.
- **Mac OS X Period & Tiger Deluxe:** Period 2002–2006 Aqua desktops with Camino, Audacity, VLC, GLtron, and **iLife ’06 + Quake III Arena** in **Tiger Deluxe**. On `x86_64` PCs, RetroBoot **6.0.1** recommends **Power Mac G5 (`PowerMac7,3`, 2 CPUs, 2048 MB RAM) + ATI Radeon 9800** (`gl=on` Full GL) for **10.4 Tiger** (with guided 128 KB Mac FCode ROM setup), while **10.3.9 Panther Period Edition** runs on **Power Mac G4**; you can switch Tiger or custom blank OS X disks between Power Mac G5 and Power Mac G4 anytime in **Startup Disk → Options…** or Web **Machine & Startup**.

Downloading an edition imports it as an independent Mac alongside your existing ones and creates an automatic **Fresh Install** checkpoint. Add additional third-party HTTPS catalogs anytime via **Image Servers…** ([guide](image-servers.md)).

![Download complete prompt offering restart into the newly imported Mac](../images/download-finished.png)
