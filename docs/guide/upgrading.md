# Upgrade to RetroBoot 7.7.4

If Windows stops at startup on RetroBoot 7.7.1, [use Software Update](../manual/11-updates-recovery-and-troubleshooting.md#windows-stops-at-startup-on-retroboot-771). You can update while Windows is stopped. Keep **Clean Update** off to preserve your machines.

**Run from USB** supports Software Update on sticks set up with the 7.6.1 PC ISO or later. Choose **Ctrl+Alt+Delete → Software Update → Check for Updates → Download and Install**. Save your work and choose **Restart to Update**. Keep the USB stick connected until startup finishes. Allow at least 2 GiB free for a typical PC update. Your systems, files and settings stay on the stick. Clean Update is unavailable in portable mode. After a successful update, **Go Back** starts the previous version with the same data.

A 7.6.0 stick requires a [one-time upgrade](../guide/usb-760.md). Reflashing a used stick erases its contents.

Use the version shown in Software Update or on the downloads portal. For a signed 7.7.4 bundle, match the platform and Product or Debug edition, then verify the file against the [7.7.4 checksums](https://github.com/amcchord/RetroBoot/releases/tag/v7.7.4).

Use a normal update to keep your machines, settings and saves. **Clean Update deletes every machine on the device**, including Windows, Mac and Pippin disks. It also deletes shared files, checkpoints and settings. Saved Wi-Fi networks stay on the device. Older versions may refer only to Macs in the warning.

Choose the method for the computer running RetroBoot. Shut down your guests cleanly before moving storage or updating the system.

| Computer | Upgrade path | Recovery |
| --- | --- | --- |
| **x86-64 PC** | Signed A/B **Software Update** (online or `.rbu` file), matching Product or Debug | **Go Back to the Previous Version** or automatic rollback |
| **Raspberry Pi 4, Pi 5 & Pi 400** | Signed A/B **Software Update** (`tryboot`, online or `-rpi-.rbu` file), or flash a second card and migrate | Automatic `tryboot` fallback, **Go Back**, or keep previous card |
| **Raspberry Pi Zero 2 W** | Signed A/B **Software Update** (`tryboot`, online or `-rpi-zero2w-.rbu` file) on 4-partition MBR cards; flash & migrate `RBDATA` once from legacy 3-part cards | Automatic `tryboot` fallback, **Go Back**, or keep original card |
| **Planet Computers Gemini PDA** | Signed A/B **Software Update** (online or `-gemini-.rbu` file on `6.2.0+` initrd); one-time `gemini-install.sh --keep-data --activate` from pre-6.2.0 installs | Automatic slot fallback, **Go Back**, or `--rollback previous` from Gemian |

### Display settings after the update

New Mac OS 9 downloads use ATI Radeon when the graphics hardware and guest drivers support it. Existing Macs keep their graphics settings. To change an existing Mac, see [Display and 3D graphics](../manual/06-display-and-3d-graphics.md).

In Windows 3.11, select **Match display** and choose a pixel size. Restart Windows for the new desktop size to take effect. A fixed desktop size stays fixed when you change pixel size.

### Windows disks

On PCs, RetroBoot 7.7.4 fixes the [striped Radeon pointer](../manual/11-updates-recovery-and-troubleshooting.md#the-windows-pointer-looks-like-a-striped-square) in Windows 95 and 98 SE. A normal update keeps your disk and graphics choice. No Windows registry changes are needed.

To [switch cards](../manual/14-windows-311-95-98.md#choosing-a-windows-graphics-card), choose **Startup Disk → Options… → Graphics card** and restart that PC. If the browser still shows the previous options, reload the page and reopen **Storage & Media → Options…**.

On Intel Alder Lake-N PCs such as the N100, Windows 98 SE can use Radeon with the standard KVM interrupt controller. If you switched to **Compatibility** on this PC, [choose Automatic](../manual/14-windows-311-95-98.md#choosing-the-windows-98-se-processor-mode) to try hardware virtualization again.

If Windows 98 SE [times out during startup](../manual/11-updates-recovery-and-troubleshooting.md#windows-98-se-times-out-before-the-desktop-appears) with hardware virtualization active, RetroBoot retries once in **Compatibility**. The saved processor mode stays the same.

**Windows 3.11** — With **Match display**, restart Windows after changing **Pixel Size**. At 2× on a 1920 × 1080 display, the desktop measures 960 × 540. See [display settings](../manual/06-display-and-3d-graphics.md).

**Scorched Earth** — Shut Windows down normally, then start it again. On supported Deluxe and Mega Deluxe disks, RetroBoot adds missing defaults and updates the original Windows 95 and 98 shortcuts. It keeps custom settings and shortcuts. [Launch the game or reset its preferences](../manual/14-windows-311-95-98.md#scorched-earth).

For the current [Windows 95 and 98 SE Radeon editions](../manual/14-windows-311-95-98.md#radeon-7000-pci) on x86-64 PCs, use RetroBoot 7.7.4 or later. Windows 3.11 requires 7.3.0 or later. All eight include mouse wheel support. Windows 3.11 Base v3, Deluxe v4 and Mega Deluxe v3 also include the idle driver. A normal RetroBoot update preserves your installed disks. On an older disk, [add the mouse wheel helper](../manual/14-windows-311-95-98.md#existing-windows-installations) or [install the Windows 3.11 idle driver](../manual/14-windows-311-95-98.md#windows-311-cpu-use). For adjustable desktop sizes on an older Cirrus disk, install a new Windows 3.11 edition as a separate PC and copy your files.

A normal update keeps the device settings and saved games on each Windows disk. For Windows Logon and live resolution changes, install the current **Windows 95 Base** or **Deluxe** edition as a separate PC after updating. Copy your files before removing an older installation. Use Display Properties inside Windows on a v1 disk.

Updating the host corrects the Windows 98 AudioPCI playback rate. Windows 98 SE Deluxe v6 includes the **LEGO Island** sound fix. If an older disk has audio gaps, [run the sound update in Windows](../manual/14-windows-311-95-98.md#lego-island-sound) after updating RetroBoot. You can keep your installed disk. Deluxe v6 also includes the earlier Quake II Test and Need for Speed II SE sound fixes. Download Windows 95 Deluxe v4 for Encarta 97 or Windows 98 SE Deluxe v6 for Encarta 98. Both open from the desktop without a CD. Keep the older disk until you have copied your saved games and documents.

## x86 PC

On the Intel Surface Laptop 3 model 1872, closing the lid now suspends the computer by default. Check **Battery** for separate [battery and adapter settings](../manual/05-everyday-use-and-peripherals.md#lid-sleep--built-in-vs-external-displays).

1. Press **Ctrl+Alt+Delete** and open **Software Update**. In a paired browser, choose **Software Update** or **Updates**. Choose **Check for Updates**, then **Download and Install**.
2. Or download the signed `.rbu` bundle manually (`retroboot-update-7.7.4-product.rbu` or `-debug.rbu`) from [RetroBoot downloads](https://mcchord.net/retroboot-downloads/#advanced) and choose **Choose Update File…** or **Install from USB Disk**.
3. Leave **Clean Update** unchecked and choose **Restart to Update** to keep your machines and files. If the machine cannot shut down, [check the guest display and save your work](../manual/11-updates-recovery-and-troubleshooting.md#if-shutdown-blocks-the-update). The installed version controls shutdown. If it has no **Force Shut Down…** option in Software Update, shut down the guest first, then reopen Software Update with the guest stopped.

### Updating from 5.2.1 or earlier with Mac OS X 10.2 Jaguar

**Restart to Update** is carried out by the RetroBoot you have installed, and RetroBoot `5.2.1` and earlier can't shut down Jaguar: with Jaguar running, the update stops with *"Mac OS X's Shut Down controls could not be verified."* Install `5.2.2` while Jaguar isn't running:

1. Open **Ctrl+Alt+Delete → Startup Disk** and untick **Start Mac OS automatically** (*When This Computer Starts*).
2. In Jaguar, choose **Apple ▸ Shut Down…** and click **Shut Down**. RetroBoot turns off when Jaguar finishes.
3. Turn the computer on. RetroBoot opens its window with *Mac OS is not running* instead of starting Jaguar.
4. Open **Software Update** and click **Restart to Update**.
5. After the update, tick **Start Mac OS automatically** again in **Startup Disk**, then click **Start Mac OS**.

From `5.2.2` on, Shut Down, Restart and Restart to Update work with Jaguar running.

## Raspberry Pi

### Raspberry Pi 4/5 & Zero 2 W (OTA Software Update)

1. Open **Ctrl+Alt+Delete → Software Update…** (or **Software Update** in the paired browser) and choose **Check for Updates**, or use a signed `retroboot-update-<ver>-rpi-product.rbu` (Pi 4/5) or `retroboot-update-<ver>-rpi-zero2w-product.rbu` (Zero 2 W) bundle.
2. Click **Restart to Update**. RetroBoot updates the inactive root partition and uses the Raspberry Pi firmware's `tryboot` flag for the trial boot—falling back automatically if the trial fails.

Since 7.1.3, RetroBoot uses less memory when writing Pi boot files. Upgrading from an earlier version still uses the old updater. If a Pi Zero 2 W restarts during staging, check the installed version in **Software Update**. If it is still the previous version, save your work, choose **Overview → Shut Down Mac OS…** in the paired browser and retry the update with Mac OS stopped. Keep power connected until the update finishes.

### Second-card migration (for pre-A/B 3-partition Zero 2 W cards)

1. Flash `retroboot-7.7.4-rpi-zero2w-product.img.xz` (or `retroboot-7.7.4-rpi-product.img.xz`) to a spare card and boot it once so `RBDATA` expands, then shut down cleanly.
2. Connect both cards to a Linux computer with `xfsprogs` and `rsync` installed, check partition labels (`lsblk`), unmount both if auto-mounted, and run:

```sh
lsblk -o NAME,SIZE,FSTYPE,LABEL,MODEL
sudo bash image/rpi/scripts/migrate-data.sh /dev/OLD_DATA_PARTITION /dev/NEW_DATA_PARTITION
```

3. Boot from the new card and keep the original card as a ready backup. See [Migration helper](../../image/rpi/scripts/migrate-data.sh).

## Gemini PDA

From `6.2.0` onward, Planet Gemini PDAs with the A/B initrd update directly from **Ctrl+Alt+Delete → Software Update…** (or Web **Software Update**) using `retroboot-update-7.7.4-gemini-product.rbu` / `-debug.rbu` across `/retroboot` (slot `a`), `/retroboot-b` (slot `b`), and shared `/retroboot-data`.

To install `7.7.4` or upgrade an older pre-6.2.0 single-directory install into A/B mode once from Gemian, extract `retroboot-7.7.4-gemini.tar`, verify its SHA-256, copy it to the device under Gemian, and run:

```sh
cd retroboot-7.7.4-gemini
sudo sh gemini-install.sh --verify
sudo sh gemini-install.sh --keep-data --activate
```

To revert on Gemini, choose **Go Back to …** in **Software Update**, or boot Gemian and run `sudo sh gemini-install.sh --rollback previous`.
