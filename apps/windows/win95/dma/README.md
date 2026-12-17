# Windows 95 factory IDE transfers

Run `stage95.py` on Linux with Python 3.10+, GNU cp, mtools and libfaketime.
It accepts exactly two unbooted factory pairs of `config.json` and `disk.img`.
The output must be a new directory outside the source. Keep the original
factory pair for rollback.

| Source | Output | PCI slots |
| --- | --- | --- |
| win-95-base-v3 | win-95-base-v4 | PCnet 3, Voodoo2 4 |
| win-95-deluxe-v4 | win-95-deluxe-v5 | Voodoo2 3, PCnet 4 |

Use a hostd build that lists `win-95-base-v4` under `WIN95_NETWORK_FIRST`.
An incorrect PCI order can trigger a Voodoo2 driver disk prompt at boot.

Set `SOURCE` to the source directory, `WORK` to a new private directory
and `FAKETIME_LIB` to the absolute path to `libfaketime.so.1`.

```sh
set -eu
umask 077
mkdir "$WORK"
python3 apps/windows/win95/dma/stage95.py "$SOURCE" "$WORK/factory" "$FAKETIME_LIB"
RB_DMA_FAKETIME="$FAKETIME_LIB" python3 -m unittest discover -s apps/windows/win95/dma
```

Package the unbooted output. Boot only disposable copies for validation.
On first boot the guest's REGEDIT requests DMA for the primary IDE master.
Both factory versions use `hdc\0003`. The Windows 95 driver negotiates the
transfer mode and reports `DMACurrentlyUsed`. The temporary startup script
deletes the import, runs the original sound and idle commands and restores
the original `AUTOEXEC.BAT`. Confirm that both `C:\RB95DMA.REG` and
`C:\RB95DMA.SAV` are gone. On a second boot, check for QEMU IDE DMA
reads and writes, working sound and networking, saved files and a clean exit.

To change the setting after installation, open **Control Panel → System →
Device Manager → Disk drives → GENERIC IDE DISK TYPE95 → Properties →
Settings**. Set or clear **DMA** on the hard disk and restart Windows.
Leave the CD-ROM and secondary IDE channel unchanged. The factory builder
rejects disks modified after installation.
