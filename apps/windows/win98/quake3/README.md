# Quake III Arena Demo for Windows 98 SE

Build a separate, private Deluxe v8 or Mega Deluxe v4 from the unbooted
Deluxe v7 or Mega Deluxe v3 factory directory. These inputs come from
the December 2026 period-games build (`c250078`). Never use a player's disk.
This tool preserves the existing games and adds a single Start menu shortcut
to **Programs → Games → 3dfx 3D Games**. The Kids menu stays unchanged.

## Inputs

- Linux, Python 3.10+, GNU cp, mtools, libfaketime and the matching hostd.
- A private directory for the output, archive and verification copy. Allow
  16 GiB of free space per edition.
- The English Windows demo installer `Q3ADemo.exe`, SHA-256
  `6af96cb1b5c97535c9923d8855ca85ec21b21b65b48738b2c5e674e17c65835d`.
  Run the installer on a disposable Windows PC with permission to accept
  its terms. Copy the complete installed directory from the offline disk
  before the first game launch. Keep the names and casing as read by
  `mcopy -s`. The builder pins the names and contents of 303 files, including
  the original help, license and game data. Only the local uninstall log
  is omitted.

Keep the installer, installed tree, archives, restored machines and any
catalog proposals private. Publication needs separate review.

## Build

Run from the checkout root. Set `SOURCE` to the corresponding parent directory
with `config.json` and `disk.img`, `MEDIA` to the installed demo directory,
`FAKETIME_LIB` to the absolute path to `libfaketime.so.1`, and `WORK` to
a new private directory. For Mega Deluxe, use `edition=mega` and
`id=win-98-mega-deluxe-v4`.

```sh
set -eu
umask 077
edition=deluxe
id=win-98-deluxe-v8
mkdir "$WORK"
python3 apps/windows/win98/quake3/prepare.py \
    "$edition" "$SOURCE" "$MEDIA" "$WORK/factory" "$FAKETIME_LIB"
python3 guest/build/catalog_archive.py "$WORK/factory" "$WORK/$id.thin.tar.gz" \
    --level 6 --verify "$WORK" --json "$WORK/facts.json"
```

## Check

Import each archive into a private staging directory through
`retroboot.catalog.install_machine`. Compare its `disk.img` SHA-256 with the
factory disk and `verify.disk_sha256` in `facts.json`. For the optional
integration test, set `RB_Q3_IMPORTS` to the directory containing
`deluxe/installed/win-98-deluxe-v8` and `mega/installed/win-98-mega-deluxe-v4`.
Omit it for media-free unit tests.

```sh
python3 -B -m unittest discover -s apps/windows/win98/quake3
PYTHONPATH=hostd python3 -B -m unittest discover -s apps/windows/win98/mega
```

Boot **copies** of the imports. Launch Quake III Arena Demo through its
shortcut, select a game, check sound and input, quit to Windows and launch
another game. The shortcut selects the installed 3dfx OpenGL driver at
640 × 480 and sets half volume. It starts at the menu. No recorded match,
benchmark, custom frame cap or low-detail setting is forced.
