# Windows 98 SE Mega Deluxe

Build a separate disk from an unbooted, privately imported Windows 98 SE Deluxe v6.
The [published v2 disk](https://mcchord.net/retroboot-downloads/#win-98-mega-deluxe) is in the 7.3 catalog. The builder runs locally and leaves hosted files unchanged. Use software you have permission to run. Keep media, logs, archives and
registration data outside Git.

## Inputs

* Linux, Python 3.10+, GNU cp, mtools, libfaketime and the matching hostd source.
* The original v6 factory directory containing `config.json` and `disk.img`.
  The builder checks the disk SHA-256 and uses the existing FAT32 partition.
* An offline directory of the original ZIPs named and pinned in
  [inputs.json](inputs.json). The Humongous Entertainment files are English
  Windows [demos](https://www.scummvm.org/demos/). Use the updated airport
  and Freddi Fish demos, which work without installing WinG. Home Planet is
  [release 3.0 Full](https://www.fourmilab.ch/homeplanet/download/3.0/).
  The remaining inputs are period shareware or freely distributed programs.
  See [notices.txt](notices.txt) and the documents in the original packages.
  Archive availability does not establish rights to distribute a bundled disk.
* A copy of the matching 7.3 catalog, including the unchanged parent entry.
  Use the release fixture under `hostd/tests/data` for an offline test.

## Build and import

Run from this checkout's root. Use a private working directory with room
for four 4 GiB disks, the archive and the input ZIPs. Set `SOURCE`, `MEDIA`
and `FAKETIME_LIB` to the Windows directory, ZIP directory and absolute
libfaketime.so.1 path respectively. Set `WORK` to a new private directory.

```sh
set -eu
umask 077
tool=apps/windows/win98/mega
id=win-98-mega-deluxe-v2
mkdir "$WORK"
python3 "$tool/build.py" "$SOURCE" "$MEDIA" "$WORK/factory" "$FAKETIME_LIB"
python3 guest/build/catalog_archive.py "$WORK/factory" "$WORK/$id.thin.tar.gz" \
  --level 6 --verify "$WORK" --json "$WORK/facts.json" \
  --url "https://mcchord.net/retroboot-downloads/files/$id.thin.tar.gz"
python3 "$tool/stage.py" hostd/tests/data/retroboot-public.json \
  "$WORK/facts.json" "$WORK/$id.thin.tar.gz" "$WORK/installed"
RB_MEGA_DISK="$WORK/installed/$id/disk.img" python3 -m unittest discover -s "$tool" -v
```

Use the original 7.3.0 fixture from before v2 was added. The staging
tool rejects an ID or URL already in that catalog. It installs the local file
through `catalog.install_machine`. It verifies the reconstructed disk and
writes only the candidate entry to `installed/proposal.json`. Test a writable
copy of the installed machine. Leave the generated factory disk unbooted.
When changing any shipped bytes, use a new immutable edition ID and URL.

[Collection rows](collection.json) list a group, a title and an existing
Programs shortcut without its extension (or an absolute guest shortcut).
Five-field rows instead specify a folder under C:\KIDS, the executable and
the source ZIP. Original applications and installed helpers are left intact.
Deluxe v6 points SimCity at `C:\GAMES\SC2K`. The builder copies the installed
resources there, including its scenarios and sounds. The optional CD movie
is skipped when the drive is empty.
The Kids desktop shortcut opens the same folders used by the Start menu.
See the [Windows manual](../../../../docs/manual/14-windows-311-95-98.md).

See [Proxmox validation](validation.md) for the v2 play checks and limits.
