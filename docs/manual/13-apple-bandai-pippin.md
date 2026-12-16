[← Previous](12-settings-reference.md) · [Table of Contents](README.md) · [Next →](14-windows-311-95-98.md)

# Chapter 13: Apple / Bandai Pippin Console Mode

RetroBoot **4.0.0** adds full **Apple / Bandai Pippin** (`-M pippin`) console emulation alongside Classic Macintosh and Mac OS X. Built on the same isolated PowerPC emulator stack (`qemu-system-ppc`) and unified `rb-presenter` controller pipeline, Pippin mode provides a controller-first console experience with Bluetooth and USB gamepads, AppleJack 18-bit input and analog trackball support, an integrated Archive.org Redump/non-Redump disc browser, streaming ZIP/BIN+CUE-to-ISO conversion, and shared Web UI management.

---

## Hardware Architecture & Platform Support

Pippin sends one picture. A second monitor mirrors the game or the Game Chooser. See [Two displays](06-display-and-3d-graphics.md#two-displays).

| Component | Pippin Specification in RetroBoot (`hostd/retroboot/pippin.py`) |
| --- | --- |
| **QEMU Machine** | `qemu-system-ppc -M pippin` (`pippin-runtime-1` and Red Book audio `pippin-cdda-1` features in `/usr/lib/retroboot/qemu/` `linux-ppc-r28`) |
| **Processor** | PowerPC 603 (66 MHz class) with `-rtc base=localtime`, Taos `TAOS_INT_VBL_BIT` (`1U << 21`) VBL interrupt (`PlanB` IRQ), GrandCentral PIC latching, and `mos6522` T1/T2 IRQ latching |
| **Video (`Taos`)** | `ntsc` (`640 × 480`, default), `pal` (`640 × 512`), or `vga` (`640 × 480`) |
| **Memory (`pippin.ram_mb`)** | `13 MB` recommended/default; configurable to `5`, `6`, `8`, `13`, or `16 MB` |
| **Boot Firmware** | User-supplied 4 MB (`4,194,304` B) **Kinka 1.3** boot ROM (`pippin.rom`) |
| **Optical Drive** | SCSI CD-ROM (`mesh-scsi.0`, ID `3`, `SONY CD-ROM CDU-8003A 1.9a` with Apple vendor quirks & Red Book CD-DA SCSI commands `READ_SUB_CHANNEL` / `PLAY_AUDIO_*` / `PAUSE_RESUME` / `STOP_PLAY_SCAN` driven by `.iso.cue` + `.iso.cdda`) |
| **Persistence Storage** | `flash.img` (`128 KiB` Save Flash, `pflash`), `nvram.img` (`8 KiB`, `mtd 0`), `pram.img` (`256 B`, `mtd 1`). *(Additional hard drives are intentionally disabled for Pippin.)* |
| **Supported Hosts** | **x86-64 PC**, **Intel Mac**, **Raspberry Pi 4 / 5 / 400 / CM4 / CM5**, and **Gemini PDA** *(not supported on 512 MB Pi Zero 2 W)* |

> [!NOTE]
> Pippin console state is stored in `/var/lib/retroboot/machines/<id>/` using `schema_version: 4` (`flash.img`, `nvram.img`, `pram.img`), keeping saved game progress safely in `RBDATA` across Software Updates and restarts.

---

## 6-Step Pippin Console Setup Wizard

On a fresh x86-64 PC or Raspberry Pi 4/5 install, RetroBoot **4.0.0** presents the unified onboarding flow (**Welcome** → **Time Zone** → **Set Up Mac or Pippin**). Choosing **Apple / Bandai Pippin**—or selecting **Download a Mac → Apple / Bandai Pippin (Set Up…)**, **Startup Disk → Set Up Mac or Pippin…**, or **Set Up Pippin… / Use at Startup** in Web **`#/storage` → Import from Catalog** anytime later after installing Mac OS (such as **Mac OS 9.2.2**)—launches the 6-step Pippin wizard (`hostd/retroboot/panel/pippin_oobe.py`) and lets you switch cleanly between Mac OS and Pippin without replacing your existing Mac disks:

<img src="../images/manual/oobe-pippin-wizard.png" width="560" alt="Apple / Bandai Pippin Setup Wizard rendered in RetroBoot Platinum">

```mermaid
flowchart LR
    S1["Step 1: Welcome and Copyright Notice"] --> S2["Step 2: Kinka 1.3 Boot ROM (4 MB)"]
    S2 --> S3["Step 3: Bluetooth and USB Controllers"]
    S3 --> S4["Step 4: Archive.org and USB Game Library"]
    S4 --> S5["Step 5: Console Mode, Video Out, and RAM"]
    S5 --> S6["Step 6: Verify, Extract ISO, and Launch"]
    S6 -->|"Chooser mode"| Chooser["Pippin Game Chooser (Controller UI)"]
    S6 -->|"Direct mode"| Game["Direct Boot into Active Disc"]
    Chooser -->|"Play Game"| Game
    Game -->|"Home or Select+Start or Ctrl+Alt+Del"| Overlay["In-Game Pippin Overlay"]
    Overlay -->|"Switch Game"| Chooser
```

### Step 1 — Welcome & Copyright Notice (`pippin-welcome`)

Because Apple / Bandai Pippin firmware and commercial CD titles are third-party copyrighted works, RetroBoot never bundles proprietary Pippin ROMs or games inside the OS image. You must review and check the mandatory **Copyright & Software License Notice** confirmation box before continuing.

### Step 2 — Kinka 1.3 Boot ROM (`pippin-rom`)

Pippin requires a 4 MB (`4,194,304` bytes) boot ROM stored in `/var/lib/retroboot/roms/pippin.rom`:

- **Download Kinka 1.3 ROM:** Fetches the verified 4 MB Kinka 1.3 ROM directly over HTTPS from the Internet Archive (`archive.org`, primary & mirror URLs) and verifies its SHA-256 digest (`4e13dbbc5d9cc3e2169e52257a876bc60788fba262b7462347b3e7340b527365`).
- **Copy from USB Disk…:** Scans attached USB drives for `.rom`, `.bin`, or `.fd` files matching known Pippin 4 MB ROMs (`Kinka 1.3`, `Kinka 1.0`, or `Kinka Dev`) or valid 4 MB images (`validate_pippin_rom_bytes`).
- You can also upload `pippin.rom` later from a paired browser on **Storage & Media** (`#/storage`).

### Step 3 — Bluetooth & USB Game Controllers (`pippin-controllers`)

Displays all currently connected USB and Bluetooth gamepads along with battery percentages and the **AppleJack** button mapping overview; **All AppleJack Buttons…** opens the full [AppleJack button chart](#applejack-button-chart). Click **Pair Bluetooth Controller…** to connect wireless controllers (Xbox, PlayStation DualShock/DualSense, Nintendo Switch Pro, 8BitDo) right inside setup. Generic USB pads with numbered buttons, such as the Logitech Dual Action, work too (see [Chapter 5](05-everyday-use-and-peripherals.md#supported-controllers)).

Pippin has no USB controller. RetroBoot maps input to AppleJack and can copy game discs from a USB drive. [Direct USB](08-files-usb-and-printing.md#direct-usb) is unavailable for this system.

### Step 4 — Archive.org & USB Game Library (`pippin-games`)

Browse and queue one or more Pippin titles from two sources:

- **Archive.org Pippin Catalog (`hostd/retroboot/pippin_catalog.py`):** Merges and deduplicates titles from the **Redump** (`bandai-pippin-redump`) and **non-Redump** (`non-redump_apple-bandai_pippin`) collections, preferring Redump releases, pinning featured titles (*Super Marathon*, *Pippin Navigator*, *@WORLD Basics*, *Macintosh on Pippin*, *Mr. Potato Head*, *Power Rangers*, *Tamagotchi*, *Tunin' Glue*, *TV Works*) at the top, and filtering live by **Search** text and **Region** (`All Regions`, `USA`, `Japan`, `Europe`, `Other`).
- **Add Disc from USB…:** Import `.iso`, `.bin`/`.cue`, `.zip`, `.img`, `.toast`, or `.cdr` disc images from an attached USB flash drive.

### Step 5 — Console Mode & Settings (`pippin-settings`)

Configure your new console:

- **Console name:** Friendly name shown in **Startup Disk** and **Web Storage** (defaults to `Apple Pippin`).
- **Startup Mode (`pippin.boot_mode`):**
  - **Show Pippin Game Chooser at startup (`chooser`, default):** Opens the controller-navigable Game Chooser whenever the console starts.
  - **Boot straight into a game (`direct`):** Boots directly into your chosen **Startup game** (`pippin.active_disc`) like a physical console with a disc inserted.
- **Video Output (`pippin.video_out`):** Choose **NTSC (`640 × 480`, USA / Japan)**, **PAL (`640 × 512`, Europe)**, or **VGA (`640 × 480`, Monitor)**.
- **Memory (`pippin.ram_mb`):** Defaults to **13 MB** (matching a retail Pippin with an 8 MB expansion card), or choose `5`, `6`, `8`, or `16 MB`.

### Step 6 — Streaming Verification, ISO Extraction & Launch

RetroBoot downloads selected Archive.org `.zip` archives with live speed/ETA progress, verifies Archive.org **SHA-1** digests when provided, and streams raw `2352`-byte `MODE1/2352` or `MODE2/2352` `.bin` tracks (guided by `.cue` sheets inside `.zip` or standalone `.bin`/`.cue`) directly into clean `2048`-byte `.iso` images stored in `/var/lib/retroboot/pippin/games/`. For **multi-track Red Book audio** titles (`pippin_catalog.py`), RetroBoot also preserves the companion `.iso.cdda` PCM audio track and `.iso.cue` track table so `scsi-cd` (`cue=<disc>.iso.cue` when `pippin-cdda-1` is present) plays genuine in-game soundtrack audio, and synchronizes `cuda-idle-irq-ms=50` and AppleJack `adb_input_activity` / SRQ / `0x01+0x46` `LISTEN R3` signaling with ClassicMac 5.5.0. Once finished, your Pippin console launches into the **Pippin Game Chooser** or straight into your selected game.

---

## Pippin Game Chooser vs. Direct Boot

<img src="../images/manual/pippin-game-chooser.png" width="560" alt="Controller-navigable Pippin Game Chooser rendered in RetroBoot Platinum">

In **Chooser** mode (`pippin.boot_mode = "chooser"`), RetroBoot opens the controller-navigable **Pippin Game Chooser** before launching QEMU:

- **Controller navigation (`presenter/src/gamepad.c`):** Whenever a RetroBoot panel or Game Chooser is visible, **D-Pad / Left Stick** moves through lists and controls, **A (South)** or **Start** activates the default button (**Play Game**, **Open**, **Done**), **Y (North)** presses the focused button, checkbox or pop-up menu, **B (East)** triggers **Back / Cancel**, and **LB / RB** (`Shift+Tab` / `Tab`) move between controls. On numbered-button pads these are **2** / **10**, **4**, **3** and **5** / **6**.
- **Quick actions:** Select a game in the list and click **Play Game** (or press **A** / **Return**, or double-click) to launch it, or click **Download More Games…** to open the Archive.org library, **Add from USB…**, **Bluetooth Controllers…**, **Pippin Settings…**, or **Shut Down**.
- **Direct Boot (`pippin.boot_mode = "direct"`):** Skips the Game Chooser at power-on and boots straight into the active disc (`pippin.active_disc`). Press **Home** / **Select+Start** / **Ctrl+Alt+Delete** anytime in-game and select **Switch Game…** to return to the Game Chooser.

---

## Game Controllers, AppleJack Mapping & Trackball Modes

RetroBoot's `rb-presenter` reads up to **8** simultaneous USB and Bluetooth `evdev` game controllers (`presenter/src/gamepad.c`) and pairs BlueZ LE/Classic controllers with `UserspaceHID=true` and `ClassicBondedOnly=false` (`image/rootfs/etc/bluetooth/input.conf`) plus `input`-group permissions (`72-retroboot-gamepad.rules`). Both standard gamepads and pads with numbered buttons (Logitech Dual Action and other DirectInput pads) are read; the controller lists show only the controllers RetroBoot reads.

On the Pippin, game controllers always use **AppleJack** unless `input.gamepad_mode` is **Off** (the **Arrow keys** / **WASD** choice applies to Mac OS only; **Controller Mapping…** and Web **Display & Input** show what the Pippin uses). Physical controller inputs translate directly to the Pippin **AppleJack** 18-bit ADB gamepad and trackball protocol:

### Default Physical Controller → AppleJack Mapping

| Physical Controller Input | Numbered pad (Dual Action) | AppleJack Input | 18-Bit Mask / Action |
| --- | --- | --- | --- |
| **D-Pad / Hat** | D-pad | **D-Pad** (Up, Down, Left, Right) | `RB_AJ_DPAD_*` |
| **A / Cross** (`south`) | **2** | **Red** (Bottom button) | `RB_AJ_RED` |
| **B / Circle** (`east`) | **3** | **Green** (Right button) | `RB_AJ_GREEN` |
| **X / Square** (`west`) | **1** | **Yellow** (Left button) | `RB_AJ_YELLOW` |
| **Y / Triangle** (`north`) | **4** | **Blue** (Top button) | `RB_AJ_BLUE` |
| **LT / L2** (`tl2`) | **7** | **Left Trigger** | `RB_AJ_LTRIGGER` |
| **RT / R2** (`tr2`) | **8** | **Right Trigger** | `RB_AJ_RTRIGGER` |
| **Select / View** (`select`) | **9** | **Square** (System Left) | `RB_AJ_SQUARE` |
| **LB / L1** (`tl`) | **5** | **Circle** (System Center) | `RB_AJ_CIRCLE` |
| **Start / Menu** (`start`) | **10** | **Triangle** (System Right) | `RB_AJ_TRIANGLE` |
| **Home / Guide** or **Select + Start** | **13**, or **9 + 10** | **Open In-Game Pippin Overlay** | Triggers RetroBoot recovery panel chord |

### AppleJack Button Chart

RetroBoot can show which control presses each AppleJack button, on your controller and on the keyboard, following your own button mapping, analog stick mode and keyboard setting:

- **On the RetroBoot screen:** press **Home** or **Select + Start** in a game (or **Control-Alt-Delete**), open **Controller Mapping…**, and choose **All AppleJack Buttons…** (with a controller: **RB** to reach the button, then **Y**). The Pippin setup's controller step has the same button. The **AppleJack Buttons** window lists every AppleJack button (D-Pad, Red, Yellow, Green, Blue, both triggers, Square, Circle, Triangle), the trackball and the RetroBoot menu, with three columns: **AppleJack**, **Game controller** and **Keyboard**. With a numbered-button pad connected, the controller column also gives the button numbers.
- **In a paired browser:** **Display & Input → AppleJack Pippin Controller** shows the same chart above **Configure Button Mapping…**.

<img src="../images/manual/pippin-applejack-buttons.png" width="560" alt="AppleJack Buttons window listing each AppleJack button with its game controller button and keyboard key, with a Logitech Dual Action connected">

If you change a button under **Configure Button Mapping…**, both charts show the new assignment; buttons mapped to nothing show **Not mapped**. With **Play with keyboard** off, the keyboard column is empty.

> [!TIP]
> **Custom button remapping:** Open **Display & Input → AppleJack Pippin Controller → Configure Button Mapping…** (`#/display`) in a paired browser to remap any of the 17 physical `evdev` inputs to any AppleJack target (`input.pippin_gamepad_map`).

### Analog Stick Trackball Modes (`input.pippin_stick_mode`)

Real AppleJack controllers feature a built-in trackball alongside the D-Pad. RetroBoot maps analog thumbsticks using a 15% deadzone (`0.15`) and quadratic curve (`input.pippin_stick_mode`, applies live):

| Mode | Behavior |
| --- | --- |
| **`bothTrackball`** *(default)* | Both left and right analog sticks steer the AppleJack trackball cursor |
| **`leftTrackball`** | Left stick steers the trackball |
| **`rightTrackball`** | Right stick steers the trackball |
| **`leftDpadRightTrackball`** | Left stick acts as the AppleJack D-Pad (with hysteresis); right stick steers the trackball |
| **`disabled`** | Analog sticks do not drive the trackball |

### Keyboard Controller Mode (`input.pippin_keyboard_mode`)

Enabled by default (`true`), allowing you to play Pippin titles even without a physical gamepad:

| PC Keyboard Key | AppleJack Input |
| --- | --- |
| **Arrow keys** (`↑ ↓ ← →`) | **D-Pad** |
| **`Z` / `X` / `C` / `V`** | **Red** / **Yellow** / **Green** / **Blue** |
| **`Q` / `E`** | **Left Trigger** / **Right Trigger** |
| **`1` / `2` / `3`** | **Square** / **Circle** / **Triangle** |

---

## In-Game Overlay (`Home`, `Select+Start`, or `Ctrl+Alt+Delete`)

Pressing the **Home / Guide** button, **Select + Start** together on any controller, or **Ctrl+Alt+Delete** on a keyboard pauses or overlays the Pippin display with the tailored **Apple Pippin** control panel (`hostd/retroboot/panel/controller.py`):

- **Switch Game…** — Opens the **Pippin Game Chooser** to pick or launch another disc.
- **Controller Mapping…** — Turn controllers on (**AppleJack (Pippin)**) or **Off** for the Pippin (the Mac OS choice of Arrow keys or WASD, shown below, is kept), choose analog stick trackball mode, toggle keyboard controller keys, and open the **AppleJack Buttons** chart.
- **Bluetooth Controllers…** — Scan, pair, or inspect battery levels on wireless controllers.
- **Pippin Settings…** — Adjust `pippin.video_out` (`NTSC` / `PAL` / `VGA`), `pippin.ram_mb`, `pippin.boot_mode`, and analog stick behavior.
- **Startup Disk**, **Display & Sound**, **Network & Web Access**, **Software Update**, **Date & Time**, **Diagnostics**, **Restart Pippin**, **Force Reboot…**, **Shut Down…**, and **Return to Pippin**.

---

## Managing Pippin from the Web UI (`#/storage`, `#/machine`, `#/display`, `#/devices`)

Every Pippin setting and library tool is available from a paired phone or desktop browser:

- **Storage & Media (`#/storage`):** Dedicated **Apple Pippin Console & Games** card showing Pippin emulator status, Kinka 1.3 ROM status (download over HTTPS or upload `.rom`), **Create Pippin Console** one-click provisioning, **Upload Disc (`.iso`/`.bin`/`.cue`/`.zip`)**, **Installed Games** with **Play** and **Remove** buttons, and the searchable, region-filtered **Archive.org Pippin Game Library** (`GET /api/v1/pippin/games`).
- **Machine & Startup (`#/machine`):** Shows `Apple Pippin`, `PowerPC 603`, `pippin.ram_mb`, `pippin.video_out`, and `pippin.boot_mode`, with quick links to manage games and AppleJack controls.
- **Display & Input (`#/display`):** Displays `Pippin Taos Video` (`NTSC`/`PAL`/`VGA`) and the **AppleJack Pippin Controller** window with the AppleJack button chart and **Configure Button Mapping…** for full per-button customization.
- **Devices & Controllers (`#/devices`):** Lists all connected USB and Bluetooth game controllers alongside Bluetooth pairing and paired browser sessions.

---

When watching a Pippin game in **Screen**, turn on **Sound** in the browser. A quiet game menu can leave the stream silent until the game resumes. Use **Test Sound** in the panel to check the local output separately.

## Troubleshooting Pippin Controls

- **The controller isn't listed under Controller Mapping:** RetroBoot isn't reading it; see [If a controller doesn't respond](05-everyday-use-and-peripherals.md#if-a-controller-doesnt-respond).
- **The trackball and triggers work but the D-pad or colour buttons don't:** make sure **Controller Mapping…** shows **AppleJack (Pippin)**, and that the game is a Pippin title that uses the AppleJack (Mac games on Pippin discs may only use the mouse and keyboard).
- **A button does something unexpected:** open **All AppleJack Buttons…** to see the current assignment, and change it under **Display & Input → Configure Button Mapping…** in a paired browser.

---

[← Previous](12-settings-reference.md) · [Table of Contents](README.md) · [Next →](14-windows-311-95-98.md)
