"""Two file-backed PC slots beside a read-only installer, on its own RBUSB volume."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from . import slotenv
from .bundle import sha256_file
from .writer import WriteError, release_info
from ..util import atomic_write_json

ENV = "slots.env"
BOOT = ("vmlinuz", "initrd.img", "microcode.cpio")
RESERVE = 512 << 20


def storage(live: Path, data: Path) -> tuple[Path, str]:
    """Use the data mount verified by the live initramfs, never a disk scan."""
    marker = (live / "iso-marker").read_text().strip()
    disk = (live / "medium-device").read_text().strip()
    if not re.fullmatch(r"\.retroboot-installer-[A-Za-z0-9.-]+", marker) or not re.fullmatch(r"/dev/sd[a-z]+", disk):
        raise ValueError("Invalid installer identity")
    sys = Path("/sys/class/block") / Path(disk).name
    if (not re.search(r"/usb[0-9]+/", str(sys.resolve()))
            or (live / "usb-diskseq").read_text().strip() != (sys / "diskseq").read_text().strip()
            or not data.is_mount() or data.stat().st_dev != Path(disk + "4").stat().st_rdev
            or (data / ".rb-usb").is_symlink() or (data / ".rb-start").is_symlink()
            or not (data / ".rb-start").is_file() or (data / ".rb-usb").read_text().strip() != marker):
        raise ValueError("USB storage changed")
    base = data / ".rb-system" / marker
    if base.resolve() != base or any((base / name).is_symlink() for name in (*slotenv.SLOTS, ENV, ENV + ".bak")):
        raise ValueError("Invalid USB update directory")
    current = (live / "usb-slot").read_text().strip() if (live / "usb-slot").exists() else "a"
    if current not in slotenv.SLOTS:
        raise ValueError("Unknown USB slot")
    return base, current


class PortableWriter:
    def __init__(self, base, current, release, ops, work):
        self.base = base
        self.current = current
        self.release = release
        self.ops = ops
        self.work = work

    def target(self):
        return slotenv.other(self.current)

    def slot_release(self, slot, *, boot_entries=None):
        # Slot A is the untouched ISO until it is replaced by a second update.
        path = self.base / slot
        try:
            if slot == "a" and not (path / "ready").exists():
                if boot_entries:
                    return {}
                return json.loads((self.base / "original.json").read_text())
            meta = json.loads((path / "ready").read_text())
            if boot_entries is not None:
                if set(boot_entries) != {"root.sqfs", *BOOT} or meta["hashes"] != boot_entries:
                    return {}
                if any(sha256_file(path / name) != digest for name, digest in boot_entries.items()):
                    return {}
            return meta["release"]
        except (KeyError, OSError, ValueError, TypeError):
            return {}

    def resync_state(self, slot, *, clean=False):
        # No state copy is required. Both versions use the same data mount.
        if clean or slot != self.target() or not self.slot_release(slot):
            raise WriteError("The saved USB system is unavailable.")
        return []

    def write(self, bundle, progress, *, clean=False):
        if clean:
            raise WriteError("USB systems support updates that keep your files.")
        slot = self.target()
        base = self.base
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        env, _ = slotenv.read_env(base, ENV)
        if env["rb_active"] != self.current or env["rb_next"]:
            raise WriteError("Restart from the active USB system before updating.")
        manifest = bundle.manifest
        offset, size = bundle.member_range("root.sqfs")
        if shutil.disk_usage(base).free < size + RESERVE:
            raise WriteError("Free more space on this USB stick and try again.", "not-enough-space")
        if self.current == "a" and not (base / "a/ready").exists():
            atomic_write_json(base / "original.json", self.release)
        self.work.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix=".writing-", dir=base) as tmp:
            new = Path(tmp)
            image = new / "root.sqfs"
            with open(bundle.path, "rb") as src, image.open("xb") as dst:
                src.seek(offset)
                left = size
                while left:
                    buf = src.read(min(left, 2 << 20))
                    if not buf:
                        raise WriteError("The update file is incomplete.")
                    dst.write(buf)
                    left -= len(buf)
                    progress(0.7 * (size-left) / size, "Saving the update to USB…")
                dst.flush()
                os.fsync(dst.fileno())
            hashes = {"root.sqfs": manifest["root"]["sha256"]}
            progress(0.75, "Checking the saved system…")
            if sha256_file(image) != hashes["root.sqfs"]:
                raise WriteError("The saved USB system did not match the update.")
            with tempfile.TemporaryDirectory(dir=self.work) as mnt:
                self.ops.mount_squashfs(str(image), 0, size, mnt)
                try:
                    root = Path(mnt)
                    release = release_info(root)
                    if (not (root / "usr/lib/retroboot/bin/rb-usb-shift").is_file()
                            or any(release.get(k) != manifest[k] for k in ("version", "build_id", "flavor"))):
                        raise WriteError("This update does not support portable USB startup.")
                    for name in BOOT:
                        src = root / "boot" / name
                        hashes[name] = sha256_file(src)
                        shutil.copyfile(src, new / name)
                        if sha256_file(new / name) != hashes[name]:
                            raise WriteError("Could not verify the USB startup files.")
                finally:
                    self.ops.umount(mnt)
            atomic_write_json(new / "ready", {"release": release, "hashes": hashes})
            self.ops.sync()
            # Never unlink the running version. A failed write leaves it selected.
            slotenv.update_env(base, ENV, rb_other_ok="0")
            dest = base / slot
            if dest.exists():
                if dest.is_symlink():
                    raise WriteError("Invalid USB slot directory.")
                shutil.rmtree(dest)
            os.replace(new, dest)
            slotenv.fsync_dir(base)
            progress(1.0, "USB update ready.")
        return {"slot": slot, "boot_entries": hashes, "carried": [], "converted_grub": False}
