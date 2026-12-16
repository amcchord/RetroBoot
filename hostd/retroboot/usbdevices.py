"""Inventory and admission checks for one explicitly selected USB device.

Device IDs are scoped to the running machine and one enumeration. A port,
serial number or vendor/product pair alone must never authorize capture.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .usbshare import PROTECTED_LABELS

USB = Path("/sys/bus/usb/devices")
BLOCK = Path("/sys/class/block")
BUS = Path("/dev/bus/usb")
PROC = Path("/proc")
PORT = re.compile(r"[0-9]+-[0-9]+(?:\.[0-9]+)*")
BUSY = "In use. Close open files and eject shared drives first."
DRIVERS = {"03": ("", "usbhid"), "07": ("", "usblp"), "08": ("usb-storage", "uas"), "ff": ("",)}
PROTECTED = "Reserved for this computer."


class UsbError(Exception):
    pass


@dataclass(frozen=True)
class Device:
    token: str
    name: str
    port: str
    node: Path
    inode: int
    storage: bool
    reason: str
    disks: tuple[str, ...]

    def open(self) -> int:
        fd = os.open(self.node, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            st = os.fstat(fd)
            minor = (int(self.node.parent.name) - 1) * 128 + int(self.node.name) - 1
            if (not stat.S_ISCHR(st.st_mode) or st.st_rdev != os.makedev(189, minor)
                    or st.st_ino != self.inode):
                raise UsbError("The device changed. Refresh and select it again.")
            return fd
        except BaseException:
            os.close(fd)
            raise


def _read(path: Path) -> str:
    return path.read_text(errors="replace").strip()


def _storage(root: Path) -> tuple[str, tuple[str, ...]]:
    """Account for the entire device, including every partition and LUN."""
    disks = []
    members = set()
    for entry in BLOCK.iterdir():
        if root not in entry.resolve(strict=True).parents:
            continue
        members.add(entry.name)
        if any((entry / "holders").iterdir()):
            return BUSY, ()
        if not (entry / "partition").exists():
            if not re.fullmatch(r"sd[a-z]+", entry.name) or _read(entry / "device/type") != "0":
                return PROTECTED, ()
            disks.append(entry.name)
    if not disks:
        return "Waiting for the drive. Refresh after it is ready.", ()
    # Use the same protected labels as USB Share. Mounted filesystems, swap,
    # stacked devices and installer media are never detached here.
    result = subprocess.run(
        ["lsblk", "-J", "-o", "NAME,TYPE,LABEL,PARTLABEL,FSTYPE,MOUNTPOINTS",
         *("/dev/" + disk for disk in disks)], capture_output=True, check=True, timeout=4)
    roots = json.loads(result.stdout)["blockdevices"]
    if {d["name"] for d in roots} != set(disks):
        return PROTECTED, ()
    for disk in roots:
        for item in [disk, *disk.get("children", [])]:
            members.remove(item["name"])
            labels = {str(item[k] or "").upper() for k in ("label", "partlabel")}
            if (item["type"] not in ("disk", "part") or labels & PROTECTED_LABELS
                    or item["fstype"] in ("swap", "iso9660", "squashfs", "linux_raid_member", "LVM2_member")):
                return PROTECTED, ()
            if any(item["mountpoints"]):
                return BUSY, ()
    if members:
        return PROTECTED, ()
    return "", tuple(sorted(disks))


def _in_use(nodes: set[str]) -> bool:
    # Also catch user-space clients which have not claimed an interface yet.
    for proc in PROC.iterdir():
        if not proc.name.isdigit():
            continue
        try:
            for fd in (proc / "fd").iterdir():
                try:
                    if os.readlink(fd) in nodes:
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    return False


def _policy(root: Path, node: Path) -> tuple[str, bool, tuple[str, ...]]:
    interfaces = list(root.glob(root.name + ":*"))
    if (_read(root / "authorized") != "1" or _read(root / "bNumConfigurations") != "1"
            or not interfaces or len(interfaces) != int(_read(root / "bNumInterfaces"))):
        return PROTECTED, False, ()
    classes = set()
    for interface in interfaces:
        kind = _read(interface / "bInterfaceClass").lower()
        classes.add(kind)
        driver = interface / "driver"
        bound = driver.resolve(strict=True).name if driver.is_symlink() else ""
        if kind == "09":
            return "USB hubs stay with this computer.", False, ()
        if (any(interface.rglob("input")) or
                (kind == "03" and _read(interface / "bInterfaceProtocol") in ("01", "02"))):
            return "Host input is reserved for controls and recovery.", False, ()
        if bound == "usbfs":
            return BUSY, False, ()
        # Reject unknown and composite functions, in particular network,
        # Bluetooth, audio, internal readers, and serial console interfaces.
        if bound not in DRIVERS.get(kind, ()):
            return PROTECTED, False, ()
    if len(classes) != 1 or ((root / "removable").exists() and _read(root / "removable") == "fixed"):
        return PROTECTED, False, ()
    storage = classes == {"08"}
    why, disks = _storage(root) if storage else ("", ())
    if not why:
        nodes = {str(node), *("/dev/" + d for d in disks)}
        for uevent in root.rglob("uevent"):
            if uevent.parent.name.startswith(("lp", "hidraw", "sg", "sd")):
                for line in _read(uevent).splitlines():
                    if line.startswith("DEVNAME="):
                        nodes.add("/dev/" + line[8:])
        if _in_use(nodes):
            why = BUSY
    return why, storage, disks


def scan(session: str, *, inventory_only=False) -> list[Device]:
    devices = []
    if not USB.is_dir():
        return devices
    for port in sorted(USB.iterdir()):
        if not PORT.fullmatch(port.name):
            continue
        try:
            root = port.resolve(strict=True)
            bus, addr = int(_read(root / "busnum")), int(_read(root / "devnum"))
            node = BUS / f"{bus:03d}" / f"{addr:03d}"
            st = node.stat()
            ids = _read(root / "idVendor") + ":" + _read(root / "idProduct")
            name = _read(root / "product") if (root / "product").exists() else "USB device"
            name = " ".join(re.sub(r"[^ -~]", " ", name).split())[:36] or "USB device"
            key = (session, port.name, root.stat().st_ino, ids, bus, addr, st.st_ino)
            token = hashlib.sha256(repr(key).encode()).hexdigest()[:32]
        except (OSError, ValueError):
            continue  # unplugged or not yet enumerated
        why, storage, disks = "", False, ()
        if not inventory_only:
            try:
                why, storage, disks = _policy(root, node)
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                why = "Cannot verify ownership. Refresh and try again."
        devices.append(Device(token, f"{name} ({ids}, port {port.name})", port.name,
                              node, st.st_ino, storage, why, disks))
    return devices
