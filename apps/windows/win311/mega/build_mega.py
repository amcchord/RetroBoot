"""Create a separate Windows for Workgroups PC from licensed Deluxe v3 media."""

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from win311.build import Fat, items, seal

BASE = "win-311-deluxe-v3"
BASE_SHA = "207ca14e83620ee64e0f72dfb9d627b94861ca22477ed1091d527a0597f5a188"
EDITION = "win-311-mega-deluxe-v3"
# Bind the edition to one canonical manifest, without exposing its private file list.
MANIFEST_SHA = "9cc970d20f2a0dab9050ec99eff2d0996d0ce77a270afe0a03ee338d18555489"

# Caption, DOS path and optional arguments, optional source for a cached icon.
GROUPS = {
    18: (
        "Start Here",
        [
            ("Read Me", "WINDOWS/NOTEPAD.EXE CLUB/START.TXT", "NOTEPAD"),
            ("Pictures ABC", "ABC/PICABC.EXE", None),
            ("Coloring Book", "COLOR/COLOR.EXE", None),
            ("Puzzles", "PUZZLE/PUZZLES.EXE", None),
            ("Match", "MATCH/MATCH.EXE", None),
            ("Europe!", "EUROPE/EUROWIN.EXE", None),
            ("Freddi Fish", "FISH/FREDDEMO.EXE", None),
            ("Abacus", "ABACO/ABACO.EXE", None),
            ("Word Rescue", "WORD/WR1.EXE", "CARDFILE"),
            ("Math Rescue", "MATH/MR1.EXE", "CALC"),
        ],
    ),
    19: (
        "Studio and Lab",
        [
            ("Paintbrush", "WINDOWS/PBRUSH.EXE", "PBRUSH"),
            ("Write", "WINDOWS/WRITE.EXE", "WRITE"),
            ("Piano", "PIANO/PIANO.EXE", None),
            ("Canyon", "WINDOWS/MPLAYER.EXE WINDOWS/CANYON.MID", "MPLAYER"),
            ("Moon Walk", "WINDOWS/SOUNDREC.EXE PLANET/MOONSTEP.WAV", "SOUNDREC"),
            ("Home Planet", "PLANET/HPLANET.EXE", None),
            ("The Moon", "WINDOWS/PBRUSH.EXE PLANET/FULLMOON.BMP", "PBRUSH"),
            ("Calculator", "WINDOWS/CALC.EXE", "CALC"),
            ("Clock", "WINDOWS/CLOCK.EXE", "CLOCK"),
            ("Notes", "WINDOWS/NOTEPAD.EXE CLUB/NOTES.TXT", "NOTEPAD"),
        ],
    ),
    14: (
        "Adventures",
        [
            ("Lemmings", "LEMMINGS/VGALEMMI.EXE", "DOSPRMPT"),
            ("Block Breaker", "BLOCK/BLOCK.EXE", None),
            ("Daisy", "GARDEN/DGARDEN.EXE", None),
            ("Oregon Trail", "GAMES/DOS/OREGON/PLAY.BAT", "OREGON"),
            ("Prince", "GAMES/DOS/POP/PLAY.BAT", "POP"),
            ("SimCity", "GAMES/DOS/SIMCITY/PLAY.BAT", "SIMCITY"),
        ],
    ),
}


def short_name(name):
    if not re.fullmatch(r"[A-Z0-9_-]{1,8}(?:\.[A-Z0-9_-]{1,3})?", name) or re.fullmatch(
        r"CON|NUL|AUX|PRN|COM[1-9]|LPT[1-9]", name.split(".")[0]
    ):
        raise ValueError(f"Invalid DOS name: {name}")
    return name


def dib_icon(data):
    """Convert the original 32-pixel Win16 DIB to Program Manager's two planes."""
    if data[:16] != struct.pack("<IIIHH", 40, 32, 64, 1, 4) or len(data) < 744:
        raise ValueError("Expected 32x32, 16-color icon")
    # Standard VGA palette. DIB scanlines are bottom-up, DDB rows top-down.
    rows = [data[i : i + 16] for i in range(104, 616, 16)]
    masks = [data[i : i + 4] for i in range(616, 744, 4)]
    # The 8-bit desktop reserves the first and last eight palette slots.
    colors = [(r, g, b) for b, g, r, _ in struct.iter_unpack("4B", data[40:104])]
    system = [
        (0, 0, 0),
        (128, 0, 0),
        (0, 128, 0),
        (128, 128, 0),
        (0, 0, 128),
        (128, 0, 128),
        (0, 128, 128),
        (192, 192, 192),
        (128, 128, 128),
        (255, 0, 0),
        (0, 255, 0),
        (255, 255, 0),
        (0, 0, 255),
        (255, 0, 255),
        (0, 255, 255),
        (255, 255, 255),
    ]
    indices = []
    for rgb in colors:
        index = min(range(16), key=lambda j: sum((c - t) ** 2 for c, t in zip(rgb, system[j])))
        indices.append(index if index < 8 else index + 240)
    xor = bytes(indices[i] for row in reversed(rows) for x in row for i in (x >> 4, x & 15))
    return [struct.pack("<5HBB", 16, 16, 32, 32, 4, 1, 8), b"".join(reversed(masks)), xor]


def native_icon(data):
    ne = struct.unpack_from("<I", data, 60)[0]
    if data[ne : ne + 2] != b"NE":
        raise ValueError("Expected Win16 executable")
    pos = ne + struct.unpack_from("<H", data, ne + 36)[0]
    shift = struct.unpack_from("<H", data, pos)[0]
    pos += 2
    while True:
        kind, count = struct.unpack_from("<HH", data, pos)
        if not kind:
            raise ValueError("No suitable application icon")
        pos += 8
        for _ in range(count):
            offset, length = struct.unpack_from("<HH", data, pos)
            pos += 12
            if kind == 0x8003:
                start = offset << shift
                raw = data[start : start + (length << shift)]
                if raw[:16] == struct.pack("<IIIHH", 40, 32, 64, 1, 4):
                    return dib_icon(raw)


def path(name):
    return ("C:/" + name).replace("/", "\\").encode("ascii")


def group(title, entries):
    """Encode PMCC records, including a per-item working directory."""
    data = bytearray(34 + len(entries) * 2)
    struct.pack_into(
        "<4s15H",
        data,
        0,
        b"PMCC",
        0,
        0,
        1,
        3,
        3,
        598,
        172,
        31,
        187,
        len(data),
        32,
        32,
        0x108,
        0,
        len(entries),
    )
    data.extend(title.encode("ascii") + b"\0")
    tags = bytearray(struct.pack("<HHH4s", 0x8000, 0xFFFF, 10, b"PMCC"))
    for i, (caption, command, iconfile, icon) in enumerate(entries):
        pos = len(data)
        struct.pack_into("<H", data, 34 + i * 2, pos)
        data.extend(bytes(24))
        offsets = []
        for field in [*icon, caption.encode("ascii") + b"\0", command + b"\0", iconfile + b"\0"]:
            offsets.append(len(data))
            data.extend(field)
        struct.pack_into(
            "<12H", data, pos, 41 + i % 5 * 116, 6 + i // 5 * 70, 0, *map(len, icon), *offsets
        )
        cwd = command.split()[0].rsplit(b"\\", 1)[0] + b"\\\0"
        tags.extend(struct.pack("<HHH", 0x8101, i, 6 + len(cwd)) + cwd)
    if len(data) % 2:
        data.append(0)
    struct.pack_into("<H", data, 6, len(data))
    return seal(data + tags + struct.pack("<HHH", 0xFFFF, 0xFFFF, 0))


def desktop(fat):
    ini = fat.read("WINDOWS/PROGMAN.INI")
    files = {int(n): p.decode() for n, p in re.findall(rb"Group(\d+)=C:\\WINDOWS\\(\w+\.GRP)", ini)}
    if set(files) != set(range(1, 18)) or files[14] != "DOSGAMES.GRP":
        raise ValueError("Unexpected Deluxe groups")
    icons = {}
    for num in (1, 2, 14):
        raw = fat.read("WINDOWS/" + files[num])
        for i, (name, label, icon) in enumerate(items(raw)):
            if num == 14:
                name = ("KEEN4", "POP", "SCORCH", "OREGON", "SIMCITY", "CIV", "DOOM")[i]
            icons[name] = icon
    for n, (title, shortcuts) in GROUPS.items():
        entries = []
        for caption, cmd, source in shortcuts:
            exe, *args = cmd.split()
            binary = fat.read(exe)
            for name in args:
                fat.read(name)
            ico = path(exe)
            if source is None:
                icon = native_icon(binary)
            else:
                icon = icons[source]
            entries.append((caption, b" ".join(map(path, cmd.split())), ico, icon))
        files[n] = f"CLUB{n}.GRP"
        fat.write("WINDOWS/" + files[n], group(title, entries))
    order = [18, 19, 14, 12, 15, 16, 17, 13, 4, 2, 1, 10, 11, 8, 5, 3, 6, 7, 9]
    for i, n in enumerate(order[1:]):
        filename = "WINDOWS/" + files[n]
        raw = bytearray(fat.read(filename))
        struct.pack_into("<H", raw, 8, 2)
        struct.pack_into("<HH", raw, 18, 31 + 101 * (i % 6), 187 + 73 * (i // 6))
        fat.write(filename, seal(raw))
    ini = ini.split(b"[Groups]")[0]
    ini = re.sub(rb"Order=[^\r\n]+", b"Order= " + b" ".join(str(n).encode() for n in order), ini)
    ini += b"[Groups]\r\n"
    for n, name in sorted(files.items()):
        ini += f"Group{n}=".encode() + path("WINDOWS/" + name) + b"\r\n"
    fat.write("WINDOWS/PROGMAN.INI", ini)


def validate_media(media, lock):
    canonical = json.dumps(lock, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != MANIFEST_SHA:
        raise ValueError(f"Unexpected activity manifest for {EDITION}")
    folders = {k.split("/")[0] for k in lock}
    expected = {cmd.split("/")[0] for _, group in GROUPS.values() for _, cmd, _ in group}
    if folders != expected - {"WINDOWS", "GAMES"}:
        raise ValueError("Expected the complete private activity set")
    required = {
        "FISH/WING32.DLL",
        "FISH/WING.DLL",
        "MATH/VENDOR.DOC",
        "WORD/VENDOR.DOC",
        "EUROPE/EUROWIN.TXT",
        "GARDEN/README.TXT",
        "BLOCK/BLOCKE.TXT",
        "PIANO/READ.ME",
    }
    if not required <= lock.keys():
        raise ValueError("Missing runtime or notices")
    files = {}
    for name, digest in sorted(lock.items()):
        folder, file = name.split("/")
        src = media / short_name(folder) / short_name(file)
        if src.is_symlink() or src.parent.is_symlink() or not src.is_file():
            raise ValueError(name)
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(name)
        if folder == "FISH" and file in {
            "WING.DLL",
            "WING32.DLL",
            "WINGDE.DLL",
            "WINGDIB.DRV",
            "WINGPAL.WND",
        }:
            name = "WINDOWS/SYSTEM/" + file
        files[name] = data
    return folders, files


def startup(auto):
    # With PCnet loaded, Math Rescue needs the 28 KiB held by SMARTDRV.
    cache = b"LH C:\\DOS\\SMARTDRV.EXE 2048\r\n"
    if not auto.startswith(b"@ECHO OFF\r\n") or auto.count(cache) != 1:
        raise ValueError("Unexpected Windows startup script")
    # DOS reports local clock values. Use GMT for the planetarium model.
    return auto.replace(cache, b"").replace(b"@ECHO OFF\r\n", b"@ECHO OFF\r\nSET TZ=GMT0\r\n", 1)


def install(fat, media, lock):
    folders, files = validate_media(media, lock)
    for folder in sorted(folders | {"CLUB"}):
        subprocess.run(["mmd", *fat.drive, "::/" + short_name(folder)], check=True, env=fat.env)
    for name, data in files.items():
        fat.write(name, data)
    for doc in ("START.TXT", "NOTES.TXT"):
        data = Path(__file__).with_name(doc).read_text(encoding="ascii")
        fat.write("CLUB/" + doc, data.replace("\n", "\r\n").encode())
    fat.write("AUTOEXEC.BAT", startup(fat.read("AUTOEXEC.BAT")))
    desktop(fat)


def build(archive, media, lock, dest):
    dest.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=dest) as tmp, archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != BASE_SHA:
            raise ValueError("Requires the original 7.3.0 Deluxe v3 archive")
        stream.seek(0)
        subprocess.run(
            ["tar", "xzf", "-", "-C", tmp, "disk.img", "config.json"], stdin=stream, check=True
        )
        disk, config = Path(tmp) / "disk.img", Path(tmp) / "config.json"
        disk.chmod(0o600)
        template = json.loads(config.read_bytes())
        if template["id"] != BASE or template["win311Display"] != "rb-vbe-1":
            raise ValueError(BASE)
        install(Fat(disk), media, lock)
        template["id"] = EDITION
        (dest / "config.json").write_text(json.dumps(template, indent=2) + "\n")
        disk.rename(dest / "disk.img")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("archive", "media", "lock", "dest"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    if not Path(os.environ.get("FAKETIME_LIB", "")).is_file():
        parser.error("Set FAKETIME_LIB to libfaketime.so.1")
    build(args.archive, args.media, json.loads(args.lock.read_bytes()), args.dest)
