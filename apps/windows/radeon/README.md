# Private Windows 95 and 98 SE Radeon images

Use a new offline copy with the ATI driver already installed and the PC Radeon 7000 primary in slot 2. The tested Windows 95 OSR2.5 profile used driver 9031 and adapter 0002. Windows 98 SE used 9165 and 0001. Verify the adapter number in the private image's Display registry branch. These are separate profiles from the stock Windows VGA catalog. Keep the original disk, PC video BIOS and installed driver private.

On Linux, install mtools and the i686 MinGW cross compiler. Set the input disk and driver SHA-256 values from your private fixture records. The disk uses a FAT partition at byte 1048576. The output must be new. Use an absolute private work directory.

```sh
mkdir -m 700 "$WORK/helper"
OUT="$WORK/helper" sh apps/windows/radeon/build-helper.sh 98
python3 apps/windows/radeon/stage.py --windows 98 --adapter 0001 \
  --source "$SOURCE" --disk-sha256 "$DISK_SHA" --driver-sha256 "$DRIVER_SHA" \
  --helper "$WORK/helper/RBDISP9X.EXE" --output "$WORK/test.img" --quake3
```

To build a **private** RetroBoot archive, replace `--output "$WORK/test.img"`
in the staging command with `--machine-dir "$WORK/pc"`. Choose a new
directory. The builder writes `disk.img` and `config.json` with the
corresponding Windows profile and `"win9xDisplay": "radeon7000"`.
Then run the following command with enough space for a temporary
extracted disk.

```sh
python3 guest/build/catalog_archive.py "$WORK/pc" "$WORK/pc.tar.gz" --verify "$WORK"
```

Use a PC build with Radeon archive support and the verified 36 KB PC
BIOS. The archive contains Windows and the installed driver. Keep it
out of source control and public release assets. The BIOS is installed
separately. An older importer may discard the adapter selection.

## Preparing future Windows 95 and 98 SE downloads

Install both the ATI Radeon 7000 and 3dfx Voodoo2 drivers and keep the
standard VGA desktop driver. Set `"win9xDisplay": "radeon7000"` in both
the archive's `config.json` and the official catalog entry. The installer
uses the catalog field to fetch the separate BIOS with the user's consent.
The disk template tells Startup Disk that the ATI driver is present.
The original 7.7 downloads also have a catalog ID fallback.

Before publishing a revision, boot a writable copy in Automatic, ATI,
Voodoo2 and None. Switch back to ATI on the same disk. Check the desktop
size, pointer, keyboard input and clean shutdown on every boot. Verify
the selected 3D device with the Windows graphics probe and check that
None has no 3D HAL. Keep a new driver or SYSTEM.INI binary out of the
startup repair allowlist until it has been tested separately.

For a private Windows 98 SE DOS return test, append `--trace-vga` after
`98` when building the helper. Attach a separate QEMU debugcon log to the
test session. The helper writes a startup line and the status of each
desktop repaint request. Omit the flag for a regular image. See the
[VGA handoff check](../../../docs/dev/windows-radeon.md#repeated-mode-changes-on-windows-98-se).

Omit `--quake3` unless the demo is already installed at C:\Q3ADEMO on the matching Windows 98 factory volume. The additional Games shortcut uses system OpenGL at 1024 × 768. The 3dfx shortcuts remain unchanged. The optional `--dma` flag applies only to the pre-DMA Windows 98 factory layout with its original first-boot registry importer. For Windows 95 select 95 in both steps, select the actual adapter and omit the optional switches.

Use `--single-model` with `--quake3` to limit pauses when new opponents join. This adds `+set cg_forceModel 1` to the shortcut. All players use the same model. The game can save this setting. Use `/cg_forceModel 0` in the console to restore different player models and remove the option from the shortcut to keep them on the next launch.

Use `--quake3 --bot-match` on a fresh demo installation to add **Quake III Bot Match (Radeon)** alongside the regular launcher. This starts a local free-for-all on q3dm7 with individual player models, system OpenGL and 1024 × 768. The game loads six appearances before filling the match with bots. Expect a longer start. The match lasts ten minutes or 50 frags. This option sets `cg_forceModel 0` even if the regular launcher specifies `--single-model`.

Use `--quake3 --local-play` for **Quake III Local Play (Radeon)**. The shortcut opens the demo menu with system OpenGL, binds to loopback and keeps the saved video mode. Each map loads six free-for-all appearances before restoring the selected player. It does not select a map, add bots or delay opponents already joining a game. Loading takes longer. Other skins and team colors can still cause pauses. The launcher sets `cg_forceModel 0`, `cg_deferPlayers 0`, `com_maxfps 125` and `timedemo 0`. Use the regular shortcut for network games.

You can install both options together on a fresh image. The builder reserves `rb3bots.cfg` and `rb3warm.cfg` for Bot Match, `rb3local.cfg` and `rb3load.cfg` for Local Play. Both save current settings to `C:\Q3ADEMO\DEMOQ3\rb3prefs.cfg` and read them back after cycling appearances. This file can include player information and key bindings. Keep it private. The game may save match settings in its normal configuration. See the [join tests](../../../docs/dev/windows-radeon-games.md#quake-iii-player-preloading).

For an expanded Windows 95 image, build the 95 helper and use `--windows 95 --adapter 0002 --expand-modes` with the tested 9031 installation. Omit the 98-specific options. The builder checks the installed driver digest and the 9031 code layout. It assigns 32 entries to restrictions and 48 to custom timings while preserving the space for both lists. This option applies only when preparing a new disk.

For more integer scaling choices, use `--scaled-modes` in place of `--expand-modes` on Windows 95 (9031) or Windows 98 SE (9138). This profile keeps the 57 desktop sizes and adds 26, including 1720 × 720 for a 3440 × 1440 monitor at 2×. It assigns eight entries to restrictions and 72 to custom sizes. The driver supplies 1920 × 1080 and 1920 × 1200 without custom entries. The profile depends on the cleared restriction list in the new image. Do not apply the DLL by itself to an existing disk.

Use `--combined-modes` on a fresh image to keep the 97 earlier desktop sizes and seven portrait sizes together. The 104 choices include 2160 × 1350, 1440 × 2560 and 1600 × 2560. Select one mode profile. Windows 98 SE requires the 9138 display files. On either OS add `--wide-opengl` for direct OpenGL startup above 2048 pixels. Use a single Radeon adapter. The combined 9138 profile stores the custom list in the driver's automatic data segment. Windows 95 uses the existing space for restrictions and large desktops.

The builder updates timing records in a private copy of ATI2I9AG.DLL. It replaces redundant refresh rates above 100 Hz (85 Hz for `--scaled-modes` and 80 Hz for `--combined-modes`) and reduces blanking on the original 2048 × 1536 timing. The virtual display uses the CRT connection. The output is for the emulator only. Do not install these timings on a physical CRT. The script adds the ATI mode keys on first boot, then Windows removes the one-time registry file. The helper requests a 32-bit desktop and acknowledges only the live requested GDI size. Windows 98 needs a global mode update so Explorer follows the screen edge.

The combined profile supports up to 2560 × 1600 in landscape or 1600 × 2560 in portrait, with widths divisible by eight. Use host scaling for a 4K monitor. The driver does not change a game's built-in mode list.

Since RetroBoot 7.7.1, the PC installer can add up to eight sizes on Windows 95 or Windows 98 SE when installing a verified 7.7.0 download. It preserves every factory size. Connect the target display before importing the archive. This [one-time operation](../../../docs/dev/windows-radeon.md#panel-sizes-during-installation) runs on the extracted copy and does not apply to private builds with a different archive digest.

With the scaled or combined profile, add `--panel 2944x1856` to the staging command to reserve the Windows sizes for that panel. Repeat `--panel` for each display or rotation you want the image to support. The builder keeps the original 57 desktop sizes and replaces unused supplemental timings as needed. It prints each substitution as `OLD=NEW`. Pass those pairs to the mode probe with `--replace-mode OLD=NEW`. Omit `--panel` when assigning the slots manually. Changing the set of installed timings requires a new private image.

For a fixed Quake III size on a Windows 98 SE image with the expanded 9138 display profile, use `--quake3 --local-play --local-size 1472x928`. With `--panel`, the builder reserves that additional game size alongside the panel sizes. Otherwise select an installed desktop size. Add `--wide-opengl` if either dimension exceeds 2048. For example, use `--combined-modes --wide-opengl --quake3 --local-play --local-size 1440x2560` for a portrait display. The shortcut selects fullscreen and sets the custom size at startup. Omit both `--local-size` and `--local-wide` to follow the saved game settings.

For a fixed size narrower than 4:3, the builder compiles the [Local Play MiniGL driver](rbq3gl.c) with the i686 MinGW compiler and its OpenGL import library. For an image that uses the saved game resolution, add `--fit-menus` alongside `--quake3 --local-play`. Omit `--local-wide` in that case. The driver fits the menu on a narrow screen while the game fills the viewport. The demo uses software gamma in this configuration.

For the [optional Local Play download](../../../docs/manual/14-windows-311-95-98.md#local-play-on-narrow-screens), build just the two files from this directory. Use an empty output folder.

```sh
python3 - <<'PY'
from pathlib import Path
import menu_gl, stage
out = Path("local-play")
out.mkdir()
(out / "RBQ3GL.DLL").write_bytes(menu_gl.build())
(out / "Local Play.lnk").write_bytes(stage.link(
    stage.GAME, stage.GAMES, arguments=stage.local_args(fit_menus=True)))
PY
```

The builder adds `C:\Q3ADEMO\RBQ3GL.DLL` to the new disk and selects `r_glDriver rbq3gl` on the Local Play shortcut only. Keep the Windows OpenGL library, demo executable and data archive intact. Existing disks and the released 7.7.0 images keep their original shortcuts. See [portrait menu checks](../../../docs/dev/windows-radeon.md#portrait-menus-in-local-play).

Use the RetroBoot 7.7.3 emulator and presenter for mouse input. While Local Play is in front, the DLL requests relative PS/2 motion so that the game can recenter its pointer. Windows gets the USB tablet back after the game stops requesting it. This applies on landscape screens too when you build with `--fit-menus`.

For Windows 95 OpenGL above 2048 pixels, use `--combined-modes --wide-opengl` with the original 9031 installation. The builder checks the installed 9031 OpenGL library size and code layout and raises its format discovery limit to 2560 on the new disk. Use the matching emulator with support for [wide page flips](../../../docs/dev/windows-radeon.md#fullscreen-opengl-mode-changes). An earlier emulator can show a clipped or blank frame. Leave off `--wide-opengl` for desktop-only changes.

## Windows 98 SE low game resolutions

The optional `--display-9138 DIR --display-sha256 DIGEST` pair selects a private test profile. Start with an offline 9165 image. Supply the four unpacked display files and the RV100 setup information from a verified 4.14.01.9138 package under the lowercase names below. Keep both the package digest and the digest of this file list in the private fixture registry. Compute the latter once on the verified inputs with GNU coreutils.

```sh
cd "$DISPLAY_DIR"
sha256sum ati2cqag.dll ati2drag.drv ati2i9ag.dll ati2vxag.vxd setup.inf | sha256sum
```

Supply the recorded file list digest when staging. The regular `--driver-sha256` still checks the installed 9165 timing DLL. The builder modifies the 9138 timings on the new disk, keeps the installed OpenGL and Direct3D components, and adds the low resolutions separately from the desktop timings. It leaves the installed 3D registry selection intact.

Add `--queue-storage` to test returning from fullscreen DOS programs with the 9138 display files. This option checks the complete SHA-256 digest of the private queue library and keeps the saved list in the queue. It only changes the new Windows 98 SE image. Leave it off to retain the supplied library. See [Windows 98 SE DOS exit](../../../docs/dev/windows-radeon-games.md#windows-98-se-dos-exit).

Add `--expand-modes` with `--display-9138 DIR --display-sha256 DIGEST` for all 57 desktop sizes and the low game resolutions on one Windows 98 SE image. The builder verifies the display DLL layout and changes the limits of two adjacent lists from 40 each to 32 restricted and 48 custom entries. The combined size stays fixed. Use this only on the tested private image, which clears the factory restriction list. An unknown layout stops the build. Rebuild from the original to switch profiles.

Use the matching emulator with the Radeon ring pointer fix. Older builds can replay drawing commands and exit when a second game starts. Test the [low modes](../../../docs/dev/windows-radeon.md#check-low-resolutions) and a second game launch on each image. Keep the files and disk private.

## Validation

Use the matching x86 emulator build and PC video BIOS. Include the READY startup helper on the disposable test fixture. Start with an unobscured factory taskbar at the bottom of a 1024 × 768 desktop. Run from the source root with Pillow installed.

```sh
python3 -B -m unittest discover -s apps/windows/radeon
python3 emulator/tests/win9x/capture_modes.py --radeon-matrix --windows 98 \
  --qemu "$QEMU" --support "$SUPPORT" --rom "$PC_ROM" \
  --disk "$WORK/test.img" --output "$WORK/modes"
```

Match the capture options to the new disk.

| Windows | Display files | Extra capture options | Desktop sizes |
| --- | --- | --- | ---: |
| 95 | 9031 | None | 51 |
| 95 | Expanded 9031 | `--expand-modes` | 57 |
| 95 | Scaled 9031 | `--scaled-modes` | 83 |
| 95 | Combined 9031 | `--combined-modes` | 104 |
| 98 SE | 9165 | None | 57 |
| 98 SE | 9138 | `--display-9138` | 51 |
| 98 SE | Expanded 9138 | `--display-9138 --expand-modes` | 57 |
| 98 SE | Scaled 9138 | `--display-9138 --scaled-modes` | 83 |
| 98 SE | Combined 9138 | `--display-9138 --combined-modes` | 104 |

The two 51-size profiles omit 1280 × 854, 1600 × 1000, 1600 × 1024, 1280 × 600, 1024 × 480 and 856 × 480. Both expanded profiles retain the original sizes. The probe also returns to 1024 × 768 after the last size.

To plan a new scaled image, supply one or more physical panel sizes in the orientation you use. From the source root run the following command.

```sh
python3 apps/windows/radeon/panel_modes.py --combined-modes 3440x1440 3200x2000 2160x2160
```

The planner uses RetroBoot’s Windows geometry for Automatic and 1× through 4×. It prints the selected profile and any `--replace-mode` options needed by both the builder and the probe. Review the substitutions before building. The planner preserves the original 57 sizes and all the requested panels’ grids. It allows 47 extra sizes with `--combined-modes` or 26 when invoked without that flag. It rejects requests beyond the profile or driver limits. An untested timing still needs a live check.

For a focused check, add `--only 1152x2048 1440x2560 1600x2560` to the `--radeon-matrix --combined-modes` probe. Use the same profile and substitutions as the image builder. The probe rejects sizes absent from that profile and always returns to 1024 × 768. Omit `--only` to run the full list.

For a specific display, pass the same `--replace-mode OLD=NEW` option to the builder and the probe. On a 57-size image, `--replace-mode 1128x752=1720x720` reuses one custom timing for a 3440 × 1440 monitor at 2×. Repeat the option for additional displays. The builder keeps the standard desktop sizes and does not silently remove any other configured size. The private lab also tested `896x1440=1472x928` and `640x960=832x1280` on the same disk. Use a fresh disk for each profile.

On a separate unexpanded 9138 disk we tested these six substitutions together. Each removes the size on the left and adds the size on the right. Select only the ones needed for the target display.

```sh
--replace-mode 896x1440=1280x854 --replace-mode 640x960=1600x1000 \
--replace-mode 2256x1504=1600x1024 --replace-mode 1128x752=1280x600 \
--replace-mode 1368x912=1024x480 --replace-mode 720x1280=856x480
```

For a RetroBoot 7.7.3 Windows 95 or 98 SE panel test, use a fresh verified installation with the target monitor attached. The installer can extend the 9031 or 9165 OpenGL limit and assign 128 MiB for large modes. For 9031, verify that the launcher also requests a 256 MiB BAR so each aperture covers all 128 MiB. Check the registered panel modes and `radeon_large_gl` before testing a size above 2560. The Python helper `local_args(size, fit_menus=True)` can select an installed panel size up to 3840 × 2160 or 2160 × 3840 on that prepared copy. Use the exact width, including any final one to seven pixels. Include `RBQ3GL.DLL` for this shortcut. The factory `--local-size` option still requires a width divisible by eight and a mode in the factory profile.

Use widths divisible by eight and a minimum of 640 × 480. The maximum is 2560 × 1600 in landscape and 1600 × 2560 in portrait with the combined profile. The older profiles limit portrait height to 1920. The driver may still reject an individual mode or pan a larger desktop. Verify each new combination with the guest running. Desktop timings do not add game modes to Quake III.

For [Widescreen Local Play](../../../docs/dev/windows-radeon-games.md#widescreen-local-play) at 1920 × 1080 or 2048 × 1152, use the saved Quake III custom mode. Above 2048 pixels, choose an installed timing on a fresh Windows 98 SE image with an expanded, scaled or combined 9138 profile.

* Add `--wide-opengl` to let a new OpenGL process start directly at the wide size. This changes the pixel format size limit in the installed 9165 `ATIO9XXX.DLL` on the output copy only. The builder checks the library size and the digest of the headers and executable sections. Use it with the matching RV100 emulator that handles compact back buffers and eight-row alignment. Keep `--quake3 --local-play` to use the saved resolution.
* For an image with the original OpenGL library, `--quake3 --local-play --local-wide 2560x1600` reserves `rb3wide.cfg`. This shortcut starts at 1024 × 768 and switches to the configured size on each launch. It overrides the saved resolution. The regular and Bot Match shortcuts keep their settings.

Test [OpenGL startup and mode changes](../../../docs/dev/windows-radeon.md#fullscreen-opengl-mode-changes) separately from the desktop timings.

The probe checks the resize serial, two visible screen captures, the settled Start button position, a return to 1024 × 768, Start menu response and shutdown. Use `MODEINFO.EXE` separately for GDI enumeration. Windows 95 and 98 SE may accept a timing through ChangeDisplaySettings even if EnumDisplaySettings omits it. Check physical frame cadence using the [game procedure](../../../docs/dev/windows-radeon.md#extended-desktop-and-game-tests).

Windows 98 SE can hang when a fullscreen DOS program exits. Keep the standard VGA configuration on machines that need reliable DOS switching.
