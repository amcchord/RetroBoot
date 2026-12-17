# Windows 98 SE Deluxe v7 and Mega Deluxe v3

Both disks add 12 native Windows games. See the [game folders and controls](../../../../docs/manual/14-windows-311-95-98.md#windows-98-game-folders).

## Private inputs

Use Linux, Python 3.10+, mtools, GNU cp, libfaketime and the matching hostd source.
The build never fetches media. Keep commercial content and all output outside Git.

* Import the unbooted Deluxe v6 and Mega Deluxe v2 disks separately.
  The builder checks both configuration and disk hashes. Do not boot the originals.
* Supply the licensed Windows application directories under a private media
  directory. The folder names and EXEs are in `TITLES` in [period.py](period.py).
  [Package hashes](packages.json) cover each relative file name and file contents.
  Keep the original install layouts and notices. The private release inventory
  identifies the exact media, releases, installed files and setup options.
* Use the original catalog containing the parents, before either replacement.
  Have room for the archive, factory image, verification, import and a writable copy.

## Build and verify

Run from the checkout root with absolute paths in SOURCE, MEDIA, WORK, FAKETIME
and CATALOG. Use a new WORK directory. For Mega Deluxe change the parent,
set edition to mega and id to win-98-mega-deluxe-v3.

```sh
set -eu
umask 077
tool=apps/windows/win98/period
edition=deluxe
id=win-98-deluxe-v7
out="$WORK/$edition"
mkdir -p "$out"
python3 "$tool/period.py" "$edition" "$SOURCE" "$MEDIA" "$out/factory" "$FAKETIME"
python3 guest/build/catalog_archive.py "$out/factory" "$out/$id.thin.tar.gz" \
  --level 6 --verify "$out" --json "$out/facts.json" \
  --url "https://mcchord.net/retroboot-downloads/files/$id.thin.tar.gz"
python3 "$tool/stage.py" "$edition" "$CATALOG" "$out/facts.json" \
  "$out/$id.thin.tar.gz" "$out/installed"
```

After both imports run `PERIOD_IMAGES="$WORK" python3 -m unittest discover -s apps/windows/win98/period -v`.
The installer writes a candidate catalog entry to each installed directory.
Test writable copies on the Windows 98 SE profile with 128 MB and an empty
CD drive. Confirm saves after relaunch, audio, controls and Windows shutdown.
A change to published bytes requires new IDs, URLs and checksums.
