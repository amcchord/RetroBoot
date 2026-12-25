# Software Update

If Windows 95 or 98 SE shows a [striped square instead of the pointer](../manual/11-updates-recovery-and-troubleshooting.md#the-windows-pointer-looks-like-a-striped-square) on a PC with Radeon graphics, install RetroBoot **7.7.4** or later. Keep your existing Windows disk and graphics settings.

If Windows stops at startup on RetroBoot 7.7.1, [update to 7.7.4](../manual/11-updates-recovery-and-troubleshooting.md#windows-stops-at-startup-on-retroboot-771). Windows can stay closed. Leave **Clean Update** off to keep your machines and files. If Windows 98 SE [times out before the desktop appears](../manual/11-updates-recovery-and-troubleshooting.md#windows-98-se-times-out-before-the-desktop-appears) with hardware virtualization active, let RetroBoot retry in **Compatibility** mode.

**Run from USB** supports Software Update on sticks set up with the 7.6.1 PC ISO or later. Choose **Ctrl+Alt+Delete → Software Update → Check for Updates → Download and Install**. Save your work and choose **Restart to Update**. Keep the USB stick connected until startup finishes. Allow at least 2 GiB free for a typical PC update. Your systems, files and settings stay on the stick. Clean Update is unavailable in portable mode. After a successful update, **Go Back** starts the previous version with the same data.

A 7.6.0 stick requires a [one-time upgrade](../guide/usb-760.md). Reflashing a used stick erases its contents.

A normal update keeps your machines, documents, settings, Wi-Fi networks and paired browsers. You can keep working while RetroBoot prepares the update. Save your work before choosing **Restart to Update**.

If you use [Save States](../manual/05-everyday-use-and-peripherals.md#save-and-restore-a-game), save progress inside your game before updating. A different emulator build can prevent a state from loading. **Clean Update** erases saved states along with the machines.

Windows 98 SE Deluxe v5 and v6 include the **LEGO Island** sound fix. If speech or music cuts out on an older disk, [install the sound update inside Windows](../manual/14-windows-311-95-98.md#lego-island-sound) after updating RetroBoot.

The version you had before stays on the computer. If the new one doesn't start properly, the computer goes back to the old one by itself, and you can also go back on purpose.

<img src="../images/manual/web-update.png" width="760" alt="The web page's Software Update: This RetroBoot with the installed and previous versions and an Updated notice, Install an Update File with Choose Update File…, USB Disk with Look Again, Update Server with Check for Updates, Previous Version with Go Back, History">

<sub>Software Update after installation, rendered with sample data in the Platinum theme.</sub>

On the computer, the same controls are in **Ctrl+Alt+Delete ▸ Software Update…**:

<img src="../images/manual/panel-software-update.png" width="520" alt="Software Update window in RetroBoot">

## Where updates come from

An update is a signed bundle whose name ends in `.rbu`—for example `retroboot-update-7.7.4-product.rbu` (x86-64 PC), `retroboot-update-7.7.4-rpi-product.rbu` (Raspberry Pi 4/5), or `retroboot-update-7.7.4-rpi-zero2w-product.rbu` (Raspberry Pi Zero 2 W). RetroBoot verifies the signature before writing anything and refuses unsigned files, corrupted downloads, or bundles for the wrong architecture, board, Pi model, or flavor.

| Way | How |
| --- | --- |
| **Web page** | Open the device's web page and choose **Software Update** (under Maintenance, or in the RetroBoot menu). Click **Choose Update File…** and pick the `.rbu` file |
| **USB disk** | Copy the `.rbu` file to a USB disk (at the top level or in a folder named `RetroBoot`) and plug it in. On the computer, press **Ctrl+Alt+Delete**, then **Software Update…** and **Install from USB Disk**. On the web page, the file appears under *USB Disk* with an **Install** button; **Look Again** checks the disk again |
| **Update server** | Open **Software Update** in a paired browser. Leave the server address blank for the built-in list or enter a custom `https://` address. Choose **Check for Updates**, then **Download and Install** |

## Installing

1. Start the update and wait until it is ready. You can keep using the running machine during the download.
2. Leave **Clean Update** unchecked to keep your machines, files and settings. The panel and paired browsers share this choice once the update is staged.
3. Choose **Restart to Update** and confirm. Save any open documents when prompted. RetroBoot waits for the machine to shut down before restarting.

If shutdown stalls, choose **Cancel** and check the guest display. The update stays ready. Choose **Try Again** after resolving the problem, or reopen **Software Update**. **Don’t Install** removes the pending update.

Use **Force Shut Down…** only if the named machine remains stuck. Forcing it off loses unsaved work. It may also lose recently saved changes or damage the disk. Review the [shutdown warning and force confirmation](../manual/11-updates-recovery-and-troubleshooting.md#if-shutdown-blocks-the-update) before proceeding.

## Clean Update (fresh start)

If you want a brand-new, just-installed RetroBoot experience—whether you are moving to a newer release or reinstalling the same version—choose **Clean Update**:

- **On the computer:** Open **Ctrl+Alt+Delete ▸ Software Update…** and tick **Clean Update**, or choose **Clean Update (<version>)…** when RetroBoot is already up to date.
- **On the web page:** On **Software Update**, tick **Clean Update** when uploading a `.rbu` file, click **Clean Update** next to a USB or update-server release (including the current version when up to date), or toggle **Clean Update** under *Ready to Install* before restarting.

A Clean Update keeps your saved **Wi-Fi networks** so the machine can reconnect right away, and erases all Macs, disk images, checkpoints, shared files, media, Bluetooth pairings, paired browsers, and settings. After it restarts, RetroBoot opens straight into first-time Setup.

## If the new version doesn't start

The first start of a new version is a trial. If it doesn't reach Mac OS within a few minutes, if it stops with an error, or if the power goes out before it gets there, the next start uses the version you had before. Nothing is lost. When the version it goes back to is 0.3.0 or later, the web page and the Software Update window say what happened (“RetroBoot 0.3.1 didn't finish starting, so this computer went back to RetroBoot 0.3.0.”) and offer **Try Again** (**Try Again…** on the web page).

## Going back to the previous version

Press **Ctrl+Alt+Delete**, choose **Software Update…**, then **Go Back to …** (or use the same button on the web page). Mac OS shuts down first, then the computer restarts with the earlier version. Your Mac and settings are kept. If you later want the newer version again, the button reads **Switch to …**.

Versions before 0.3.0 can't install updates by themselves. If you go back to one of them, update again with the RetroBoot installer USB disk (below).

## Updating with the installer USB disk

Computers that still run RetroBoot 0.2, or whose RetroBoot can't update itself, are updated with the installer:

1. Start the computer from the RetroBoot installer USB disk.
2. Check the model, capacity and serial number ending when shown. Choose the computer's disk. Because it already has RetroBoot, the installer offers **Update** (keeps Mac OS, documents and settings) next to **Erase and Install…**.
3. Choose **Update**, wait for “RetroBoot is updated.”, remove the USB disk and click **Restart**.

The installer only updates a disk it recognizes as RetroBoot. Anything else is left alone and the installer says so.

## For the curious

RetroBoot writes the update to the inactive system slot, checks each file and starts the new slot for one trial boot. The previous slot stays available for [recovery](../manual/11-updates-recovery-and-troubleshooting.md). Rollback was tested under virtual firmware on Proxmox.
