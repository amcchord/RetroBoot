"""Install RBIDLE on a new copy of a finished Windows 3.11 factory disk."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from win311.build import Fat

DRIVER_SHA256 = "2bb5cb246581e1776f3bcbf164ac2a3879066f0df9c0306ca6987136c25354da"


def verified_driver(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != DRIVER_SHA256:
        raise ValueError("Unexpected RBIDLE.386 build")
    return data


def enable_idle(data):
    """Keep all existing bytes and the repeated device keys in their original order."""
    lines = data.split(b"\r\n")
    sections = [i for i, line in enumerate(lines) if line.strip().lower() == b"[386enh]"]
    if len(sections) != 1 or b"rbidle.386" in data.lower():
        raise ValueError("Expected one [386Enh] section and no existing RBIDLE entry")
    start = sections[0] + 1
    entries = set()
    for line in lines[start:]:
        if line.lstrip().startswith(b"["):
            break
        entries.add(line.strip().lower())
    if not {b"device=*vmpoll", b"device=winvbe.386"} <= entries:
        raise ValueError("Expected a RetroBoot Windows 3.11 WINVBE factory disk")
    lines.insert(start, b"device=RBIDLE.386")
    return b"\r\n".join(lines)


def stage(source, output, driver):
    if not Path(os.environ.get("FAKETIME_LIB", "")).is_file():
        raise ValueError("Set FAKETIME_LIB for reproducible FAT timestamps")
    contents = verified_driver(driver)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        disk = Path(work) / "disk.img"
        subprocess.run(["cp", "--sparse=always", "--", source, disk], check=True)
        disk.chmod(0o600)
        fat = Fat(disk)
        ini = "WINDOWS/SYSTEM.INI"
        updated = enable_idle(fat.read(ini))
        names = subprocess.check_output(["mdir", "-b", *fat.drive, "::/WINDOWS/SYSTEM/"], env=fat.env)
        if any(Path(p).name.lower() == "rbidle.386" for p in os.fsdecode(names).splitlines()):
            raise ValueError("Driver already present")
        fat.write("WINDOWS/SYSTEM/RBIDLE.386", contents)
        fat.write(ini, updated)
        os.link(disk, output)  # Never replace the input or a previous output.


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "driver"):
        parser.add_argument(name, type=Path)
    stage(**vars(parser.parse_args()))
