[← Previous](04-first-start-and-mac-library.md) · [Table of Contents](README.md) · [Next →](06-display-and-3d-graphics.md)

# Chapter 5: Everyday Use, Input & Peripherals

In day-to-day use, RetroBoot behaves like a dedicated classic Macintosh: press power to boot directly to the Finder, use your keyboard, mouse, game controller, speakers, or laptop hardware naturally, cap emulator CPU usage live via **Speed Limit** when needed, and choose **Special ▸ Shut Down** when finished. This chapter covers startup chimes, boot progress, clean shutdown and power-button behavior, keyboard and Legacy mouse tracking, game controllers, ALSA `softvol` audio, Bluetooth pairing, live CPU speed limiting, and laptop, touchscreen, and stylus support.

---

## Power-On Startup Chimes & Happy Mac Progress

### Startup Chimes

To silence startup and keep Mac OS sound on, open **Ctrl+Alt+Delete → Display & Sound → Sound** or **Sound** in the paired browser. Choose **Startup chime → Off** and apply the change. Leave **Sound** checked. The choice takes effect the next time the Mac starts.

When a chime is selected, RetroBoot plays it during the checkerboard at RetroBoot’s output volume. Muting the output or setting the volume to zero also silences the chime. The volume control inside Mac OS becomes available later in startup.

| Setting | Behavior |
| --- | --- |
| **Automatic (by Mac model)** *(default)* | Plays `quadra` on 68k Quadra 800 Macs (`System 7.5.5` / `8.1`) and `os9` on PowerPC Macs. |
| **Mac OS 9** | Classic Power Mac G3/G4 chime (`os9`). |
| **Quadra** | Early-1990s 68040 Quadra chord (`quadra`). |
| **Power Mac** | PCI Power Macintosh chime (`powermac`). |
| **Mac II** | Macintosh II startup chord (`macii`). |
| **Macintosh SE** | Classic 68000 single-beep chime (`se`). |
| **Off** | Silent startup (`off`). |

RetroBoot prepares the audio output stage (`ucm_prepare`, `hda_output_stage`, `vc4_softvol` / `ensure_softvol`, and `warm_up` on ES8336 codecs) before playing the chime once per launch and waiting for it to finish cleanly before starting QEMU so amplifiers never pop or get cut off on cold boot.

### Happy Mac Progress Bar & Windows BIOS POST Splash

While Linux, audio, and the emulator initialize silently underneath the checkerboard, classic Mac OS guests show a **Happy Mac** sitting in the exact coordinates where Mac OS will draw its own startup icon (`presenter/src/startup.c`). Its screen displays a progress bar learned from your machine's recent startup timings (`LAUNCH_MS` / `startup.py`), advancing smoothly until Mac OS draws its first frame—then fading into the smiling Happy Mac in roughly a quarter of a second.

- When starting a **Windows 3.11 / 95 / 98** PC (`winpc`), `rb-presenter` instead displays the **RetroBoot Modular BIOS v7.00PG** POST progress screen (`bios-post-60pct.png` / `bios-post-100pct.png` in [Chapter 14](14-windows-311-95-98.md)) while quiet SeaBIOS boots into Windows. For Windows 3.11 with the RetroBoot driver, open **Display & Sound → Monitor**, choose a desktop size and restart Windows. See [Windows desktop size](14-windows-311-95-98.md#windows-311-desktop-size).
- To show a plain checkerboard without the progress bar on Classic Mac OS, uncheck **Show progress while Mac OS starts** in **Ctrl+Alt+Delete → Startup Disk** (`startup.progress_indicator`).
- Mac OS X shows a gray screen and spinner. The desktop can change size as the display driver loads. To adjust it, open **System Preferences → Displays** in Mac OS X.

---

## Clean Shut Down, Restart, Power Button & Screensaver Wake

- **Shut Down** — Save your work. In classic Mac OS choose **Special → Shut Down**. In Mac OS X choose **Apple → Shut Down**. In Windows 3.11 use **File → Exit Windows** in Program Manager. In Windows 95 and 98 SE use **Start → Shut Down**.
- **Restart** — Check **Machine & Startup → Next startup** if you changed disks. In the paired browser, **Restart Windows** asks Windows to shut down before starting the selected disk. Answer any save prompts in Windows. To restart within classic Mac OS, choose **Special → Restart**.
  - **Windows PC (`win311` / `win95` / `win98`):** RetroBoot captures `Ctrl+Alt+Delete` locally to open the **RetroBoot** window, and provides **Send Ctrl+Alt+Delete to Windows** (`POST /api/v1/guest/send-cad`) in the Web UI (`#/screen`, `#/machine`, `#/recovery`, Start Menu) whenever you want to send `Ctrl+Alt+Delete` directly into Windows.
  - **System 1.1** has no Shut Down command. Save your changes and return to Finder. When you request **Restart** or **Shut Down**, RetroBoot closes Finder folders if necessary, selects the disks and chooses **File ▸ Eject**. Wait for all disk icons to dim. This lets Finder finish writing the disks before RetroBoot stops the Mac. A request during startup may take about a minute.
  - **Later compact Macs** use Finder’s **Special** menu. RetroBoot waits for the reset on System 3.2 or the safe-to-switch-off message on System 5.0 through 7.1.
  - **Power Macs running classic Mac OS** may take a few seconds to finish opening Startup Items after Finder appears. RetroBoot waits for them to settle before asking the Mac to shut down. If a menu stays open, RetroBoot closes it and waits for the original power dialog. During a resolution change, RetroBoot checks for a picture before sending Power. If the request fails, wait for the desktop to return and try again.
  - **68040 Quadra 800 & Old World Power Mac 7500:** RetroBoot performs **Restart** reliably as a clean guest **Shut Down** followed by a fresh emulator start (preserving NVRAM and avoiding warm-reset hangs).
- **Mac OS X** — RetroBoot uses the Mac’s own Shut Down dialog for **Shut Down**, **Restart** and **Restart to Update**. For a restart, it starts the Mac again after a clean shutdown.
  - **10.3 Panther and 10.4 Tiger** — RetroBoot opens **Apple ▸ Shut Down…**. On Panther 10.3.9, RetroBoot recognizes the **Shut Down** button as it pulses. Leave the dialog open while RetroBoot confirms it.
  - **10.2.8 Jaguar** — Full Keyboard Access is off by default. RetroBoot moves the pointer to the left edge and presses the keyboard’s power key to open Jaguar’s **Restart / Sleep / Cancel / Shut Down** alert.
  - Leave the confirmation open while RetroBoot checks it. Finder can still be redrawing, especially on a Power Mac G5. Answer any application save prompts yourself. If you see *“Mac OS X’s Shut Down controls could not be verified”*, exit any full-screen game and choose **Apple ▸ Shut Down…** in Mac OS X. **Force Shut Down** can lose unsaved changes.
- **Power Button:** Pressing the computer's physical power button matches a real Macintosh (`hostd/retroboot/supervisor.py`):

| Current State | What Pressing the Power Button Does |
| --- | --- |
| **Mac OS is running** | On Quadra 800 and Power Mac guests, sends the Mac ADB power key so Mac OS asks whether to **Restart**, **Cancel**, or **Shut Down** (and offers **Sleep** on laptops). On **Compact 68k Macs** and **Apple Pippin** (which have no soft-power dialog), opens RetroBoot's own Platinum **Restart / Cancel / Shut Down** alert. With Mac OS X, Mac OS X's own Shut Down question appears for you to answer; on 10.2.8 Jaguar it offers **Restart**, **Sleep**, **Cancel** and **Shut Down**. |
| **Mac OS is still starting** | RetroBoot holds the press until the Finder appears, then opens Mac OS's shutdown dialog automatically a few seconds later. |
| **Mac OS is asleep (laptop)** | Wakes Mac OS immediately. |
| **Mac OS is not running** | Shows RetroBoot's own Platinum alert with **Restart**, **Cancel**, and **Shut Down**. |

### After Dark and battery use

Flying Toasters animates the screen continuously. A Mac can use more power while the screen saver runs than while the Finder is still. On a computer with a battery, RetroBoot 7.2.0 starts new Mac OS 9.2.2 Deluxe v11, SuperDeluxe v8 and Mega Deluxe v7 catalog downloads with After Dark off. The choice is made once during installation. Unplugging the computer does not switch the screen saver on or off.

**To disable After Dark on an existing Mac OS 9 disk**, save your work and open **Apple menu → Control Panels → Extensions Manager**. Choose **Create New Set** if prompted. Under **Control Panels**, clear **After Dark 4.94** and click **Restart**. To restore the control panel, select it again and restart. This method avoids a Type 1 error seen when closing After Dark’s own panel on SuperDeluxe v8.

**To enable animation on a new laptop download**, open **Apple menu → Control Panels → After Dark 4.94** and use the switch at the top. The original delay and modules are still available. If the panel reports a Type 1 error on closing, dismiss the alert and check the switch after restarting.

### Automatic After Dark Screensaver Wake Before Shut Down

When enabled, After Dark can cover the Mac’s shutdown dialog. The ADB power key alone does not dismiss it.

Before sending a clean Shut Down or Restart request (from the power button, **Ctrl+Alt+Delete → Shut Down…**, Web Overview, or Software Update), RetroBoot checks whether the Mac menu bar is obscured (`supervisor._wake_screen`). If a screensaver is active, RetroBoot automatically nudges the pointer 8 pixels for 0.5 seconds and back (`qmp.pointer_nudge()`), waits up to `4.0` seconds (`power_wake_settle_s`) for Mac OS to redraw the desktop, and then opens the Shut Down dialog cleanly.

- **Live Optical Discs & Extra Drives:** Use **CD-ROM Drive** in the local **Ctrl+Alt+Delete** panel or **Storage & Media** (`#/storage`) in the Web UI to **Swap Disc…**, **Eject**, or **Force Eject / Force Replace** CD-ROM images and physical USB/optical drives live without rebooting, and attach up to 4 additional hard drives while stopped (see [Section 8.4](08-files-usb-and-printing.md#84-cd-rom-drives--disc-images) and [Section 8.7](08-files-usb-and-printing.md#87-additional-hard-drives-extra_disks)).

---

## Save and restore a game

**Save States** keeps one position per Quadra 800 on this computer. It saves the running Mac, including its memory, disk and startup settings (PRAM). Use a single display and one internal disk. If a disc was attached at startup, eject it and restart the Mac before playing. Other Mac models, Windows, Pippin, extended desktops, extra drives, Direct USB, emulated AirPort and Voodoo2 are unsupported.

The tested game is *Spectre Supreme* on Mac OS 7.5.5. Use single-player mode. A saved state cannot reconnect a network game.

1. Before you play, press **Ctrl+Alt+Delete** and open **Save States**. If prompted, save any open documents and choose **Turn Off Shared Volume… → Turn Off and Restart**. This affects all systems. Your shared files stay on the computer.
2. Start the game. At the position you want to keep, pause in the game if possible. Mac OS continues running behind the panel until the save begins.
3. Open **Ctrl+Alt+Delete → Save States → Save State**. If a state already exists, **Replace** overwrites it. Wait for the panel to close. You can keep playing, or quit the game and shut down normally.
4. After turning the computer back on, start the same Mac. At Finder, choose **Ctrl+Alt+Delete → Save States → Restore State…**. Save any open work before confirming. RetroBoot shuts down the current Mac, keeps its disk in **Checkpoints** as **Before Restore State**, then returns you to the saved position. You can restore the same position again.

<img src="../images/manual/panel-save-states.png" width="552" alt="Save States showing the Mac, saved time, Delete, Save State and Restore State">

*Local Platinum panel rendered with an example Mac and time.*

**Delete…** removes the saved position. Your current disk and checkpoints stay in place. A [checkpoint](11-updates-recovery-and-troubleshooting.md#checkpoints--disk-safety) saves the disk after a clean shutdown. Restoring one starts Mac OS normally. For space, shutdown or compatibility errors, see [Save state recovery](11-updates-recovery-and-troubleshooting.md#save-state-recovery).

---

## Keyboard & Mouse (`Keyboard & Mouse`)

During [first start](04-first-start-and-mac-library.md), **Tab** and **Shift+Tab** move focus. Arrows select a row or edition. Press **Space** to activate the focused control. In the Platinum installer, **Return** activates the default button, including **Cancel** or **Back** on erase screens. You can leave the Command key at its default and change it later.

On x86 PCs, RetroBoot checks for Windows screen changes more often while you move the pointer, click or type. Scrolling uses the normal display interval. This works with existing disks.

For Mac OS 9 games such as Quake III Arena, leave **Legacy mouse tracking** enabled. On disks with USB Overdrive, the built-in trackpad and pointing stick send movement through the emulated USB mouse. This lets you move through game menus and keep turning past the edge of the desktop. **Pointer speed** adjusts trackpad sensitivity. Touchscreens and the browser’s **Screen** page still send screen positions.

Windows 3.11 and 95 use the relative PS/2 mouse while the absolute driver is inactive. When Windows takes control again, old motion is discarded. If [the mouse does not move in Windows 95 Base](11-updates-recovery-and-troubleshooting.md#the-mouse-does-not-move-in-windows-95-base), update RetroBoot and start that disk again. On Compact Macs, Old World Macs and Pippin, short movements accumulate so fine adjustments at low speed still move the pointer.

If the pointer moves but looks like a [striped square in Windows 95 or 98 SE](11-updates-recovery-and-troubleshooting.md#the-windows-pointer-looks-like-a-striped-square), update RetroBoot to 7.7.4 or later.

Open **Ctrl+Alt+Delete → Keyboard & Mouse** (or the **Keyboard** tab inside **Display & Sound**, or **Display & Input** in the Web UI) to tune keyboard shortcuts and pointer feel:

<img src="../images/manual/panel-keyboard-mouse.png" width="540" alt="Display & Sound Keyboard & Mouse tab with Command key mapping, recovery keys, gamepad mode, Legacy mouse tracking, Mouse DPI and drawing tablet pressure">

### Drawing tablet pressure in Mac OS 9

Pressure support is experimental. Leave **Drawing tablet pressure** off to use the pen as a pointer. Hover moves the pointer, the tip clicks, and the side buttons act as right and middle clicks.

To try pressure on a Power Mac G4 running Mac OS 9, use a pen that RetroBoot detects as a drawing tablet and a drawing program with a pressure-sensitive brush.

1. Install a Wacom PenPartner driver licensed for your virtual Mac. RetroBoot does not include the driver. We tested Wacom Tablet Driver 4.5.0 with simulated pen input in Mac OS 9.2.2.
2. Open **Keyboard & Mouse** and select **Drawing tablet pressure**. In a paired browser, use **Display & Input → Keyboard and Pointer**.
3. Choose **Apply and Restart**. After Mac OS starts, open **Apple menu → Control Panels → Wacom Tablet**. With 4.5.0, leave **Mapping** set to **Pen Mode**, **Inset Mapping Mode**, **Entire Display** and **To Fit**. Changing the tablet area can shift the pointer.
4. Open **Tip Feel** and draw from light to firm pressure in **Draw here**. The line should widen as you press harder. Check it before lifting the pen, which clears the test area.
5. In the drawing program, enable pressure for brush size. Try the same stroke again.

The driver controls the first barrel button in pen mode. The second still sends a middle click. A USB or Bluetooth pad maps to the whole Mac screen, excluding the borders. When a RetroBoot panel is open, the pad maps to the panel. A pen display follows its physical screen. Lift the pen before switching between the Mac and RetroBoot controls.

If the driver does not select tablet mode, the pen stays a pointer. If the brush stays the same size, check the driver and brush settings. To restore ordinary pen input, turn the option off and restart Mac OS. You can reconnect the tablet without restarting after the option has taken effect. Keep the tablet connected to RetroBoot and leave **Direct USB** off for that device.

### PC-to-Mac Key Mapping & Recovery Chords

| PC Key | Mac OS Key | Notes |
| --- | --- | --- |
| **Windows** (or Super) | **Command (`⌘`)** | Default **Mac-style (Win = Command)**. |
| **Alt** | **Option (`⌥`)** | Default **Mac-style**. |
| **Ctrl** | **Control** | Used for Control-clicks and terminal/app shortcuts. |
| **Ctrl+Alt+Delete** | Opens **RetroBoot** window | Intercepted by RetroBoot; Mac OS never sees it. |

- **Swap Command and Option (`Command key`):** Switch between **Mac-style (Win = Command)** and **PC-style (Alt = Command)** anytime (`input.swap_command_option`, applies live). If you plug in an Apple keyboard where `⌘` and `⌥` are already in Mac positions, leave this setting on **Mac-style**. (On the Planet Computers Gemini PDA, the presenter's Gemini layer maps Alt to Command and Fn+Alt/Ctrl to Option automatically.)
- **Recovery keys (`input.recovery_chord`):** Choose **Control-Alt-Delete** (default on PC/Pi), **Control-Alt-Backspace** (default on Gemini PDA, where Delete is Fn+Backspace), **Control-Alt-Escape**, **Control-Shift-Delete**, or a single key: **F12**, **F13** (also a PC keyboard's **Print Screen**, which Mac OS treats as F13), or **Pause/Break**. A single key always opens RetroBoot and **no longer reaches Mac OS** (for example, Tiger's Dashboard key F12); the panel says so under the popup. Control-Shift-Delete and the single keys are meant for virtual machine windows and Linux desktops that keep Control-Alt for themselves (QEMU's windows, VirtualBox, GNOME's Control-Alt-Delete log-out dialog). Game controllers (**Home** or **Select+Start**) and the web **Screen** page's **Recovery…** button open the same window whatever you choose.

### Legacy Classic Mac Mouse Tracking (Default ON Since 3.2.0)

Classic Mac OS (System 7, Mac OS 8, and Mac OS 9) was designed around a low-DPI relative mouse whose ballistics are handled inside Mac OS's own **Mouse** control panel. Starting in RetroBoot **3.2.0** (decision D088), **Legacy mouse tracking** (`input.legacy_mouse`) is **enabled by default** (`True`):

- **External mouse** — RetroBoot converts mouse travel to the equivalent of a 200 DPI mouse. Mac OS applies its own acceleration. Use the Mac OS **Mouse** control panel to adjust tracking.
- **Pointing stick and trackpad** — A ThinkPad TrackPoint measures pressure. RetroBoot keeps the normal acceleration for pointing sticks and trackpads, even with Legacy mouse tracking on. Use **Pointer speed** to change their sensitivity. **Mouse DPI** only affects a relative mouse. Trackpads support **Tap to click** and two-finger scrolling.
- **Mouse DPI (`input.mouse_dpi`, applies live):** Leave at **`0` (automatic)** to let RetroBoot read your device's `udev` `MOUSE_DPI` property (falling back to `1000` DPI if unreported), or type an explicit DPI between **`100` and `100,000`** to fine-tune sensitivity for high-DPI gaming mice.
- **Pointer speed** adjusts local trackpad, pointing stick and mouse motion in the RetroBoot panel and guest. In **Keyboard & Mouse**, drag the slider or use the arrow keys. Move the pointer around the panel to try each speed immediately. Choose **Apply** to save it and use it in the guest, or **Cancel** to return to the saved speed. Browser changes take effect on **Apply**. Both the local panel and **Display & Input** in the browser offer 0.25× to 4× in 0.25× steps. Try 1.5× if 1× feels slow. Touchscreen positions stay unchanged.
- **Relative pointer compatibility across Classic Macs & Mac OS X:** Compact 68k Macs (`128K`–`SE` quadrature & ADB mice, plus System 6 Mouse Control Panel stability in `linux-m68k-r12`), Power Mac 7500 (`pmac7500` with RaDACal visible hardware cursor in `linux-ppc-r27`), Apple Pippin, and **Mac OS X 10.2 Jaguar** use relative mouse input (`absolute_pointer=false` in `pointer.scene_input_flags()`). RetroBoot automatically converts absolute tablet/touchscreen/browser coordinates into smooth relative steps (`rb_pointer_rel_step`) so pointers and trackpads work everywhere. (Touchscreens, stylus pens, and Web **Screen** use direct absolute coordinates on Quadra 800, Power Mac G4 OS 9, and Mac OS X 10.3/10.4.)
- **Raspberry Pi Zero 2 W mouse, Finder idle & QFB responsiveness (`4.0.0`):** Caps high-speed USB interrupt endpoints at 250 Hz while letting full-speed USB and Bluetooth mice use native intervals, wakes active display refresh immediately on relative pointer motion, narrows cursor damage and incremental local panel repaints, advances the first ADB poll in a burst, fixes the Quadra framebuffer (`QFB`) dirty-page race, and ships **RetroBoot Idle 1.1** (`rbidle-2`) to enter interrupt wait earlier when Mac OS 8.1 **Launcher** is idle in the foreground.

For a program that needs the USB device itself, see [Direct USB and the controller compatibility table](08-files-usb-and-printing.md#direct-usb). RetroBoot keeps keyboards, pointing devices and mapped gamepads available for local control and recovery.

### USB Overdrive 1.4, Right-Click & Natural Scrolling

For Windows 3.11, 95 and 98 SE, use the [Windows wheel helper](14-windows-311-95-98.md#mouse-wheel). Point at a document in the active window and turn the wheel or slide two fingers vertically. Sideways gestures do not send Shift to Windows.

- **Right-click, middle-click & scroll wheel (`pointer.py`, `usboverdrive.py`):** Prepared Mac OS 8.5–9.2.2 disks on Power Mac G4 include registered **USB Overdrive 1.4**, and RetroBoot attaches a virtual `usb-mouse` (with `wheel-per-report=1`) alongside the virtio tablet:
  - **Right mouse button:** Sends **Control-click** to open Mac OS contextual menus.
  - **Scroll wheel:** Scrolls **3 lines per notch** (avoiding USB Overdrive's runaway acceleration mode).
  - **Middle mouse button:** Sends **⌘ Command-click** (open links in new browser windows or toggle Finder selections).
  - **ADB-only Mac OS 8.0–8.6 & 68k Macs (`1.1`–`8.1`):** On ADB-only Power Mac 7500 (`8.0`–`8.6`) and Quadra 800 (`8.0`–`8.1`), RetroBoot automatically turns a right-click or two-finger click/tap into **Control + click** (`ctrl_right_click`), and safely suppresses trackpad scroll wheel events on System 1–8.1 / 68k / Old World / Pippin (`scroll_supported=false`) so two-finger scrolling never sends stray Shift keypresses. On System 1–7.5.5, hold **Control** while clicking if an app supports contextual menus.
- **Natural scrolling (`input.natural_scroll`, applies live):** Reverses vertical and horizontal scroll direction so window contents move in the same direction as your fingers or wheel.
- **Tap to click (`input.tap_to_click`, applies live):** Enabled by default (`true`); tap lightly with one, two, or three fingers on a laptop trackpad to left-click, right-click, or middle-click instead of physically pressing the clickpad down (also supports tap-and-drag). For physical clicks only, clear **Tap to click** next to **Natural scrolling** in **Keyboard & Mouse**, or use **Display & Input** in the browser.

---

## Game Controllers (`Arrow keys`, `WASD`, `AppleJack`, or `Off`)

USB gamepads and paired Bluetooth controllers work out of the box in Classic Mac games, **Apple / Bandai Pippin** titles, and RetroBoot's local Platinum menus (`presenter/src/gamepad.c`, BlueZ `UserspaceHID=true` & `ClassicBondedOnly=false` in `/etc/bluetooth/input.conf`, `72-retroboot-gamepad.rules`). RetroBoot reads up to **8** simultaneous controllers over `evdev`.

### Supported controllers

RetroBoot reads two kinds of controller:

- **Standard gamepads** — controllers with named buttons (A/B/X/Y, shoulders, Start/Select): Xbox 360 / One / Series, PlayStation DualShock 4 / DualSense, Nintendo Switch Pro, 8BitDo in X-input or Switch mode, and most current pads.
- **Numbered-button pads** — older and generic USB pads that identify themselves as a joystick with buttons numbered **1–12**: the **Logitech Dual Action** (and Logitech F310 / F710 / RumblePad 2 with the switch on **D**), "USB Gamepad" SNES- and PlayStation-style pads, and other DirectInput controllers. RetroBoot gives them the layout printed on the Dual Action: **1** = left (X), **2** = bottom (A), **3** = right (B), **4** = top (Y), **5 / 6** = LB / RB, **7 / 8** = LT / RT, **9** = Select, **10** = Start, **11 / 12** = stick clicks, **13** = Home. Their right stick works as a right stick (Pippin trackball), not as two half-pressed triggers; Bluetooth Xbox pads that report their sticks the same way get working analog triggers too.

Mice, keyboards, touchscreens, touchpads and drawing tablets are never taken for controllers. The connected-controller lists (Pippin **Controller Mapping…**, the Pippin setup's controller step, and Web **Devices & Controllers**) show exactly the controllers RetroBoot reads; a controller that appears there responds in Mac OS and on the Pippin.

Choose **Game controller** in **Keyboard & Mouse** (or **Controller Mapping…** / Web **Display & Input**, `input.gamepad_mode`, applies live):
- **`Arrow keys`** *(default for Classic Mac)* — D-pad, HAT0, and left analog stick (50% press / 35% release hysteresis) send **Up / Down / Left / Right** arrow keys.
- **`WASD`** — D-pad, HAT0, and left analog stick send **`W` / `S` / `A` / `D`**.
- **`Apple Pippin (AppleJack)`** *(default for Pippin)* — Routes 18-bit AppleJack ADB buttons and analog-stick trackball movement directly to `-M pippin` (see [Chapter 13](13-apple-bandai-pippin.md#game-controllers-applejack-mapping--trackball-modes) for the AppleJack button chart, button remapping and trackball modes).
- **`Off`** — Disables gamepad input routing.

| Controller Input | Numbered pad | Classic Mac (`Arrows` / `WASD`) | Local Panel / Game Chooser Navigation |
| --- | --- | --- | --- |
| **D-Pad / Hat / Left Stick** | D-pad / left stick | Arrow keys (or `W` / `A` / `S` / `D`) | Move focus / scroll lists |
| **South button** (A / Cross) | **2** | **Space** | **Return** (Activate / Play / Continue) |
| **East button** (B / Circle) | **3** | **Option (`⌥`)** | **Escape** (Back / Cancel) |
| **West button** (X / Square) | **1** | **Control** | — |
| **LB / L1** & **RB / R1** | **5** & **6** | **Control** (`L1`) / **Option (`⌥`)** (`R1`) | **Shift+Tab** (`LB`) / **Tab** (`RB`) |
| **North button** (Y / Triangle) or **Start** | **4** or **10** | **Return** | **Y**: presses the focused button, checkbox or pop-up menu (**Space**); **Start**: **Return** (when not in chord) |
| **Select** (Back / View) | **9** | **Escape** | — |
| **Home / Guide** or **Select + Start** | **13**, or **9 + 10** | Opens **RetroBoot** overlay (`panel_chord`) | Opens / returns to **RetroBoot** overlay |

The button you use to leave a RetroBoot menu (for example **A** on **Return to Mac OS**) is not passed on to Mac OS or the Pippin: release it, and the next press reaches the game.

### If a controller doesn't respond

- **It isn't listed as connected:** RetroBoot isn't reading it. Unplug it and plug it in again, try another USB port or cable, or pair it again under **Bluetooth**. A pad with a mode switch (Logitech **D** / **X**, 8BitDo start-button combinations) works in either mode.
- **It is listed but a game ignores it:** check **Game controller** isn't **Off**, and that the game uses the keys the mode sends (**Arrow keys** or **WASD**); many Mac games let you choose their keys.
- **Buttons are in unexpected places:** numbered-button pads follow the Dual Action layout above. On the Pippin you can move any button under **Display & Input → Configure Button Mapping…** in a paired browser.

---

## Sound & ALSA `softvol` (`3.3.0+`)

Choose the output, turn on sound, raise the volume and click **Test Sound**. PCI HD Audio speakers can play the test while a guest is running. On a Windows PC this plays a short 440 Hz tone. A failure or timeout means RetroBoot could not finish playback. If the tone plays but a game is silent, check the guest mixer and the game’s audio device. Windows keeps its virtual sound card when muted or when the host has no output. Restart the guest after changing its output device.

Manage Mac OS sound, output devices, startup chimes, and volume in **Ctrl+Alt+Delete → Display & Sound → Sound** or the browser **Sound** page (`hostd/retroboot/audio.py`, `network.py`):

<table>
  <tr>
    <td align="center">
      <img src="../images/manual/web-sound.png" width="420" alt="Web UI Sound page with output selector, startup chime, Main Volume slider, and Test Sound">
    </td>
    <td align="center">
      <img src="../images/manual/macos9-volume-osd.png" width="320" alt="Mac OS 9 style volume on-screen indicator">
    </td>
  </tr>
</table>

**If QuickTime skips on a Power Mac G5**, play the same file from the startup disk and close other busy applications. The G5 sound device can catch up on delayed transfers within its 60 ms playback buffer. It cannot recover samples that the guest never supplied. **Test Sound** checks the selected output independently of the movie.

### Output Selection & Automatic Priority

- **Automatic (`auto`):** At every guest launch, RetroBoot inspects `/proc/asound` and DRM/EDID audio status to pick a real playback PCM:
  - **Desktop PCs:** Prefers an **HDMI / DisplayPort** monitor with valid audio EDID → **Built-in analog speakers / headphone jack** → **USB Audio**.
  - **Laptops (built-in screen as main):** Prefers **Built-in Speakers / headphones** (`analog`) over HDMI so connecting a silent monitor or capture KVM does not steal sound away from the laptop's speakers.
  - **Raspberry Pi Zero 2 W** uses its single mini-HDMI port when the connected display supports sound. A USB audio device can provide sound if the display does not.
  - **Raspberry Pi 4 / 5:** Prefers the actively driven **vc4-hdmi** port (`HDMI-A-1` / `HDMI-A-2` when EDID advertises audio) → **USB Audio** → Pi 4's 3.5 mm jack (`bcm2835 Headphones`; Pi 5 has no analog jack).
  - **Bluetooth audio:** If a PipeWire/PulseAudio sound server is active and exposes a `bluez` sink (`pactl list short sinks`), **Bluetooth Audio** also appears in **Sound output** (`bluetooth` / `bt:<sink>`). Standard minimal RetroBoot appliance images ship pure ALSA without a PipeWire audio server, so Bluetooth audio sinks only appear when that stack is running.
- **Play Mac OS sound (`audio.enabled`):** Enables or disables QEMU's emulated Screamer/audio device (takes effect when Mac OS restarts).
- **Raspberry Pi without speakers** can start a guest with HDMI unplugged. If there is no local output, **Test Sound** reports “No audio output is connected.” Open **Screen** in the paired browser and enable sound there. To switch back to local sound, connect the display or USB audio device, select the output and restart the guest.
- **Sound output (`audio.output`):** Pick **Automatic**, **Built-in Speakers**, **HDMI / DisplayPort**, **USB Audio**, or **Bluetooth**. Host controls and **Test Sound** switch immediately; Mac OS audio switches at the next Mac OS restart.
- **Test Sound:** Plays the active startup chime (or a 440 Hz diagnostic tone if chime WAVs are absent) directly through the selected output so you can verify cabling and volume without waiting for Mac OS. Note that **Test Sound** warns if the output is currently muted.

### ALSA `RetroBoot` `softvol` for Mixerless Outputs (`3.3.0+`)

Many HDMI/DisplayPort codecs (such as AMD HD Audio HDMI outputs exposing only `IEC958` switches) and some USB DACs have no hardware playback volume control (`pvolume`). Starting in **RetroBoot 3.3.0** (decision D091):

- RetroBoot's `/etc/alsa/conf.d/50-retroboot.conf` defines `pcm.rb_softvol_keepalive` (for aligned/keepalive HDA and ES8336 codecs) and `pcm.rb_softvol`, wrapping an ALSA `softvol` control named **`RetroBoot`** (`"RetroBoot Playback Volume"`, `-51.0` to `0.0 dB`, 256 steps) over shared `audio`-group `dmix` IPC (`ipc_perm 0660`).
- Before launching QEMU or probing the mixer, `hostd` plays 10 ms of silence (`ensure_softvol`, or `vc4_softvol` on Raspberry Pi `vc4-hdmi` `PCM`) so the software volume control exists immediately. Both `hostd` (`root`) and QEMU (`rbguest`) share the `dmix` sink cleanly—so **Test Sound**, chimes, key clicks, and Mac OS audio all work together without blocking each other.

### Perceptual Volume Hotkeys (`3.2.0+`) & Mute Sync

- Pressing **Volume Up / Down** steps `audio.volume` by **`6%`** (`VOLUME_STEP = 6`).
- `AudioMixer` (`network.py`) applies perceptual loudness scaling rather than raw linear percentages:
  - Controls with ALSA dB metadata (including `RetroBoot` `softvol`) use `amixer -M`.
  - Controls without dB metadata use a **`2.2` power law** (`(percent / 100)^2.2`, clamped to `>= 1%` for non-zero levels).
  - PipeWire/Bluetooth sinks use `pactl set-sink-volume` and `pactl set-sink-mute`.
- **Mute Sync:** Toggling **Mute** in **Display & Sound** or pressing the **Mute** key keeps `laptop.muted` synchronized across the mixer, panel checkbox, and OSD; pressing **Volume Up** or moving the **Main Volume** slider automatically unmutes.

---

## Bluetooth (`Bluetooth`)

On computers equipped with a Bluetooth adapter, **Ctrl+Alt+Delete → Bluetooth** (featuring RetroBoot's new royal-blue Platinum **Bluetooth** icon, `rbplatinum 9`) and **Devices & Controllers** / **Network → Bluetooth** in the Web UI manage wireless keyboards, mice, trackpads, and game controllers (`hostd/retroboot/bluetooth.py`, configured with `UserspaceHID=true` and `ClassicBondedOnly=false` for DualShock, DualSense, Switch, Xbox, and 8BitDo controllers). Pairings are stored under `/var/lib/retroboot/bluetooth` on `RBDATA`, so they survive Software Updates and A/B rollbacks.

<img src="../images/manual/panel-bluetooth.png" width="540" alt="Bluetooth window showing connected Magic Trackpad with battery level and nearby devices in pairing mode">

### Pairing Devices

1. Put your keyboard, mouse, trackpad, or controller into pairing mode.
2. Open **Ctrl+Alt+Delete → Bluetooth** (or click **Scan Again**). Devices in pairing mode appear below already-paired devices, sorted by signal strength.
3. Select the device and click **Pair** (or press **Return**):
   - **Keyboards (Passkey / PIN):** RetroBoot displays a 6-digit code (and counts digits as classic keyboards report them). Type the code on the **Bluetooth keyboard itself** and press **Return** on it. *(If pairing from the Web UI, the code is shown only in the browser that started the pairing.)*
   - **Mice, trackpads & game controllers:** Pair automatically via Just Works (or legacy `0000` PIN).
   - **Numeric comparison devices:** If a device with a screen shows a 6-digit number, verify it matches RetroBoot's prompt and click **Pair**.
4. Paired devices show a **check mark** when connected, their device kind, and **battery percentage** when reported. Use **Connect** to wake an idle paired device, **Forget…** to remove a pairing, or **Use Bluetooth** (`bluetooth.enabled`) to switch the radio off without losing pairings.

### Zero-Keyboard Automatic Setup Assistant

If you start RetroBoot without a wired keyboard attached, RetroBoot never interrupts Mac OS's boot animation:

- **With a mouse/trackpad but no keyboard:** Roughly **25 seconds** after Mac OS reaches the Finder (or is stopped), or **10 seconds** in first-time setup/installer, RetroBoot asks: *“No keyboard is connected. Pair a Bluetooth keyboard?”* Clicking **Not Now** dismisses the prompt until the next restart or keyboard hotplug; uncheck **Offer to pair a keyboard when none is connected** to disable it permanently.
- **With neither a keyboard nor a mouse:** RetroBoot opens its unattended **Bluetooth Setup** window (matching a Mac's Setup Assistant) and automatically pairs the first Bluetooth keyboard or mouse it finds in pairing mode (giving up after **3 minutes** / 180 seconds over the Finder so Mac OS gets the screen back).

### Bluetooth Limits

- **Not available in pre-boot firmware:** Bluetooth keyboards connect once RetroBoot's kernel and checkerboard are running (they cannot open PC BIOS/UEFI menus, though **Escape** on the checkerboard works once connected).
- **Audio vs. HID:** RetroBoot's Bluetooth manager pairs HID input devices; Bluetooth audio sinks are only usable when a PipeWire/Pulse `bluez` sink is present on the host.
- **Unsupported pairing mode:** Devices that ask you to type a code shown on the *device's own screen* onto the computer are not supported.

---

## Live CPU Speed Limit (`Speed Limit`)

Classic Macintosh games and busy applications often spin the emulated CPU continuously, which can make laptops run warm, spin up fans, or drain battery faster than needed. Starting in RetroBoot **5.2.0**, you can throttle emulator processor time live without restarting Mac OS:

<img src="../images/manual/panel-speed-limit.png" width="564" alt="Speed Limit window showing Mac OS and host processor meters, Emulator CPU limit popup set to 75% CPU, and active quota notice">

1. Press **Ctrl+Alt+Delete** (or **Home** / **Select+Start** on a game controller) and open **Speed Limit** (or open **Machine & Startup → CPU speed limit** in the paired Web UI).
2. The **Speed Limit** window shows live machine and computer activity meters alongside the **Emulator CPU limit** selector (`machine.cpu_limit`, applies live across Classic PowerPC, 68k Quadra 800, Power Mac G4/G5 OS X, Windows and Apple Pippin):
   - **Full speed (no limit)** (`100`, default)
   - **75% CPU** (`75`)
   - **50% CPU** (`50`)
   - **25% CPU** (`25`)
   - **10% CPU** (`10`)

### Reading the CPU meters

The first bar in **Speed Limit** and the main RetroBoot window shows the time the guest processors spent running over about two seconds. On a two-CPU G5, one fully busy processor and one idle processor give a reading of 50%. A single-CPU guest can show 100% while the computer uses about 13% across eight processors. Display, sound, storage and other programs also contribute to the computer reading.

RetroBoot 7.4.0 included time waiting for a processor in the machine reading. It could also count other emulator work on Mac OS X or add several processors together. Updated builds exclude those counts. The first bar has no percentage until per-processor samples are available.

### How the Live CPU Quota Works

- **Startup always stays at full speed:** Whenever Mac OS, Mac OS X, or an Apple Pippin disc starts, `hostd` temporarily clears the limit (`CPUQuota=`) until startup finishes (Finder menu bar or first Pippin content visible), so booting never slows down. While Mac OS is still starting, **Speed Limit** notes *"Mac OS is starting at full speed. The CPU limit engages after startup."*
- **Cgroup v2 enforcement (`hostd/retroboot/cpulimit.py`):** On systemd Linux appliances with the cgroup v2 `cpu` controller (`CPUAccounting=yes` on `retroboot-guest.service`), `hostd` applies a runtime `CPUQuota` with a responsive `20 ms` period (`CPUQuotaPeriodSec=20ms`) directly to the guest unit. On multi-vCPU **Power Mac G5** guests, the quota scales automatically by active virtual CPUs (`limit_pct × vcpus`, e.g., `50%` on a 2-CPU G5 sets `100%` total quota across both virtual cores).
- **Clean teardown:** Exiting or failing to start Mac OS clears the runtime quota automatically.

---

## Laptops, Touchscreens & Stylus Pens

On laptops with a battery, RetroBoot runs PowerPC Mac OS as a **PowerBook** (`via=pmu-adb`, `via-pmu.battery=on`, `hostd/retroboot/battery.py`, `laptop.py`, `keys.py`).

### Faulty battery gauges

If your laptop reports 0% while it still has charge, connect the power adapter before changing this setting. Automatic shutdown is on by default.

1. Press **Ctrl+Alt+Delete** and open **Battery**, or open **Machine & Startup → Battery** in a paired browser.
2. Clear **Shut down automatically when the battery is critically low**. Choose **Save** on the laptop or **Apply → Apply Anyway** in the browser.
3. Check **Overview** for the laptop's reported charge. The setting applies immediately, survives restarts and covers every startup disk.

If the shutdown notice is opening when you disable automatic shutdown, RetroBoot closes it. RetroBoot still warns you when the gauge reads low. It skips automatic shutdown and forced power-off for low charge. A system that receives battery updates sees at least **20%** and still detects the power adapter. For example, a reading of 7% appears as 20% in the guest and 7% in RetroBoot. A reading of 55% stays at 55%.

**The battery can run out while the guest shows 20%.** Save often and keep the adapter connected. Check the box again to restore automatic shutdown and normal readings. A shutdown already underway inside the guest can still finish.

<img src="../images/manual/panel-battery.png" width="554" alt="Battery panel with a gauge reading of 0% and automatic shutdown enabled">

### PowerBook Battery Gauge & Low-Battery Protection

- Mac OS displays real battery charge in the **Control Strip Battery Monitor** and **menu bar** (with a lightning bolt while charging), updating within ~5 seconds of plugging or unplugging AC power. `guestprep` sets Energy Saver's portable **Battery** and **Power Adapter** sleep timers to **Never** so Mac OS doesn't nap unexpectedly while you read.
- RetroBoot's `DrainEstimate` tracks actual discharge slope (`percent/min`) over a rolling window and overrides inaccurate firmware `power_now` estimates when calculating time remaining.
- **Low-battery thresholds with automatic shutdown enabled:**
  - **15%:** Mac OS shows its own *“You are now running on reserve battery power.”* alert.
  - **8%** *(or <3 minutes projected to floor)*: RetroBoot warns briefly, wakes Mac OS if asleep, triggers a **clean Mac OS Shut Down**, and powers off the laptop.
  - **5%:** If Mac OS is still running, Mac OS puts itself to sleep.
  - **2%** *(or <1 minute projected / 180 s critical timeout)*: RetroBoot forces power-off to protect hardware before battery cut-out.
- RetroBoot checks the battery again after the warning and before each retry. If you plug in the power adapter, the charge recovers, or the reading becomes unavailable, RetroBoot cancels the pending shutdown request.
- Turning off **Show the battery in Mac OS** (`system.battery_passthrough`) in Web **Machine & Startup** switches to desktop Power Mac mode (using RetroBoot's 10% caution and 4% clean shutdown thresholds).

### Brightness, Volume & Mute Keys (Native Mac OS HUD vs. RetroBoot HUD)

If the brightness keys don't work, open **Display & Input → Current Display** in a paired browser. Use **Built-in display brightness** to adjust the backlight.

- **When Mac OS is at the Finder (`input.mac_os_keys` on):**
  - **Volume Up / Down & Mute** control Mac OS's own sound level and mute state, displaying Mac OS's native **Volume** and **Mute On/Off** HUDs.
  - **Brightness keys** (and the **Brightness** slider in Mac OS's **Monitors** control panel for **Color LCD**) adjust your laptop's real backlight along a 16-step perceptual square-law curve and display Mac OS's native **Brightness** HUD.
- **Outside the Finder** (during boot, while stopped/paused/asleep, or while the **Ctrl+Alt+Delete** panel is open): RetroBoot handles the keys directly on the host and displays a matching Platinum-styled HUD (shown in the sound section above) with a crisp key-click feedback sound.

### Lid, Sleep & Built-in vs. External Displays

Open **Ctrl+Alt+Delete → Battery** and choose **Save**, or open **Machine & Startup → Battery** in the browser and choose **Apply**. On a PC laptop with lid and sleep support, choose what happens **On battery** and **Plugged in** separately. Changes take effect the next time you close the lid.

- **Sleep computer** suspends the laptop with the running session in memory. Open the lid to wake it. On some laptops you may need a short press of the power button. Web access resumes when the network reconnects. Save your work before a long break because sleep still uses some battery.
- **Keep running** switches off only the built-in display. The guest and web interface remain available.
- **Sleep Mac OS only** is available with a running classic PowerBook guest. The laptop stays awake. If you switch to an incompatible guest, the built-in display turns off and the guest keeps running.
- **Keep running with an external display** is on by default. Clear it to use the battery and plugged-in choices with an external monitor.

The Intel Surface Laptop 3 model 1872 defaults to **Sleep computer** on both power sources. Other PC laptops default to **Keep running**. RetroBoot waits for active jobs to finish before suspending. Opening the lid during the wait cancels the request. Critical battery shutdown takes priority.

You can also control sleep and displays within the running system.

- **Mac OS Sleep:** Choosing **Special ▸ Sleep** (or **Sleep** in the PowerBook power-button dialog) halts the emulated CPU and blanks displays; press any key, click, or press the power button to wake in under a second (moving the pointer alone does not wake it).
- **Main display** selects the built-in or external screen on laptops. **Display & Sound → Displays → Main connector** overrides that choice. With an extended Quadra desktop, closing the lid shows both Mac screens on the remaining display. Opening the lid restores the two pictures. See [Two displays](06-display-and-3d-graphics.md#two-displays).

### Touchpad, Touchscreens & Stylus Pens

On a PC with an Intel IPTS touchscreen, the same input device serves the local panel and the guest. To test it, switch between **Monitor** and **Sound** in **Display & Sound** several times. In Mac OS, tap a menu, tap the desktop to dismiss it, then drag a window by its title bar. Lift your finger to drop the window. Wait 30 seconds without touching the screen and repeat the test.

With **Touch gestures** on, start moving before the secondary click. A stationary hold triggers it after 900 ms on the Intel Surface Laptop 3 with controller `045E:0984`, or 650 ms on other touchscreens. When this controller sends only short reports, use one finger. Two- and three-finger gestures need full scans.

- **Laptop Trackpad (`presenter/src/input.c`):** Built-in laptop trackpads work smoothly right out of the box with:
  - **Smooth accelerated cursor tracking:** Trackpads use libinput's accelerated pointer curve rather than raw unaccelerated sensor counts, so small precision edits and fast across-screen swipes both feel natural.
  - **Tap to click (`input.tap_to_click`, default `true`):** Lightly tap with 1 finger to left-click, 2 fingers to right-click, or 3 fingers to middle-click (plus tap-and-drag). Turn **Tap to click** off in **Keyboard & Mouse** or Web **Display & Input** if you prefer pressing the pad down physically.
  - **Two-finger scrolling:** Drag two fingers up, down, left, or right to scroll windows smoothly on Mac OS 8.5–9.2.2 (with USB Overdrive) and Mac OS X (flip direction anytime with **Natural scrolling**). On System 1–8.1, 68k, Old World PowerPC, and Pippin guests, scroll wheel events are safely suppressed so two-finger gestures never trigger unwanted Shift keypresses.
  - **Two-finger right-click:** Click or tap with two fingers (`clickfinger` + `LRM` tap mapping) for **Control-click** contextual menus on Mac OS 8.0–9.2.2 and right-click on Mac OS X.
  - **Disable-while-typing (palm rejection):** Automatically ignores accidental palm brushes on the trackpad while you type on the laptop keyboard.
  - **Relative pointer compatibility:** Works seamlessly across both absolute-tablet guests (Mac OS 9, Quadra 800, OS X 10.3/10.4) and relative-pointer classic guests (Compact 68k 128K–SE, Power Mac 7500, Pippin, and OS X 10.2 Jaguar).
- **Touchscreen (`input.touch_gestures`, `input.touch_transform`, shown when a touch screen is attached):** Built-in touchscreens map automatically to the internal panel; USB touch monitors pair with external displays by name (`RETROBOOT_OUTPUT` udev override available if needed). Taps hold for **50 ms** (`RB_TOUCH_TAP_RELEASE_MS = 50`, and relative-mode button transitions space cleanly) so Classic Mac OS (60 Hz tick) and Mac OS X (`10 ms` USB tablet polling) catch every tap—including fast double-taps:

| Touch Gesture | Action in Mac OS / RetroBoot |
| --- | --- |
| **Tap / Tap twice** | Left-click / Double-click (50 ms timed release; fast double-taps preserved) |
| **Drag** | Press and drag icons, windows, scroll bars, or text |
| **Touch and hold** | Right-click (Control-click contextual menu; slide to choose an item). On the boot **checkerboard**, opens **Startup Details** (same as **Escape**) |
| **Tap with two fingers** | Right-click (Control-click contextual menu) |
| **Tap with three fingers** | Opens the **RetroBoot** Control Panel (ideal on keyboardless x86 tablets; on the preboot view, opens startup details) |
| **Drag two fingers** | Scrolls lists in the RetroBoot panel, supported Macs and Windows with the wheel helper |

Unchecking **Touch gestures** turns touch into a plain single-button mouse (press, drag, release). Use **Touchscreen orientation** (`input.touch_transform`, applies live in **Keyboard & Mouse** and Web **Display & Input**) if touches land rotated or flipped relative to the display (`Standard`, `Swap X and Y`, `Flip horizontally`, `Flip vertically`, `Flip X and Y (180°)`, and rotated variants).

- **Graphics tablets and pens** map to the active screen. See [Drawing tablet pressure in Mac OS 9](#drawing-tablet-pressure-in-mac-os-9) for pen buttons, pressure and driver setup.

[← Previous](04-first-start-and-mac-library.md) · [Table of Contents](README.md) · [Next →](06-display-and-3d-graphics.md)
