[← Previous](05-everyday-use-and-peripherals.md) · [Table of Contents](README.md) · [Next →](07-networking-airport-and-web-helper.md)

# Chapter 6: Display Scaling & 3D Graphics

Classic Mac OS was drawn pixel-by-pixel for crisp 72-dpi displays. RetroBoot preserves that razor-sharp look on modern high-DPI monitors, laptops, and Raspberry Pi screens by aligning the bootloader checkerboard, the local Platinum panel, and Mac OS itself onto a single shared integer pixel grid. This chapter explains integer pixel scaling, hardware cursor compositing, the anchored checkerboard, per-Mac screen sizes and physical display modes, **G4 ATI Radeon (`ATY,Rage6p`)** and **Power Mac G5 ATI Radeon 9800 / 7000 (`OpenGL 3.3 Core`)** acceleration, **Standard VGA live resize**, **Raspberry Pi DSI/DPI displays**, and **screen rotation, mirroring and extended desktops**.

---

## Display Composition, Hardware Cursors & 3D EGL Pipelines

The Quadra 800 sends small screen changes such as cursor movement as a region of the shared frame (`QFB` dirty-page race fixed in `4.0.0`). Relative mouse movement wakes the active refresh rate immediately when the display has been idle, the local Platinum panels repaint only changed regions as you move the pointer, and when a guest provides a hardware cursor plane, `rb-presenter` composites it directly (`rb_cursor_compose` / `hw_cursor_rect`) without re-uploading the full framebuffer.

```mermaid
flowchart LR
    HOST["Display & Input Settings (Pixel Size, Mac Screen, Scaling, Rotation, Graphics)"]
    DISP["hostd Display & Graphics Policy (display.py + graphics.py + g5_graphics.py)"]
    STD["Standard VGA (qemu_vga.ndrv or G5 VGA.host-resize=on)"]
    ATI["G4 ATI Radeon R100 (Host Surfaceless EGL / GLES 3)"]
    G5["G5 ATI Radeon 9800 / 7000 (Host EGL OpenGL 3.3 Core + 128 KB FCode ROM)"]
    RBD["RetroBoot Display Startup (restores the firmware resolution after ATI initializes)"]
    PRES["rb-presenter (Hardware Cursor, 1x-4x Integer Scale or Sharp-Bilinear Fit)"]
    OUT["Physical Display (DRM/KMS Scanout + Primary, Mirrored or Extended Outputs)"]

    HOST --> DISP
    DISP --> STD
    DISP --> ATI
    DISP --> G5
    ATI --> RBD
    G5 --> PRES
    STD --> PRES
    RBD --> PRES
    PRES --> OUT
```

---

## Integer Pixel Scaling vs. Smooth `Fill the screen`

Use **Sharp** for pixel art. RetroBoot repeats whole pixels and reuses rows when scaling up. **Fill the screen** uses the same viewport for drawing and pointer input. The Windows display readout follows the frame Windows sends, so a game can show 640×480 while the desktop is set to 1024×768. The physical monitor can stay in its current mode.

On x86 PCs running Windows, RetroBoot checks the guest screen every 4 ms while you move the pointer, click or type. It returns to the usual 16 ms interval when you scroll or after 120 ms without input. An idle desktop can refresh less often. The monitor keeps its selected refresh rate.

On a 4K monitor, **Automatic** gives Windows 95 or 98 a 960 × 540 desktop at **4×**. Choose **2×** for 1920 × 1080. A [new Windows installation prepared for that display](14-windows-311-95-98.md#radeon-7000-pci) can also use **1×** for 3840 × 2160. The same setting on a portrait 4K display gives 2160 × 3840 if the driver has that size.

Other Windows 95 and 98 disks keep their desktop limits of **2560 × 1600** in landscape and **1600 × 2560** in portrait. A saved 1× request above those limits falls back to a supported pixel size. Changing pixel size leaves the monitor resolution unchanged.

On Windows 3.11 disks with the RetroBoot driver, select **Match display** or a fixed desktop size and restart Windows. With **Match display**, **Pixel Size** sets the desktop resolution at startup. Restart Windows after changing it. With a fixed size, Pixel Size changes how the desktop is drawn while Windows runs. On existing Cirrus disks use Windows Setup. All current Windows 95 and 98 catalog editions support live desktop resizing. For older images without the display helper, use Windows Display Properties. See [Windows display and games](14-windows-311-95-98.md).

**Windows Radeon.** Connect the display you plan to use before installing Windows 95 or 98 SE. A new installation can add desktop sizes for that display and its available pixel scales. See [Radeon 7000 PCI](14-windows-311-95-98.md#radeon-7000-pci) for the supported downloads and limits.

On laptops with a supported backlight, open **Display & Input → Current Display** in a paired browser. **Built-in display brightness** affects only the built-in screen. Some panels round the percentage to the nearest available level.

Open **Ctrl+Alt+Delete → Display & Sound → Monitor** (or **Display & Input** in the Web UI) to configure how Mac pixels map onto your physical display (`hostd/retroboot/display.py`, `presenter/src/scale.c`):

<table>
  <tr>
    <td align="center">
      <img src="../images/manual/panel-display-sound.png" width="390" alt="Local Display & Sound Monitor page showing Pixel Size, Scaling, Resolution, and 3D acceleration">
    </td>
    <td align="center">
      <img src="../images/manual/web-display.png" width="390" alt="Web UI Display & Input page showing Pixel Size, the main connector, mirroring and extended screen settings">
    </td>
  </tr>
</table>

**Apply** saves the window's changes and keeps **Display & Sound** open on the same page with a short **Changes applied.** note, so you can try one setting after another (a new display mode still asks **Keep** / **Revert** first and then returns here). **Apply and Restart** applies restart-class changes and restarts Mac OS. The left button reads **Close** when nothing is waiting to be applied (it is then the default button, so **Return** closes the window) and **Cancel** while the window holds changes that **Apply** has not saved; **Cancel** drops them. **Escape** works as either. The **Main Volume** slider and **Mute** still apply at once.

### `Scaling`: `Sharp (whole pixels)` vs. `Fill the screen (smooth)`

- **`Sharp (whole pixels)` (`integer`, default):** Every Mac pixel is drawn as an exact `s × s` square of physical display pixels using nearest-neighbor scaling, centered on a grid-aligned origin. Nothing blurs or shimmers.
- **`Fill the screen (smooth)` (`fit`):** Preserves Mac OS's aspect ratio while stretching to fill the display edge-to-edge using **sharp bilinear** filtering (an exact integer prescale `k = floor(factor)` followed by a single-pass bilinear filter), useful when you choose a fixed 4:3 Mac screen such as `1024 × 768` on a widescreen monitor and prefer no black borders.

### `Pixel size` (`1×`–`4×` and `Automatic`)

RetroBoot offers integer pixel sizes from **`1×`** up to **`4×`**. A numeric scale `s` is offered whenever dividing your display gives a Mac OS screen of at least **`640 × 480`** (up to `3840 × 2160` landscape, or `512 × 640` to `2160 × 3840` portrait), with width rounded down to a multiple of 8 pixels (`floor(W / s / 8) * 8 × floor(H / s)`). In other words, `s` needs a display of at least `640·s × 480·s`: `2×` needs `1280 × 960`, `3×` needs `1920 × 1440` and `4×` needs `2560 × 1920`.

Sizes your display can't use are dimmed, and both the local panel (a note under **Pixel Size**) and the Web UI (the option's label and the setting's help) say why, for example *"2× needs a display of at least 1280 × 960; this display is 1024 × 768."*

**68k Macs (Quadra 800: System 7.5.5, Mac OS 8.1):** the smallest Mac screen is **`512 × 384`**, the size of Apple's Macintosh 12" RGB Display (as on the LC and Color Classic). For a 68k startup Mac the pixel sizes are judged against `512 × 384` instead of `640 × 480`, so a `1024 × 768` display offers **`2×` (`512 × 384`)** and `3×` needs `1536 × 1152`. The checkerboard and the RetroBoot panel keep their own `640 × 480`-or-larger grid (the panel's windows need it); only Mac OS's pixels are doubled. PowerPC Macs, Mac OS X and the Pippin keep `640 × 480`: if you switch the startup Mac to one of them, a stored `2×` that its display can't use falls back to the nearest size it can (`1×` on `1024 × 768`).

For classic Mac OS, **Automatic** starts with the largest whole factor that keeps the Mac screen at least **720 × 540**. With **Best for this display** and a Radeon that supports custom timings, it prefers a factor of 2× or higher that fills both axes exactly. On a 2496 × 1664 panel, this gives **1248 × 832 at 2×**. Choosing **3×** manually gives 832 × 554, leaving two physical rows unused.

| Physical Display | `Automatic` Scale | Resulting Mac Screen (`Best for this display`) | Math Check (`long / s >= 720` and `short / s >= 540`) |
| --- | --- | --- | --- |
| **`1280 × 800`** | **`1×`** | `1280 × 800` | `800 / 2 = 400 < 540`, so `1×` is used |
| **`1920 × 1080`** (1080p) | **`2×`** | `960 × 540` | `1920 / 2 = 960`, `1080 / 2 = 540` (`3×` → `360 < 540`) |
| **`2160 × 1440`** (N5105) | **`2×`** | `1080 × 720` | `2160 / 2 = 1080`, `1440 / 2 = 720` (`3×` → `480 < 540`) |
| **`2560 × 1440`** (1440p) | **`2×`** | `1280 × 720` | `2560 / 2 = 1280`, `1440 / 2 = 720` (`3×` → `480 < 540`) |
| **`2560 × 1600`** | **`2×`** | `1280 × 800` | `2560 / 2 = 1280`, `1600 / 2 = 800` (`3×` → `533 < 540`) |
| **`3840 × 2160`** (4K) | **`4×`** | `960 × 540` | `3840 / 4 = 960`, `2160 / 4 = 540` (`5×` → `432 < 540`) |

### Mac OS X startup resolution

Open **Display & Sound → Monitor**. Leave **Pixel Size** on **Automatic** and choose **Best for this display** under **Resolution**. RetroBoot requests 1× on common displays up to 1920 × 1200. It uses the resolution currently running on the main output, even through a KVM or when another screen mirrors it. RetroBoot’s own controls can still use 2×.

<img src="../images/manual/panel-display-osx.png" width="571" alt="Monitor panel with Automatic selected and a 1920 × 1080 startup request for OS X">

| Main display | OS X startup request | Sharp scaling if accepted |
| --- | --- | --- |
| 1280 × 800 | 1280 × 800 | 1× |
| 1366 × 768 | 1360 × 768 | 1× with a narrow margin on each side |
| 1920 × 1080 | 1920 × 1080 | 1× |
| 1920 × 1200 | 1920 × 1200 | 1× |
| 2560 × 1440 | 1280 × 720 | 2× |
| 3840 × 2160 | 1920 × 1080 | 2× |

For other timings, RetroBoot chooses a common size that fits. **Sharp** centers the image with margins when necessary. With no usable display timing, the startup request is 1024 × 768. RetroBoot recalculates it when a display appears or the main display changes. Some drivers need a Mac OS X restart to use the new timing.

**System Preferences → Displays** sets the desktop size inside OS X. A driver or saved choice can change the size before Finder appears. For example, Jaguar may use 1024 × 768 on a larger display. Select a larger size there if offered. The same graphics card can offer different sizes on different monitors. RetroBoot leaves saved choices on the disk. A numeric **Pixel Size** or fixed **Startup screen size** overrides automatic sizing.

---

## Anchored DPI-Aware Checkerboard & Seamless Handoff

From the moment the bootloader hands off to the kernel, RetroBoot draws a classic **50% black-and-white dithered checkerboard** (`presenter/src/startup.c`):

- **Exact Alignment:** The checkerboard's origin is anchored to the top-left corner of Mac OS's active screen area (starting with a black square, matching Classic Mac OS's desktop gray pattern). Because GRUB (`rb-bootdisplay` via `retroboot.pixel_scale=`), the early splash, and `rb-presenter` use the exact same geometry rules, nothing jumps or shifts during boot.
- **DPI-Aware Square Size (`rb_checker_multiple`):** On very dense, small screens, single-pixel dither squares blur into flat gray. When DRM/EDID (or RetroBoot's panel quirk table) reports physical dimensions, RetroBoot chooses an integer square multiple (`1`–`8`) targeting **72–110 squares per inch**—for example, `3 × 3`-pixel squares on the GPD MicroPC's 6-inch `1280 × 720` screen.
- **Seamless Handoff:** The Happy Mac progress indicator sits over the checkerboard at the exact coordinates Mac OS will draw its own Happy Mac. As soon as Mac OS paints its startup screen, the progress bar fades into the smiling face in 0.25 seconds.

---

For [drawing tablet pressure](05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9), a pad covers the Mac picture even when it has black borders. On a pen display, check **Touchscreen orientation** if the pen moves along the wrong axis.

For a slow trackpad or pointing stick, open **Keyboard & Mouse**, move the **Pointer speed** slider and try the pointer in the panel. Choose **Apply** to keep that speed in both the panel and guest. **Mouse DPI** is for a separate mouse.

## Per-Mac Screen Size, Physical Modes & 15-Second Auto-Revert

- **Mac screen (`display.guest_size`, applies live):**
  - **`Best for this display` (`auto`):** Gives classic Mac OS your display divided by the active pixel size (`960 × 540` at `2×` on 1080p, `1280 × 720` at `2×` on 1440p, etc.), using `qemu_vga.ndrv` (or `RetroBoot Display` with ATI Radeon) so Mac OS boots directly to that resolution.
  - **Fixed sizes (`640×480`, `800×600`, `1024×768`, `1152×870`, `1280×1024`; `512×384` for 68k Macs only):** Centered on the screen. `512 × 384` is offered only while a 68k Mac is the startup Mac; any other Mac with it stored uses `640 × 480`, and the panel and Web UI say so. With **Sharp** scaling, RetroBoot draws at your chosen pixel size if it fits, or the largest integer factor that fits (for example, `1024 × 768` on a `1920 × 1080` display drops from `2×` to `1×` with black margins); if a fixed size exceeds the physical display, it smoothly downscales to fit.
  - **In-guest mode changes:** Resolutions chosen inside Mac OS's **Monitors** control panel or by full-screen games (such as *Zoombinis* or *Quake III* switching to `640 × 480`) are preserved and scaled live without fighting the game.
- **Physical Display Resolution (`display.host_mode`):**
  - **`Automatic` (default):** Keeps the firmware's current video mode so the monitor never blanks or switches modes during startup.
  - **Explicit mode (`WxH@R Hz`):** Switches your monitor or TV to any hardware mode it advertises. To protect against out-of-range modes, RetroBoot displays a **15-second confirmation prompt** (**Keep** / **Revert**, with **Revert** as the default). If you do not confirm within 15 seconds—or if you triggered the change from the Web UI without confirming—RetroBoot automatically restores the previous display mode.

---

### Quake on Mac OS 9.2.2 Mega Deluxe v7

If **Monitor Resolution** changes but **Game Resolution** returns to 640×480, quit Quake. In the Finder, open **Macintosh HD → Games → Quake**, select the Quake application and choose **File → Get Info → Memory**. Set **Preferred Size** to the **Suggested Size** shown there. Relaunch Quake and set both resolutions.

On the ThinkPad X1 Carbon, increasing Preferred Size from 9,565 K to the suggested 15,565 K allowed Quake 1.08.2 to draw at 1024×768. The desktop returned to 960×540 on exit. The values can vary by machine.

## Power Mac G5 Graphics: ATI Radeon 9800, Radeon 7000 & Standard VGA Live Resize (`4.0.0` / `5.1.0`)

The G5 uses the same keyboard and pointer with each graphics card. If Finder appears but ignores clicks, check keyboard input with **Command-N** before changing the graphics card. On portrait displays, Mac OS X may choose a landscape resolution. Use **System Preferences → Displays** to check the active mode.

Power Mac G5 emulation in RetroBoot builds on **Howard Spoelstra (`@cat7` / `Cat_7`)**'s [`cat7/qemu`](https://github.com/cat7/qemu/tree/G5-openbios) and [`cat7/openbios`](https://github.com/cat7/openbios/tree/G5-openbios) `G5-openbios` branches (with thanks to him for bringing `PowerMac7,3` and `ati-radeon9800` emulation to QEMU and OpenBIOS), paired with RetroBoot `5.1.0`'s hardware-accelerated Linux DRM/EGL Desktop OpenGL 3.3 Core (`libopengl0` / `libOpenGL.so.0`, 16bpp color-buffer GL offload, EDID 1.3 digital flat-panel mode preservation including `1280×800`) and Radeon 7000 EGL/GLES 3.0 backends (`emulator/g5/retroboot-g5-ati-{r350,rv100}-egl.patch`, `retroboot-g5-ati-r350-perf.patch`). When running **Mac OS X 10.4.11 Tiger** (or a custom G5-compatible OS X disk) on an `x86_64` PC as a **Power Mac G5 (`PowerMac7,3`)**, RetroBoot exposes three dedicated display choices (`display.g5_graphics` in `hostd/retroboot/g5.py`):

| G5 Graphics Option (`display.g5_graphics`) | Emulated Hardware & ROM | Acceleration / Resize Behavior |
| --- | --- | --- |
| **`ATI Radeon 9800 (3D acceleration)`** (`ati-radeon9800`, recommended) | Emulated Radeon 9800 (`ati-radeon9800`) with verified 128 KB Mac FCode ROM (`ati-radeon-9800.rom`) | Uses **Linux EGL Desktop OpenGL 3.3 Core** (`libOpenGL.so.0` -> `libGL.so.1` fallback, `g5_graphics.py`: `EGL_EXT_platform_device`, `EGL_OPENGL_API` `0x30A2`, rejecting Mesa software rasterizers), EDID 1.3 digital flat-panel modes (cold-boot native resolution & `1280×800`), 16bpp/32bpp GL offload, `RB3D_BLENDCNTL` discard-unchanged gating on active blending (`blend != 0`), and DXT1 1-bit transparent alpha preservation (`linux-ppc64-g5-r4`, informed by `dadanobel/ptolemy`). Choose `display.g5_gl_mode`: **`on`** (Full GL, default), **`fast`**, or **`off`** (Software fallback). |
| **`ATI Radeon 7000`** (`ati-radeon7000`) | Emulated Radeon 7000 (`ati-vga,model=rv100,agp=on`) with verified 128 KB Mac FCode ROM (`ati-radeon-7000.rom`) | Uses **Linux EGL/GLES 3.0** (`gl=on` when `display.g5_gl_mode` is `on`/`fast` and supported by the G5 emulator package, otherwise `gl=off`) with EDID 1.3 `1280×800` mode support and the >1,024 texture eviction fix. |
| **`Standard VGA`** (`standard`) | Built-in QEMU Standard VGA (`-vga std`, `VGA.host-resize=on`, `VGA.vgamem_mb=64`) | Requires no external ROM; supports **live host-resize** (`VGA.host-resize=on`) and is used automatically for CD boot (`boot_cd`) or if a Radeon ROM is not yet installed. |

The Radeon 9800 in `linux-ppc64-g5-r6` skips unchanged rows above and below the updated area. A display mode, surface or color table change still refreshes the entire picture. Hardware acceleration handles supported drawing commands. Movie decoding and some drawing operations still use the CPU.

### Guided Radeon ROM Download & USB Import Workflow (`roms.py`)

Because ATI Radeon 9800 and 7000 Mac FCode ROMs (128 KB) are copyrighted Apple/ATI firmware, RetroBoot never bundles them inside the OS image. Whenever you pick `ati-radeon9800` or `ati-radeon7000` in **RetroBoot Setup**, **Startup Disk → Options…**, **Display & Sound**, or Web **`#/machine` / `#/display` / `#/storage`**:

<img src="../images/manual/oobe-g5-tiger.png" width="540" alt="Power Mac G5 hardware and ATI Radeon 9800 selector with host OpenGL 3.3 Core readiness and ROM prompt">

1. Review the **Copyright & Software License Notice** and check the confirmation box.
2. Click **Download ROM** to fetch the verified 128 KB FCode ROM over HTTPS (`mcchord.net`, verified by SHA-256) into `/var/lib/retroboot/roms/`, **or** click **Copy from USB Disk…** / **Upload ROM File…** to import your own `.rom` / `.bin` / `.fd` file (checked for PCI `0x55AA` / `PCIR` vendor `0x1002` or known SHA-256).
3. If you prefer not to use an external ROM right away, select **Use Standard VGA** anytime—RetroBoot falls back cleanly with zero errors.

---

## Windows Radeon 7000 PC video BIOS

On x86-64 PCs running RetroBoot 7.7.4 or later, new Windows 95 and 98 SE downloads include the ATI driver and use **Radeon 7000 PCI** for the desktop, DirectDraw, Direct3D and system OpenGL. Leave **Graphics card** on **Automatic** for Glide games. Existing Windows disks retain their graphics configuration.

If the Radeon pointer appears as a [striped square](11-updates-recovery-and-troubleshooting.md#the-windows-pointer-looks-like-a-striped-square), use **Software Update** to install RetroBoot 7.7.4 or later. Keep your current Windows disk and video BIOS.

The built-in PC catalog offers the video BIOS after you accept the software notice. For a custom catalog or USB import, install the BIOS first. Installing firmware alone cannot add the driver to an existing disk.

The [Radeon editions](14-windows-311-95-98.md#radeon-7000-pci) support 104 desktop sizes. A new Radeon installation can use all 1366 columns of a 1366 × 768 display at **1×**. Standard VGA uses 1360 columns, as do installations made before 7.7.1. For 1440 × 2560 or 1600 × 2560, choose **1×** for a full portrait desktop. For OpenGL at 3840 × 2160 or 2160 × 3840, install Windows 95 or 98 SE with the 4K monitor connected. Individual games can offer fewer sizes. For Quake III, use landscape or install the [Local Play helper](14-windows-311-95-98.md#local-play-on-narrow-screens) for portrait play.

On the tested ThinkPad X1 Carbon with Intel UHD 620 graphics, the Windows Radeon profile raises the GPU minimum from 300 to 900 MHz on AC power when the GPU supports it. This can reduce pauses at high resolutions and increase fan noise. RetroBoot restores the previous minimum on battery power or when Windows exits. It leaves custom minimum settings alone.

On Windows 98 SE Base v5, Deluxe v10 and Mega Deluxe v6, the emulator normally queues delayed timer interrupts when the Radeon desktop and hardware virtualization are both active. This helps the game clock keep up during rendering. On Intel Alder Lake-N processors such as the N100, RetroBoot 7.7.3 and later use the standard KVM timer instead. **Compatibility** mode keeps its usual timer behavior.

If a game runs at **2160 × 1350** on a **1920 × 1080** monitor, RetroBoot can scale it to **1728 × 1080** while preserving the aspect ratio. The Windows resolution and game settings stay the same.

To install the PC BIOS manually, open Web Management.

1. Open **Storage & Media** and scroll to **Mac & Hardware ROMs**.
2. In **Windows PC (95 and 98 SE)**, choose **Get ROM…** next to **ATI Radeon 7000 PCI for Windows (36 KB)**. The 128 KB Power Mac G5 ROM contains Mac firmware.
3. Read the copyright notice. If you have the right to use the ROM, check the box and choose **Download ROM**. RetroBoot checks the download from mcchord.net against its expected size and SHA-256. To supply your own compatible x86 video BIOS, choose **Upload ROM File…**.
4. Check for **Installed**. Adding firmware leaves the selected video adapter and Windows driver unchanged.

<img src="../images/manual/web-radeon-pc.png" width="760" alt="Radeon 7000 PC copyright notice with Download ROM disabled until confirmation">

## 3D Acceleration on Power Mac G4 (Emulated ATI Radeon R100 / `ATY,Rage6p`)

On the first start of a new Mac OS 9 download, RetroBoot selects **ATI Radeon** when the emulator, the computer’s graphics hardware and the disk’s ATI drivers support it. Otherwise it selects **Standard VGA**. A software update keeps your existing choice. Starting from a CD always uses Standard VGA for that session.

To switch back to Standard, clear **3D acceleration (ATI Radeon)** in **Display & Sound → Monitor** or choose **Standard** in the browser under **Display & Input → Graphics card**. Restart Mac OS for the change to take effect.

Checking **3D acceleration (ATI Radeon)** in **Display & Sound** (or selecting it under **Graphics card** in the Web UI or per-Mac **Options…**) replaces QEMU's standard VGA card with an emulated **ATI Radeon R100** (`ati-vga,model=r100,vgamem_mb=32`, reported in Apple System Profiler as **`ATI,Rage6p`**, vendor ID `1002`, `32 MB` VRAM). Changes take effect when Mac OS restarts. RetroBoot **7.1.0** (`linux-ppc-r28` & `canonical-c18`) incorporates **ClassicMac 5.5.0** and `@jm2` upstream ATI R100 and PPC FPU improvements (PRs `#27`, `#28`, `#29`) alongside an **ARM64 NEON AltiVec/FPU fast path** inspired by `dadanobel/ptolemy` (`5072/5072` IEEE-754 hash parity on both x86-64 and ARM64):

- **>1,024 Texture Cache Eviction Fix:** Evicts stale entries cleanly beyond 1,024 active Radeon R100 textures instead of blacking out complex 3D scenes in Mac OS 9 and Mac OS X.
- **Texture Alpha & Readback Performance:** Enables texture alpha compositing (`ati-vga.x-tex-alpha` on) and trims GPU stalls with lazy readbacks, fence retirement tracking, scoped 2D sync ranges, wait-until-idle batching, and GL presentation optimizations.
- **Faster PowerPC FPU & ARM64 NEON SIMD:** Accelerates hot FMA paths (`ff-fma-hot`, `ff-lazy-exact`) with `FMA3`/`AVX` on x86-64 and single-rounding `vfmaq_f32` / `vqtbl2q_u8` NEON intrinsics on ARM64 Raspberry Pi / Gemini hardware.

### Mac OS 9 rendered textures

Some games draw a scene into an offscreen surface and use it as a texture in a later draw. RetroBoot 7.2.0 keeps the latest pixels available to the Radeon. It copies compatible surfaces on the GPU and reads back overlapping pixels when conversion is needed. This fixes black or outdated textures without a driver change. It does not change the Mac OS X or Windows graphics cards.

With **Standard** graphics, supported direct framebuffer disks check for changes every 200 ms after one second without drawing or input. Pointer movement, clicks and keys immediately restore the active rate. A change that originates inside the Mac, such as the first frame of an animation, can take up to one idle interval to appear.

### Mac OS 9 vs. Mac OS X Support

- **Mac OS 9 (RAVE and OpenGL)** uses the ATI drivers installed in the guest. Firmware draws the Happy Mac at the selected resolution. The driver may switch briefly to 640 × 480 as it loads. RetroBoot keeps the last full-size frame visible for up to 12 seconds while **RetroBoot Display Startup** restores the selected size. A click or key press reveals the live screen. Disks without the startup extension may switch later at the Finder or stay at 640 × 480.
  - *Missing ATI software on older disks:* Clean `os922-full-v5` and later curated editions already include ATI's software. On older OS 9 disks (such as 9.2.1), add your Mac OS 9.2.1 CD image in **Storage & Media** and click **Install ATI Software…** on Web **Display & Input**.
- **G4 with Jaguar 10.2.8** uses **Standard VGA**. Jaguar has no qualified ATI profile.
- **G4 with Panther 10.3.9 (`7W98`) or Tiger 10.4.11 (`8S165`)** can use **ATI Radeon** for Quartz Extreme and OpenGL on a compatible x86-64 PC. Select ATI Radeon for a Period disk. Tiger Deluxe selects it automatically when available. On these builds, the Radeon can share depth data between drawing surfaces. This lets Panther draw the pieces as well as the board in Chess. The Radeon also handles Panther’s video byte order so a paused QuickTime frame keeps its colors.
  - To check Panther Chess, choose **Game → Game Log** and start a regular game as White against the computer. Drag the top of the pawn in front of the king forward two squares. Check for **e2–e4** and the computer’s reply in the log. If the piece stays in place, start the drag higher on the pawn.
  - Check the active desktop size in **System Preferences → Displays** inside Mac OS X. A saved size can differ from the startup screen. With **Best for this display**, RetroBoot avoids small nonstandard timings such as 960 × 540.
  - Choose **Standard VGA** to compare a drawing problem with software rendering. OpenGL applications may still draw correctly with Quartz Extreme off. The G5 has [separate graphics options](#power-mac-g5-graphics-ati-radeon-9800-radeon-7000--standard-vga-live-resize-400--510).
- **68k Macs:** Quadra 800 (`System 7.5.5` / `8.1`) guests use their built-in 68k framebuffer only; ATI Radeon is not offered.
- **Windows 95 and 98 SE** have a [Graphics card menu](14-windows-311-95-98.md#choosing-a-windows-graphics-card) in **Startup Disk → Options…** or **Storage & Media → Options…**. Choose Radeon, Voodoo2, VGA only or **Automatic**. **Windows 3.11** uses Cirrus or standard VGA, depending on the installed driver.

With host OpenGL active, the GPU draws the 3D scene. The CPU still runs Windows, the game and the 3dfx driver. RetroBoot groups triangles with matching graphics settings and sends the finished picture to the display after a buffer swap. On x86-64 PCs it also reuses shader programs for frequently used 3dfx settings. These changes work with existing Windows disks.

### Checking Mac OS X desktop response

Check the active resolution in **System Preferences → Displays**. In Tiger, open **System Profiler → Graphics/Displays** to check the graphics card and **Quartz Extreme** status. A Mac can start at a different resolution from the one you requested.

Once the Mac OS X menu bar appears, RetroBoot can sample the desktop more often during a window drag and use newer pixels for the next refresh. This happens automatically with Standard and ATI graphics on a single, unrotated 50–75 Hz display with page flipping. To check local response, drag the same Finder window on the connected display with **Remote Screen** closed. A browser adds its own capture, network and display delays.

### Host GPU Requirement (`EGL` / `GLES 3`), VirtualBox `VMSVGA` / `SVGA3D` & Diagnostics

At startup, `hostd` probes the host GPU as the unprivileged `rbguest` user (`graphics.probe_host_gl()`, `g5_graphics.probe_host_gl()`, `osx_graphics.probe_host_gl()`), and `gpuinfo.collect_host_graphics()` enumerates every DRM graphics card (`pci.ids` + sysfs VRAM/BARs) for **Diagnostics** and **Display & Sound**:

- Requires `libEGL.so.1`, `libGLESv2.so.2` (or `libOpenGL.so.0` for G5 Radeon 9800), an accessible `/dev/dri/renderD*` hardware render node (`73-retroboot-drm.rules`), and a non-software renderer (RetroBoot always rejects software rasterizers such as `llvmpipe`, `softpipe`, and `swrast` rather than mislabeling them as hardware 3D).
- **VirtualBox `VMSVGA` + `SVGA3D`:** RetroBoot includes the `vmwgfx` and `vboxvideo` kernel modules and Mesa's **SVGA3D** driver (`vmwgfx_dri.so`). On **VirtualBox 7.0+**, selecting **VMSVGA**, **Enable 3D Acceleration**, and **128 MB Video Memory** exposes a real `SVGA3D` render node for hardware 3D acceleration. On **VirtualBox 6.0** `VMSVGA` or **VBoxVGA**/**VBoxSVGA**, no hardware 3D render device is exposed; RetroBoot boots safely with built-in software graphics and shows clear, jargon-free guidance in **Display & Sound**, **Diagnostics**, and OOBE.

### Supported ATI Resolutions & 162 MHz Pixel-Clock Cap

- With emulator packages supporting `ati-edid-modes`, RetroBoot embeds your exact Mac screen size (`640 × 480` through `1920 × 1440`, landscape, width divisible by 8) into the emulated monitor's EDID detailed timing (`hostd/retroboot/graphics.py`).
- RetroBoot tries 75, 60 and 50 Hz for the emulated monitor, with a pixel clock limit of 162 MHz. For custom modes below 50 MHz it also tries 85, 100 and 120 Hz so the Mac driver can recognize the timing. This does not change the physical display's refresh rate.
- **Fallbacks:** Portrait modes, resolutions above `1920 × 1440` (such as `3840 × 2160` at `1×`), or modes exceeding 162 MHz even at 50 Hz automatically select the largest fitting fixed ATI mode (`640×480`, `800×600`, `832×624`, `1024×768`, `1152×870`, `1280×800`, `1280×960`, `1280×1024`, `1600×1200`, `1792×1344`, `1856×1392`, `1920×1080`, `1920×1200`, or `1920×1440`).

### Why 2D Drawing Stays in Software & `directFramebuffer` Compatibility

- **2D stays in software on purpose:** During installation of the `radeon-3d` driver set, `rbguestprep` deliberately leaves `ATI Graphics Accelerator` (ATI's 2D QuickDraw extension) in `Extensions (Disabled)`. Under QEMU emulation, enabling ATI's 2D accelerator made offscreen `CopyBits` operations roughly **40× slower** (`ati.py`). QuickDraw draws directly into VRAM in software while 3D RAVE/OpenGL runs on your host GPU.
- **`directFramebuffer` (`VGA.untracked-vram=on`):** On the standard VGA card, some classic Mac games write directly to framebuffer memory without triggering dirty-page tracking. Machine templates can opt in to `directFramebuffer: true` (`hostd/retroboot/machines.py`), instructing QEMU to scan framebuffer rows and emit only changed lines so idle Finder screens stay low-CPU (used by Deluxe/SuperDeluxe images; off by default).

### Real Benchmark & Compatibility Caveats

Because Mac OS 9's OpenGL and RAVE geometry pipeline runs on the emulated PowerPC CPU before sending triangles to your host GPU, 3D frame rates still depend heavily on single-core host CPU speed:

- ***Quake III Arena* Timedemo (Mac OS 9.2.2, Physical Hardware):** **88 fps** on the AMD Ryzen AI 9 HX 370 mini PC (package r18), **17 fps** on the Intel Celeron N5105 laptop (r18), and **7.2 fps** on the GPD MicroPC Celeron N4100 (r16). *(Unplayable in Apple's software renderer on the standard VGA card.)*
- ***Cro-Mag Rally* (Mac OS 9.2.2, Ryzen HX 370, `1920 × 1080`):** Runs with full sound at **~175 fps** in menus and **30–36 fps** in races (RetroBoot `2.0.0+` non-blocking GPU readback and GPU back-buffer clear), bounded by Mac OS OpenGL on the emulated G4.
- ***Speedometer 4.02* Monochrome Graphics Test:** When ATI Radeon 3D acceleration is enabled, Speedometer skips its monochrome Graphics benchmark (*“does not support monochrome graphics”*). Switch back to Standard graphics if you want a full 4-part Speedometer score.
- **VM vs. Physical Hardware Caveat:** Proxmox VM QA verifies driver loading, modesetting, and rendering correctness (typically via Mesa software GL when no GPU is passed through, or VirtualBox `7.0+` `VMSVGA` `SVGA3D`); real 3D frame rates and display sync require testing on physical GPU hardware.

---

## Raspberry Pi Displays (`Pi Display`)

HDMI displays work out of the box on all Raspberry Pi models, and official Raspberry Pi DSI touchscreens are auto-detected on Pi 4 and Pi 5 (`hostd/retroboot/rpidisplay.py`, `docs/guide/raspberry-pi-displays.md`). Note that the Raspberry Pi Zero 2 W has no DSI connector.

### Supported Presets

| Preset File (`retroboot/displays/`) | Display | Supported Boards & Notes |
| --- | --- | --- |
| `auto.txt` *(default)* | Automatic (`HDMI` or official `DSI` auto-detect) | Pi 4, Pi 5, Zero 2 W (HDMI only) |
| `hdmi.txt` | HDMI (`display_auto_detect=0`) | Pi 4, Pi 5, Zero 2 W |
| `dsi-touch.txt` | Original Raspberry Pi 7-inch Touch Display (`800 × 480`) | Pi 4, Pi 5 (`vc4-kms-dsi-7inch`; connect to Pi 5 **CAM/DISP1**) |
| `dsi-touch2-5.txt` | Raspberry Pi 5-inch Touch Display 2 (`720 × 1280`) | Pi 4, Pi 5 (`vc4-kms-dsi-ili9881-5inch`; Pi 5 **CAM/DISP1**, 22-way to 15-way cable; use Rotation for landscape) |
| `dsi-touch2-7.txt` | Raspberry Pi 7-inch Touch Display 2 (`720 × 1280`) | Pi 4, Pi 5 (`vc4-kms-dsi-ili9881-7inch`; Pi 5 **CAM/DISP1**) |
| `hyperpixel4.txt` | Pimoroni HyperPixel 4.0 (`800 × 480` landscape) | Pi 4, Pi 5, Zero 2 W (`vc4-kms-dpi-hyperpixel4,rotate=90`) |
| `hyperpixel4-square.txt` | Pimoroni HyperPixel 4.0 Square (`720 × 720`) | Pi 4, Pi 5, Zero 2 W (`vc4-kms-dpi-hyperpixel4sq`; touch requires newer board marked **HyperPixel XP**—pre-2021 Square boards need a legacy driver outside this preset's touch support) |

> [!WARNING]
> **HyperPixel GPIO & Audio Trade-offs:** HyperPixel 4.0 and 4.0 Square occupy the 40-pin GPIO header and automatically disable GPIO serial (`enable_uart=0`), I2C (`dtparam=i2c_arm=off`), SPI (`dtparam=spi=off`), and analog audio (`dtparam=audio=off`). Remove other GPIO accessories before connecting, and use HDMI or USB audio for sound. On **Pi 5**, DSI/DPI panels and HDMI are separate display devices—simultaneous mirroring between them is not implemented.

### Safe One-Start Trial & Offline SD Card Recovery

1. **Changing displays safely (`Ctrl+Alt+Delete → Display & Sound → Pi Display` or Web `Display & Input`):**
   - Pick your connected display preset and click **Try Next Start**, then click **Restart Computer** (restarting Mac OS alone does not reload Raspberry Pi device-tree overlays).
   - Before Mac OS launches on that trial boot, `hostd` writes the previous working preset back onto the SD card (`retroboot/display.txt`) while letting the trial boot continue.
   - Once you see the display working, open **Pi Display** and click **Keep Display** to save it permanently. If the screen stays blank or unreadable, simply power-cycle or restart the Pi once—it reverts automatically to your previous working display.
2. **Offline SD recovery:** If a manual edit or incompatible overlay prevents RetroBoot from booting far enough to run the trial recovery, power off the Pi, insert the SD card into another computer, copy `retroboot/displays/auto.txt` (or `hdmi.txt`) over `retroboot/display.txt` (keeping the exact filename `display.txt`), eject safely, and boot again. (`DISPLAY-SETUP.txt` on the boot partition summarizes these same steps.)

---

## Rotation & Multi-Display Outputs

Open **Display & Sound → Monitor → Rotation** (or Web **Display & Input**) to rotate the display (`docs/guide/rotation-and-touch.md`):

- **Rotation modes (`display.rotation`, applies live):**
  - **`Automatic` (`auto`, default):** Keeps sideways built-in panels upright automatically (such as the GPD MicroPC's portrait-mounted `720 × 1280` panel), and on convertibles/tablets with an accelerometer, rotates smoothly after holding still for 0.5 seconds (laying flat preserves the current orientation).
  - **`Standard` (`0°`)**, **`90° clockwise` (`90°`)**, **`180°` (`180°`)**, and **`90° counterclockwise` (`270°`)**.
- **Rotation Lock (`display.rotation_lock`):** Shown only when an accelerometer is detected; locks the current orientation while **Automatic** is selected.
- **Portrait Mac OS screens:** At `90°` or `270°`, **Mac OS itself switches to a portrait resolution** (`536 × 960` at `2×` on 1080p, `800 × 1280` on `1280 × 800`; fixed sizes `1024 × 768`, `800 × 600`, and `1280 × 1024` turn to `768 × 1024`, `600 × 800`, and `1024 × 1280`, while `640 × 480` and `1152 × 870` stay centered). On subsequent boots, the checkerboard and Happy Mac also start in the saved rotation.

## Two displays

Connect both monitors before starting the guest. RetroBoot mirrors the startup screen and the local panel. The default **Mirror** setting also shows the same desktop on both monitors. The first two outputs can use different resolutions. This requires two active outputs on the same supported graphics device.

| Startup disk | Guest screens | Second monitor |
| --- | --- | --- |
| Quadra 800 with System 7.5.5 or Mac OS 8.1, including Deluxe editions | One or two | Mirror or Extend |
| Quadra 800 with System 7.1 | One | Mirror |
| Compact Macintosh, Power Mac 7500, G4 or G5, including Mac OS X | One | Mirror |
| Windows 3.11, 95 or 98 SE, or Apple/Bandai Pippin | One | Mirror |

1. Open **Display & Sound → Displays** or **Display & Input** in the paired browser. Choose **Main connector** for the screen with the Mac menu bar. **Automatic** uses the **Main** preference on the Monitor tab.
2. Choose the output resolution on **Monitor** for the main display and **Displays** for the second. Confirm a connector or resolution change within 15 seconds to keep it. If the screen goes blank, wait for the previous setting.
3. On a supported Quadra, choose **Extend** and the **Second Mac screen** size. Apply the change and restart the Mac. Drag a Finder window across the left edge. On the tested catalog disks, the second screen started on the left.
4. To change the layout, arrange the screens in the Mac’s **Monitors** control panel. Align their top edges for left or right, or their left edges for above or below. Set **Position** in RetroBoot to match. This sets the layout for Remote Screen and recovery. It does not move the screens inside the Mac.
5. Choose **Sharp** or **Fill the screen** separately on each screen. The main screen uses the Monitor tab. The second screen uses the Displays tab. Additional outputs mirror the main screen.

<img src="../images/manual/panel-displays.png" width="571" alt="Displays tab with Extend selected and the second Mac screen set to 800 by 600 on the left">

If either monitor disappears during an extended session, the remaining display shows both screens together. Reconnect the monitor to restore separate pictures. With only one display at startup, the Mac starts with one video card. Connect the second monitor and restart the Mac to use the saved Extend setting. See the [catalog and test results](../dev/multiple-displays.md).


[← Previous](05-everyday-use-and-peripherals.md) · [Table of Contents](README.md) · [Next →](07-networking-airport-and-web-helper.md)
