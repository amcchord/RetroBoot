[← Previous](11-updates-recovery-and-troubleshooting.md) · [Table of Contents](README.md) · [Next →](13-apple-bandai-pippin.md)

# Chapter 12 — Complete Settings & Technical Reference

This chapter is a complete reference for every configuration key in RetroBoot's shared settings schema (`SCHEMA_VERSION = 1` in `hostd/retroboot/schema.py`), along with keyboard/mouse/gamepad/touch/pen mappings, appliance filesystem paths, and network ports and protocols.

---

## Settings Schema Reference (All 88 Keys)

The local panel and the Web UI share 88 settings keys. There are `84` standard settings and `4` hidden **Developer Tools** settings. Each setting has one of three apply policies.

- **Live:** Applies immediately with no interruption to Mac OS (`live`).
- **Mac OS Restart:** Saved right away and takes effect the next time Mac OS starts (`guest_restart`).
- **Timed 15s:** Applies immediately and automatically reverts after 15 seconds unless explicitly confirmed (`live` with `confirm=15`).

### Machine & Startup (`machine`, `system`, `power`, `startup`)

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `machine.active` | Startup machine | `null` | Installed machine ID (`^[a-z0-9][a-z0-9-]{0,47}$`) or `null` | Guest Restart | Selects the next startup disk. **In Use Now** identifies the current machine until the next launch. |
| `machine.ram_mb` | Memory | `512` | `256`, `384`, `512`, `768`, `896` MB | Mac OS Restart | PowerPC Classic (`powermac`, `classic`) only; capped at `768` MB when `machine.cpu` is `g3`. |
| `machine.osx_ram_mb` | Memory | `"auto"` | `"auto"`, `128`, `256`, `384`, `512`, `768`, `896`, `1024`, `1536`, `2048` MB | Mac OS Restart | PowerPC Mac OS X (`powermac`, `macosx-*`) only; `128` MB is disallowed on Tiger (`macosx-10.4`, min `256` MB). |
| `machine.quadra_ram_mb` | Memory | `128` | `64`, `128`, `256` MB | Mac OS Restart | 68k Quadra 800 (`quadra800`) only; capped at `128` MB on Raspberry Pi Zero 2 W, and defaults to `64` MB on Zero 2 W and hosts/VMs with `<= 1 GB` RAM. |
| `machine.winpc_ram_mb` | Memory | `"auto"` | `"auto"`, `16`, `32`, `64`, `128`, `256`, `512` MB | Guest Restart | Windows PC (`winpc`) only; `"auto"` picks `16` MB (`win311`), `64` MB (`win95`), or `128` MB (`win98`). Capped at `128` MB on Raspberry Pi Zero 2 W (`win311`/`win95` only). |
| `machine.g5_cpus` | G5 processors | `2` | `1` to `16` | Mac OS Restart | Power Mac G5 (`powermac-g5`) only; Mac OS X 10.3 is capped at `2`. |
| `machine.g5_ram_mb` | G5 memory | `2048` | `512`, `1024`, `1536`, `2048`, `3072`, `4096`, `6144`, `8192`, `12288`, `16384` MB | Mac OS Restart | Power Mac G5 (`powermac-g5`) only (`1`–`16 GB`). |
| `machine.cpu` | Processor | `"7400"` | `"7400"` (PowerPC G4), `"g3"` (PowerPC G3) | Mac OS Restart | PowerPC Classic (`powermac`, `classic`) only; Mac OS X always uses `7400`. |
| `machine.boot_speed` | Startup speed | `"realtime"` | `"realtime"` *(hidden diagnostic option: `"accelerated"`)* | Mac OS Restart | PowerPC Classic (`powermac`, `classic`) only; Mac OS X always boots in real time. |
| `machine.cpu_limit` | CPU speed limit | `100` | `100` (Full speed (no limit)), `75` (`75% CPU`), `50` (`50% CPU`), `25` (`25% CPU`), `10` (`10% CPU`) | Live | Requires `cpu_limit` capability (systemd cgroup v2 `cpu` controller); applies to all families (`families=None`), engaging after Mac OS starts so startup stays at full speed. |
| `system.timezone` | Time zone | `"UTC"` | Valid IANA tzdb zone name (e.g., `America/New_York`, `Europe/Berlin`, `UTC`) | Mac OS Restart | Sets Classic/68k Mac OS RTC zone; on Mac OS X, change guest time zone in System Preferences. |
| `system.battery_shutdown` | Shut down automatically when the battery is critically low | `true` | `true`, `false` | Live | Requires `host_battery`. Applies to all startup disks. When off, RetroBoot warns without shutting down and reports at least 20% to guests with battery support. See [Faulty battery gauges](05-everyday-use-and-peripherals.md#faulty-battery-gauges). |
| `system.lid_battery` | Close lid on battery | `blank` | `suspend`, `blank`, `sleep` | Live | Sleep computer, keep running or sleep Mac OS only. Requires `lid_suspend`. Model 1872 defaults to `suspend`. |
| `system.lid_ac` | Close lid when plugged in | `blank` | `suspend`, `blank`, `sleep` | Live | Uses the same actions on external power. Model 1872 defaults to `suspend`. Guest-only sleep requires a running classic PowerBook guest. |
| `system.lid_external` | Keep running with an external display | `true` | `true`, `false` | Live | Overrides both [lid settings](05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) while an external display is connected. |
| `system.battery_passthrough` | Show the battery in Mac OS | `true` | `true`, `false` | Mac OS Restart | Requires `battery` capability; PowerPC Classic (`powermac`, `classic`) only (runs Mac OS 9 as a PowerBook). |
| `startup.autostart` | Start Mac OS automatically | `true` | `true`, `false` | Live | When `false`, opens Startup Options instead of auto-starting Mac OS at boot. |
| `startup.progress_indicator` | Show startup progress | `true` | `true`, `false` | Live | Shows the Happy Mac progress bar for classic Macs or the BIOS splash for Windows until the first guest video. Applies at the next startup. |

**Per-machine USB controller.** Mac OS 8.6 on a Power Mac 7500 and Windows 95 have a separate `usb_controller` setting. It defaults to `false`. Choose **Enable Controller** or **Disable Controller** under [Direct USB](08-files-usb-and-printing.md#direct-usb) and restart that guest. The setting saves only the controller choice. Attached devices are never saved.

### Display (`display`)

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `display.pixel_scale` | Pixel size | `"auto"` | `"auto"`, `"1"`, `"2"`, `"3"`, `"4"` | Live, except Windows 3.11 with Match display (Windows restart) | Whole-pixel scaling (`1×`–`4×`). With both sizes automatic, classic Radeon guests prefer an exact whole-panel fit at 2× or higher when supported. Mac OS X requests 1× where supported, independent of the panel scale. Scales whose resulting Mac screen falls below `640 × 480` (`512 × 384` for a 68k startup Mac) are disabled. Windows desktop requests are at least 640 pixels wide. Windows 95 and 98 support up to `2560 × 1600` plus [sizes prepared during installation](14-windows-311-95-98.md#radeon-7000-pci) up to `3840 × 2160` on RetroBoot 7.7.4. Windows 3.11 supports up to `3840 × 2160`. The limits swap in portrait. A stored scale the display can't use falls back to the nearest one it can. |
| `display.guest_size` | Mac screen size | `"auto"` | `"auto"`, `"512x384"`, `"640x480"`, `"800x600"`, `"1024x768"`, `"1152x870"`, `"1280x1024"` | Live | `512x384` (Macintosh 12" RGB) is accepted only for a 68k startup Mac; another Mac with it stored uses `640 × 480`. On Mac OS X, sets the startup request. Automatic uses the main output when pixel size is also automatic. The driver and **Displays** determine the desktop. The display helper handles desktop changes in all current Windows 95 and 98 catalog editions. Older disks without a compatible driver use their own display controls. |
| `display.win311_size` | Windows 3.11 desktop | `"auto"` | `auto` (Match display), `640x480`, `800x600`, `1024x768`, `1152x870`, `1280x720`, `1280x800`, `1280x1024`, `1360x768`, `1440x900`, `1600x900`, `1600x1200`, `1680x1050`, `1920x1080`, `1920x1200`, `2560x1440`, `2560x1600`, `3200x1800`, `3440x1440`, `3840x2160`, `768x1024`, `1080x1920`, `2160x3840` | Windows restart | Requires the RetroBoot Win16 driver. Match display divides the monitor dimensions by Pixel Size at startup. Fixed sizes keep their orientation. [Automatic sizing and recovery](14-windows-311-95-98.md#windows-311-desktop-size). |
| `display.scaling` | Scaling | `"integer"` | `"integer"` (Sharp, whole pixels), `"fit"` (Fill the screen, smooth) | Live | Scales the image on all families. Games may change guest resolution independently. |
| `display.primary` | Main display | `"internal"` | `"internal"` (Built-in display), `"external"` (External display when connected) | Live | Requires `internal_display` capability (laptops/portable panels). |
| `display.main_port` | Main connector | `"auto"` | `"auto"` or a connected output name | **Timed 15s** | Overrides Main display while the connector is available. |
| `display.second_mode` | Second display resolution | `"auto"` | `"auto"` or `WxH@R` offered by the second output | **Timed 15s** | Requires `second_display`. |
| `display.desktop` | Two displays | `"mirror"` | `"mirror"`, `"extend"` | Mac OS Restart | Extend needs two active outputs and a Quadra 800 with System 7.5.5 or Mac OS 8.1. |
| `display.second_size` | Second Mac screen size | `"800x600"` | `"512x384"`, `"640x480"`, `"800x600"`, `"1024x768"`, `"1152x870"`, `"1280x1024"` | Mac OS Restart | Extended Quadra desktop. |
| `display.second_scaling` | Second screen scaling | `"integer"` | `"integer"`, `"fit"` | Live | Extended Quadra desktop. |
| `display.arrangement` | Second screen position | `"left"` | `"left"`, `"right"`, `"above"`, `"below"` | Live | Match the Mac’s layout for Remote Screen and recovery. |
| `display.rotation` | Rotation | `"auto"` | `"auto"`, `"0"`, `"90"`, `"180"`, `"270"` | Live | Rotates the primary display (`90`/`270` give Mac OS a portrait screen). |
| `display.rotation_lock` | Rotation Lock | `false` | `true`, `false` | Live | Requires `accelerometer` capability; freezes orientation when `display.rotation` is `"auto"`. |
| `display.graphics` | Graphics card | `"standard"`, with `"ati-radeon"` selected on first start for supported Mac OS 9 downloads | `"standard"`, `"ati-radeon"` (3D acceleration) | Mac OS Restart | PowerPC (`powermac`) only. Radeon requires compatible graphics hardware, emulator support and [ATI drivers](06-display-and-3d-graphics.md#mac-os-9-vs-mac-os-x-support). |
| `display.g5_graphics` | G5 graphics card | `"ati-radeon9800"` | `"ati-radeon9800"`, `"ati-radeon7000"`, `"standard"` | Mac OS Restart | Power Mac G5 (`powermac-g5`) only; Radeon cards require a verified 128 KB Mac FCode ROM. |
| `display.g5_gl_mode` | G5 3D acceleration | `"on"` | `"on"` (Full GL, Recommended), `"fast"` (Fast), `"off"` (Software) | Mac OS Restart | Power Mac G5 (`powermac-g5`) only; controls host OpenGL acceleration for ATI Radeon 9800 (OpenGL 3.3 Core) and ATI Radeon 7000 (`gl=on` via EGL/GLES 3.0 when supported). |
| `display.winpc_3d` | Windows graphics | `"auto"` | `"auto"`, `"ati"`, `"voodoo"`, `"none"`, legacy `"on"` and `"off"` | Guest Restart | [Graphics card](14-windows-311-95-98.md#choosing-a-windows-graphics-card) in the Windows 95 or 98 SE disk’s **Options…**. The machine stores `winpc_3d`. ATI requires a prepared disk and PC video BIOS. The legacy values control Voodoo2 only. |
| `display.host_mode` | Display resolution | `"auto"` | `"auto"` or `WxH@R` from detected display modes (e.g., `1920x1080@60`) | **Timed 15s** | Requires `display_modes` capability; reverts after 15 seconds unless confirmed. |

### Apple / Bandai Pippin (`pippin`)

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `pippin.video_out` | Pippin video output | `"ntsc"` | `"ntsc"` (`640 × 480`), `"pal"` (`640 × 512`), `"vga"` (`640 × 480`) | Mac OS Restart | Apple Pippin (`pippin`) only. |
| `pippin.ram_mb` | Pippin memory | `13` | `5`, `6`, `8`, `13`, `16` MB | Mac OS Restart | Apple Pippin (`pippin`) only (`13` MB recommended). |
| `pippin.boot_mode` | Pippin startup mode | `"chooser"` | `"chooser"` (Show Pippin Game Chooser), `"direct"` (Boot straight into game) | Live | Apple Pippin (`pippin`) only. |
| `pippin.active_disc` | Active Pippin disc | `"none"` | `"none"` or installed Pippin disc ID (`^(none\|[A-Za-z0-9][A-Za-z0-9 ._()+,'&!-]{0,159})$`) | Mac OS Restart | Apple Pippin (`pippin`) only; chooses the disc inserted in the MESH SCSI CD-ROM drive. |

### Keyboard, Mouse, Touch & Bluetooth (`input`, `bluetooth`)

The Power Mac G5 uses the built-in USB controller for the keyboard and pointer. RetroBoot selects it automatically. Changing the graphics card leaves this connection in place.

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `input.swap_command_option` | Swap Command and Option | `false` | `true`, `false` | Live | Swaps Alt/Meta (`Option`/`Command`) across local keyboards and non-Mac browsers. |
| `input.recovery_chord` | Recovery keys | `"ctrl+alt+delete"` | `"ctrl+alt+delete"`, `"ctrl+alt+backspace"`, `"ctrl+alt+escape"`, `"ctrl+shift+delete"`, `"f12"`, `"f13"` (also Print Screen), `"pause"` (Pause/Break) | Live | Keys intercepted by `rb-presenter` to open the RetroBoot window (never forwarded to Mac OS). A single-key choice (`f12`, `f13`, `pause`) takes that key away from Mac OS entirely. Control-Shift-Delete and the single keys suit VM windows and desktops that keep Control-Alt. Gemini PDA defaults to `"ctrl+alt+backspace"`. An older RetroBoot reads a choice it lacks as its default. |
| `input.pointer_speed` | Pointer speed | `1.0` | `0.25` to `4.0` (step `0.25`) | Live | The local slider previews mouse, trackpad and pointing stick speed immediately. Apply saves it for the panel and guest. Cancel ends the preview. |
| `input.legacy_mouse` | Legacy mouse tracking | `true` | `true`, `false` | Mac OS Restart | Lets Mac OS 7/8/9 track the local mouse. With USB Overdrive, trackpads and pointing sticks also send relative movement for games. |
| `input.pen_pressure` | Drawing tablet pressure | `false` | `true`, `false` | Mac OS Restart | Experimental on the classic Power Mac. Requires a compatible Wacom PenPartner driver and a pressure-aware app in Mac OS 9. [Setup](05-everyday-use-and-peripherals.md#drawing-tablet-pressure-in-mac-os-9) |
| `input.mouse_dpi` | Mouse DPI | `0` | `0` (automatic) or `100` to `100000` | Live | Sets the physical mouse DPI for Legacy mouse tracking. Trackpads and pointing sticks use Pointer speed. |
| `input.touch_gestures` | Touch gestures | `true` | `true`, `false` | Live | Requires `touch` capability; enables tap (50 ms release), drag, long-press/two-finger right-click, two-finger scroll, and three-finger tap to open the RetroBoot menu. |
| `input.touch_transform` | Touchscreen orientation | `"none"` | `"none"`, `"swap-xy"`, `"invert-x"`, `"invert-y"`, `"invert-x,invert-y"`, `"swap-xy,invert-x"`, `"swap-xy,invert-y"`, `"swap-xy,invert-x,invert-y"` | Live | Requires `touch` capability; adjusts touchscreen axes if touches land rotated or flipped relative to the display (`Standard`, `Swap X and Y`, `Flip horizontally`, `Flip vertically`, `Flip X and Y (180°)`, and rotated variants). |
| `input.gamepad_mode` | Game controller | `"arrows"` | `"arrows"`, `"wasd"`, `"pippin"` (AppleJack), `"off"` | Live | Maps USB and Bluetooth game controllers to Arrow keys, WASD, Apple Pippin AppleJack, or disables mapping. |
| `input.pippin_stick_mode` | Pippin analog stick mode | `"bothTrackball"` | `"bothTrackball"`, `"leftTrackball"`, `"rightTrackball"`, `"leftDpadRightTrackball"`, `"disabled"` | Live | Maps analog thumbsticks to the Pippin AppleJack trackball and D-Pad. |
| `input.pippin_keyboard_mode` | Pippin keyboard controller mapping | `true` | `true`, `false` | Live | Maps keyboard keys (Arrows, `Z/X/C/V`, `Q/E`, `1/2/3`) to AppleJack buttons alongside physical gamepads. |
| `input.pippin_gamepad_map` | Pippin controller button map | `{}` | JSON object mapping `PIPPIN_EVDEV_BUTTONS` (`17` keys) to `PIPPIN_APPLEJACK_BUTTONS` (`14` targets) | Live | Custom button bindings for Pippin AppleJack (`{}` uses the built-in default mapping). |
| `input.natural_scroll` | Natural scrolling | `false` | `true`, `false` | Live | Reverses scroll wheel / trackpad scroll direction. |
| `input.tap_to_click` | Tap to click | `true` | `true`, `false` | Live | Tap a laptop trackpad lightly (`1`/`2`/`3` fingers for left/right/middle click) instead of pressing the pad down. |
| `input.mac_os_keys` | Volume and brightness keys in Mac OS | `true` | `true`, `false` | Mac OS Restart | Requires `mac_os_keys` capability; PowerPC Classic (`powermac`, `classic`) only (triggers native PowerBook OSD windows). |
| `bluetooth.enabled` | Bluetooth | `true` | `true`, `false` | Live | Requires `bluetooth` capability; powers the Bluetooth radio on or off while keeping pairings. |
| `bluetooth.offer_keyboard_setup` | Offer to pair a keyboard when none is connected | `true` | `true`, `false` | Live | Requires `bluetooth` capability; runs pairing assistant after Finder if no keyboard is attached. |

### Sound (`audio`)

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `audio.enabled` | Sound | `true` | `true`, `false` | Guest Restart | Enables guest audio output. Windows keeps the SB16 or ES1370 device when output is disabled. |
| `audio.volume` | Volume | `70` | `0` to `100` (%) | Live | Requires `audio` capability; sets host mixer output level. |
| `audio.startup_chime` | Startup chime | `"auto"` | `"auto"`, `"os9"`, `"quadra"`, `"powermac"`, `"macii"`, `"se"`, `"off"` | Live | Selects the next Macintosh startup chime. Off silences only the chime and preserves the output volume. Hidden for Windows PCs. |
| `audio.output` | Sound output | `"auto"` | `"auto"` or detected output ID (e.g., `speakers`, `analog`, `hdmi`, `usb`, `bluetooth`; `^[A-Za-z0-9._:-]{1,64}$`) | Guest Restart | Applies to Test Sound right away and to the running guest after restart. |

### Networking & Modern Web Helper (`network`)

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `network.guest` | Mac OS networking | `"nat"` | `"nat"` (Share this computer's connection), `"none"` (No network) | Mac OS Restart | Controls whether QEMU exposes a user-mode NAT network interface to Mac OS. |
| `network.guest_adapter` | Mac OS network adapter | `"ethernet"` | `"ethernet"`, `"airport"` | Mac OS Restart | Requires `airport` capability; PowerPC Classic (`powermac`, `classic`) only (Mac OS X and 68k always use Ethernet). |
| `network.port_forwards` | Port forwarding | `[]` | List of up to `16` `{proto, host_port, guest_port}` (`tcp`/`udp`, host `1024–65535` excluding `631`/`5353`/`8443`, guest `1–65535`, unique `(proto, host_port)`) | Guest Restart | Forwards TCP or UDP ports from the host into the guest via QEMU SLIRP `hostfwd`. |
| `network.web_proxy` | Modern Web Helper | `"on"` | `"on"`, `"off"` | Live | Requires `web_proxy` capability; intercepts guest HTTP/DNS transparently via `rbwebproxy`. |
| `network.web_proxy_view` | Page view | `"auto"` | `"auto"`, `"simplified"`, `"full"` | Live | Requires `web_proxy` capability; controls article simplification vs. script/CSS-stripped full layout. |
| `network.web_proxy_homepages` | Send old home pages to new ones | `true` | `true`, `false` | Live | Requires `web_proxy` capability; rewrites retired Apple/MSN/Netscape start & search URLs. |
| `network.web_proxy_search` | Search page | `"frogfind"` | `"frogfind"`, `"bing"`, `"duckduckgo"`, `"wiby"`, `"none"` | Live | Requires `web_proxy` capability; destination for redirected vintage browser searches. |
| `network.web_proxy_redirects` | Home page redirects | 16 built-in entries (`system7today.com` & `search`) | List of up to `64` objects `{host, path, to}` (`http(s)://...` or `"search"`) | Live | Requires `web_proxy` capability. |
| `network.web_proxy_lan` | Allow pages on the local network | `true` | `true`, `false` | Live | Requires `web_proxy` capability; allows guest browsers to reach LAN HTTP devices (never RetroBoot itself). |
| `network.web_proxy_bypass` | Sites not to help (whitelist) | `["system7today.com", "frogfind.com", "68k.news", "wiby.me", "theoldnet.com", "oldweb.today"]` | List of up to `128` hostnames or IPv4 addresses | Live | Requires `web_proxy` capability; subdomains are matched automatically. |

### Storage, Media, Sharing, Printing, Web Management & Updates (`media`, `share`, `storage`, `management`, `remote`, `catalogs`, `update`)

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `media.cd` | CD-ROM drive | `"none"` | `"none"`, registered Media Library disc image name, or `drive:<id>` | **Live** | Changes apply immediately without restarting the guest (or at next startup if shut down) via QMP `blockdev-change-medium` / `eject` (inline **Force Eject / Force Replace** if guest locks the tray). |
| `share.enabled` | Shared volume | `true` | `true`, `false` | Mac OS Restart | Classic Mac99 and Quadra 800 use 9P on hard disk starts. For Power Mac 7500, use [Mount as CD](08-files-usb-and-printing.md#copy-files-to-a-power-mac-7500). Windows uses a separate SMB connection. The control is unavailable on Mac OS X. |
| `share.volume_name` | Shared volume name | `"RetroBoot Share"` | 1–27 chars (`^[A-Za-z0-9 _-]{1,27}$`) | Mac OS Restart | Finder label on supported Macs. Unavailable on Power Mac 7500 and Mac OS X. |
| `printer.enabled` | Enable printing | `true` | `true`, `false` | Live | Enables RetroBoot's virtual PostScript printer (`LPD 515`, `IPP 631`, `AppSocket 9100`) out of the box. |
| `printer.target` | Mac printer output | `"pdf"` | `"pdf"` or `cups:<queue-name>` (`^(pdf\|cups:[A-Za-z0-9][A-Za-z0-9_-]{0,47})$`) | Live | Routes Mac OS print jobs to `RetroBoot Share/Printed PDFs` or a configured CUPS queue. |
| `printer.keep_pdf` | Also save a PDF copy in RetroBoot Share | `false` | `true`, `false` | Live | When printing to a CUPS queue, also archives a PDF in `RetroBoot Share/Printed PDFs`. |
| `printer.mac_auto_setup` | Automatically set up Mac OS 9 Desktop Printer | `true` | `true`, `false` | Mac OS Restart | Provisions *RetroBoot Printer* (LPR `10.0.2.2`, queue `retroboot`, AppleTalk off) on Mac OS 9 startup. |
| `usb_share.enabled` | USB flash drives in Share | `true` | `true`, `false` | Live | Exposes plugged-in USB drives inside `RetroBoot Share/USB Drives`. |
| `management.web` | Web management | `"on"` | `"on"`, `"off"` | Live | Enables/disables the HTTPS web portal on LAN interfaces (loopback HTTP stays active). |
| `management.hostname` | Computer name | `"retroboot"` | 1–63 lowercase alphanumeric/hyphen chars (`^(?!-)[a-z0-9-]{1,63}(?<!-)$`) | Live | Sets system hostname and `<hostname>.local` mDNS name. |
| `remote.screen` | Remote screen | `"control"` | `"off"`, `"view"` (View only), `"control"` (View and control) | Live | Controls browser access to `/api/v1/screen/stream` WebSocket. |
| `catalog.urls` | Image server URLs | `[]` | List of up to `8` full `https://` catalog URLs (no credentials, `?`, or `#`) | Live | Custom HTTPS catalogs shown alongside the built-in 29-Mac library. |
| `update.url` | Update server | `""` | Empty string `""` or `https://` URL (max 2,048 chars) | Live | Custom update feed URL (`retroboot-feed/1`); empty uses RetroBoot downloads feed when signed in. |

### Developer Tools (`developer` — Hidden Settings)

These **4 hidden settings** (`hidden=True`, excluded from `schema.describe()` and default Web UI navigation) are revealed only after unlocking **Developer Tools** via a 5-tap on the version/build badge in Web **Recovery (`#/recovery`)** or navigating directly to `#/developer`:

| Key | UI Label | Default | Allowed Values / Range | Apply Policy | Platform / Family / Capability Notes |
| --- | --- | --- | --- | --- | --- |
| `developer.enabled` | Developer tools | `false` | `true`, `false` | Live | **Hidden / Developer Tools:** Reveals `#/developer` in Web Management navigation and allows key-only SSH and custom QEMU arguments. |
| `developer.ssh_enabled` | Developer SSH server | `false` | `true`, `false` | Live | **Hidden / Developer Tools:** Starts key-only `retroboot-dev-ssh.service` on port `22` (`PasswordAuthentication no`, `KbdInteractiveAuthentication no`). Cross-validation requires at least one valid OpenSSH public key in `developer.ssh_authorized_keys`. |
| `developer.ssh_authorized_keys` | Authorized SSH public keys | `""` | Newline-separated OpenSSH public keys (`ssh-ed25519`, `ssh-rsa`, `ecdsa-sha2-*`, `sk-ssh-ed25519@openssh.com`) | Live | **Hidden / Developer Tools:** Validated and written with `0600` permissions to `/var/lib/retroboot/ssh/authorized_keys` (`ConditionFileNotEmpty`). |
| `developer.qemu_extra_args` | Custom QEMU arguments | `""` | Shell-tokenized string (`shlex.split`, no NUL bytes or control characters) | Mac OS Restart | **Hidden / Developer Tools:** Extra command-line flags appended to QEMU when Mac OS starts (logged as `developer_qemu_args` only when `developer.enabled` is `true` and non-empty). |

---

## Keyboard, Mouse, Touch & Pen Shortcuts Cheat Sheet

### PC & External USB / Bluetooth Keyboards

| Physical Key / Action | Mac OS / RetroBoot Action | Notes |
| --- | --- | --- |
| **Windows / Super** | **Command (⌘)** | Reversed when `input.swap_command_option` is `true` |
| **Alt** | **Option (⌥)** | Reversed when `input.swap_command_option` is `true` |
| **Ctrl** | **Control** | — |
| **Ctrl+Alt+Delete** | Open **RetroBoot** window | Intercepted by `rb-presenter`; configurable via `input.recovery_chord` (`Ctrl+Alt+Backspace`, `Ctrl+Alt+Escape`, `Ctrl+Shift+Delete`, or the single keys `F12`, `F13`/Print Screen, `Pause`, which Mac OS then never receives) |
| **Escape** *(on checkerboard)* | Open **Startup Details** | Press **Return** inside Startup Details to open **Startup Options** |
| **Host Power Button** | Mac OS **Power Key** (Shut Down / Restart / Sleep dialog) | Held until Finder if pressed during startup; opens RetroBoot Shutdown alert if Mac OS is stopped |
| **Right Mouse Button** | **Control-click** (Contextual Menu) | Powered by USB Overdrive on Mac OS 9 and native tablet/mouse mapping |
| **Middle Mouse Button** | **Command-click** | Opens links in new window / adds to selection (via USB Overdrive) |
| **Scroll Wheel** | Scroll 3 lines per notch | Delivered via `usb-mouse,wheel-per-report=1` |
| **Volume / Mute / Brightness Keys** | Native Mac OS 9 PowerBook OSD & backlight | Requires `system.battery_passthrough` + `input.mac_os_keys` on PowerPC Classic |

### Apple / Intel Mac Keyboards

- On an Apple USB or Bluetooth keyboard, **⌘ Command** already maps to Command and **⌥ Option** already maps to Option—leave **Swap Command and Option** (`input.swap_command_option`) **off**.
- Hold **Option (⌥)** at power-on to open the Intel Mac firmware startup picker when booting from a RetroBoot USB installer.
- Volume and brightness keys on Apple keyboards work like laptop hardware keys.

### Planet Computers Gemini PDA

| Gemini PDA Key / Action | Mac OS / RetroBoot Action |
| --- | --- |
| **Ctrl + Alt + Backspace** *(or Ctrl+Alt+Fn+Backspace)* | Opens the **RetroBoot** window |
| **Alt** | **Command (⌘)** (e.g., `Alt+Q` quit, `Alt+W` close, `Alt+S` save) |
| **Ctrl** | **Control** |
| **Fn + Alt** or **Fn + Ctrl** | **Option (⌥)** (`Alt+Fn+Esc` = `⌘⌥Esc` Force Quit) |
| **Fn + tap / drag** | **Option-click / Option-drag** |
| **Esc/On** *(tap)* / *(hold ~1 s)* / *(hold ~10 s)* | **Escape** / **Mac power key dialog** / **Force power-off** |
| **Fn + C / V** | Volume down / Volume up |
| **Fn + B / N / T** | Brightness down / Brightness up / Mute |
| **Fn + ↑ / ← / ↓ / →** | Page Up / Home / Page Down / End |
| **Fn + Backspace / Tab** | Forward Delete / Caps Lock |
| **Fn + K, L, M** / **I, O, P, J** / **7, 8, 9, 0** / **1..6** / **`\ \|`** | `;` `"` `'` / `+` `-` `=` `_` / `[` `]` `{` `}` / `~` `` ` `` `£` `€` `<` `>` / `:` |
| **Shift + `,` / `.`** / **Fn + Shift + 1..0** | `/` / `?` / **F1–F10** |
| **Esc/On + silver side button** *(at power-on)* | Boot into **Gemian** recovery |

### Remote Screen (Web Browser)

- **Key bar buttons:** Sends browser-reserved shortcuts directly to Mac OS or Windows: `⌘Q`, `⌘W`, `⌘Tab`, `⌘.`, `Esc`, **Force Quit…** (`⌘⌥Esc`), **Shut Down…** (ADB power key / Windows ACPI power), **RetroBoot Window…** (`Ctrl+Alt+Delete`), **Send Ctrl+Alt+Delete to Windows** (`POST /api/v1/guest/send-cad` when `winpc` is running), **Audio** (PCM stream), and sticky modifier toggles (`Shift`, `Control`, `Option`, `⌘`).
- **Full Screen mode:** Captures keys such as `⌘W` in Chromium-based browsers so they reach Mac OS instead of closing the browser tab.
- **Paste Text…:** Types up to 8,000 Mac OS Roman characters into the frontmost Mac app.
- **Mobile browser Trackpad mode:** Relative cursor movement; two-finger tap sends right-click.

### Touchscreen & Stylus / Pen

| Gesture / Pen Input | Mac OS / Panel Behavior |
| --- | --- |
| **Tap** / **Tap twice** | Click / Double-click (50 ms timed release; fast double-taps preserved) |
| **Press & drag** | Click and drag icons, windows, or text |
| **Touch and hold** *(or two-finger tap)* | Right-click (`Control-click` contextual menu); on the checkerboard, opens **Startup Options** |
| **Three-finger tap** | Opens the **RetroBoot** Control Panel (keyboardless tablets; on preboot view, opens startup details) |
| **Two-finger drag** | Scroll window under pointer (requires USB Overdrive on Mac OS 9) |
| **Stylus hover / tip / barrel button** | Moves pointer / primary mouse button / right-click (`Control-click`); indirect tablets map full pad area onto the active Mac screen (or full RetroBoot panel when open) |

---

## System Paths Reference

### Persistent Data Partition (`/var/lib/retroboot/` — XFS `RBDATA`)

| Path | Purpose |
| --- | --- |
| `/var/lib/retroboot/config/settings.json` | Active settings store (`settings.json.bak` keeps prior revision) |
| `/var/lib/retroboot/config/hostd.local.json` | Per-device `hostd` configuration overlay (survives A/B updates & Go Back) |
| `/var/lib/retroboot/config/lab-auth.env` | Optional RetroBoot downloads sign-in (`0600`, never included in logs or `.rbu` bundles) |
| `/var/lib/retroboot/machines/<id>/` | Per-machine directory: `machine.json`, `disk.img`, `state.json` (plus `Quadra800.rom` & `pram.img` for 68k, `nvram.img` for OS X G4/G5, or `flash.img`, `nvram.img`, `pram.img` for Pippin) |
| `/var/lib/retroboot/pippin/games/` | Extracted 2048-byte `.iso` Apple Pippin disc library |
| `/var/lib/retroboot/checkpoints/<id>/<ts>/` | Clean-shutdown XFS reflink checkpoints (`checkpoint.json`, `disk.img`, `machine.json`, and `nvram.img` for OS X) |
| `/var/lib/retroboot/roms/` | Root-only (`0700`/`0600`) verified ROM store (`<sha256>.rom` for Quadra 800, `ati-radeon-9800.rom`, `ati-radeon-7000.rom`, `pippin.rom`) |
| `/var/lib/retroboot/share/` | Host folder backing **RetroBoot Share** (`NAME`, `NAME.rdump`, `NAME.idump`, `Printed PDFs/`, `USB Drives/`) |
| `/var/lib/retroboot/media/` | Registered Media Library (CD images, archives, disk images) |
| `/var/lib/retroboot/network/connections/` | Root-only (`0700`/`0600`) NetworkManager Wi-Fi keyfiles |
| `/var/lib/retroboot/ssh/` | Developer Tools key-only SSH state (`authorized_keys` `0600`, dedicated Ed25519/RSA host keys when `retroboot-dev-ssh.service` is active) |
| `/var/lib/retroboot/bluetooth/` | BlueZ pairing store (`0700`), bind-mounted at `/var/lib/bluetooth` |
| `/var/lib/retroboot/state/` | Pairing secrets, TLS cert/key, `known-good.json`, `startup-icon.rbi`, `startup-timing.json`, `airport-names.json` |
| `/var/lib/retroboot/logs/` | Persistent `lifecycle.jsonl`, `hostd.log`, `guest-serial.log`, `evidence/<id>/`, `bundles/<id>.tar.gz` |
| `/var/lib/retroboot/update/` | Software Update `state.json`, `incoming/*.rbu`, and per-build `settings/<build_id>/` snapshots |
| `/var/lib/retroboot/downloads/` | Cached/resumable catalog `.tar.gz` and `.part` downloads |
| `/var/lib/retroboot/assets/platinum/` | Extracted Platinum UI assets (never shipped in Git or base OS) |

### Read-Only System Slot (`/usr/lib/retroboot/`, `/etc/retroboot/`)

| Path | Purpose |
| --- | --- |
| `/usr/lib/retroboot/bin/rb-presenter` | DRM/KMS display compositor and input router (C) |
| `/usr/lib/retroboot/bin/rb-splash` | Initramfs early checkerboard splash binary |
| `/usr/lib/retroboot/hostd/` | `hostd` and `guest-launcher` Python package (`retroboot`) |
| `/usr/lib/retroboot/qemu/` | Pinned PowerPC Classic & Pippin emulator (`qemu-system-ppc`, `-M pippin`, OpenBIOS, `qemu_vga.ndrv`, `ndrvloader`) |
| `/usr/lib/retroboot/qemu-osx/` | Pinned PowerPC G4 Mac OS X emulator runtime (`openbios-ppc-osx`, `macosx-flash-seed.img`) |
| `/usr/lib/retroboot/qemu-g5/` | Pinned Power Mac G5 (`PowerMac7,3`) emulator runtime (`qemu-system-ppc64`, `openbios-ppc64-g5`, Radeon 9800 GL 3.3 Core) |
| `/usr/lib/retroboot/qemu-m68k/` | Optional 68k Quadra 800 emulator (`qemu-system-m68k`, `mac_qfb.rom`, `classicvirtio-68k.rom`, `q800-pram-seed.img`) |
| `/usr/lib/retroboot/qemu-x86/` | Pinned x86 Windows PC emulator runtime (`qemu-system-i386`, `bios-256k.bin`, `acpi-rb-battery.aml`) |
| `/usr/lib/retroboot/qemu-ndrv/` | RetroBoot video driver overlay (`qemu_vga.ndrv`, `manifest.json`) |
| `/usr/lib/retroboot/qemu-classicvirtio/` | RetroBoot `classicvirtio` shared-folder loader overlay (`ndrvloader`, `manifest.json`) |
| `/usr/lib/retroboot/win98-theme/` | Local Windows 98 panel theme assets (`RBUI_THEME_WIN98` when `startup_style` is `"winpc"`) |
| `/usr/lib/retroboot/web/` | Static Web Management client |
| `/usr/lib/retroboot/webproxy/rbwebproxy` | Modern Web Helper translating proxy service |
| `/usr/lib/retroboot/apps/rbapps/` | Classic Mac media archive/volume inspection tools |
| `/usr/lib/retroboot/update/keys/` | Trusted Ed25519 Software Update public keys (`*.pub` and optional `revoked`) |
| `/usr/lib/retroboot/release.json` | Installed slot release metadata (`product`, `version`, `flavor`, `build_id`, `settings_schema`) |
| `/etc/retroboot/defaults.json` | Read-only image setting defaults |
| `/etc/retroboot/hostd.json` | Read-only image `hostd` configuration |

### Volatile Runtime State (`/run/retroboot/`)

| Path | Purpose |
| --- | --- |
| `/run/retroboot/display.sock` | `AF_UNIX` `SOCK_SEQPACKET` shared-memory display & input socket (QEMU ⇄ `rb-presenter`) |
| `/run/retroboot/presenter.sock` | `AF_UNIX` `SOCK_STREAM` JSON control socket (`hostd` ⇄ `rb-presenter`) |
| `/run/retroboot/remote.sock` | Frame tap and remote input socket for Web Screen (`rb-presenter` ⇄ `hostd`) |
| `/run/retroboot/airport.sock` | AirPort / Wi-Fi bridge socket (`hostd` ⇄ QEMU Hermes-I AirPort card or Windows ORiNOCO `11C1:AB20` card) |
| `/run/retroboot/power.sock` | Battery, lid, and sleep bridge socket (`hostd` ⇄ QEMU PMU or Windows `rb-battery`) |
| `/run/retroboot/qmp-control.sock` / `qmp-events.sock` | QEMU QMP sockets for `hostd` and `guest-launcher` |
| `/run/retroboot/guest/argv.json` & `status.json` | Structured QEMU argv and `guest-launcher` session state |
| `/run/retroboot/webproxy.json` | Generated Modern Web Helper configuration (consumed by `retroboot-webproxy.service`) |
| `/run/retroboot-webproxy/status.json` | Modern Web Helper status & request counters |
| `/run/retroboot/update/healthy.json` | Trial-boot health flag checked by `retroboot-slot-guard.service` |

---

## Network Ports & Protocols Reference

| Port / Socket | Protocol | Bind Scope | Purpose & Security Notes |
| --- | --- | --- | --- |
| **443 / TCP** | HTTPS & WebSocket (`wss://`) | `0.0.0.0` (when `management.web = on`) | Web Management UI, REST API (`/api/v1/*`), and Remote Screen WebSocket (`/api/v1/screen/stream`). TLS 1.2+ with per-device self-signed cert; requires paired `rb_session` cookie (`HttpOnly; Secure; SameSite=Strict`), `X-RetroBoot-CSRF`, and validated `Host`/`Origin`. |
| **80 / TCP** | HTTP | `0.0.0.0` | On LAN interfaces, issues `301`/`308` redirect to `https://` (`421` for unknown `Host`). Full API is served over plain HTTP on **loopback (`127.0.0.1` / `::1`) only** for local host tools (Remote Screen WebSocket always requires TLS). |
| **8080 / TCP** | HTTP Proxy (`rbwebproxy`) | `127.0.0.1` (loopback) | Modern Web Helper translating proxy for vintage Mac browsers (`10.0.2.2:8080` inside QEMU user-mode NAT). Restricted to `rbguest` UID via `nftables`. |
| **8053 / TCP & UDP** | DNS Forwarder (`rbwebproxy`) | `127.0.0.1`, `::1` (loopback) | Modern Web Helper DNS responder used when intercepting guest web queries. |
| **515 / TCP** | LPD (RFC 1179) | Host loopback / guest NAT (`10.0.2.2`) | RetroBoot virtual printer queue (`retroboot`) for Mac OS 9 *LaserWriter 8* / LPR Desktop Printer (`Print to PDF` or CUPS forwarding). |
| **631 / TCP** | IPP (RFC 8010/8011) | Host loopback / guest NAT (`10.0.2.2`) | RetroBoot virtual IPP printer for Mac OS X / LPR IPP clients; host CUPS daemon itself communicates strictly over Unix socket `/run/cups/cups.sock`. |
| **9100 / TCP** | AppSocket / JetDirect | Host loopback / guest NAT (`10.0.2.2`) | Raw PostScript / PDF print stream listener for RetroBoot virtual printer. |
| **445, 139 / TCP** | SMB1 (`win_share.py`) | Loopback-only (`10.0.2.4` via SLIRP `guestfwd`) | Maps `\\10.0.2.4\RETROBOOT` (`Z:` inside Windows 3.11/95/98 guests) directly to `/var/lib/retroboot/share/`. |
| **5353 / UDP** | mDNS / DNS-SD (Avahi) | LAN multicast | Publishes `<hostname>.local` (auto-disambiguates to `retroboot-<4hex>.local` on conflict) and browses network printers (`_ipp._tcp`, `_ipps._tcp`, `_pdl-datastream._tcp`, `_printer._tcp`). |
| **22 / TCP** | OpenSSH (`retroboot-dev-ssh.service`) | `0.0.0.0` (only when unlocked & enabled) | Disabled and stopped by default on Product builds (`ssh.service` remains masked). When enabled in hidden **Developer Tools** (`#/developer`) with a valid public key, accepts key-only authentication (`PasswordAuthentication no`, `AuthenticationMethods publickey`). |
| **QEMU NAT `10.0.2.0/24`** | User-mode NAT (`slirp`) | Guest `rbguest` UID | Default guest network (`network.guest = nat`). Permanent `nftables` table `inet retroboot_guest` permits `rbguest` access **only** to DNS (`53`, `8053`), Modern Web Helper (`8080`), and virtual printer ports (`515`, `631`, `9100`) on local host addresses—blocking `443`, `80`, SSH, and loopback services with TCP RST / ICMP admin-prohibited. |

---

[← Previous](11-updates-recovery-and-troubleshooting.md) · [Table of Contents](README.md) · [Next →](13-apple-bandai-pippin.md)
