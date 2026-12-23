#!/usr/bin/env python3
"""One-time offline upgrade from the official 7.6.0 PC USB to 7.6.1.

Use only on an unmounted USB disk, from a separate Linux system. See usb-760.md.
The GPT and the start and end of RBUSB are fixed. Never partition or format.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

OLD = ".retroboot-installer-7.6.0-20261222T234707Z-278c49c8"
NEW = ".retroboot-installer-7.6.1-20261223T003147Z-45ae6634"
ISO_SHA = "c2869fb24717c8323e71395854064dae7bce87ba6bb6b56b586c6d8e65a2c4fc"
HEADER, EFI, SYSTEM = 32768, 65536, 37814272
END = 803375104 - HEADER
# The FAT volume can also contain startup reports and network settings.
# Match the rest of the original image, excluding both GPTs.
ORIGINAL = (
    (0, 440, "0b42c1d63832cf5e95fe3e86ceb557ba1990b258480ac443068c0d7c80c700d1"),
    (HEADER, EFI, "78d09782503a4404a2701027803ff64f390bb8ef6c9b576994084a1bba857f42"),
    (SYSTEM, END, "5d18a9f6c8069289019a5c16a2fc1a41dfa6260747bedeba3483ce4a793608d8"),
)


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def identity(disk):
    check(re.fullmatch(r"/dev/sd[a-z]+", disk) and os.path.realpath(disk) == disk, "Choose the whole USB disk.")
    sys = Path("/sys/class/block") / Path(disk).name
    check(re.search(r"/usb[0-9]+/", str(sys.resolve())) and (sys / "ro").read_text().strip() == "0",
          "This is not a writable USB disk.")
    seq = (sys / "diskseq").read_text().strip()
    table = json.loads(subprocess.check_output(["sfdisk", "--json", disk]))["partitiontable"]
    parts = table["partitions"]
    check(table["label"] == "gpt" and table["sectorsize"] == 512 and len(parts) == 4, "Unexpected partition table.")
    layout = [(64, 64, "Gap0"), (128, 73728, "EFI boot partition"), (73856, 1495172, "Gap1"),
              (1570816, int((sys / "size").read_text()) - 1570816 - 63, "RBUSB")]
    for n, (part, expected) in enumerate(zip(parts, layout), 1):
        node = disk + str(n)
        kernel = sys / Path(node).name
        check(part["node"] == node and (part["start"], part["size"], part["name"]) == expected
              and int((kernel / "start").read_text()) == part["start"]
              and int((kernel / "size").read_text()) == part["size"], "Unexpected USB layout.")
    return table["id"], seq, os.stat(disk).st_rdev


@contextlib.contextmanager
def mount(device, kind, opts):
    # Never recursively clean a mountpoint, even if unmount fails.
    directory = tempfile.mkdtemp()
    try:
        subprocess.run(["mount", "-t", kind, "-o", "nodev,nosuid,noexec," + opts, device, directory], check=True)
        try:
            yield Path(directory)
        finally:
            subprocess.run(["umount", directory], check=True)
    finally:
        os.rmdir(directory)


def efi_image(original, new):
    # Modify copies only. Preserve all other files on the stick's EFI partition.
    with tempfile.TemporaryDirectory() as directory:
        before, after = Path(directory) / "old.img", Path(directory) / "new.img"
        before.write_bytes(original[EFI:SYSTEM])
        after.write_bytes(new[EFI:SYSTEM])
        with mount(after, "vfat", "ro,loop") as src, mount(before, "vfat", "rw,loop") as dst:
            for file in ("EFI/BOOT/BOOTX64.EFI", "EFI/BOOT/BOOTIA32.EFI"):
                check((dst / file).is_file(), "Missing EFI boot file.")
                (dst / file).write_bytes((src / file).read_bytes())
        return before.read_bytes()


def marker(disk, expected, replacement):
    with mount(disk + "4", "xfs", "rw,noatime") as data:
        tag = data / ".rb-usb"
        check(not tag.is_symlink() and tag.is_file() and tag.read_text().strip() == expected
              and not (data / ".rb-system").exists(), "This stick already has updates or belongs to another installer.")
        with tempfile.NamedTemporaryFile(dir=data, delete=False) as tmp:
            tmp.write((replacement + "\n").encode())
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, tag)


def write_checked(fd, start, buf):
    for i in range(0, len(buf), 4 << 20):
        data = buf[i:i+(4 << 20)]
        check(os.pwrite(fd, data, start+i) == len(data), "Short USB write.")
    os.fsync(fd)
    for i in range(0, len(buf), 4 << 20):
        data = buf[i:i+(4 << 20)]
        check(os.pread(fd, len(data), start+i) == data, "USB verification failed.")


def upgrade(disk, iso, backup):
    token = identity(disk)
    check(iso.is_file() and iso.stat().st_size == 792631296, "Choose the 7.6.1 PC ISO.")
    new = memoryview(iso.read_bytes())
    check(hashlib.sha256(new).hexdigest() == ISO_SHA, "ISO checksum mismatch.")
    with open(disk, "rb", opener=lambda path, flags: os.open(path, flags | os.O_EXCL)) as f:
        old = memoryview(f.read(END))
    for start, stop, digest in ORIGINAL:
        check(hashlib.sha256(old[start:stop]).hexdigest() == digest, "Expected an original 7.6.0 PC installer.")
    esp = efi_image(old, new)
    check(len(esp) == SYSTEM - EFI, "Wrong EFI partition size.")
    print(f"Upgrade {disk} ({token[0]}) from RetroBoot 7.6.0 to 7.6.1.")
    check(input(f"Type {disk} to proceed: ").strip() == disk, "Cancelled.")
    check(identity(disk) == token, "USB device changed.")
    with backup.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(old)
        f.flush()
        os.fsync(f.fileno())
    check(identity(disk) == token, "USB device changed.")
    marker(disk, OLD, NEW)
    try:
        fd = os.open(disk, os.O_RDWR | os.O_EXCL | os.O_NOFOLLOW)
        try:
            check(os.fstat(fd).st_rdev == token[2] and identity(disk) == token
                  and os.pread(fd, HEADER, 0) == old[:HEADER], "USB device changed.")
            try:
                write_checked(fd, SYSTEM, new[SYSTEM:-HEADER])
                write_checked(fd, EFI, esp)
                write_checked(fd, HEADER, new[HEADER:EFI])
                write_checked(fd, 0, new[:440])
            except BaseException:
                write_checked(fd, HEADER, old[HEADER:])
                write_checked(fd, 0, old[:440])
                raise
        finally:
            os.close(fd)
    except BaseException:
        if identity(disk) == token:
            marker(disk, NEW, OLD)
        raise
    print("Verified RetroBoot 7.6.1. Eject the USB stick and boot from it.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("disk")
    parser.add_argument("iso", type=Path)
    parser.add_argument("backup", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        upgrade(args.disk, args.iso, args.backup)
    except (OSError, RuntimeError, subprocess.CalledProcessError, KeyError, ValueError) as e:
        raise SystemExit(f"Upgrade stopped. {e}")
