"""Build a separate Windows 3.11 machine from verified, private catalog media."""

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import tempfile
from pathlib import Path

# The inputs predate native display support. The live catalog contains the outputs.
ORIGINAL_ARCHIVES = {
    "win-311-base-v1": "e0c799d37607415bf68adc7cfd209f565a89834b974fb6cb612f8e1364aff6b1",
    "win-311-deluxe-v2": "84f49fabb8904fe5e61cf66f84d85573eec2c6f4b47aba3d759bea9b89b6606b",
}
PACKS = (
    "CRUEL GOLF WINMINE PEGGED TP TETRIS TIC IDLEWILD",
    "FREECELL JIGSAWED PIPE RATTLER RODENT STONES TUTSTOMB",
    "FUJIGOLF KLOTSKI LIFEGEN SKI TETRAVEX TRIPEAKS WORDZAP",
    "CHESS CHIPS BLAKJAK GOFIGURE JEZZBALL MAXWELL TICTACDP",
)
WEP = b"C:\\GAMES\\WEP\\"


def unpack(source, edition, dest):
    expected = ORIGINAL_ARCHIVES[edition]
    with source.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Expected the original {edition} thin archive")
        f.seek(0)
        subprocess.run(
            ["tar", "xzf", "-", "-C", dest, "disk.img", "config.json"], stdin=f, check=True
        )
    disk = dest / "disk.img"
    disk.chmod(0o600)
    return disk


class Fat:
    """Only the private, freshly extracted first partition is writable."""

    def __init__(self, disk):
        with disk.open("rb") as f:
            mbr = f.read(512)
        start = struct.unpack_from("<I", mbr, 454)[0]
        if not start or mbr[510:] != b"\x55\xaa":
            raise ValueError("Missing partition table")
        self.drive = ["-i", f"{disk}@@{512 * start}"]
        self.env = dict(os.environ, TZ="UTC", MTOOLSRC="/dev/null")
        if "FAKETIME_LIB" in os.environ:
            self.env.update(LD_PRELOAD=os.environ["FAKETIME_LIB"], FAKETIME="2026-12-15 00:00:00")

    def read(self, name):
        return subprocess.check_output(["mtype", *self.drive, "::/" + name], env=self.env)

    def write(self, name, data):
        subprocess.run(
            ["mcopy", "-o", *self.drive, "-", "::/" + name], input=data, check=True, env=self.env
        )
        if self.read(name) != data:
            raise ValueError(f"Readback failed for {name}")


def checksum(data):
    return sum(x for (x,) in struct.iter_unpack("<H", data + b"\0" * (len(data) % 2))) & 0xFFFF


def seal(group):
    struct.pack_into("<H", group, 4, 0)
    struct.pack_into("<H", group, 4, -checksum(group) & 0xFFFF)
    return bytes(group)


def items(data):
    """Read names, command lines and the cached icon planes from Win16 groups."""
    if data[:4] != b"PMCC" or checksum(data):
        raise ValueError("Bad Program Manager group")
    (count,) = struct.unpack_from("<H", data, 32)
    for (pos,) in struct.iter_unpack("<H", data[34 : 34 + count * 2]):
        if not pos:
            continue
        fields = struct.unpack_from("<12H", data, pos)
        label, command = (data[p : data.index(0, p)] for p in fields[9:11])
        icon = [data[p : p + n] for p, n in zip(fields[6:9], fields[3:6])]
        if any(len(i) != n for i, n in zip(icon, fields[3:6])):
            raise ValueError("Truncated group icon")
        yield command.upper().split(b"\\")[-1].split(b".")[0].decode(), label, icon


def make_group(number, entries, icons):
    # PMCC contains absolute 16-bit offsets. Copy only the cached icon data,
    # never offsets into the old group. The extension records set working dirs.
    count = len(entries)
    group = bytearray(34 + count * 2)
    struct.pack_into(
        "<4sHH13H",
        group,
        0,
        b"PMCC",
        0,
        0,
        1 if number == 1 else 2,
        4,
        4,
        480,
        189,
        21 + max(0, number - 2) * 80,
        208,
        len(group),
        32,
        32,
        0x108,
        0,
        count,
    )
    group.extend(f"Entertainment Pack {number}\0".encode())
    for i, name in enumerate(entries):
        label, icon = icons[name]
        target = WEP + name.encode() + b".EXE\0"
        pos = len(group)
        struct.pack_into("<H", group, 34 + 2 * i, pos)
        group.extend(bytes(24))
        offsets = []
        for field in [*icon, label + b"\0", target, target]:
            offsets.append(len(group))
            group.extend(field)
        struct.pack_into(
            "<12H", group, pos, 38 + 112 * (i % 4), 8 + 76 * (i // 4), 0, *map(len, icon), *offsets
        )
    if len(group) % 2:
        group.append(0)
    struct.pack_into("<H", group, 6, len(group))
    group.extend(struct.pack("<HHH4s", 0x8000, 0xFFFF, 10, b"PMCC"))
    for i in range(count):
        group.extend(struct.pack("<HHH", 0x8101, i, 7 + len(WEP)) + WEP + b"\0")
    group.extend(struct.pack("<HHH", 0xFFFF, 0xFFFF, 0))
    return seal(group)


def games(fat):
    prog = fat.read("WINDOWS/PROGMAN.INI").replace(b"vbesvga.drv", b"winvbe.drv")
    icons = {name: (label, icon) for name, label, icon in items(fat.read("WINDOWS/WEPGAMES.GRP"))}
    # Keep the OS Minesweeper and Win32s FreeCell entries. The Win16 pack
    # editions are different executables. Use explicit paths and labels.
    for source, game, title in [
        ("GAMES", "WINMINE", b"Minesweeper (WEP)"),
        ("WIN32APP", "FREECELL", b"FreeCell (WEP)"),
    ]:
        icon = next(i for n, _, i in items(fat.read("WINDOWS/" + source + ".GRP")) if n == game)
        icons[game] = title, icon
    icons["TIC"] = b"TicTactics", icons["TIC"][1]
    for file in ("CHIPS.DAT", "CARDS.DLL", "ABOUTWEP.DLL", "IWLIB.DLL"):
        fat.read("GAMES/WEP/" + file)
    if not fat.read("GAMES/WEP/FUJIGOLF.DAT"):
        raise ValueError("Missing Fuji Golf data")
    for number, pack in enumerate(PACKS, 1):
        for name in pack.split():
            if not fat.read("GAMES/WEP/" + name + ".EXE").startswith(b"MZ"):
                raise ValueError(name)
        path = f"WEP{number}.GRP"
        fat.write("WINDOWS/" + path, make_group(number, pack.split(), icons))
        if number == 1:
            prog = prog.replace(b"WEPGAMES.GRP", path.encode())
        else:
            prog += f"Group{13 + number}=C:\\WINDOWS\\{path}\r\n".encode()
    # Give every other group its own position below Pack 1, including at VGA.
    others = []
    for index, path in re.findall(rb"Group(\d+)=C:\\WINDOWS\\(\w+\.GRP)", prog):
        if path.startswith(b"WEP"):
            continue
        i = len(others) + 3
        others.append(index)
        name = "WINDOWS/" + path.decode()
        group = bytearray(fat.read(name))
        struct.pack_into("<H", group, 8, 2)
        struct.pack_into("<HH", group, 18, 21 + 80 * (i % 7), 208 + 74 * (i // 7))
        fat.write(name, seal(group))
    if len(others) != 13 or b"Group12=C:\\WINDOWS\\WEP1.GRP" not in prog:
        raise ValueError("Unexpected Program Manager groups")
    order = b"Order= 12 15 16 17 " + b" ".join(others)
    prog = re.sub(b"Order=[^\r\n]*", order, prog)
    prog = re.sub(b"Window=[^\r\n]*", b"Window=4 4 632 470 1", prog)
    fat.write("WINDOWS/PROGMAN.INI", prog)


def display(fat, driver):
    for name in ("WINVBE.DRV", "WINVBE.386"):
        fat.write("WINDOWS/SYSTEM/" + name, (driver / name).read_bytes())
    ini = fat.read("WINDOWS/SYSTEM.INI")
    fat.write("WINDOWS/RBOLD.INI", ini)
    for old, new in [
        (b"display.drv=vbesvga.drv", b"display.drv=winvbe.drv"),
        (b"display=vddvbe.386", b"display=*vddvga\r\ndevice=winvbe.386"),
        (b"386grabber=vbevmdib.3gr", b"386grabber=vga.3gr"),
    ]:
        if old not in ini:
            raise ValueError("Unexpected original display configuration")
        ini = ini.replace(old, new)
    # 16 MiB guests cannot spare another 8 MiB shadow at UHD.
    ini += (
        b"\r\n[WINVBE]\r\nWidth=640\r\nHeight=480\r\nDepth=8\r\n"
        b"ShadowBuffer=0\r\nVMware=0\r\nWriteCombining=0\r\n"
    )
    fat.write("WINDOWS/SYSTEM.INI", ini)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("driver", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--deluxe", action="store_true", help="Use the 3.11 Deluxe v2 archive")
    args = parser.parse_args()
    if not Path(os.environ.get("FAKETIME_LIB", "")).is_file():
        parser.error("Set FAKETIME_LIB to the path to libfaketime.so.1 for FAT timestamps")
    args.dest.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=args.dest) as tmp:
        stage = Path(tmp)
        edition = "win-311-deluxe-v2" if args.deluxe else "win-311-base-v1"
        fat = Fat(unpack(args.archive, edition, stage))
        if args.deluxe:
            games(fat)
        display(fat, args.driver)
        config = stage / "config.json"
        value = json.loads(config.read_text())
        value["win311Display"] = "rb-vbe-1"
        config.write_text(json.dumps(value, indent=2) + "\n")
        for path in (config, stage / "disk.img"):
            path.rename(args.dest / path.name)


if __name__ == "__main__":
    main()
