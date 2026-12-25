[← Previous](10-creating-and-serving-images.md) · [Table of Contents](README.md) · [Next →](12-settings-reference.md)

# Chapter 11 — Updates, Recovery, and Troubleshooting

**Run from USB** supports Software Update on sticks set up with the 7.6.1 PC ISO or later. Choose **Ctrl+Alt+Delete → Software Update → Check for Updates → Download and Install**. Save your work and choose **Restart to Update**. Keep the USB stick connected until startup finishes. Allow at least 2 GiB free for a typical PC update. Your systems, files and settings stay on the stick. Clean Update is unavailable in portable mode. After a successful update, **Go Back** starts the previous version with the same data.

A 7.6.0 stick requires a [one-time upgrade](../guide/usb-760.md). Reflashing a used stick erases its contents.

### Windows stops at startup on RetroBoot 7.7.1

If an x86-64 PC or Intel Mac reports **Windows stopped unexpectedly** within seconds of starting Windows 3.11, 95 or 98 SE, check the RetroBoot version in **Overview**. In 7.7.1 the emulator can’t read some of its built-in firmware files. The fix applies to all installed Windows disks.

1. Press **Ctrl+Alt+Delete** and open **Software Update**. In a paired browser, choose **Software Update** or **Updates**. Windows can stay stopped.
2. If the update isn’t listed, choose **Check for Updates** or **Check Again**. For RetroBoot **7.7.2** or later, choose **Download and Install**. Leave **Clean Update** off. It erases machines and files.
3. Choose **Restart to Update** and confirm. If Windows doesn’t start automatically, choose **Start Windows** in **Overview**.

<img src="../images/manual/web-win98-update.png" width="760" alt="Software Update in a paired browser with RetroBoot 7.7.1 installed and Download and Install available for 7.7.4">

*Paired browser example with simulated data. Choose **Download and Install** under **Update Server**.*

Keep your Windows disk. You don’t need to download Windows again or replace the Radeon video BIOS.

### Windows 98 SE times out before the desktop appears

If Windows 98 SE shows no graphics after three minutes with hardware virtualization active, RetroBoot 7.7.3 and later retry once in **Compatibility** mode. Let the retry finish. If Windows shows its startup menu, select **Normal**.

This works in **Automatic** and **Prefer hardware virtualization**. The retry leaves your processor and graphics settings unchanged. The next time you start this PC, RetroBoot uses your saved choices.

If you keep seeing the delay, save **Compatibility** for this disk.

1. With Windows stopped, open **Ctrl+Alt+Delete → Startup Disk** or **Storage & Media** in a paired browser.
2. Select the Windows 98 SE disk and open **Options…**. Set **Processor mode** to [**Compatibility**](14-windows-311-95-98.md#choosing-the-windows-98-se-processor-mode) and choose **Save**. Keep the current graphics card.
3. Start Windows again. When the desktop appears, open **Start** to check that Windows responds.

Compatibility can run more slowly and affects only the selected PC. If the problem continues, open **Diagnostics** and choose **Capture Evidence** on the computer or **Collect Evidence** in the browser.

### The Windows pointer looks like a striped square

On a PC running Windows 95 or 98 SE with Radeon graphics, a large striped square can follow the mouse in place of the arrow. RetroBoot 7.7.4 corrects the pointer, including the I-beam in Windows 95 text fields. Keep your existing Windows disk and graphics settings. You don’t need to edit the Windows registry.

1. Save your work. Open **Ctrl+Alt+Delete → Software Update → Check for Updates**.
2. Choose **Download and Install** for RetroBoot **7.7.4** or later. Leave **Clean Update** off. Choose **Restart to Update** and confirm.
3. Start Windows. Check for an arrow on the desktop and an I-beam over the text area in Notepad.

### The mouse does not move in Windows 95 Base

If the pointer works in RetroBoot but stays still in Windows 95 Base v5, install RetroBoot 7.7.3 or later using **Software Update**. Leave **Clean Update** off. Start that Windows disk again.

On affected Radeon downloads, RetroBoot restores the missing mouse driver entry in `C:\WINDOWS\SYSTEM.INI` and keeps the original as `RBMS95.OLD`. It checks the original settings file and driver first. If either file has been customized, RetroBoot leaves it alone.

### Windows disks

Use RetroBoot 7.7.4 or later for the [Windows 95 and 98 SE Radeon editions](14-windows-311-95-98.md#radeon-7000-pci) on an x86-64 PC. To switch an older installation to Radeon, install a new edition as a separate PC and copy your files. An update alone leaves the existing video adapter and Windows driver in place. Raspberry Pi and Gemini retain the earlier VGA editions. All eight include mouse wheel support. Windows 3.11 Base v3, Deluxe v4 and Mega Deluxe v3 also include the idle driver. A normal RetroBoot update preserves your installed disks. On an older disk, [add the mouse wheel helper](14-windows-311-95-98.md#existing-windows-installations) or [install the Windows 3.11 idle driver](14-windows-311-95-98.md#windows-311-cpu-use). For adjustable desktop sizes on an older Cirrus disk, install a new Windows 3.11 edition as a separate PC and copy your files.

A normal update keeps the device settings and saved games on each Windows disk. For Windows Logon and live resolution changes, install the current **Windows 95 Base** or **Deluxe** edition as a separate PC after updating. Copy your files before removing an older installation. Use Display Properties inside Windows on a v1 disk.

Updating the host corrects the Windows 98 AudioPCI playback rate. Windows 98 SE Deluxe v6 includes the **LEGO Island** sound fix. If an older disk has audio gaps, [run the sound update in Windows](14-windows-311-95-98.md#lego-island-sound) after updating RetroBoot. You can keep your installed disk. Deluxe v6 also includes the earlier Quake II Test and Need for Speed II SE sound fixes. Download Windows 95 Deluxe v4 for Encarta 97 or Windows 98 SE Deluxe v6 for Encarta 98. Both open from the desktop without a CD. Keep the older disk until you have copied your saved games and documents.

System updates write to a separate, inactive system slot. If the new version fails to start, RetroBoot can return to the previous version. See [Trial boot and rollback](#staging-live-progress-trial-boot-and-rollback).

---

### A System 1.1 disk needs repair

A disk last used on an older version can still show a repair prompt. Review it in Finder. RetroBoot leaves the decision to you. To prevent unfinished writes, use **Shut Down** or **Restart** and wait for the disk icons to dim before turning off the computer.

### Classic Mac OS does not shut down

Save any open documents and dismiss application alerts. If the Mac has just started, allow time for Startup Items to finish. A control panel or web request waits for the Mac’s power dialog. If the dialog disappears before confirmation, check the desktop and request **Shut Down** again.

### Game audio and display checks

- If Quake on Mac OS 9.2.2 returns to 640×480, [check the memory assigned to Quake](06-display-and-3d-graphics.md#quake-on-mac-os-922-mega-deluxe-v7).
- On System 6.0.8, Brickles 7.0 can run through five balls in under two seconds. The game’s Slower setting and the host CPU limit did not fix the timing or sound in testing. Glider+ responded normally on the same system.
- On a Quadra running System 7.1, color depth can change immediately. If a new resolution does not take effect, save your work and restart the guest. We tested 800×600 and 640×480.
- If a shutdown request on a Quadra running Mac OS 8.1 opens Help, close Help and choose **Special → Shut Down** in the Finder. Updating RetroBoot corrects the menu selection when the power dialog does not appear.
- On Windows 3.11 or 95, select Sound Blaster effects and AdLib music in the game’s setup. On Windows 98, check the AudioPCI mixer and update the host before retesting.
- In Tiger Deluxe, the Quake III Arena intro may appear black or green while the music plays. Press Escape during the long movie to reach the next screen. Use your own license key when prompted.
- If Power Mac G5 audio drops out, stop other demanding workloads and replay the same passage. In the G5 machine’s options, try **Processors → 1 CPU**, save and restart the guest. This reduced interruptions on Tiger in testing. If performance gets worse, restore the previous value. The default is **2 CPUs**.
- In Mac OS X Panther, a resolution change can leave part of the desktop temporarily undrawn. Wait for the screen to settle before clicking. If it stays incomplete, return to the previous resolution.

### Tiger opens at a low resolution

Check **Display & Input** for the main display and guest screen. Use **Automatic** for pixel size and **Best for this display** for the startup screen. If a KVM limits the main display, connect the monitor or select its input before starting Mac OS X again. If Tiger still opens at 848 × 480 or 800 × 600, choose a supported size in **System Preferences → Displays**. Keep the current physical display mode if it already matches your monitor.

### A window is on a disconnected monitor

Wait for the combined view or open **Screen** in the paired browser. Move the window back to the main screen. To stop extending, use the recovery keys (normally **Ctrl+Alt+Delete**), open **Display & Sound → Displays**, choose **Mirror** and restart the Mac. If you selected a missing connector, choose **Automatic**. A new connector or output resolution reverts after 15 seconds without confirmation.

### Blank browser screen after starting without a monitor

Open **Screen** in a browser that was paired before startup. Choose **Recovery…** to check the guest state. If the browser needs a pairing code, reconnect a display and open **Network & Web Access** on the computer.

### Windows 3.11 starts at the wrong size

On a disk with the RetroBoot display driver, press **Ctrl+Alt+Delete** and open **Display & Sound → Monitor**. Choose **640 × 480** and restart Windows. You can also use **Display & Input** in a paired browser. If a previous startup never reached its requested size, RetroBoot tries VGA on the next start. A temporary VGA start leaves the saved size unchanged. For an older disk without the desktop list, use Windows Setup.

### Windows shows 100% at the desktop

Check [Windows CPU use](14-windows-311-95-98.md#checking-windows-cpu-use) in **Speed Limit**. A screen saver or game can keep running even when you are not using the keyboard. Dismiss the screen saver and close the game before checking again. Windows 98 SE can also keep a single processor busy while waiting for an interrupt. The updated PC emulator reduces that polling on existing disks. Keep the Windows 3.11 idle driver off Windows 95 and 98.

### Windows 98 shows a blinking cursor after sitting idle

On older versions, Windows 98 SE can enter standby and fail to wake. If you can still use Windows, save your work and install RetroBoot 7.1.3 or later from **Software Update**. On a frozen desktop, press **Ctrl+Alt+Delete** to open RetroBoot. Try a normal restart first. Force Restart can lose unsaved changes.

The update removes **Stand by** from the Windows shutdown dialog. You can still set monitor and hard disk timeouts under **Control Panel → Power Management**. The host computer’s own power settings are unchanged.

### Laptop and Pi checks

- If the computer stays awake with the lid closed, check **Battery → On battery** and **Plugged in**. Choose **Sleep computer** for the power source in use. Check the external display override and let any active update or copy finish. If opening the lid does not wake the laptop, briefly press its power button. Use **Keep running** if your laptop cannot resume reliably.
- If a sleeping laptop disappears from the browser, open the lid and wait for the network to reconnect. [Lid settings](05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays) apply across all startup disks.
- If the fan runs while a classic Mac is idle, move the pointer to dismiss the animated screen saver. Compare fan noise after a minute at the Finder. To reduce sustained CPU use, change the screen saver in the guest.
- For a slow trackpad or TrackPoint, try **Keyboard & Mouse → Pointer speed → 1.5×**. Test the speed in the panel before choosing **Apply**. Adjust **Mouse DPI** only for a separate mouse.
- If a trackpad works in Finder but cannot move through Mac OS 9 game menus, enable **Keyboard & Mouse → Legacy mouse tracking**, then restart Mac OS. Check that USB Overdrive is installed on the startup disk.
- If an older Pi stops at startup with HDMI unplugged, connect an audio-capable display or a USB audio device. Update to 7.1.3 or later. The guest can then start without a local audio device. Listen through **Screen** in the paired browser.
- On a Pi Zero 2 W, select **Automatic** in Sound and use **Test Sound**. Check the display volume and that the mini-HDMI cable reaches a display that supports audio. If the display has no speakers, try USB audio.

## Software Updates

A normal update replaces RetroBoot and its emulators while keeping your machines, documents, Wi-Fi networks and settings.

<table>
<tr>
<td><img src="../images/manual/panel-software-update.png" width="410" alt="Software Update window in the RetroBoot local panel"></td>
<td><img src="../images/manual/web-update.png" width="410" alt="Software Update page in the RetroBoot web interface"></td>
</tr>
</table>

### Signed Ed25519 `.rbu` Bundles

Every RetroBoot update is packaged as an uncompressed POSIX tar bundle ending in `.rbu`—for example `retroboot-update-7.7.4-product.rbu` (x86-64 PC), `retroboot-update-7.7.4-rpi-product.rbu` (Raspberry Pi 4/5/400), `retroboot-update-7.7.4-rpi-zero2w-product.rbu` (Raspberry Pi Zero 2 W), or `retroboot-update-7.7.4-gemini-product.rbu` (Planet Gemini PDA). Each bundle contains four members in strict order:

1. `manifest.json` — version, `build_id`, flavor (`product` or `debug`), `min_version`, `settings_schema`, kernel arguments, and payload hashes.
2. `manifest.sig` — an **Ed25519** signature (`retroboot-update-sig/1`) over the exact bytes of `manifest.json`.
3. `root-files.json.gz` — gzipped manifest of every file, mode, owner, symlink, and SHA-256 in the new root filesystem.
4. `root.sqfs` — XZ-compressed SquashFS root image.

Before writing anything, `hostd` verifies `manifest.sig` against trusted public keys in `/usr/lib/retroboot/update/keys/*.pub` (checking any `revoked` list), verifies compatibility with your installed architecture, flavor, and `min_version`, and later re-verifies every extracted file on disk against `root-files.json.gz`.

### Update Architecture by Platform

| Platform | Mechanism | Rollback / Recovery |
| --- | --- | --- |
| **x86-64 PC & Intel Mac** | Dual A/B ext4 system partitions (`RBROOT_A` and `RBROOT_B`, 3 GiB each) controlled by GRUB (`grub/retroboot/slots.env`, `slot-a.cfg`, `slot-b.cfg`). `RBDATA` (`/var/lib/retroboot`) is shared and never reformatted. | Automatic GRUB fallback if the trial boot fails; manual **Go Back to …** anytime. |
| **Raspberry Pi 4, Pi 5 & Pi 400** | Dual A/B GPT system slots controlled by `retroboot/slots.env` and the Raspberry Pi firmware's one-shot `tryboot.txt` (`systemctl reboot "0 tryboot"`). | Automatic fallback to the active `config.txt` slot if trial fails; **Go Back to …** or second-card migration. |
| **Raspberry Pi Zero 2 W** | Dual A/B system slots on a **4-partition MBR layout** (`p1` FAT32 boot, `p2` `RBROOT_A`, `p3` `RBROOT_B`, `p4` `RBDATA`) controlled by `retroboot/slots.env`, MBR `PARTUUID`s, and `tryboot.txt`. *(Older 3-partition Zero 2 W cards must be flashed once to gain `RBROOT_B`, optionally migrating `RBDATA` with `image/rpi/scripts/migrate-data.sh`.)* | Automatic fallback to the active slot if trial fails; **Go Back to …** anytime. |
| **Planet Gemini PDA** | Dual A/B system directories inside `PARTNAME=linux` (`a` = `/retroboot`, `b` = `/retroboot-b`) with shared persistent data (`/retroboot-data` bind-mounted onto `/var/lib/retroboot`), `/.retroboot-slots.env` (+ `.bak`), and `boot.img` sync (`6.2.0+` initrd). Upgrading a pre-6.2.0 install requires a one-time `sudo sh gemini-install.sh --keep-data --activate` from Gemian. | Automatic initrd fallback to the active slot if trial fails (`rb_tries=0`), **Go Back to …**, `sudo sh gemini-install.sh --rollback previous` from Gemian, or automatic fallback to Gemian after 3 failed boots. |

### Three Ways to Deliver an Update

When you open **Software Update** on the computer, RetroBoot checks for updates. It skips this check if it ran within the last ten minutes or an update is ready to install. In a paired browser, choose **Check for Updates**. RetroBoot waits for you to start the download.

1. **Update Server (`https://`):**
   On **Ctrl+Alt+Delete → Software Update…** (or the web **Software Update** page), choose **Check for Updates**. By default, RetroBoot checks the public RetroBoot update feed (`https://mcchord.net/retroboot-downloads/feed.json`, which separates PC `updates` from Raspberry Pi and Gemini `platform_updates` matched strictly by architecture, board, and model), or uses your RetroBoot downloads sign-in / custom `https://` feed URL (`update.url`, `retroboot-feed/1` JSON format). Click **Download and Install** when a newer matching bundle appears.
2. **Web Upload:**
   In a paired browser, open **Software Update**, click **Choose Update File…**, and select a downloaded `.rbu` file.
3. **USB Disk:**
   Copy the `.rbu` file to the top level of a USB flash drive or inside a `RetroBoot/` folder on the drive, and plug it in. RetroBoot polls removable partitions every 10 seconds (`update_usb_poll_s`), or click **Look Again** in the web UI. Choose **Install from USB Disk**.

### Staging, Live Progress, Trial Boot, and Rollback

```mermaid
stateDiagram-v2
    [*] --> Committed_A : "Active Slot (rb_active=a)"
    Committed_A --> Writing_B : "Install .rbu (guest can stay running)"
    Writing_B --> Staged_B : "Files verified & host state carried"
    Writing_B --> Committed_A : "Power loss or verify error (slot A untouched)"
    Staged_B --> Committed_A : "Don't Install clicked"
    Staged_B --> Trial_B : "Restart to Update (rb_next=b, rb_tries=1 / tryboot)"
    Trial_B --> Committed_B : "Guest shows content or waits in the panel"
    Trial_B --> FellBack_A : "Guard 300s timeout, guest failure, or power cut"
    FellBack_A --> Staged_B : "Try Again offered"
    Committed_B --> Committed_A : "Go Back to Previous Version"
```

1. **Background staging with live progress:**
   The guest can stay running or stopped. `hostd` formats the inactive slot (`mkfs.ext4`), copies `root.sqfs` at idle CPU/I/O priority (`ionice -c 3 nice -n 19`, bandwidth-limited to `32768 KB/s`), verifies every file, carries over host identity/Wi-Fi/SSH keys, and updates `slots.env`. Both the local panel and web UI display live transfer speed and ETA (`TransferMeter`).
2. **Restart to Update:**
   Leave **Clean Update** unchecked to keep your machines, files and settings. Choose **Restart to Update** and confirm. RetroBoot asks the running system to shut down. Save any open documents. RetroBoot waits for the machine to stop and release its disks before it schedules a single trial boot. **Don’t Install** removes the pending update.
3. **Trial boot and health commit:**
   `retroboot-slot-guard.service` monitors the new slot with a **300-second** boot deadline. `hostd` commits the new slot (`rb_active=<new>`, `rb_next=""`, `rb_tries=0`, `rb_other_ok=1`, writes `/run/retroboot/update/healthy.json`) as soon as either:
   - The selected system shows its first screen content (`guest_content`), or
   - The local panel stays open with the selected system deliberately stopped or paused and no startup failure (`update_panel_health_s`).
4. **Automatic rollback and Go Back:**
   If the selected system fails to start, the trial crashes, power is lost or the 300-second deadline expires, RetroBoot starts the previous version on the next boot and offers **Try Again**. A normal update keeps all machines and settings. At any time later, you can choose **Go Back to \<version\>…** (or **Switch to \<version\>…** to return forward).
5. **Updating via the Installer USB Disk:**
   Systems running very old builds (pre-0.3.0) or unslotted installs can boot the RetroBoot installer medium, select the existing RetroBoot disk, and choose **Update** (next to **Erase and Install…**) to upgrade in place while preserving Macs, documents, and settings. *(Verified across 17 lab VM tests including forced power cuts and bad signatures in `image/reports/update-2026-10-11.md`; forced rollback behavior on real laptop firmware has not been tested in the lab yet.)*

---

## If shutdown blocks the update

1. Choose **Cancel** to leave the update ready. If the machine finishes shutting down later, open **Software Update** again to restart. Cancel cannot undo a shutdown the guest already accepted.
2. Check the guest display or open **Screen** in the paired browser. Wait for startup or disk activity to finish. Save your work and close any dialogs. On Windows 3.11, return to Program Manager. On Mac OS X, wait for the menu bar.
3. Choose **Try Again** if the warning is still open. Otherwise choose **Restart to Update** again.
4. If the machine remains stuck, choose **Force Shut Down…**. Check the machine name and the update mode. **Force Shut Down** loses unsaved work and can damage the disk. Even recently saved changes may be lost if the machine is still writing to disk. Confirm only if you accept that risk. **Cancel** is the default. A Clean Update also erases all machines and requires **Force Shut Down and Erase**.

| Shutdown blocked | Force confirmation |
| --- | --- |
| <img src="../images/manual/panel-update-blocked.png" width="400" alt="Cancel, Try Again and Force Shut Down for Windows 3.11 Deluxe"> | <img src="../images/manual/panel-update-force.png" width="400" alt="Force confirmation names the running guest and warns about unsaved changes and disk damage"> |

A changed session, update or erase choice invalidates an open confirmation. Reopen **Software Update** and review the current choice. If a machine crashes or its disk stays busy, check **Recovery** before trying again. A normal update preserves your machines and files. It cannot recover work lost during a forced shutdown.

## Clean Update (3.3.0+)

**Clean Update deletes every installed machine**, including Windows, Mac and Pippin disks. It also removes checkpoints, saved states, shared files, settings and browser pairings. RetroBoot keeps saved Wi-Fi networks and returns to Setup. Older versions may refer only to Macs in this warning. Leave **Clean Update** unchecked to keep your machines and data.

Back up important files to another device before erasing. In **Software Update**, select **Clean Update** before downloading or restarting. For a staged update, changing the checkbox saves that choice for the local panel and paired browsers. Check it again before confirming. To reinstall the current version, choose **Clean Update (version)…**. Confirm with **Erase and Update** only if you want to start over.

| Normal restart in Windows | Clean Update in Windows |
| --- | --- |
| <img src="../images/manual/win98-panel-restart.png" width="400" alt="Restart to Update keeps all machines, documents and settings"> | <img src="../images/manual/win98-panel-erase.png" width="400" alt="Erase and Update warns about all machines and defaults to Cancel"> |

| Category | Erased by Clean Update | Preserved by Clean Update |
| --- | --- | --- |
| **Machines & Disks** | `/var/lib/retroboot/machines/*`, `/var/lib/retroboot/checkpoints/*`, `/var/lib/retroboot/roms/*` | — |
| **Shared Files & Media** | `/var/lib/retroboot/share/*`, `/var/lib/retroboot/media/*`, `/var/lib/retroboot/downloads/*`, `/var/lib/retroboot/assets/*`, `/var/lib/retroboot/cache/*` | — |
| **Settings & Pairing** | `config/settings.json`, `config/settings.json.bak`, `state/known-good.json`, pairing secrets & TLS cert (`state/*`), `bluetooth/*`, `cups/*`, `update/settings/*`, `update/incoming/*` | `config/lab-auth.env`, `config/hostd.local.json`, `config/hostd.local.migrated`, `state/growdata.done`, `state/microcode.json`, `state/boot-network.json`, `update/state.json` (history) |
| **Wi-Fi & Host Identity** | `etc/machine-info`, `var/lib/alsa/asound.state`, `var/lib/systemd/backlight`, `var/lib/systemd/rfkill`; resets `hostname` to `retroboot` and `timezone` to `Etc/UTC` | **Saved Wi-Fi networks** (`/var/lib/retroboot/network/connections` & NetworkManager keyfiles), `etc/machine-id`, `etc/ssh/ssh_host_*`, `root/.ssh`, `var/lib/systemd/random-seed`, `var/lib/systemd/timesync/clock` |
| **Logs & Boot Art** | `logs/evidence/*`, `logs/bundles/*`; ESP `display.cfg`, generated `checker-*.png`, and `startup-*.cpio`/`.rbi` | Persistent logs (`logs/lifecycle.jsonl`, `logs/hostd.log`, `logs/guest-serial.log`, `/var/log/journal`), default checkerboard |

---

## Checkpoints & Disk Safety

RetroBoot protects your Mac OS disks with zero-copy XFS reflinks and automatic pre-repair snapshots:

- **Instant XFS reflink checkpoints:**
  Under **Ctrl+Alt+Delete → Startup Disk → Checkpoints…** (or **Storage & Media → Checkpoints** on the web), **Save Checkpoint** takes an instant snapshot under `/var/lib/retroboot/checkpoints/<machine>/<timestamp>/` using `cp --reflink=always`. Because reflinks share underlying disk extents on `RBDATA`, a checkpoint completes in seconds and consumes extra blocks only as the Mac modifies data later.
  - Checkpoints require a **clean shutdown**. If Mac OS is running on that machine, RetroBoot shuts Mac OS down cleanly first before copying.
  - For **PowerPC Mac OS X**, checkpoints save both `disk.img` and `nvram.img` (`schema: 2`), and **Restore…** uses Linux `renameat2(..., RENAME_EXCHANGE)` to swap the entire machine directory atomically so disk and NVRAM can never fall out of sync.
- **Automatic "Fresh Install" checkpoint:**
  Every Mac imported from a catalog or archive automatically receives a **Fresh Install** checkpoint (`kind: "fresh-install"`) immediately after import, giving you a permanent clean baseline.
- **Pre-repair safety snapshot & silent disk repair:**
  Whenever a previous session did not end cleanly (such as a power loss or **Force Stop**), RetroBoot automatically saves a **Pre-repair backup** (`kind: "pre-fsck"`) checkpoint before running offline `fsck.hfsplus` (PowerPC), `fsck.hfs` (68k), or `fsck.fat -a` (Windows PC FAT16/FAT32 disks) silently in the background. It also disables Mac OS's built-in *"This computer may not have been shut down properly"* dialog (`Smrt` resource / `Shutdown Check` file) so repaired volumes boot straight to the desktop without interruptions.
- **Broken-disk recovery dialog:**
  If offline `fsck` cannot safely repair a disk (`result == "failed"`), RetroBoot halts before launching QEMU and displays the **Disk needs recovery** alert (`corrupt-disk-recovery`) offering:
  1. **Restore Last Clean Checkpoint** (the most recent clean checkpoint before the failure)
  2. **Reset to Fresh Install**
  3. **Startup Disk…** (to switch to another Mac)

---

## Save state recovery

- **Mac OS is busy.** Quit the game and close any dialogs. In *Spectre Supreme*, you may need to press **Command+Q** twice to return to Finder. Try **Restore State…** again. A forced stop leaves the disk unclean. Start the Mac normally and shut down cleanly first.
- **Not enough space.** Allow room for memory and a disk copy during a save, and for the saved disk plus a checkpoint of the current disk during restore. Each restore keeps a separate **Before Restore State** checkpoint. Review old checkpoints before deleting any.
- **Incompatible state.** Use the original Mac, ROM, emulator build, RAM, display, input and network settings. Eject discs, disconnect additional drives and turn off Shared volume. Save progress inside the game before updating RetroBoot. A new emulator build can make the state unusable.
- **Interrupted save or restore.** Start the Mac normally. An unfinished save does not replace a completed one. If a restore stops during startup, RetroBoot checks for an unfinished disk exchange before starting that Mac again. To return to your previous files after a successful restore, use **Startup Disk → Checkpoints…** and choose the corresponding **Before Restore State**.
- **Privacy.** A state includes everything in Mac memory, which may contain passwords or open documents. Keep it on your computer. Use **Save States → Delete…** when you no longer need it.

## Recovery & Diagnostics

If Windows appears stuck, check **Screen** for a save prompt or a startup error. **Idle detected** alone cannot tell you whether Windows accepts input. Try opening **File** in Program Manager on Windows 3.11 or **Start** on Windows 95 or 98 SE. The local **Diagnostics** panel reports first video and any idle time. See the [timeline entries](09-web-management-and-remote-screen.md#92-complete-13-page-tour) before collecting evidence.

<table>
<tr>
<td><img src="../images/manual/panel-force-reboot.png" width="410" alt="Force reboot or restart confirmation alert in the RetroBoot local panel"></td>
<td><img src="../images/manual/panel-diagnostics.png" width="410" alt="Diagnostics window in the RetroBoot local panel"></td>
</tr>
<tr>
<td><img src="../images/manual/web-recovery.png" width="410" alt="Recovery page in the RetroBoot web portal"></td>
<td><img src="../images/manual/web-diagnostics.png" width="410" alt="Diagnostics page in the RetroBoot web portal"></td>
</tr>
</table>

### Recovery Key Chord (`Ctrl+Alt+Delete`)

Pressing **Ctrl+Alt+Delete** (configurable in **Display & Sound → Keyboard → Recovery keys** to **Ctrl+Alt+Backspace**, **Ctrl+Alt+Escape**, **Ctrl+Shift+Delete**, or a single **F12**, **F13**/Print Screen, or **Pause/Break** key; on the Planet Gemini PDA, **Ctrl+Alt+Backspace** is always accepted) opens the **RetroBoot** window over the dimmed guest screen. The guest keeps running. RetroBoot reserves the selected keys, including a single key if chosen. Use **Send Ctrl+Alt+Delete to Windows** in the browser to send that combination directly to Windows.

Other ways in, whatever the keys: **Home** or **Select+Start** on a game controller, and the **Recovery…** button on the web **Screen** page (it presses the chosen keys for you). If you go back to an older RetroBoot that lacks the key you chose, it uses its default (**Ctrl+Alt+Delete**) instead; the rest of your settings are kept.

### Frozen Mac OS Detection

RetroBoot continuously monitors guest responsiveness without interrupting normal use (`hostd/retroboot/freeze.py` and `supervisor.py`):

1. **QMP emulator watchdog:** Every **10 seconds**, `hostd` queries QEMU's QMP `query-status` socket with a **5-second** timeout. If QEMU fails to respond within 5 s, Mac OS is marked unresponsive immediately.
2. **Framebuffer freeze detector:** While Mac OS runs, its menu-bar clock normally updates at least once a minute. If the guest framebuffer (`last_damage_ms`) has not changed for **75 seconds** (`frozen_stale_s`) **and** no keyboard or pointer input occurred for **30 seconds** (`frozen_quiet_s`), `hostd` verifies the screen is not asleep (mostly black frames >= 98% are skipped), then asks the presenter to perform a **1-pixel `pointer_nudge`** (moves 1 px and restores 120 ms later; Mac OS X 10.2, which has only a relative mouse, gets a 4-count move and its way back).
3. If Mac OS fails to redraw the software cursor within **3 seconds** (`frozen_nudge_wait_s`), `hostd` sets `responsive = false`. The local panel displays *"Mac OS is not responding."* with **Force Shut Down…** and **Force Restart…**, and the web Overview displays **Needs attention**.
4. **Never automatic:** RetroBoot never restarts a frozen Mac on its own—so a full-screen game that hides the cursor and draws a static screen will never lose progress. Any subsequent framebuffer update clears the flag automatically.

### Force Reboot & Force Stop

When Mac OS refuses a normal **Shut Down** or **Restart** (or is completely hung):

- Choose **Force Reboot…** at the bottom-left of the **RetroBoot** window (or **Force Restart…** / **Force Shut Down…** when flagged unresponsive, or use the **Recovery** page in the web UI).
- The **Force reboot or restart?** dialog offers **Force Restart Mac OS** (stops only QEMU and restarts Mac OS) and **Force Reboot Computer** (reboots the entire host computer).
- Every forced action **saves diagnostics evidence first** (screenshots or last good guest frame, `lifecycle.jsonl`, `guest-serial.log`, `qemu-stderr.log`, and `status.json`), then sends SIGTERM (followed by SIGKILL after **3 seconds** if needed), and schedules silent `fsck` before the next Mac OS start.

### Preboot Recovery: `Escape` on the Checkerboard

If a problem prevents Mac OS from reaching the desktop, press **Escape** while the checkerboard startup screen is visible (or **touch and hold** / **two-finger tap** on a touchscreen):

- **Startup Details:** Opens `rb-bootdiag`, showing boot progress stages, detected display/keyboard hardware, any errors found, and recent system messages. (If startup stalls for 45 seconds, the checkerboard automatically prompts *"Press Esc for startup details"*.)
- **Startup Options (`Return`):** Pressing **Return** inside Startup Details opens the **RetroBoot** window before Mac OS starts (or pauses QEMU immediately via QMP `stop` if it was already launching—titled *Startup Options*, *"Mac OS is paused while you choose"*). From here you can switch **Startup Disk**, change **Display & Sound**, run **Diagnostics**, or start **Software Update**.

### Presenter 10-Second Built-in Fallback

`rb-presenter` owns the physical display and keyboard independently of `hostd`. If `hostd` crashes or fails to answer the recovery key chord within **10 seconds**, the presenter displays its own built-in Platinum alert—**"RetroBoot needs to restart."**—with **Restart** and **Shut Down** buttons that call `systemctl reboot` / `systemctl poweroff` directly without ever dropping to a Linux console.

### Automatic Corrupt-Settings Recovery

Every settings change is written atomically via temp file + `fsync` + rename (`settings.json`), backed up to `settings.json.bak`, and mirrored when proven healthy (after 30 seconds of successful Mac OS operation) to `/var/lib/retroboot/state/known-good.json`. If `settings.json` becomes unreadable or fails schema validation, `hostd` preserves the damaged file as `settings.json.corrupt-<timestamp>`, recovers automatically in order from `.bak` → `known-good.json` → factory defaults, and shows a brief notice: *"RetroBoot restored its settings."* You can also click **Restore Known Working Settings** manually on the web **Recovery** page.

---

## Troubleshooting & FAQ

### Evidence IDs, Host Graphics Diagnostics & Redacted Bundles

When an unexpected error occurs, RetroBoot assigns an **Evidence ID** such as `RB-20261124-054255-3944`. Both **Ctrl+Alt+Delete → Diagnostics…** and Web **`#/diagnostics`** display RetroBoot versions, Mac OS status, display mode, network addresses, and a **Graphics** / **Graphics Hardware** section listing each detected host graphics card (`pci.ids`), its Graphics RAM (VRAM), and hardware 3D acceleration readiness (`Supported` vs. plain-language guidance if unavailable, such as VirtualBox `VBoxVGA` vs. `VMSVGA`). To collect a complete diagnostics archive:

- **On the computer:** **Ctrl+Alt+Delete → Diagnostics… → Capture Evidence**.
- **In a paired browser:** **Diagnostics → Collect Evidence**, then download the `.tar.gz` bundle.

Before any log or bundle is saved or served, RetroBoot's redactor automatically strips or masks Wi-Fi passwords, session cookies, CSRF tokens, live pairing codes, QR payloads, and RetroBoot downloads credentials.

### Alert Reference Table

| Alert / Notice | Cause | What to Do |
| --- | --- | --- |
| *"Mac OS is not responding."* | QMP watchdog (5 s) or 75 s static screen + 3 s nudge check detected a hung guest, or Clean Shut Down timed out | Collect diagnostics if needed, then choose **Force Restart…** or **Force Shut Down…** |
| *"Mac OS X's Shut Down controls could not be verified."* | RetroBoot didn't recognize Mac OS X's Shut Down question (another language or appearance, or a full-screen app hiding it), so it pressed nothing. RetroBoot `5.2.1` and earlier showed this for every Mac OS X 10.2 Jaguar Shut Down, Restart and Restart to Update (fixed in `5.2.2`) | Choose **Apple ▸ Shut Down…** in Mac OS X and answer any save questions; if Mac OS X is frozen, choose **Force Shut Down…** or **Force Reboot…** |
| *"Mac OS could not start."* (with Evidence ID) | Mac OS crashed or failed twice in a row before showing its startup screen | Click **Restart**, or open **Startup Disk** to restore a checkpoint |
| *"“\<name\>” disk needs recovery."* | Offline `fsck.hfsplus` / `fsck.hfs` after an unclean stop could not safely repair the volume | Choose **Restore Last Clean Checkpoint** (or **Reset to Fresh Install**) |
| *"RetroBoot needs to restart."* | Built-in presenter fallback triggered after `hostd` was unreachable for > 10 s on recovery chord | Click **Restart** or **Shut Down** |
| *"RetroBoot restored its settings."* | Corrupted `settings.json` recovered automatically from `.bak`, `known-good.json`, or defaults | Review your display/network preferences and continue |
| *"RetroBoot \<ver\> didn't finish starting, so this computer went back to RetroBoot \<old\>."* | New Software Update failed its trial start or hit the 300 s guard timeout and rolled back | Stay on the working version or click **Try Again** in **Software Update** |
| *"The disk you inserted was not readable"* (macOS host) | macOS cannot mount Linux/GPT partitions on a flashed RetroBoot USB stick or SD card | Click **Ignore** (or **Eject**) — **never click Initialize** |
| *"Windows (encrypted)"* (in installer) | Target drive uses Windows BitLocker / Device Encryption | Back up your BitLocker recovery key at `aka.ms/myrecoverykey` before disabling Secure Boot or erasing |

### Setup stops before the desktop

- **No disk available** means the installer has no eligible destination. Connect a writable drive of at least 8 GiB and choose **Check Again**. Allow additional space for systems. If the disk changed, verify its identity and confirm the selection again.
- **No matching city** means the current search has no result. Clear Search and choose a region, or enter a nearby city in your time zone.
- If a transfer stops after erasing a disk, keep the installer open. Reconnect and choose **Try Again** or **Skip**. Skipping leaves completed systems in place. When none finished, choose a system after restart. See [installation](03-installation.md) and [first start](04-first-start-and-mac-library.md).

### Touch stops after a few taps

Test several taps and a drag in both **Display & Sound** and the guest. If both stop responding, leave **Touchscreen orientation** unchanged. It only corrects a rotated or reversed pointer.

On the Intel Surface Laptop 3 with controller `045E:0984`, touch can stop after a few taps on older installations. The controller sometimes switches from full scans to short reports that also contain finger positions. The updated touch service reads both formats for one finger and releases a stuck contact if reports stop.

To check recovery after idle, wait 30 seconds, then tap and drag again. If a slow drag opens a shortcut menu, start moving sooner or turn off **Touch gestures** in **Keyboard & Mouse** for direct single-button input. Use the trackpad or a USB mouse if touch remains unreliable. [Microsoft’s Surface touch test](https://support.microsoft.com/en-us/surface/screen/how-to-fix-touch-issues-on-your-surface-touchscreen) checks the screen in UEFI independently of the operating system.

### Platform & Hardware Caveats

- **Verification boundary (Proxmox VMs vs. physical hardware):** Boot timings, A/B update power-cut tests, and virtual touch/tilt checks were validated in the Proxmox VM lab; physical hardware caveats below reflect testing on specific laptops, Raspberry Pi boards, and the Gemini PDA.
- **Brief firmware logo & display blink:** Your PC's UEFI/BIOS logo appears briefly before RetroBoot's checkerboard; some laptops also blank HDMI once (`0.1–0.9 s`) during initial KMS/DRM driver probe.
- **GPD MicroPC with HDMI attached at boot:** Powering on a GPD MicroPC with an HDMI cable already plugged in leaves its internal panel dark (hardware firmware behavior); RetroBoot routes output to the HDMI monitor automatically. Unplug HDMI before power-on or restart to use the internal screen.
- **Laptop low-battery reserve:** Save open documents promptly if Mac OS warns at **15 %** (*reserve battery power*). RetroBoot initiates a clean shutdown at **8 %** (with battery passthrough on) or **4 %** (passthrough off) and forces power-off at **2 %**.
- **Speedometer Graphics test with 3D acceleration:** With **ATI Radeon** enabled, Speedometer skips its monochrome Graphics test (*"does not support monochrome graphics"*); switch **Graphics card** back to **Standard** in **Display & Input** if comparing monochrome scores.
- **Raspberry Pi Zero 2 W memory and supported Macs** are listed in [System Requirements & Compatibility](01-system-requirements.md).
- **Gemini PDA recovery to Gemian:** If RetroBoot fails 3 consecutive boots, the initrd automatically sets `para=boot-recovery` and boots back into Gemian. You can also hold **Esc/On + the silver side button** at power-on to enter Gemian recovery.

### Frequently Asked Questions

**Why is a Quadra using CPU while Finder is idle?**
After an update, RetroBoot installs **RetroBoot Idle 1.2** on the existing disk the next time you start a Quadra. This version supports System 7.1 Deluxe as well as System 7.5.5 and Mac OS 8.1. It leaves disabled extensions disabled.

Check that **RetroBoot Idle** is in **System Folder → Extensions** and **Virtual Memory** is off in the Mac's **Memory** control panel. Restart Mac OS after changing either setting. An active screen saver or a background application can also keep the emulated CPU busy.

On Mac OS 8.1, RetroBoot Idle lets the Quadra wait sooner when **Launcher** is in front and you stop using the keyboard and mouse.

**Does a Macintosh Plus need the extension?**

No. RetroBoot paces the Macintosh Plus clock for System 3.2 and System 3.2 Deluxe. This reduces CPU use while Finder waits for input. Startup and CPU-intensive work can take longer. You can keep your existing floppy or hard disk.

**Why does the checkerboard remain on screen for several seconds at power-on?**
RetroBoot starts the Linux kernel, display compositor, audio, and Mac emulator silently underneath so you never see console text or half-painted boot frames. The Happy Mac progress bar scales dynamically to your computer's learned boot time.

**Can I open a Linux terminal or boot menu?**
No. Product builds mask `getty@tty1` and `ssh.service`, and hide GRUB (`timeout=0`) so Linux stays invisible, including during recovery. Developers who intentionally need shell diagnostics or custom emulator flags on a Product appliance can unlock the hidden **Developer Tools (`#/developer`)** page by tapping the subtle version/build badge in Web **Recovery (`#/recovery`)** **5 times**, then adding an OpenSSH public key for key-only SSH (`retroboot-dev-ssh.service`, password logins disabled) or setting custom QEMU arguments—and can clear keys and turn access back off in one click. Developer Debug builds continue to provide pre-enabled SSH and serial console access (`docs/dev/README.md`).

**Why did Rufus produce an unbootable USB installer on Windows?**
Always choose **DD Image mode** when Rufus prompts. ISO mode alters the partition layout and breaks dual UEFI/BIOS boot and the `RBINSTEFI` partition.

**Why does VirtualBox fail to boot the raw `.img` or stop at `UEFI Interactive Shell`?**
Check three settings: (1) use a **64-bit Linux** guest type (e.g. `Debian (64-bit)`, never `Mac OS X (32-bit)` or 32-bit templates), (2) boot `retroboot-installer-6.2.0-product.iso` or a SATA/IDE raw VMDK rather than raw USB whenever possible (for **2006–2007 32-bit EFI Intel Macs**, always flash the PC `.iso`, whose 36 MB FAT32 EFI System Partition holds `BOOTIA32.EFI`, rather than the Universal `.img.xz`, which keeps MBR `0x0c` for Pi 4 compatibility), and (3) if attaching over virtual USB under VirtualBox EFI, disable **USB 1.1 (OHCI)** and use **USB 2.0 (EHCI)** or **USB 3.0 (xHCI)** because VirtualBox's UEFI firmware does not include an OHCI driver.

**Do I need to install VirtualBox Guest Additions (`VBoxLinuxAdditions.run`)?**
No. Debian 13 dropped `virtualbox-guest-utils`, and RetroBoot runs without X11 or Wayland—using the mainline Linux kernel drivers (`vboxguest`, `vmwgfx`, and `vboxvideo`) built straight into the appliance. **Diagnostics** (`Ctrl+Alt+Delete → Diagnostics…` and Web **`#/diagnostics`**) reports **VirtualBox integration** status in plain English; to move files between your host and Mac OS, use **RetroBoot Share** or **Web Files** (`#/files`) rather than mounting the Guest Additions ISO.

**How do I open the RetroBoot window inside VirtualBox, QEMU, or another virtual machine?**
Many VM windows and Linux desktops keep **Ctrl+Alt** for themselves: VirtualBox never passes Ctrl+Alt+Delete from the keyboard, and QEMU's windows use Ctrl+Alt to release the mouse. Either send the keys through the VM's own menu (VirtualBox: **Input → Keyboard → Insert Ctrl-Alt-Del**, or **Host+Delete**, where Host is Right Ctrl by default), or (RetroBoot `5.2.1` and later) open **Display & Sound → Keyboard** once that way and set **Recovery keys** to **Control-Shift-Delete**, **F12**, **F13** (Print Screen), or **Pause/Break**. A single key then no longer reaches Mac OS. A game controller's **Home** or **Select+Start** and the web **Screen** page's **Recovery…** button also open the window.

**Why didn't the mouse move in Mac OS X 10.2 Jaguar under VirtualBox (Mouse Integration) in earlier releases?**
With **Input → Mouse Integration** on, VirtualBox gives the VM an absolute pointer (a tablet), the way a Proxmox/QEMU USB tablet or a KVM console does. Jaguar has only a relative USB mouse, and RetroBoot `5.2.0` and earlier forwarded absolute positions that Jaguar ignores, so its cursor never moved (clicks still worked). RetroBoot `5.2.1` and later turns those positions into relative moves sized for Jaguar's own mouse acceleration, so the cursor follows the host pointer and clicks land where you point; if the two drift apart (for example after changing Jaguar's Tracking Speed), touching any screen edge lines them up again. On `5.2.0` and earlier, untick **Input → Mouse Integration** (VirtualBox then captures the mouse and sends relative motion; press the Host key, Right Ctrl by default, to release it). Other Mac OS X versions and classic Mac OS use an absolute tablet and were not affected.

**Why did Compact 68k (`128K`–`SE`) or Power Mac 7500 mouse movement, System 6 Mouse Control Panel, or Restart/Shut Down improve in `6.1.0`?**
RetroBoot `6.1.0` ships updated `linux-m68k-r12` and `linux-ppc-r27` emulators plus native **Special**-menu and clean-shutdown orchestration (`power_compact.py` and `supervisor.py`):
- **Compact 68k mouse & System 6 Mouse Control Panel:** Fixed quadrature phase/vertical axis sign on Macintosh `128K`/`512K`/`Plus` and ADB Shift-IN timing on Macintosh `SE`/`Classic`, stabilizing pointer motion across `128K`–`SE` and preventing System 6 Mouse Control Panel freezes.
- **Restart and Shut Down** use Finder’s **Special** menu on compact Macs that provide those commands. The Power Mac 7500 restarts by shutting down and starting again.
- **Power Mac 7500 visible cursor & multisync resolutions:** Added `RaDACal` hardware cursor rendering and multisync monitor-sense / 1280px support (`640×480` through `1280×1024`) on Power Mac 7500, including **Mac OS 8.6** and **Mac OS 8.6 Deluxe**.

**How does laptop trackpad support work on classic Macs?**
Built-in laptop trackpads use libinput's smooth accelerated cursor tracking (instead of external-mouse raw unaccelerated Legacy scaling), **Tap to click** (`input.tap_to_click`, enabled by default and toggleable live in **Keyboard & Mouse** or Web **Display & Input**), two-finger vertical/horizontal scrolling (on Mac OS 8.5–9.2.2 with USB Overdrive and Mac OS X; safely suppressed on System 1–8.1 / 68k / Old World / Pippin so scrolling never triggers stray Shift keys), two-finger right-click (**Control-click** on Mac OS 8–9), disable-while-typing palm rejection, and automatic relative-pointer translation on Compact 68k, Power Mac 7500, Pippin, and Mac OS X 10.2.

**Why can't I open Web Access (`https://10.0.2.15/` or `https://retroboot.local/`) when running in VirtualBox?**
VirtualBox's default **NAT** network places the VM behind an isolated `10.0.2.15` address that blocks incoming browser connections and mDNS (`retroboot.local`) from the host computer. Switch the VM's **Network → Attached to** setting from **NAT** to **Bridged Adapter** so RetroBoot receives a reachable LAN address, or add a VirtualBox NAT **Port Forwarding** rule (for example Host Port `8443` → Guest Port `443`) and open `https://localhost:8443/` in your browser.

**Why does the VirtualBox screen flash when I move the mouse, or why is 3D acceleration unavailable in VirtualBox?**
In the VM's **Display** settings, set **Graphics Controller** to **VMSVGA**, allocate **128 MB Video Memory**, and power-cycle the VM. VirtualBox's **VBoxVGA** and **VBoxSVGA** virtual display adapters are 2D-only for RetroBoot and can flash or flicker whenever the mouse pointer moves or updates. For hardware 3D acceleration (**SVGA3D** via `vmwgfx`), enable **3D Acceleration** on **VirtualBox 7.0 or newer**; VirtualBox **6.0** `VMSVGA` lacks full Linux SVGA3D render-node support and falls back cleanly to built-in software graphics (reported in **Diagnostics**).

**Why did double-clicking `Macintosh HD` or folders in Mac OS X 10.2 Jaguar open a tiny window in earlier builds?**
Jaguar's `Finder` spawns `TWindowZoomRectOpenerThread` (`ZoomRects` / `AnimateWindowZoom`) when opening desktop icons, which can stall mid-animation under emulation and leave the window stuck at a tiny frame over the icon. RetroBoot now prepares unjournaled Mac OS X `10.2` volumes safely in place before launch (`rbguestprep osx apply`, `guestprep/rbguestprep/osxprep.py`) to set `ZoomRects = false` and `AnimateWindowZoom = false` in `com.apple.finder.plist` and expand any tiny or off-screen `.DS_Store` / Finder bounds to `615 × 405`.

**Why couldn't RetroBoot shut down or restart Mac OS X 10.2 Jaguar in earlier releases (`5.2.2` fix)?**
RetroBoot answers Mac OS X's own Shut Down question and presses Return only after it recognizes it. RetroBoot `5.2.1` and earlier opened that question with **Control-F2** and **Apple ▸ Shut Down…**, but Jaguar ships with Full Keyboard Access off, so Control-F2 did nothing: every Shut Down, Restart and Restart to Update ended with *"Mac OS X's Shut Down controls could not be verified"*, and Jaguar kept running until you shut it down in Jaguar or chose **Force Shut Down**. RetroBoot `5.2.2` presses the keyboard's power key instead, which opens Jaguar's **Restart / Sleep / Cancel / Shut Down** alert as on a real Mac, recognizes that alert, and chooses **Shut Down** (a Restart then starts Mac OS again). Before that it moves Jaguar's cursor to the left edge of the screen, out of the alert's way. From `5.2.2` the power button shows the same alert for you to answer.

To update a computer running `5.2.1` or earlier while Jaguar is its startup Mac, install `5.2.2` with Mac OS stopped, because the installed version carries out **Restart to Update**. Untick **Start Mac OS automatically** in **Startup Disk**, then choose **Apple ▸ Shut Down…** in Jaguar (RetroBoot turns off). Turn the computer on: RetroBoot opens its window without starting Mac OS. Open **Software Update**, click **Restart to Update**, and tick **Start Mac OS automatically** again afterwards ([Upgrade guide](../guide/upgrading.md#updating-from-521-or-earlier-with-mac-os-x-102-jaguar)).

**Why did Mac OS 8.1 fail on `640 × 480` VirtualBox 6.0+ displays or 1 GB VMs in earlier releases (`5.2.0` fix)?**
In RetroBoot `4.0.1`–`5.1.0`, booting a 68k Quadra 800 guest (such as **Mac OS 8.1**) on a `640 × 480` outer display (common on VirtualBox 6.0+ VMSVGA or when `display.guest_size` is `640x480`) could trigger three issues fixed in **5.2.0**:
1. **`nubus-qfb` `640 × 480` placeholder surface (`qemu-m68k`):** QEMU initializes consoles with a `640 × 480` placeholder `DisplaySurface`; when `mac_qfb` matched `640 × 480`, it skipped `qemu_console_resize()` and stayed black until startup timed out. `5.2.0` checks `surface_is_placeholder()` first so `640 × 480` 68k displays hand off immediately.
2. **Low-RAM TCG cache & Quadra memory defaults (`<= 1 GB` / `<= 2 GB` hosts and VMs):** `5.2.0` sizes `-accel tcg,tb-size=` to `128 MB` on `<= 1 GB` hosts/VMs (`256 MB` at `<= 2 GB`) and defaults `machine.quadra_ram_mb` to `64 MB` on `<= 1 GB` hosts/VMs (we still recommend assigning **2048 MiB+** VM RAM for headroom).
3. **Serial-less bootmark & startup alert messages:** `retroboot-bootmark.service` now ignores missing or unbacked `/dev/ttyS0` UARTs cleanly, and startup alerts preserve specific failure messages alongside the Evidence ID.

**Why are `2×`, `3×` and `4×` dimmed in Display & Sound?**
A pixel size is offered only when the Mac screen it gives is at least `640 × 480` (`512 × 384` on a 68k Mac), so each size needs a display of at least that many pixels times the size: `2×` needs `1280 × 960` for a PowerPC Mac. The note under **Pixel Size** (and the Web UI's help) names the size your display needs. On a `1024 × 768` display only a 68k startup Mac (System 7.5.5, Mac OS 8.1) can use `2×`, which gives it a `512 × 384` screen. See [Chapter 6](06-display-and-3d-graphics.md#pixel-size-14-and-automatic).

**Why did some panel text show small boxes (□) instead of `·` or `→` in earlier releases (`5.2.1` fix)?**
The RetroBoot panel draws its text with fonts read from your own Mac OS disk when it can (the Platinum bundle). Fonts from older disks (System 7.5, Mac OS 8.1, a Pippin disc) lack some characters RetroBoot's text uses, such as the middle dot between download figures (`18% · 25 of 143 MB · 3.1 MB/s`) or arrows, and the panel drew Mac OS's missing-character box for them. Since RetroBoot `5.2.1`, the panel draws any character the disk's font lacks from RetroBoot's own font of the same style. The Web UI was never affected: browsers fall back to the next font by themselves.

**Why didn't my Logitech Dual Action (or the Pippin's D-pad and buttons) work in earlier releases (`5.2.1` fix)?**
Older and generic USB pads that report numbered buttons (HID joystick class) were not read before `5.2.1`, although the Pippin's **Controller Mapping…** could list them. RetroBoot `5.2.1` reads them with the Dual Action button layout (see [Chapter 5](05-everyday-use-and-peripherals.md#supported-controllers)), and its Pippin emulator (`linux-ppc-r24`) passes the AppleJack D-pad, color and system buttons to Pippin games; earlier, only the trackball and the two triggers reached them. The [AppleJack button chart](13-apple-bandai-pippin.md#applejack-button-chart) in the panel and the Web UI shows which controller button and key gives each AppleJack button.

**Why did Mac OS 8.1's Disk First Aid report *Reserved fields in the catalog record have incorrect data* (`5.2.1` fix)?**
Files RetroBoot wrote onto 68k HFS disks while preparing them (such as **RetroBoot Idle**) carried a catalog flag that Mac OS never sets, so Disk First Aid reported the startup disk and Apple's installers warned about it. RetroBoot `5.2.1` clears those flags whenever it prepares a 68k disk; 68k Macs prepared by earlier releases are repaired once, at their next start.

**How do I reset a Mac OS disk if an extension or System Folder change breaks startup?**
Shut down Mac OS (or force stop if stuck), open **Ctrl+Alt+Delete → Startup Disk → Checkpoints…**, and restore the automatic **Fresh Install** checkpoint or your latest manual checkpoint.

**Are Wi-Fi passwords or pairing codes included in Diagnostics bundles?**
No. All Wi-Fi profiles are stored root-only under `/var/lib/retroboot/network/connections`, Mac OS never sees your Wi-Fi password (even with AirPort enabled), and the diagnostics redactor strips all passwords, cookies, CSRF tokens, and pairing codes.

---

[← Previous](10-creating-and-serving-images.md) · [Table of Contents](README.md) · [Next →](12-settings-reference.md)
