# Windows 98 SE IDE transfers

## New factory disks

Run this as the final disk step before creating a private thin archive. The
allowlist in `stage.py` pins each unbooted config and disk pair. Inputs include
Base v3, Deluxe v6–v8 and Mega Deluxe v2–v4. Choose a new ID for the same
edition. Keep the source and output directories separate.

On Linux use Python 3.10+, GNU cp, mtools and libfaketime. Set `SOURCE` to the
directory containing `config.json` and `disk.img`, `WORK` to a new private directory
and `FAKETIME_LIB` to the absolute path to `libfaketime.so.1`. For example, a
candidate based on Deluxe v8 can use the following commands.

```sh
set -eu
umask 077
mkdir "$WORK"
id=win-98-deluxe-v9
python3 apps/windows/win98/dma/stage.py "$SOURCE" "$WORK/factory" \
    "$FAKETIME_LIB" --id "$id"
python3 guest/build/catalog_archive.py "$WORK/factory" "$WORK/$id.thin.tar.gz" \
    --level 6 --verify "$WORK" --json "$WORK/facts.json"
```

The factory disk already has a one-shot `C:\RBQA\PRE.REG` import and delete
step in `AUTOEXEC.BAT`. Windows REGEDIT applies one primary-master value before
the stock Microsoft ESDI driver loads. The guest selects its own supported
transfer mode. No startup service repeats the change. The secondary channel,
optical drive, BIOS, driver files, launch settings and existing user disks
stay unchanged. Keep private disks, archives and catalog proposals out of Git.

On Deluxe and Mega Deluxe, the same one-time import also removes the
GTA2 debug value that disables sound. A zero DWORD still suppresses audio.
The game’s volume and 3D sound preferences stay unchanged. Check the menu
and street scene for sound after the first boot. Base has no GTA2 changes.

## Existing Windows 98 SE disks

Use Device Manager or build the optional standalone utility with 32-bit
MinGW. Pass a new private output directory.

```sh
python3 apps/windows/win98/dma/build.py "$WORK/tool"
```

Back up the powered-off machine. Transfer `RBDMA.EXE` to the Windows shared
drive, choose **Start → Run** and enter `Z:\RBDMA.EXE`. Choose **Yes** to
enable DMA, then save your work and restart Windows. The default response
is **No**. Run it again and confirm to restore the previous automatic setting.
A restart is required after either change.

RBDMA checks Windows 98 SE, the RetroBoot display device, the Intel PIIX3
controller, the Microsoft primary IDE driver and the original fixed disk at
drive C. It requires an unset policy and inactive DMA. It writes
a one-byte ownership marker alongside the policy for rollback. An explicit
off setting, an existing unmarked on setting or an unfamiliar layout prevents
a change. A failed write should be checked in Device Manager before restart.

For manual control, open **Control Panel → System → Device Manager → Disk
drives → GENERIC IDE DISK TYPE95 → Properties → Settings**. Set or clear
**DMA** for the hard disk and restart. Do not change the CD-ROM setting.
Use this method to turn off the factory default.

## Validation

Run unit tests from the repository root. Set `RB_DMA_FAKETIME` on the Linux
builder for synthetic FAT copy and rejection tests. The utility build test
requires `i686-w64-mingw32-gcc` and `i686-w64-mingw32-objdump`.

```sh
RB_DMA_FAKETIME="$FAKETIME_LIB" python3 -B -m unittest discover -s apps/windows/win98/dma
```

Import each private archive and verify its expanded disk SHA-256. Boot a
disposable copy. Confirm Start opens and the staged file is gone. Use Windows
REGEDIT to export `HKLM\System` and `HKLM\Enum`. On the supported images, the
binary byte `IDEDMADRIVE0` under `System\CurrentControlSet\Services\Class\hdc\0001`
is the policy set by Device Manager. `DMACurrentlyUsed` under the `Enum\ESDI`
instance for C: reports the active mode. Expect 01 for each. The DVD drive
should still report 00. Shut down cleanly and check again on a cold boot.

For opt-in migration, test No, Yes, restart, restore and restart on a separate
copy. The active status should progress from 00 to 01 and back to 00. Confirm
that `IDEDMADRIVE0` and `RetroBootDMA1` return to absent. Repeat with explicit
00 set to verify the refusal path. Keep Windows registry exports private.
