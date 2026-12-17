"""Copy an installed Quake III Arena demo into a new, private Windows 98 image."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from mega import build as base

# Unbooted Windows 98 period-game factory disks. Keep existing installs intact.
EDITIONS = {
    "deluxe": ("win-98-deluxe-v7", "win-98-deluxe-v8",
               "5817ef51ddb6efa6a88f2aa8f077d7cd23aa5cb0c2bc5f49c6c662aeaad3b792",
               "9ee3455eccad25285502de0b21188f35ae8ee53c8a64e07b3cf431605c7578d8"),
    "mega": ("win-98-mega-deluxe-v3", "win-98-mega-deluxe-v4",
             "6a4ae1aa6e5e74dbff3c7ff0f60ed3d104bbc4b8a3cb08c520708fae29224dce",
             "89455f1d76f5c983d71435344971d3cb138ffb02cade79c9120ef4f446e987ba"),
}
MEDIA = "812e75a87545db43b70e7b10ee1b6f3eb25350e0869644f367219616b4020825"
FOLDER = base.PROGRAMS + "/Games/3dfx 3D Games"
LINK = FOLDER + "/Quake III Arena Demo.lnk"
ARGS = "+set r_glDriver 3dfxvgl +set r_mode 3 +set com_introplayed 1 +set s_volume 0.5"
GAME = "/Q3ADEMO"


def verify(media):
    """Pin installed names and bytes including the license. Skip the local uninstall log."""
    digest = hashlib.sha256()
    files = []
    if media.is_symlink() or not media.is_dir():
        raise ValueError("Expected a local installation directory")
    for path in sorted(media.rglob("*")):
        if path.is_symlink():
            raise ValueError("Unexpected symlink")
        name = path.relative_to(media).as_posix()
        if path.is_dir() or name == "uninstal.log":
            continue
        if not path.is_file():
            raise ValueError(name)
        digest.update(name.encode("ascii") + b"\0" + bytes.fromhex(base.sha(path)))
        files.append(name)
    if digest.hexdigest() != MEDIA:
        raise ValueError("Expected a fresh, unplayed demo with original help and license")
    return files


def build(edition, source, media, output, faketime):
    parent, new, config_pin, disk_pin = EDITIONS[edition]
    if base.sha(source / "config.json") != config_pin or base.sha(source / "disk.img") != disk_pin:
        raise ValueError(f"Expected an unbooted {parent} factory image")
    config = json.loads((source / "config.json").read_text())
    files = verify(media)
    output.mkdir()
    with tempfile.TemporaryDirectory(dir=output) as temp:
        disk = Path(temp) / "disk.img"
        subprocess.run(["cp", "--sparse=always", "--", source / "disk.img", disk], check=True)
        disk.chmod(0o600)
        env = dict(os.environ, LD_PRELOAD=str(faketime.resolve(strict=True)), LC_ALL="C",
                   TZ="UTC", FAKETIME="1999-12-01 12:00:00")

        def fat(command, *args, data=None):
            return subprocess.check_output([command, "-i", str(disk) + "@@1048576", *args],
                                           env=env, input=data)

        def put(path, data):
            fat("mcopy", "-D", "s", "-", "::" + path, data=data)
            if fat("mtype", "::" + path) != data:
                raise ValueError(f"Readback failed for {path}")

        folders = set()
        for name in files:
            target = Path(GAME) / name
            for folder in reversed(target.parents):
                if str(folder) != "/" and folder not in folders:
                    fat("mmd", "::" + str(folder))
                    folders.add(folder)
            put(str(target), (media / name).read_bytes())
        put(LINK, base.link(GAME + "/quake3.exe", FOLDER, arguments=ARGS))
        print(fat("mdir", "::" + FOLDER).decode())
        config["id"] = new
        (output / "config.json").write_text(json.dumps(config, indent=2) + "\n")
        os.link(disk, output / "disk.img")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITIONS)
    for arg in ("source", "media", "output", "faketime"):
        parser.add_argument(arg, type=Path)
    build(**vars(parser.parse_args()))
