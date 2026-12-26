[← Previous](08-files-usb-and-printing.md) · [Table of Contents](README.md) · [Next →](10-creating-and-serving-images.md)

# Chapter 9: Web Management and Remote Screen (KVM)

RetroBoot runs its HTTPS management server outside the emulator. A paired phone, tablet or computer on the same local network can manage settings, transfer files, monitor startup and recover a frozen session even when the guest stops responding.

---

## 9.1 Pairing a Browser

1. **Show the pairing screen on the computer:** Press **Ctrl+Alt+Delete** (or your configured recovery chord) and choose **Network & Web Access…** (or click **Network…** during first-time setup).
   - The window displays the local HTTPS addresses (both IP and mDNS `<hostname>.local`), a **QR code**, a **6-digit pairing code**, and the TLS certificate's **SHA-256 fingerprint**.
   - **mDNS naming:** RetroBoot advertises `retroboot.local` by default. If another RetroBoot on the same LAN already owns `retroboot.local`, `MdnsWatch` automatically assigns a stable unique default (`retroboot-<last 4 hex digits of MAC>.local`) and shows the real published name in the panel.

<img src="../images/manual/panel-network-web-access.png" width="588" alt="Local panel Network and Web Access window showing local HTTPS URLs, pairing code, certificate SHA-256 fingerprint, QR code, and Allow web management checkbox">

> [!NOTE]
> **VirtualBox NAT (`10.0.2.15`):** VirtualBox's default **NAT** adapter assigns an isolated `10.0.2.15` address that blocks incoming connections and `retroboot.local` from the host browser. Switch the VM's **Network → Attached to** setting from **NAT** to **Bridged Adapter**, or add a NAT **Port Forwarding** rule (for example Host Port `8443` → Guest Port `443`) and open `https://localhost:8443/`.

2. **Open the address & verify the certificate:** Scan the QR code or open the `https://` URL in your browser. Because RetroBoot generates its own self-signed EC P-256 TLS certificate on first boot (no cloud CA is involved), your browser will show an untrusted-certificate warning. Open the browser's certificate details and verify that the **SHA-256 fingerprint** matches the fingerprint displayed on the RetroBoot computer before continuing.
3. **Enter the 6-digit code:** On the **Pair with RetroBoot** screen, type the 6-digit code and give this browser a recognizable device name (up to 64 characters; RetroBoot supports up to 32 paired devices).

<img src="../images/manual/web-pairing.png" width="512" alt="Pair with RetroBoot web page with 6-digit pairing code input, device name field, and certificate verification help">

### Pairing Code Rules & Privacy Masking (`PAIRING CODE HIDDEN`)

- **Single-use & 5-minute lifetime:** Each 6-digit code works once and expires after 5 minutes (`300 s`). Five wrong guesses from a client or 20 global failures trigger rate-limiting and retire the code; click **New Code** on the local panel to generate a fresh one.
- **Privacy masking on Remote Screen:** If another browser is watching the **Screen** page while the local panel displays a pairing screen (`network-web` or `installer-network`), RetroBoot automatically masks the remote stream with a lock overlay (**PAIRING CODE HIDDEN** / **CHECK THE RETROBOOT SCREEN**) and marks screenshot responses with `X-RetroBoot-Masked: 1`. Pairing codes can only ever be read physically on the RetroBoot screen.

---

## 9.2 Complete 13-Page Tour

The Web UI automatically switches between **Apple Platinum** (`html.pt`, using the active Platinum bundle's Mac OS 9 / Iconfactory Copland assets when Mac/Pippin/OOBE is active) and **Windows 98** (`html.win98`, with classic `#008080` teal desktop, raised **Start** button + Start Menu, sunken system tray, gradient `#000080 → #1084d0` title bars, original MIT-licensed Win98 pixel-art icons, and Windows-aware controls when a Windows PC startup disk is active). On desktop, the left navigation window groups all 13 pages into three sections alongside the top menu bar (or Start Menu / status bar in `win98`).

### Primary Workspace

1. **Overview (`#/overview`)** shows the current guest, its screen, startup timings and the RetroBoot computer’s addresses and version. Use **Restart** or **Shut Down** for the running guest. If **Needs attention** appears, use **Collect Evidence** before trying a forced restart in **Recovery**.

**Startup Timeline** on Overview and Diagnostics follows one session. Selecting another disk changes the next start. The current guest keeps its name and timings until the next launch. After a stop you can still read the last timeline. **Start** names the selected system. If you reconnect, check the guest name and **Machine & Startup** before sending keys. The name after **Signed in as**, such as **Mac (Safari)**, identifies the paired browser.

| Timeline entry | What RetroBoot observed |
| --- | --- |
| Emulator launched or running | The emulator started. The guest may still be booting. |
| First video detected | A picture arrived. It may be firmware or a startup screen. |
| Shown on the display | RetroBoot switched the display to the guest picture. |
| Idle detected | The guest used little CPU, or the picture stayed still when CPU activity was unavailable. A dialog can also be idle. |
| Finder detected or visible | The Mac screen matched a Finder detection rule. Only Mac sessions use this check. |

To verify that the desktop responds, open **Screen**, select **View and control** and open a menu in the guest.

<img src="../images/manual/web-overview.png" width="760" alt="Web Overview page showing Mac OS running status, live Screen thumbnail, Startup Timeline, and This RetroBoot host details">

2. **Screen (`#/screen`)** — Live lossless Remote Screen (KVM) viewer with browser keyboard/mouse/touch control, live browser audio toggle, **Paste Text…**, key bar, and game keys (detailed in [Section 9.4](#94-remote-screen-kvm)).

<img src="../images/manual/web-screen.png" width="760" alt="Web Screen page showing live Mac OS 9.2.2 window, toolbar controls, key bar, and status bar">

3. **Files (`#/files`)** — Finder-style browser for **RetroBoot Share**, drag-and-drop uploads with automatic MacBinary/BinHex/AppleDouble/StuffIt handling, inline previews (`PICT`, JPEG, PNG, GIF, PDF, text), `.zip` folder downloads, **Mount as CD** (live hot-swap), **Attach as Extra Drive…** for `.img`/`.dsk`/`.raw`/`.qcow2` disk images, and **USB Drives** safe eject (detailed in [Chapter 8](08-files-usb-and-printing.md)).

**Copy files to a Power Mac 7500.** The browser can store files on the host, but this Mac cannot mount RetroBoot Share. Choose **Files → Add Files…** or drop files on the live screen. Choose **Make CD** to save a read-only disc in the media library and insert it into the CD drive. Open **TRANSFER** in Finder and copy the files to your hard disk. If the drive is busy, eject the previous disc in Finder first.

- Select up to 40 individual files totaling 650 MiB or less. The ISO uses uppercase names of up to eight characters and a three-character extension. It preserves file bytes without converting text or expanding archives. Pack folders or classic Mac applications in a StuffIt archive first to preserve resource forks.
- For files already in the browser, download them first and select the downloads in **Add Files…**. For a ready-made disc image, choose **Mount as CD** instead.
- **Save in Files** keeps files on the host for browser access or another machine. **Make CD** saves a separate image. Ejecting the disc leaves that image in the media library.

<img src="../images/manual/web-files.png" width="760" alt="Web Files page showing RetroBoot Share Finder list view and toolbar">

### Settings

4. **Machine & Startup (`#/machine`)** — Startup Mac, Pippin, or Windows PC selector, memory (`ram_mb` / `quadra_ram_mb` / `osx_ram_mb` / `g5_ram_mb` / `pippin.ram_mb` / `machine.winpc_ram_mb`), processor (`G4` / `G3` / G5 CPUs `1`–`16`), **CPU speed limit** (`machine.cpu_limit`: **Full speed**, `75%`, `50%`, `25%`, or `10%` live CPU quota engaged after startup), **Switch to Power Mac G5 / Power Mac G4** toggle for 10.4 Tiger & G5-compatible OS X + **Download / Upload Radeon ROM…**, Pippin video output & startup mode, **Send Ctrl+Alt+Delete to Windows** (`POST /api/v1/guest/send-cad`), startup speed, time zone (with **Use This Device's Time Zone** and network auto-detection), PowerBook / Windows battery indicator, automatic startup, startup progress indicator, and an **In Use Now** summary (including live **CPU speed limit** status and `(after startup)` indicator during boot).

On supported PC laptops, **Machine & Startup → Battery** has separate [lid controls](05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) for battery power and the power adapter. Choose **Apply** to use them on the next lid close. The browser disconnects while the computer sleeps.

On laptops, **Battery** lets you turn off automatic shutdown for a [faulty battery gauge](05-everyday-use-and-peripherals.md#faulty-battery-gauges). The change applies to all startup disks without a restart. **Overview** shows the laptop's reading even when the guest shows 20%.

<img src="../images/manual/web-machine.png" width="760" alt="Machine and Startup page with Tiger selected, automatic battery shutdown enabled and the current machine details">

5. **Display & Input (`#/display`)** — Pixel size (`Automatic`, `1×`–`4×`), screen size, scaling (**Sharp** vs **Fill the screen**), main display, rotation, **Graphics card** (G4 **Standard** / **3D acceleration (ATI Radeon)** + **Install ATI Software…**, G5 **ATI Radeon 9800** Full GL / Fast / Software, **ATI Radeon 7000**, **Standard VGA** + **Download / Upload Radeon ROM…**), active Windows graphics cards, display resolution, keyboard swaps, **Game controller** (`Arrow keys` / `WASD` / `Apple Pippin (AppleJack)` / `Off`), **AppleJack Pippin Controller** stick/keyboard/button remapping (`#/display`), natural scrolling, mouse DPI (`legacy_mouse`), live outer-screen preview, and **Current Display** status.

   For classic Radeon guests, **Mac screen with it** shows the target resolution. The startup size appears separately only when it differs.

Under **Current Display**, drag **Built-in display brightness** or use the arrow keys. The change takes effect when you release the slider or press an arrow key. This control appears only when RetroBoot detects a backlight.

On Mac OS X, compare **Guest screen** with the physical display. **RetroBoot scale** applies to the local controls. When the desktop differs from the requested size, **OS X startup request** shows the original size. To change the desktop, use **System Preferences → Displays** inside OS X.

<img src="../images/manual/web-display.png" width="760" alt="Web Display and Input page showing scaling, input settings, AppleJack controls, live Screen preview, Current Display, and 3D Acceleration status">

For Mac OS 9 on a Power Mac G4, **Keyboard and Pointer → Drawing tablet pressure** takes effect on restart. See [driver and brush setup](05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9). The tablet must be connected to the RetroBoot computer. Drawing on the browser's **Screen** page sends ordinary pointer input.

<img src="../images/manual/web-drawing-tablet.png" width="760" alt="Display and Input with Drawing tablet pressure under Keyboard and Pointer on a Power Mac">

6. **Sound (`#/sound`)** — Master volume (`0–100`), mute toggle, **Startup chime** style (**Automatic**, **Mac OS 9**, **Quadra**, **Power Mac**, **Mac II**, **Macintosh SE**, **Off**), sound output device selector (supporting both hardware mixers and ALSA `softvol`), and **Test Sound**.

When Windows 98 is active, **Sound** also offers **Copy Sound Update to Z:**. Follow [LEGO Island sound](14-windows-311-95-98.md#lego-island-sound) to run the installer in Windows.

<img src="../images/manual/web-sound.png" width="760" alt="Web Sound page showing Volume, Startup chime selector, Sound output, and Test Sound button">

7. **Printers (`#/printers`)** — **Enable printing** toggle (`printer.enabled`, **on by default**), **Mac / Windows Printer Output** destination (`Save as PDF` vs any configured CUPS printer, **Also save a PDF copy**, Mac OS 9 **Auto-configure Mac OS 9 Desktop Printer**, and Windows 98 SE pre-configured **`RetroBoot Print to PDF`** `10.0.2.2:9100` / `RBTCP:` guidance with Desktop Printer setup hidden when Windows is running), **Configured Printers**, **Add a Printer** (**Find Nearby & USB Printers** / **Add Printer by Address…**), and **Recent Print Jobs** with **Open PDF** and **Cancel** (detailed in [Chapter 8](08-files-usb-and-printing.md#85-printing-in-retroboot-print-to-pdf--physicalnetworkusb-cups)).

<img src="../images/manual/web-printers.png" width="760" alt="Web Printers page showing Mac Printer Output, Configured Printers, Add a Printer, and Recent Print Jobs">

8. **Storage & Media (`#/storage`)** — Installed **Machines** (select startup Mac/Pippin/Windows, **Extra Drives** shortcut, **Remove…**, **New Blank Disk…** including Compact 68k `mac128k`–`macclassic`, Old World Power Mac 7500, Power Mac G5, and **Windows PC Disk**, **Start Up from CD…**), **Checkpoints** (automatic **Fresh Install** plus manual snapshots), **Additional Hard Drives** (attach up to 4 extra `.img`/`.dsk`/`.raw`/`.qcow2` drives per machine on Power Mac G4/OS X, Quadra 800, Power Mac G5, and Windows PC), **Import from Catalog** (with **Era** filter pills—*All*, *System 1–6*, *System 7–8.1*, *Mac OS 8.6–9.2.2*, *Mac OS X*, plus collapsible **Windows 98**, **Windows 95**, and **Windows 3.11** groups gated by mandatory copyright confirmation—ROM badges with guided copyright modal auto-prompt when needed, **Apple / Bandai Pippin** setup/startup switching alongside ready-made Macs, **Show older versions**, and the Power Mac G5 / Radeon prompt for **10.4 Tiger**), **Import from a File** (`.tar.gz`), **Apple Pippin Console & Games** (Kinka 1.3 ROM download/upload, **Create Pippin Console**, `.iso`/`.bin`/`.cue`/`.zip` upload, **Installed Games** Play/Remove, and searchable region-filtered **Archive.org Pippin Game Library**), **Mac & Hardware ROMs** grouped by hardware family (**Compact 68k**, **Quadra 68k**, **Old World PowerPC**, **Power Mac G5**, **Windows PC**, and **Apple / Bandai Pippin**, with copyright-confirmed HTTPS download or `.rom` file upload), live **CD-ROM Drive** (`Swap Disc…`, `Eject`, and inline `409 tray-locked` `Force Eject` / `Force Replace` for ISOs and physical optical drives), **Shared Volume** (`RetroBoot Share` / Windows `Z:` SMB1 share), and **USB flash drives in Share**.

For Windows 95 and 98 SE, open **Options…** beside the disk and choose [Graphics card](14-windows-311-95-98.md#choosing-a-windows-graphics-card). Choose **Save** and restart Windows. If the **Graphics card** menu is missing after an update, reload the browser page and reopen **Options…**. The **Processor mode** setting is separate and applies to Windows 98 SE only. A [startup retry in Compatibility](11-updates-recovery-and-troubleshooting.md#windows-98-se-times-out-before-the-desktop-appears) leaves both settings unchanged.

Use the local **Ctrl+Alt+Delete** panel to [save and restore a running Quadra](05-everyday-use-and-peripherals.md#save-and-restore-a-game). **Remove…** in **Storage & Media** deletes that Mac’s saved state along with its disk and checkpoints.

<img src="../images/manual/web-storage.png" width="760" alt="Web Storage and Media page showing Machines, Checkpoints, Additional Hard Drives, Live CD-ROM Drive, Import from Catalog, Apple Pippin Console and Games, and Shared Volume settings">

9. **Network (`#/network`)** — Quick-jump navigation bar, host **Connection** interfaces and URLs, **Wi-Fi** scanner/join/forget, **Bluetooth** controls, **Modern Web Helper** with **Sites not to help (whitelist)** and **Home page redirects**, **Mac OS / Windows Network Status**, **Mac OS Networking** / **Windows Networking** (`Share` / `No network`, `Ethernet` / `AirPort`, plus **Advanced: Port Forwarding** for SLIRP `tcp`/`udp` rules), **Web Management**, and **Remote Screen** access mode (detailed in [Chapter 7](07-networking-airport-and-web-helper.md)).

<img src="../images/manual/web-network.png" width="760" alt="Web Network page showing Connection, Wi-Fi, Modern Web Helper, Mac OS Network Status, and Web Management">

### Maintenance

10. **Diagnostics (`#/diagnostics`)** — One-click **Collect Evidence** bundle builder (logs, settings, status, and both outer and guest screenshots—with secrets redacted), **Graphics Hardware** summary (enumerating single or multiple host graphics cards via `pci.ids`, graphics RAM / VRAM per card, and hardware 3D acceleration status for OpenGL 3.3 Core and OpenGL ES 3.0 with plain-language VirtualBox/GPU guidance), captures of the computer display and the guest screen, **Versions** (including **Copy Version Info**), **Startup Timeline**, and filterable **Log Viewer** (`hostd`, `lifecycle`, `guest`, `launcher`, `presenter`, `kernel`).

<img src="../images/manual/web-diagnostics.png" width="760" alt="Web Diagnostics page showing Evidence Bundle, Graphics Hardware, Screenshots, Versions, Startup Timeline, and Log Viewer">

11. **Recovery (`#/recovery`)** — **Start**, **Restart** and **Shut Down** for the indicated system, **Turn Off or Restart RetroBoot**, **Force Restart…** / **Force Shut Down…** (saves evidence first and warns before discarding unsaved work), **Restore Known Working Settings**, **Fresh Install** checkpoint restore, and a reminder of the physical recovery key chord.
    - **Hidden Developer Tools (`#/developer`):** Tap the subtle version/build badge at the top of **Recovery** **5 times** (and confirm the warning prompt) to unlock **Developer Tools** (`developer.enabled`), revealing **Key-only SSH access** (`retroboot-dev-ssh.service` with validated OpenSSH public keys, `PasswordAuthentication no`), **Custom QEMU arguments** (`developer.qemu_extra_args` with live token preview), and a one-click **Turn Off Developer Access & Clear Keys** reset. Until unlocked, `#/developer` stays completely hidden from sidebar, Go, and mobile navigation.

<img src="../images/manual/web-recovery.png" width="760" alt="Web Recovery page showing clean and force power actions, Known Working Settings, and Recovery on the Computer">

12. **Software Update (`#/update`)** checks for signed updates, accepts a `.rbu` file and shows download progress. On a small screen, choose **Updates**. You can [fix Windows startup on 7.7.1](11-updates-recovery-and-troubleshooting.md#windows-stops-at-startup-on-retroboot-771) while Windows is stopped. **Restart to Update** keeps your machines and files. **Clean Update** erases them and keeps saved Wi-Fi networks. The panel and browser share the staged choice. If shutdown stalls, [check the guest before forcing it off](11-updates-recovery-and-troubleshooting.md#if-shutdown-blocks-the-update).

<img src="../images/manual/web-update.png" width="760" alt="Web Software Update page showing current slot version, update check, manual bundle upload, and rollback controls">

13. **Paired Devices (`#/devices`)** — Use [Direct USB](08-files-usb-and-printing.md#direct-usb) to attach or release one selected device for the running system. The page also lists connected **Bluetooth & USB Game Controllers** (connection bus, battery percentage, device node, and quick link to **AppleJack Controller Mapping…**), inline Bluetooth pairing & scan controls, and all **Paired Browsers** authorized to manage this RetroBoot (with pairing date, last active timestamp, user agent, **Sign Out…**, and **Remove…**).

<img src="../images/manual/web-devices.png" width="760" alt="Paired Devices showing Direct USB, connected game controllers and paired browsers">

### Mobile Layout

On phones and narrow screens, pages stack into a single column, the sidebar collapses into a horizontal quick-pill bar and the **Go** menu, and **Screen** exposes touch **Trackpad**, **Keyboard**, and **Game Keys** controls:

<img src="../images/manual/web-phone-overview.png" width="280" alt="Mobile Overview layout showing single-column cards and responsive Go menu">

---

## 9.3 Settings Model: Drafts, Apply, Conflicts, and Pixel Size

In the Windows theme, open **Start** and use the arrow keys to move through the menu. Press **Enter** to choose an item or **Esc** to close the menu. The display page distinguishes the running screen size from the requested desktop setting. On compatible disks, **Windows 3.11 desktop** takes effect after a Windows restart. Fitting Remote Screen to the browser leaves the desktop size unchanged. The sound page offers a test tone. Mac startup chimes and AppleJack controls are hidden for PCs.

Every setting in the Web UI follows a transactional draft-and-apply model shared with the local classic panel:

- **Drafts (`Edited`) & Changes Bar:** Changing any control marks it **`Edited`** and opens the bottom changes bar showing every modified setting as a clickable chip. Changes stay local to your browser tab until you save them (**Discard** cancels all local edits).
- **Apply Behavior by Setting Type:**
  - **Live:** Takes effect immediately when you click **Apply** (e.g., **CPU speed limit**, live **CD-ROM drive** hot-swap/eject, volume, Modern Web Helper, Remote Screen mode, display scaling/rotation, computer name). When **CPU speed limit** is changed while Mac OS is still starting, it saves right away and engages as soon as startup completes.
  - **Mac OS / Guest restart (`guest_restart`):** Marked **`Mac OS restart`** (or **`Windows restart`**). Covers hardware topology and SLIRP NAT **Port forwarding** rules (`network.port_forwards`). When the guest is running, the changes bar offers **Apply and Restart** (asks the guest to restart cleanly) or **Apply Without Restarting** (saves the value now and marks the field **`Pending`** with **`In use now: …`** until the next restart). **Discard Pending** reverts saved-but-unapplied changes back to what the guest is currently using.
  - **RetroBoot restart (`host_reboot`):** Marked **`Pending`** until the host appliance restarts.
  - **Timed confirmation (`15 s`):** Monitor mode changes apply immediately and open a **Keep the new display setting?** banner at the top of the page. If the physical screen looks wrong or blank, do nothing—RetroBoot automatically reverts to the previous mode after **15 seconds** unless you click **Keep Change** (or **Revert Now**).
- **Stale-edit conflict protection:** Every `PATCH /api/v1/settings` and `POST /api/v1/settings/apply` checks the settings `revision`. If someone modified settings on the computer or in another browser while you were editing, RetroBoot returns `409` and opens the **Settings Changed Elsewhere** dialog showing what changed and letting you choose **Keep My Changes** or **Discard My Changes**.
- **Known Working Settings:** Whenever Mac OS boots successfully, RetroBoot records that settings revision as known-good; **Recovery ▸ Restore Known Working Settings** restores it if a setting change prevents startup.
- **`View ▸ Browser Pixel Size`:** Controls how sharply the browser itself renders RetroBoot's Platinum UI (`Automatic`, `1×`, `2×`, `3×`, or `4×`), offering only integer multiples that map cleanly onto your browser display's pixels.

---

## 9.4 Remote Screen (KVM)

Open **Screen** from the sidebar or the **Go** menu. On **Overview**, use **Use Windows from This Browser** or **Use Mac OS from This Browser**. Remote Screen requires an `https://` connection (`wss://.../api/v1/screen/stream`).

### Two Mac screens

With **Extend**, Remote Screen shows both guest screens in one view. Move the pointer across their common edge to drag a window between screens. Black space beside a smaller screen is outside the desktop. If clicks land on the wrong display, match **Second screen position** in **Display & Input** to the Mac’s Monitors layout. The local settings panel uses one mirrored picture. See [Two displays](06-display-and-3d-graphics.md#two-displays).

### Starting without a monitor

Pair your browser while a display is connected. After a restart without a monitor, open **Screen** to use the guest at its own resolution. Choose **Recovery…** on the key bar for an 800×600 control panel. A connected monitor takes over display sizing. A new browser still needs the code shown on the local display.

### Video Stream, Audio & Display Controls

When the guest changes resolution, **Screen** keeps the last picture until the new one is ready. Wait for the new picture before clicking. In **Trackpad** mode, the pointer starts in the middle of the new screen. If the connection drops, the browser requests a fresh picture automatically.

Muting, hiding the tab or opening the local pairing screen discards queued sound. When playback resumes, it starts with the current audio.

- **Lossless tile stream:** `hostd` taps the presenter's sealed shared-memory surface (`/run/retroboot/remote.sock`) and sends only changed screen rectangles encoded losslessly as `zlib`-compressed BGRX tiles (or `png` fallback for browsers without `DecompressionStream`). Pacing adapts automatically—if a browser falls behind, intermediate frames are dropped rather than queued so latency stays low. (In lab measurements on a 1024×768 Mac OS 9.2.1 session with Chromium, the stream ran around 27 fps with ~19 ms median pointer latency; Safari 16.4+ and Firefox are supported in the protocol though lab timing measurements were recorded on Chromium.)
- **Browser sound.** Select **Sound: Off** to listen to the current Mac or Windows guest. The button shows **Starting…** until the host confirms the connection, then **Sound: On**. Select it again to stop. Each paired browser controls its own playback.
- **Silent desktop.** Leave sound on while the game loads. The browser stays connected through silence and resumes playback with the next sound.
- **Sound: Retry.** Check the status message. Wait until the guest is running, enable sound, unmute the host and raise its volume. If the guest started with remote viewing or guest audio disabled, enable those settings and restart the guest before trying again.
- **Privacy.** The browser receives audio from the emulator over the paired screen connection. RetroBoot does not open the microphone. Audio pauses during the private pairing screen. A guest restart can interrupt playback.
- **Toolbar:**
  - **Size:** **Fit in Window**, **Actual Size** (`1×`), **Double Size** (`2×`), or **Triple Size** (`3×`).
  - **Show:** **What the display shows** (includes RetroBoot's classic overlay panels and startup checkerboard) or **Mac OS only**.
  - **Paste Text…:** Types pasted text into the frontmost Mac OS application at ~20 characters/second using Mac OS Roman keystrokes (accents via Option dead keys; unsupported characters are skipped and counted).
  - **Full Screen:** Expands the viewer to fill your screen (and uses `navigator.keyboard.lock()` in Chrome so shortcuts like `⌘W` reach Mac OS instead of closing the browser tab).
  - **Drag-and-Drop Files:** Drop files directly onto the live screen canvas to copy them to **RetroBoot Share**.

### Keyboard, Mouse, Touch & Access Control

**Send Ctrl+Alt+Delete to Windows** sends the keys to the PC. **Recovery…** opens RetroBoot’s own controls. Use the key bar for shortcuts your browser would otherwise intercept. The available shortcuts follow the running system even if you change the next startup disk.

For Windows, select **View and control**, click inside the guest picture, then scroll over the active document. Click outside the picture or select **View only** to scroll the browser page again. Small wheel or trackpad movements add up to a notch. For older disks, see [Windows mouse wheel setup](14-windows-311-95-98.md#mouse-wheel).

On Tiger G5, click inside **Screen** and check that the Finder menu bar is active. Use **Command-N** to open a window. The local and browser keyboards both send input to the same USB keyboard in the Mac.

- **Mac desktop mouse & keyboard:** Click the canvas to focus. Right-click sends contextual clicks, scroll wheel scrolls, and keys map by physical keyboard position (`Windows` / `Command` acts as `⌘`, `Alt` as `Option`, with an **Alt is Command** checkbox on non-Apple platforms).
- **Mac Key Bar & Game Keys:** Sends browser-reserved shortcuts directly: `⌘Q`, `⌘W`, `⌘Tab`, `⌘.`, `Esc`, **Force Quit…** (`⌘⌥Esc`), **Shut Down…** (Mac Power key), **Recovery…** (`Ctrl+Alt+Delete` panel), plus sticky modifier latches (**Shift**, **Control**, **Option**, **⌘**) and an expandable **Game Keys** D-pad (`▲ ◀ ▼ ▶`, `Space`, `Return`, `Esc`).
- **Touch & Trackpad mode:** On phones and tablets, tap to click, drag to move, touch-and-hold for right-click, two-finger drag to scroll, and pinch to zoom. Toggle **Trackpad** for relative laptop-style pointer movement (two-finger tap = right-click), and tap **Keyboard** to bring up the mobile on-screen keyboard.
- **Access modes & indicator:** Under **Network ▸ Remote Screen** (`remote.screen`), choose **View and control** (default), **View only** (hides input controls), or **Off** (refuses WebSocket streams). Whenever at least one browser is watching (up to `6` concurrent viewers), a small **remote-screen icon** appears in the Mac OS menu bar on the physical computer, and the **Screen** status bar lists any other connected browsers (**Also here: …**).

---

## 9.5 Security Architecture

RetroBoot's management interface is designed for safe local-network operation without cloud accounts:

- **Local HTTPS only:** Remote browser access runs strictly over `TLSv1.2+` using the device's self-signed EC P-256 certificate (plain HTTP listens on loopback only).
- **Strict sessions & CSRF protection:** Pairing stores only a SHA-256 hash of the session token in `/var/lib/retroboot/state/pairing.json`. Browsers receive an `HttpOnly; Secure; SameSite=Strict` cookie (`rb_session`), and every mutating API call and WebSocket `hello` must present a per-session HMAC-SHA256 `X-RetroBoot-CSRF` token plus matching `Origin` and `Host` headers (defeating CSRF and DNS rebinding).
- **Typed API only:** The web server exposes only validated, typed endpoints—no raw QMP access, no shell execution, and no arbitrary host path reads.
- **Revoking access or turning Web Management off:** Remove individual browsers anytime in **Paired Devices**, or uncheck **Allow web management** in **Network & Web Access** (or set **Web management** to **Off** on the **Network** page) to stop the HTTPS listener completely. The local **Ctrl+Alt+Delete** classic panel always remains available on the computer itself.

---

## 9.6 Browser Pairing, Settings Apply & Remote Screen Flow

```mermaid
sequenceDiagram
  participant User as Browser User
  participant Panel as Local Panel (Screen)
  participant Web as hostd HTTPS Server
  participant Eng as ApplyEngine and Presenter

  User->>Panel: Press Ctrl+Alt+Delete → Network & Web Access
  Panel-->>User: Display HTTPS URL, QR, 6-digit Code, TLS SHA-256
  User->>Web: Open HTTPS, verify TLS fingerprint, POST /api/v1/pair
  Web-->>User: Set HttpOnly rb_session cookie + return CSRF token

  User->>Web: Edit settings → PATCH /api/v1/settings (revision)
  User->>Web: Click Apply / Apply and Restart → POST /api/v1/settings/apply
  Web->>Eng: Validate schema & apply (Live / Guest Restart / 15s Confirm)
  Eng-->>Web: Updated applied state & revision

  User->>Web: Open Screen → wss://.../api/v1/screen/stream (Origin + CSRF)
  Web->>Eng: Tap /run/retroboot/remote.sock (Privacy mask if pairing visible)
  Eng-->>Web: Lossless zlib/PNG tiles + optional PCM audio
  Web-->>User: Stream frames and audio, forward pointer and key events
```

---

[← Previous](08-files-usb-and-printing.md) · [Table of Contents](README.md) · [Next →](10-creating-and-serving-images.md)
