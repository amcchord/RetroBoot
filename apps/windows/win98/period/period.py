"""Build Windows 98 SE game editions offline from verified factory disks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from mega import build as base

# Parent ID, new ID, config and disk pins.
EDITIONS = {
    "deluxe": (base.PARENT, "win-98-deluxe-v7", base.CONFIG, base.DISK),
    "mega": (base.EDITION, "win-98-mega-deluxe-v3",
             "ac47f263a589c8650fc6fc17caa3a764f7e6b43ba7ffd5719f02c9c5ccc4b08e",
             "6da3530f13be0b924344ea8adfb7b4eb7fb9ae336d28e24db755602bf7639ed2"),
}
GAMES = base.PROGRAMS + "/Games"
PLAY = "/PLAY"
# Group, Start menu title, private package directory and Windows program.
TITLES = [
    ("LucasArts", "Indiana Jones and His Desktop Adventures", "INDY", "DESKADV.EXE"),
    ("LucasArts", "Star Wars - Yoda Stories", "YODA", "Yodesk.exe"),
    ("MECC", "The Oregon Trail", "OREGON", "OREGON.EXE"),
    ("MECC", "The Amazon Trail", "AMAZON", "AMAZON.EXE"),
    ("MECC", "The Yukon Trail", "YUKON", "YUKON.EXE"),
    ("MECC", "Word Munchers Deluxe", "WORD", "WMUNCHER.EXE"),
    ("MECC", "Odell Down Under", "ODELL", "ODELL.EXE"),
    ("MECC", "Storybook Weaver Deluxe", "STORY", "SBW.EXE"),
    ("MECC", "Math Munchers Deluxe", "MATH", "MUNCHER.EXE"),
    ("Maxis", "SimFarm", "FARM", "WSIMFARM.EXE"),
    ("MECC", "Knowledge Munchers Deluxe", "KNOW", "TMUNCH32.EXE"),
    ("Maxis", "SimTower", "TOWER", "SIMTOWER.EXE"),
]


def fingerprint(folder):
    """Hash names and bytes in stable order. Only accept plain DOS paths."""
    digest = hashlib.sha256()
    seen = set()
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if (path.is_symlink() or not re.fullmatch(r"[A-Za-z0-9_!~$%&'()#. /-]+", name)
                or name.casefold() in seen or any(p.endswith((" ", ".")) for p in name.split("/"))):
            raise ValueError(f"Unsafe path or FAT collision: {name}")
        seen.add(name.casefold())
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(name)
        digest.update(name.encode("ascii") + b"\0" + bytes.fromhex(base.sha(path)))
    return digest.hexdigest()


def verify(media):
    pins = json.loads((HERE / "packages.json").read_text())
    if set(pins) != {code for _, _, code, _ in TITLES}:
        raise ValueError("Package list mismatch")
    for _, _, code, exe in TITLES:
        folder = media / code
        if folder.is_symlink() or fingerprint(folder) != pins[code]:
            raise ValueError(f"Check the installed files for {code}")
        with (folder / exe).open("rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError(exe)
            f.seek(60)
            f.seek(int.from_bytes(f.read(4), "little"))
            if f.read(2) not in (b"NE", b"PE"):
                raise ValueError(f"Expected a Windows executable: {exe}")


def build(edition, source, media, output, faketime):
    parent, new, config_pin, disk_pin = EDITIONS[edition]
    if base.sha(source / "config.json") != config_pin or base.sha(source / "disk.img") != disk_pin:
        raise ValueError(f"Expected unbooted {parent}")
    config = json.loads((source / "config.json").read_text())
    verify(media)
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

        def read(path):
            return fat("mtype", "::" + path)

        def put(path, data):
            fat("mcopy", "-D", "s", "-", "::" + path, data=data)
            if read(path) != data:
                raise ValueError(f"Readback failed: {path}")

        def mkdir(path):
            fat("mmd", "::" + path)

        mkdir(PLAY)
        for _, _, code, _ in TITLES:
            package = media / code
            dest = PLAY + "/" + code
            mkdir(dest)
            for file in sorted(package.rglob("*")):
                # Loading WinG beside the EXE silently closes these 16-bit games.
                if code in ("INDY", "TOWER") and file.name.startswith("WING"):
                    continue
                if code == "TOWER" and file.name in ("WAVMIX16.DLL", "WAVEMIX.INI"):
                    continue
                path = dest + "/" + file.relative_to(package).as_posix()
                if file.is_dir():
                    mkdir(path)
                else:
                    put(path, file.read_bytes())

        # WinG loads its drivers from SYSTEM. Neither factory image has WinG.
        for file in sorted((media / "INDY").glob("WING*")):
            put("/WINDOWS/SYSTEM/" + file.name, file.read_bytes())

        put("/WINDOWS/SYSTEM/WAVMIX16.DLL", (media / "TOWER/WAVMIX16.DLL").read_bytes())
        put("/WINDOWS/YUKON.INI", b"[Game Configuration]\r\nAllow music=1\r\nAllow sound=1\r\n"
            b"Allow voice=1\r\nGame Dir=C:\\PLAY\\YUKON\r\n")
        for code, ini in (("KNOW", "TMUNCHER.INI"), ("MATH", "MUNCHER.INI"),
                          ("WORD", "WMUNCHER.INI")):
            put("/WINDOWS/" + ini, (media / code / ini).read_bytes())
        # The original Deluxe registry points to C:\GAMES\SC2K.
        # Mega already includes this mirror.
        if edition == "deluxe":
            sim = "/Program Files/Maxis/SimCity 2000/"
            listing = fat("mdir", "-b", "-s", "::" + sim).decode("cp850").splitlines()
            mkdir("/GAMES/SC2K")
            for item in sorted(listing):
                name = item.removeprefix("::" + sim)
                if name.endswith("/"):
                    mkdir("/GAMES/SC2K/" + name.rstrip("/"))
                elif "/" in name or name.upper() == "DEFAULT.SC2":
                    put("/GAMES/SC2K/" + name, read(sim + name))
        if not read("/GAMES/SC2K/DATA/DATA_USA.DAT"):
            raise ValueError("Missing SimCity 2000 resources")

        guide = (HERE / "play.txt").read_text().replace("\n", "\r\n").encode("cp1252")
        put(PLAY + "/PLAY.TXT", guide)
        roots = [GAMES]
        if edition == "mega":
            roots.append(base.KIDS)
            old = read("/KIDS/GUIDE.TXT")
            fat("mdel", "::/KIDS/GUIDE.TXT")
            put("/KIDS/GUIDE.TXT", old + b"\r\n" + guide)
        for root in roots:
            for group in sorted({row[0] for row in TITLES}):
                mkdir(root + "/" + group)
            for group, title, code, exe in TITLES:
                folder = root + "/" + group
                put(folder + "/" + title + ".lnk", base.link(f"{PLAY}/{code}/{exe}", folder))
            put(root + "/Maxis/SimCity 2000.lnk", read(GAMES + "/Windows Games/SimCity 2000.lnk"))
            put(root + "/Game Guide.lnk", base.link(PLAY + "/PLAY.TXT", root))

        print(fat("mdir", "::" + PLAY).decode())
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
