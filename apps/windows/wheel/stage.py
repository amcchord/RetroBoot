"""Stage the wheel helper in a new factory disk. Never open the input for writing."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile


def startup_ini(data: bytes) -> bytes:
    """Accept only a fresh Windows 3.11 [windows] run= slot."""
    section = b""
    lines = data.splitlines(keepends=True)
    slots = []
    for i, line in enumerate(lines):
        if line.lstrip().startswith(b"["):
            section = line.strip().lower()
        if section == b"[windows]" and re.match(rb"(?i)^\s*run\s*=", line):
            slots.append(i)
    if len(slots) != 1 or lines[slots[0]].split(b"=", 1)[1].strip():
        raise ValueError("Expected one empty run= entry in [windows]")
    i = slots[0]
    lines[i] = lines[i].replace(b"=", b"=C:\\WINDOWS\\RBWH16.EXE", 1)
    return b"".join(lines)


def stage(profile: str, source: Path, output: Path, helpers: Path) -> None:
    win16 = profile == "win311"
    exe = helpers / ("RBWH16.EXE" if win16 else "RBWH9X.EXE")
    folder = "::/WINDOWS/" if win16 else "::/WINDOWS/Start Menu/Programs/StartUp/"
    if not exe.is_file() or not source.is_file():
        raise ValueError("Missing helper or raw factory image")
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        disk = Path(work) / "disk.img"
        subprocess.run(["cp", "--sparse=always", "--", source, disk], check=True)
        disk.chmod(0o600)
        # The catalog floppy-free PC disks have one primary FAT partition.
        with disk.open("rb") as f:
            mbr = f.read(512)
        sector = int.from_bytes(mbr[454:458], "little")
        if mbr[510:] != b"\x55\xaa" or not sector or mbr[450] not in (6, 11, 12, 14):
            raise ValueError("Expected a primary FAT16 or FAT32 partition")
        drive = f"{disk}@@{sector * 512}"

        def read(path):
            return subprocess.check_output(["mtype", "-i", drive, path])

        destination = folder + exe.name
        names = subprocess.check_output(["mdir", "-b", "-i", drive, folder], text=True)
        if any(Path(n).name.lower() == exe.name.lower() for n in names.splitlines()):
            raise ValueError(f"{destination} already exists")
        subprocess.run(["mcopy", "-D", "s", "-i", drive, exe, destination], check=True)
        if read(destination) != exe.read_bytes():
            raise ValueError("Wheel helper did not verify")
        if win16:
            ini = "::/WINDOWS/WIN.INI"
            updated = startup_ini(read(ini))
            subprocess.run(["mcopy", "-o", "-i", drive, "-", ini], input=updated, check=True)
            if read(ini) != updated:
                raise ValueError("Startup entry did not verify")
        os.link(disk, output)  # publish only after verification, never replace a file


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("win311", "win95", "win98"))
    for arg in ("source", "output", "helpers"):
        parser.add_argument(arg, type=Path)
    stage(**vars(parser.parse_args()))
