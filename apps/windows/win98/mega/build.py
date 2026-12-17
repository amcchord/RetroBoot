#!/usr/bin/env python3
"""Prepare a new Windows 98 SE Mega Deluxe factory image from an imported v6."""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path, PurePosixPath
import struct
import subprocess
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
PARENT = "win-98-deluxe-v6"
CONFIG = "46150de3d0e6d06648796d67b7bc6f53fbcbafeff277153fa54a0dad4b6a78a0"
DISK = "3df8885d02803623872b9acefd08bab9bebf8dcf24c708daf5e9200cb8f45257"
EDITION = "win-98-mega-deluxe-v2"
NAME = "Windows 98 SE Mega Deluxe"
PROGRAMS = "/WINDOWS/Start Menu/Programs"
KIDS = PROGRAMS + "/Kids"
DESKTOP = "/WINDOWS/Desktop"
GUIDE = "Start Here.lnk"


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 << 20), b""):
            h.update(block)
    return h.hexdigest()


def link(path, folder, *, directory=False, arguments=""):
    """ANSI Shell Link with local LinkInfo, relative path and working directory."""
    target = "C:" + path.replace("/", "\\")
    relative = ntpath.relpath(target, "C:" + folder.replace("/", "\\"))
    attr = 16 if directory else 32
    flags = 0x1a | (0x20 if arguments else 0)  # HasArguments
    header = struct.pack("<I16sII24xII16x", 76, bytes.fromhex(
        "0114020000000000c000000000000046"), flags, attr, 0, 1)
    # Volume ID of the hash-pinned factory FAT32 partition.
    volume = struct.pack("<4I", 26, 3, 0x3A6E18EC, 16) + b"RETROBOOT\0"
    base = target.encode("ascii") + b"\0"
    end = 28 + len(volume) + len(base)
    info = struct.pack("<7I", end + 1, 28, 1, 28, 28 + len(volume), 0, end)

    def string(value):
        return struct.pack("<H", len(value)) + value.encode("ascii")
    return (header + info + volume + base + b"\0" + string(relative)
            + string(target if directory else ntpath.dirname(target))
            + (string(arguments) if arguments else b"") + bytes(4))


def members(path, expected):
    if sha(path) != expected:
        raise ValueError(f"Unexpected media hash for {path.name}")
    with ZipFile(path) as z:
        for item in sorted(z.infolist(), key=lambda x: x.filename):
            name = item.filename
            p = PurePosixPath(name)
            if not p.parts or p.is_absolute() or ".." in p.parts or any(
                    ch in name for ch in '\\:*?"<>|'):
                raise ValueError(f"Invalid media path {name}")
            if not item.is_dir():
                yield str(p), z.read(item)


def build(source, media, output, faketime):
    if sha(source / "config.json") != CONFIG or sha(source / "disk.img") != DISK:
        raise ValueError("Expected the original Windows 98 SE Deluxe v6 factory disk")
    config = json.loads((source / "config.json").read_text())
    output.mkdir()
    with tempfile.TemporaryDirectory(dir=output) as temp:
        disk = Path(temp) / "disk.img"
        subprocess.run(["cp", "--sparse=always", "--", source / "disk.img", disk], check=True)
        disk.chmod(0o600)
        env = dict(os.environ, LD_PRELOAD=str(faketime.resolve(strict=True)),
                   FAKETIME="1999-12-01 12:00:00", TZ="UTC", LC_ALL="C")

        def fat(cmd, *args, data=None):
            return subprocess.check_output([cmd, "-i", str(disk) + "@@1048576", *args],
                                           input=data, env=env)

        def read(path):
            return fat("mtype", "::" + path)

        created = set()

        def put(path, data):
            for folder in reversed(PurePosixPath(path).parents):
                if folder in created or str(folder) in ("/", "/WINDOWS", "/WINDOWS/Start Menu",
                                                        "/GAMES", PROGRAMS, DESKTOP):
                    continue
                fat("mmd", "::" + str(folder))
                created.add(folder)
            fat("mcopy", "-D", "s", "-", "::" + path, data=data)
            if read(path) != data:
                raise ValueError(f"Guest file did not verify: {path}")

        # Deluxe v6 points both SIMCITY.INI and the Maxis registry keys at
        # C:\GAMES\SC2K. Mirror its installed resources, leaving both the
        # original installation and the Windows registry untouched.
        sim = "/Program Files/Maxis/SimCity 2000/"
        listing = fat("mdir", "-b", "-s", "::" + sim).decode("cp850").splitlines()
        for path in sorted(listing):
            relative = path.removeprefix("::" + sim)
            if relative == path or relative.endswith("/"):
                continue
            if "/" in relative or relative.upper() == "DEFAULT.SC2":
                put("/GAMES/SC2K/" + relative, read(sim + relative))
        if not read("/GAMES/SC2K/DATA/DATA_USA.DAT"):
            raise ValueError("Missing SimCity 2000 newspaper data")

        pins = json.loads((HERE / "inputs.json").read_text())
        items = json.loads((HERE / "collection.json").read_text())
        for file in ("guide", "notices"):
            body = (HERE / (file + ".txt")).read_text().replace("\n", "\r\n")
            put("/KIDS/" + file.upper() + ".TXT", body.encode("cp1252"))
        for group, title, target, *addition in items:
            folder = KIDS + "/" + group
            if addition:
                exe, archive = addition
                dest = "/KIDS/" + target + "/"
                for name, data in members(media / archive, pins[archive]):
                    put(dest + name, data)
                if read(dest + exe)[:2] != b"MZ":
                    raise ValueError(f"Missing executable for {title}")
                shortcut = link(dest + exe, folder)
            else:
                src = target if target.startswith("/") else PROGRAMS + "/" + target
                shortcut = read(src + ".lnk")
            put(folder + "/" + title + ".lnk", shortcut)

        for folder in (KIDS, DESKTOP):
            put(folder + "/" + GUIDE, link("/KIDS/GUIDE.TXT", folder))
        # Keep the full Deluxe menu, but avoid featuring the general games on the desktop.
        fat("mdel", "::" + DESKTOP + "/Games.lnk")
        put(DESKTOP + "/Kids.lnk", link(KIDS, DESKTOP, directory=True))
        put(DESKTOP + "/LEGO Island.lnk", read(KIDS + "/Adventures/LEGO Island.lnk"))
        print(fat("mdir", "::/KIDS").decode())
        config.update(id=EDITION, name=NAME)
        (output / "config.json").write_text(json.dumps(config, indent=2) + "\n")
        os.link(disk, output / "disk.img")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "media", "output", "faketime"):
        parser.add_argument(arg, type=Path)
    build(**vars(parser.parse_args()))
