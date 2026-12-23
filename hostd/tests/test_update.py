"""Software Update (retroboot/update, ARCHITECTURE 13): environment, bundles, slot writer, manager, API.

The slot writer runs against FakeOps (directories stand in for partitions, the root
payload is a tar instead of squashfs); the real block-device path is exercised on
the lab VM (image/reports/update-*.md)."""
import asyncio
import base64
import gzip
import io
import json
import os
import shutil
import tarfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import helpers
from retroboot import schema, settings as settings_mod
from retroboot.hostd import Hostd
from retroboot.jobs import JobFailed
from retroboot.update import bundle as B, manager as manager_mod, slotenv, tree
from retroboot.update.writer import (SlotWriter, WriteError, carry_state, clean_reset_data,
                                     set_fstab_layout, set_fstab_root, sync_rpi_slot)
from test_lifecycle import Base

LEGACY_CMD = ("quiet loglevel=0 console=ttyS0,115200 video=efifb:off fbcon=map:9 "
              "drm_kms_helper.fbdev_emulation=0 sysctl.kernel.sysrq=0 fsck.repair=yes")
LEGACY_GRUB = f'''set timeout=0
echo -n " "
set rb_cmdline="{LEGACY_CMD}"
menuentry RetroBoot --id retroboot {{
	linux ($rb_disk,gpt3)/boot/vmlinuz root=PARTLABEL=RBROOT_A ro $rb_cmdline retroboot.pixel_scale=$rb_pixel_scale
	initrd ($rb_disk,gpt3)/boot/initrd.img
}}
'''
NEW_GRUB = (Path(__file__).resolve().parents[2] / "image/grub/grub.cfg.in").read_text().replace("@CMDLINE@", LEGACY_CMD)
NEW_CMD = LEGACY_CMD + " panic=0"


def keypair():
    k = Ed25519PrivateKey.generate()
    pem = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return k, pem, B.key_id(B.raw_public(k.public_key()))


def make_root(path: Path, version="0.3.0", build_id="0.3.0-20261012T010203Z-abcdef12", flavor="debug",
              keyfile_path=None, hostd_update=True):
    """A miniature release root with the files the writer and manager read."""
    (path / "usr/lib/retroboot/boot/esp/grub/fonts").mkdir(parents=True)
    (path / "usr/lib/retroboot/boot/esp/EFI/BOOT").mkdir(parents=True)
    (path / "etc").mkdir(parents=True, exist_ok=True)
    (path / "boot").mkdir(exist_ok=True)
    (path / "boot/vmlinuz").write_bytes(b"kernel " + version.encode())
    (path / "etc/hostname").write_text("retroboot\n")
    (path / "etc/machine-id").write_text("")
    (path / "etc/fstab").write_text("PARTLABEL=RBROOT_A / ext4 rw 0 1\nPARTLABEL=RBDATA /var/lib/retroboot xfs nofail 0 0\n")
    (path / "usr/lib/retroboot/release.json").write_text(json.dumps(
        {"product": "RetroBoot", "version": version, "flavor": flavor, "build_id": build_id, "settings_schema": 1}))
    esp = path / "usr/lib/retroboot/boot/esp"
    (esp / "grub/grub.cfg").write_text(NEW_GRUB)
    (esp / "grub/fonts/blank.pf2").write_bytes(b"font")
    (esp / "EFI/BOOT/BOOTX64.EFI").write_bytes(b"grub efi " + version.encode())
    import hashlib
    files = {f"esp/{p.relative_to(esp)}": hashlib.sha256(p.read_bytes()).hexdigest()
             for p in esp.rglob("*") if p.is_file()}
    (path / "usr/lib/retroboot/boot/boot.json").write_text(json.dumps({"kernel_cmdline": NEW_CMD,
                                                                        "files_sha256": files}))
    if hostd_update:
        (path / "usr/lib/retroboot/hostd/retroboot/update").mkdir(parents=True)
    if keyfile_path:
        (path / "etc/NetworkManager/conf.d").mkdir(parents=True)
        (path / "etc/NetworkManager/conf.d/50-retroboot-keyfile.conf").write_text(f"[keyfile]\npath={keyfile_path}\n")
    return path


def make_bundle(out: Path, root: Path, key, kid, *, version="0.3.0", build_id="0.3.0-20261012T010203Z-abcdef12",
                flavor="debug", min_version="0.2.0", tamper=None, order=None) -> Path:
    files = gzip.compress(json.dumps(tree.build(str(root))).encode())
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        tf.add(str(root), arcname=".")
    payload = buf.getvalue()
    import hashlib
    manifest = {"format": B.FORMAT, "product": "RetroBoot", "version": version, "build_id": build_id,
                "flavor": flavor, "min_version": min_version, "settings_schema": 1, "settings_schema_min": 1,
                "kernel": {"version": "6.12", "cmdline": NEW_CMD},
                "root": {"member": "root.sqfs", "format": "squashfs", "compression": "tar", "bytes": len(payload),
                         "sha256": hashlib.sha256(payload).hexdigest(), "installed_bytes": 4096, "files": 10},
                "files": {"member": "root-files.json.gz", "bytes": len(files), "sha256": hashlib.sha256(files).hexdigest()},
                "notes": "Test update."}
    mbytes = json.dumps(manifest).encode()
    sig = B.signature_document(kid, key.sign(mbytes))
    if tamper == "manifest":
        mbytes = mbytes.replace(b"Test update.", b"Evil update.")
    if tamper == "payload":
        payload = payload[:-1] + bytes([payload[-1] ^ 1])
    members = {"manifest.json": mbytes, "manifest.sig": sig, "root-files.json.gz": files, "root.sqfs": payload}
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tf:
        for n in order or B.MEMBERS:
            ti = tarfile.TarInfo(n)
            ti.size = len(members[n])
            tf.addfile(ti, io.BytesIO(members[n]))
    return out


class FakeOps:
    """Directories stand in for partitions; the root payload is a tar."""

    def __init__(self, corrupt: bool = False):
        self.corrupt = corrupt
        self.calls = []

    def mkfs(self, dev, label):
        self.calls.append(("mkfs", dev, label))
        shutil.rmtree(dev, ignore_errors=True)
        os.makedirs(dev)

    def mount(self, dev, path, ro=False):
        self.calls.append(("mount", dev, path, ro))
        if os.path.islink(path):
            os.unlink(path)
        elif os.path.isdir(path):
            os.rmdir(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(dev, path)

    def umount(self, path):
        self.calls.append(("umount", path))
        if os.path.islink(path):
            os.unlink(path)
        else:
            shutil.rmtree(path)

    def mount_squashfs(self, file, offset, size, path):
        with open(file, "rb") as f:
            f.seek(offset)
            data = f.read(size)
        os.makedirs(path, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            tf.extractall(path, filter="tar")

    def copy_tree(self, src, dst, progress):
        shutil.copytree(src, dst + "/", symlinks=True, dirs_exist_ok=True)
        if self.corrupt:
            Path(dst, "boot/vmlinuz").write_bytes(b"bit rot")
        progress(1.0)

    def verify_tree(self, list_file, root, progress):
        return tree.verify(tree.load(list_file), root, progress)

    def sync(self):
        pass

    def size_bytes(self, dev):
        return 3 * 1024 ** 3


class SlotEnvTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.esp = self.root / "esp"

    def test_short_writes_finish_both_environment_copies_and_atomic_files(self):
        write = os.write
        path = self.esp / "kernel8.img"
        with patch.object(os, "write", lambda fd, data: write(fd, data[:17])):
            env = slotenv.write_env(self.esp, dict(rb_active="b"))
            slotenv.write_chunks_atomic(path, (b"x" * 513, b"", b"y" * 509))
        for suffix in ("", ".bak"):
            self.assertEqual((self.esp / (slotenv.ENV_NAME + suffix)).read_bytes(), slotenv.format_env(env))
        self.assertEqual(path.read_bytes(), b"x" * 513 + b"y" * 509)

    def test_incomplete_atomic_file_is_never_published(self):
        path = self.esp / "initramfs8"
        slotenv.write_file_atomic(path, b"previous")

        def interrupted():
            yield b"incomplete"
            raise asyncio.CancelledError

        with self.assertRaises(asyncio.CancelledError):
            slotenv.write_chunks_atomic(path, interrupted())
        with patch.object(os, "write", return_value=0), self.assertRaises(OSError):
            slotenv.write_file_atomic(path, b"replacement")
        self.assertEqual(path.read_bytes(), b"previous")
        self.assertFalse((self.esp / "initramfs8.new").exists())

    def test_env_roundtrip_and_torn_write(self):
        v = slotenv.write_env(self.esp, {"rb_active": "b", "rb_next": "a", "rb_tries": "1", "rb_other_ok": "1"})
        data = (self.esp / slotenv.ENV_NAME).read_bytes()
        self.assertEqual(len(data), 1024)
        self.assertEqual(slotenv.read_env(self.esp), (v, "primary"))
        # Torn write: first sector new, second sector junk -> still a valid block.
        (self.esp / slotenv.ENV_NAME).write_bytes(data[:512] + b"\x00" * 512)
        self.assertEqual(slotenv.read_env(self.esp)[0]["rb_next"], "a")
        # Damaged primary -> the copy.
        (self.esp / slotenv.ENV_NAME).write_bytes(b"garbage")
        self.assertEqual(slotenv.read_env(self.esp)[1], "backup")
        with self.assertRaises(slotenv.SlotError):
            slotenv.format_env({"rb_next": "a\nrb_active=b"})
        self.assertEqual(slotenv.normalize({"rb_active": "x", "rb_next": "a", "rb_tries": "7"}),
                         {"rb_active": "a", "rb_next": "", "rb_tries": "0", "rb_other_ok": "0"})

    def test_boot_states(self):
        env = {"rb_active": "a", "rb_next": "b", "rb_tries": "0", "rb_other_ok": "0"}
        st = slotenv.boot_state
        self.assertEqual(st(env, {"retroboot.trial": "1", "retroboot.slot": "b"}, "b", True)["kind"], "trial")
        self.assertEqual(st(env, {"retroboot.slot": "a"}, "a", True)["kind"], "fell-back")
        self.assertEqual(st(dict(env, rb_tries="1"), {}, "a", True)["kind"], "not-tried")
        self.assertEqual(st(dict(env, rb_next=""), {}, "a", True)["kind"], "normal")
        self.assertEqual(st(dict(env, rb_next=""), {"retroboot.fallback": "1"}, "b", True)["kind"], "other")
        self.assertTrue(st(env, {}, "a", False)["legacy_grub"])

    def test_slot_cfg_and_legacy_grub(self):
        (self.esp / "grub").mkdir(parents=True)
        (self.esp / "grub/grub.cfg").write_text(LEGACY_GRUB)
        self.assertFalse(slotenv.grub_cfg_is_slotted(self.esp))
        self.assertEqual(slotenv.legacy_cmdline(self.esp), LEGACY_CMD)
        slotenv.write_slot_cfg(self.esp, "b", NEW_CMD, "0.3.0", "0.3.0-20261012T010203Z-abcdef12")
        self.assertEqual(slotenv.read_slot_cfg(self.esp, "b")["cmdline"], NEW_CMD)
        for bad in ('quiet"; linux /evil', "a $x", "root=/dev/sda1 quiet", "x\nset y=1"):
            with self.assertRaises(slotenv.SlotError, msg=bad):
                slotenv.write_slot_cfg(self.esp, "a", bad)
        self.assertIn(slotenv.GRUB_CFG_MARKER, NEW_GRUB)

    def test_layout_from_sysfs(self):
        sysfs = self.root / "sys"
        disk = sysfs / "block/sda"
        for num, name in ((1, "RBEFI"), (2, "BIOSBOOT"), (3, "RBROOT_A"), (4, "RBROOT_B"), (5, "RBDATA")):
            p = disk / f"sda{num}"
            p.mkdir(parents=True)
            (p / "partition").write_text(f"{num}\n")
            (p / "uevent").write_text(f"MAJOR=8\nMINOR={num}\nDEVNAME=sda{num}\nPARTN={num}\nPARTNAME={name}\n")
        (sysfs / "dev/block").mkdir(parents=True)
        os.symlink(disk / "sda4", sysfs / "dev/block/8:4")
        lay = slotenv.layout(str(sysfs), (8, 4))
        self.assertEqual((lay["current"], lay["a"], lay["b"], lay["esp"], lay["disk"]),
                         ("b", "/dev/sda3", "/dev/sda4", "/dev/sda1", "/dev/sda"))
        (disk / "sda4/uevent").write_text("PARTNAME=Other\n")
        with self.assertRaises(slotenv.SlotError):
            slotenv.layout(str(sysfs), (8, 4))

    def test_mbr_layout_and_rpi_init_esp(self):
        sysfs = self.root / "sys-mbr"
        disk = sysfs / "block/mmcblk0"
        by_label = self.root / "by-label"
        by_label.mkdir(parents=True)
        for num, lbl in ((1, None), (2, "RBROOT_A"), (3, "RBROOT_B"), (4, "RBDATA")):
            p = disk / f"mmcblk0p{num}"
            p.mkdir(parents=True)
            (p / "partition").write_text(f"{num}\n")
            (p / "uevent").write_text(f"MAJOR=179\nMINOR={num}\nDEVNAME=mmcblk0p{num}\nPARTN={num}\n")
            if lbl:
                fake_dev = self.root / f"dev-mmcblk0p{num}"
                fake_dev.write_text("")
                os.symlink(fake_dev, by_label / lbl)
        (sysfs / "dev/block").mkdir(parents=True)
        os.symlink(disk / "mmcblk0p2", sysfs / "dev/block/179:2")
        os.symlink(disk / "mmcblk0p3", sysfs / "dev/block/179:3")
        # Map names cleanly using fake by-label directory pointing to /dev/<part> names
        for lbl in ("RBROOT_A", "RBROOT_B", "RBDATA"):
            (by_label / lbl).unlink()
        os.symlink(disk / "mmcblk0p2", by_label / "RBROOT_A")
        os.symlink(disk / "mmcblk0p3", by_label / "RBROOT_B")
        os.symlink(disk / "mmcblk0p4", by_label / "RBDATA")
        lay_a = slotenv.layout(str(sysfs), (179, 2), by_label=str(by_label), probe_label=lambda _: "")
        self.assertEqual((lay_a["table"], lay_a["current"], lay_a["esp"], lay_a["a"], lay_a["b"], lay_a["data"]),
                         ("dos", "a", "/dev/mmcblk0p1", "/dev/mmcblk0p2", "/dev/mmcblk0p3", "/dev/mmcblk0p4"))
        lay_b = slotenv.layout(str(sysfs), (179, 3), by_label=str(by_label), probe_label=lambda _: "")
        self.assertEqual(lay_b["current"], "b")

        rpi_esp = self.root / "rpi-esp"
        rpi_esp.mkdir()
        (rpi_esp / "config.txt").write_text("[all]\nkernel=kernel8.img\n")
        slotenv.init_esp(rpi_esp, "quiet", "3.5.0", "3.5.0-rpi-zero2w-20261127T010203Z-1234abcd")
        self.assertFalse((rpi_esp / "grub").exists())
        self.assertTrue((rpi_esp / "retroboot/slots.env").is_file())
        meta = json.loads((rpi_esp / "retroboot/slot-a.json").read_text())
        self.assertEqual(meta["version"], "3.5.0")


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.key, self.pem, self.kid = keypair()
        self.keys = self.root / "keys"
        self.keys.mkdir()
        (self.keys / "dev.pub").write_bytes(self.pem)
        self.newroot = make_root(self.root / "new")

    def bundle(self, name="u.rbu", **kw):
        return make_bundle(self.root / name, self.newroot, self.key, self.kid, **kw)

    def test_good_bundle_verifies(self):
        b = B.Bundle(self.bundle())
        m = b.verify(B.trusted_keys(self.keys))
        self.assertEqual((m["version"], b.key_id), ("0.3.0", self.kid))
        self.assertTrue(any(e[0] == "boot/vmlinuz" for e in b.file_list()))

    def test_rejections(self):
        keys = B.trusted_keys(self.keys)
        with self.assertRaises(B.BundleError) as e:
            B.Bundle(self.bundle("m.rbu", tamper="manifest")).verify(keys)
        self.assertEqual(e.exception.code, "bad-signature")
        with self.assertRaises(B.BundleError) as e:
            B.Bundle(self.bundle("p.rbu", tamper="payload")).verify(keys)
        self.assertEqual(e.exception.code, "payload-mismatch")
        other, _, okid = keypair()
        with self.assertRaises(B.BundleError) as e:
            B.Bundle(make_bundle(self.root / "o.rbu", self.newroot, other, okid)).verify(keys)
        self.assertEqual(e.exception.code, "untrusted-key")
        with self.assertRaises(B.BundleError) as e:
            B.Bundle(self.bundle("r.rbu", order=("manifest.sig", "manifest.json", "root-files.json.gz", "root.sqfs")))
        self.assertEqual(e.exception.code, "not-a-bundle")
        (self.root / "junk.rbu").write_bytes(b"\x00" * 4096)
        with self.assertRaises(B.BundleError):
            B.Bundle(self.root / "junk.rbu")
        (self.keys / "revoked").write_text(f"{self.kid}  # rotated\n")
        self.assertEqual(B.trusted_keys(self.keys), {})

    def test_compatibility(self):
        m = B.Bundle(self.bundle()).verify(B.trusted_keys(self.keys))
        legacy = {"version": "0.2.0", "flavor": "debug", "build_id": "0.2.0-20261011T153043Z-593ad875"}
        B.compatibility(m, legacy, 1)
        for inst, code in (({**legacy, "flavor": "product"}, "wrong-flavor"),
                           ({**legacy, "version": "0.1.0"}, "too-old"),
                           ({**legacy, "version": "0.3.0", "build_id": m["build_id"]}, "same-version"),
                           ({**legacy, "version": "0.4.0", "build_id": "0.4.0-20261101T000000Z-1"}, "older")):
            with self.assertRaises(B.BundleError) as e:
                B.compatibility(m, inst, 1)
            self.assertEqual(e.exception.code, code)
        B.compatibility(m, {**legacy, "version": "0.4.0"}, 1, allow_older=True)
        self.assertEqual(B.describe_version("0.3.0", m["build_id"]), "0.3.0 (build 2026-10-12 01:02)")

    def test_rpi_build_id_and_model_compatibility(self):
        pi_id = "3.4.2-rpi-20261125T220732Z-43e6d5b7"
        z_id = "3.4.2-rpi-zero2w-20261125T222835Z-43e6d5b7"
        self.assertEqual(B.describe_version("3.4.2", pi_id), "3.4.2 (build 2026-11-25 22:07)")
        self.assertEqual(B.describe_version("3.4.2", z_id), "3.4.2 (build 2026-11-25 22:28)")
        self.assertGreater(B.version_key("3.5.0", "3.5.0-rpi-zero2w-20261127T000000Z-aaaa"),
                           B.version_key("3.4.2", z_id))
        m_pi = dict(B.Bundle(self.bundle()).verify(B.trusted_keys(self.keys)),
                    arch="arm64", board="rpi", model="pi4-5", build_id="0.3.0-rpi-20261012T010203Z-abcdef12")
        m_z = dict(m_pi, model="zero2w", build_id="0.3.0-rpi-zero2w-20261012T010203Z-abcdef12")
        inst_z = {"version": "0.2.0", "flavor": "debug", "arch": "arm64", "board": "rpi", "model": "zero2w"}
        inst_pi = {"version": "0.2.0", "flavor": "debug", "arch": "arm64", "board": "rpi", "model": "pi4-5"}
        with self.assertRaises(B.BundleError) as e1:
            B.compatibility(m_pi, inst_z, 1)
        self.assertEqual(e1.exception.code, "wrong-model")
        with self.assertRaises(B.BundleError) as e2:
            B.compatibility(m_z, inst_pi, 1)
        self.assertEqual(e2.exception.code, "wrong-model")
        B.compatibility(m_z, inst_z, 1)
        B.compatibility(m_pi, inst_pi, 1)


class TreeTests(unittest.TestCase):
    def test_verify_detects_changes(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        r = make_root(root / "r")
        os.symlink("vmlinuz", r / "boot/vmlinuz.link")
        entries = tree.build(str(r))["entries"]
        self.assertEqual(tree.verify(entries, str(r)), [])
        (r / "lost+found").mkdir()
        self.assertEqual(tree.verify(entries, str(r)), [])
        (r / "boot/vmlinuz").write_bytes(b"changed")
        (r / "extra").write_text("x")
        os.unlink(r / "etc/hostname")
        probs = tree.verify(entries, str(r))
        self.assertIn("differs boot/vmlinuz", probs)
        self.assertIn("unexpected extra", probs)
        self.assertIn("missing etc/hostname", probs)


class WriterTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.key, self.pem, self.kid = keypair()
        (self.root / "keys").mkdir()
        (self.root / "keys/dev.pub").write_bytes(self.pem)
        self.esp = self.root / "esp"
        (self.esp / "grub/retroboot").mkdir(parents=True)
        (self.esp / "grub/grub.cfg").write_text(LEGACY_GRUB)
        (self.esp / "grub/retroboot/display.cfg").write_text("set rb_scale=1\n")
        # The running (legacy 0.2.0) system with this computer's identity.
        self.running = make_root(self.root / "running", "0.2.0", "0.2.0-20261011T153043Z-593ad875", hostd_update=False)
        (self.running / "etc/hostname").write_text("mini\n")
        (self.running / "etc/machine-id").write_text("0123456789abcdef0123456789abcdef\n")
        (self.running / "etc/ssh").mkdir()
        (self.running / "etc/ssh/ssh_host_ed25519_key").write_text("PRIVATE")
        (self.running / "etc/NetworkManager/system-connections").mkdir(parents=True)
        (self.running / "etc/NetworkManager/system-connections/Home.nmconnection").write_text("[wifi]\nssid=Home\n")
        self.data = self.root / "data"
        self.data.mkdir()
        self.slots = {s: self.root / "slots" / s for s in "ab"}
        for d in self.slots.values():
            d.mkdir(parents=True)
        self.lay = {"current": "a", "a": str(self.slots["a"]), "b": str(self.slots["b"]), "esp": "x", "data": "y"}
        self.new = make_root(self.root / "new", keyfile_path="/var/lib/retroboot/network/connections")

    def writer(self, ops=None):
        return SlotWriter(self.esp, self.lay, self.root / "work", ops=ops or FakeOps(), running_root=self.running,
                          data_dir=self.data)

    def verified(self):
        b = B.Bundle(make_bundle(self.root / "u.rbu", self.new, self.key, self.kid))
        b.verify(B.trusted_keys(self.root / "keys"))
        return b

    def test_legacy_device_first_update(self):
        steps = []
        res = self.writer().write(self.verified(), lambda f, m: steps.append(m))
        self.assertEqual((res["slot"], res["converted_grub"]), ("b", True))
        slot = self.slots["b"]
        self.assertEqual((slot / "etc/hostname").read_text(), "mini\n")
        self.assertEqual((slot / "etc/machine-id").read_text(), "0123456789abcdef0123456789abcdef\n")
        self.assertEqual((slot / "etc/ssh/ssh_host_ed25519_key").read_text(), "PRIVATE")
        self.assertTrue((slot / "etc/fstab").read_text().startswith("PARTLABEL=RBROOT_B / ext4"))
        # Wi-Fi profiles move to the shared RBDATA directory the new release reads.
        self.assertTrue((self.data / "network/connections/Home.nmconnection").is_file())
        # ESP: slot a keeps its exact kernel arguments, slot b gets the new ones, a not armed.
        self.assertEqual(slotenv.read_slot_cfg(self.esp, "a")["cmdline"], LEGACY_CMD)
        self.assertEqual(slotenv.read_slot_cfg(self.esp, "b")["cmdline"], NEW_CMD)
        self.assertTrue(slotenv.grub_cfg_is_slotted(self.esp))
        self.assertEqual((self.esp / "grub/grub.cfg.legacy").read_text(), LEGACY_GRUB)
        self.assertEqual((self.esp / "grub/retroboot/display.cfg").read_text(), "set rb_scale=1\n")
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual(env, {"rb_active": "a", "rb_next": "", "rb_tries": "0", "rb_other_ok": "0"})
        self.assertIn("RetroBoot 0.3.0 is ready to install.", steps)

    def test_installer_writes_its_own_root(self):
        # The installer's "Update RetroBoot on this disk": a directory source, no bundle.
        entries = tree.build(str(self.new))["entries"]
        rel = json.loads((self.new / "usr/lib/retroboot/release.json").read_text())
        res = self.writer().write_tree(self.new, entries, rel, NEW_CMD, 4096, lambda f, m: None)
        self.assertEqual((res["slot"], res["converted_grub"], res["version"]), ("b", True, "0.3.0"))
        self.assertEqual((self.slots["b"] / "etc/hostname").read_text(), "mini\n")
        self.assertEqual(slotenv.read_slot_cfg(self.esp, "a")["cmdline"], LEGACY_CMD)

    def test_corrupted_copy_is_not_staged(self):
        slotenv.write_env(self.esp, {"rb_active": "a", "rb_other_ok": "1"})
        (self.esp / "grub/grub.cfg").write_text(NEW_GRUB)
        with self.assertRaises(WriteError) as e:
            self.writer(FakeOps(corrupt=True)).write(self.verified(), lambda f, m: None)
        self.assertEqual(e.exception.code, "verify-failed")
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual(env["rb_other_ok"], "0")        # the old previous version is gone; never offered
        self.assertIsNone(slotenv.read_slot_cfg(self.esp, "b"))

    def test_rollback_copies_wifi_back_to_a_legacy_slot(self):
        (self.data / "network/connections").mkdir(parents=True)
        (self.data / "network/connections/Cafe.nmconnection").write_text("[wifi]\nssid=Cafe\n")
        new_running = make_root(self.root / "running2", keyfile_path="/var/lib/retroboot/network/connections")
        legacy = self.root / "legacy"
        legacy.mkdir()
        carried = carry_state(new_running, legacy, self.data)
        self.assertIn("wifi:Cafe.nmconnection", carried)
        self.assertTrue((legacy / "etc/NetworkManager/system-connections/Cafe.nmconnection").is_file())

    def test_shipped_authorized_keys_survive_the_carry(self):
        src = self.root / "src-ssh"
        (src / "root/.ssh").mkdir(parents=True)
        (src / "root/.ssh/known_hosts").write_text("host key\n")
        (src / "root/.ssh/authorized_keys").write_text("ssh-ed25519 AAAAdevice owner\n")
        dst = self.root / "dst-ssh"
        (dst / "root/.ssh").mkdir(parents=True)
        (dst / "root/.ssh/authorized_keys").write_text("ssh-ed25519 AAAAlab retroboot-lab\n")
        carry_state(src, dst, self.data)
        keys = (dst / "root/.ssh/authorized_keys").read_text().splitlines()
        self.assertEqual(keys, ["ssh-ed25519 AAAAdevice owner", "ssh-ed25519 AAAAlab retroboot-lab"])
        self.assertEqual((dst / "root/.ssh/known_hosts").read_text(), "host key\n")
        # A product slot's /root/.ssh without keys: the debug image's key stays.
        (src / "root/.ssh/authorized_keys").unlink()
        dst2 = self.root / "dst2-ssh"
        (dst2 / "root/.ssh").mkdir(parents=True)
        (dst2 / "root/.ssh/authorized_keys").write_text("ssh-ed25519 AAAAlab retroboot-lab\n")
        carry_state(src, dst2, self.data)
        self.assertEqual((dst2 / "root/.ssh/authorized_keys").read_text(), "ssh-ed25519 AAAAlab retroboot-lab\n")

    def test_hostd_json_carried_only_when_the_target_has_none(self):
        src = self.root / "src-root"
        (src / "etc/retroboot").mkdir(parents=True)
        (src / "etc/retroboot/hostd.json").write_text('{"lab_qmp": true}\n')
        fresh = self.root / "fresh"
        fresh.mkdir()
        self.assertIn("etc/retroboot/hostd.json", carry_state(src, fresh, self.data))
        self.assertEqual((fresh / "etc/retroboot/hostd.json").read_text(), '{"lab_qmp": true}\n')
        shipped = self.root / "shipped"
        (shipped / "etc/retroboot").mkdir(parents=True)
        (shipped / "etc/retroboot/hostd.json").write_text('{"form_factor": "portable"}\n')
        self.assertNotIn("etc/retroboot/hostd.json", carry_state(src, shipped, self.data))
        self.assertEqual((shipped / "etc/retroboot/hostd.json").read_text(), '{"form_factor": "portable"}\n')

    def test_fstab_rewrite(self):
        r = self.root / "f"
        (r / "etc").mkdir(parents=True)
        (r / "etc/fstab").write_text("# c\nPARTLABEL=RBROOT_A  /  ext4  rw 0 1\nPARTLABEL=RBEFI /boot/efi vfat x 0 0\n")
        set_fstab_root(r, "RBROOT_B")
        self.assertEqual((r / "etc/fstab").read_text().splitlines()[1], "PARTLABEL=RBROOT_B  /  ext4  rw 0 1")


class SettingsMigrationTests(unittest.TestCase):
    def test_up_down_and_hold(self):
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        store = settings_mod.SettingsStore(root / "settings.json", root / "kg.json")
        store.load()
        old_ver, ups, downs = schema.SCHEMA_VERSION, dict(settings_mod.MIGRATIONS_UP), dict(settings_mod.MIGRATIONS_DOWN)
        self.addCleanup(lambda: (setattr(schema, "SCHEMA_VERSION", old_ver), settings_mod.MIGRATIONS_UP.clear(),
                                 settings_mod.MIGRATIONS_UP.update(ups), settings_mod.MIGRATIONS_DOWN.clear(),
                                 settings_mod.MIGRATIONS_DOWN.update(downs)))
        settings_mod.MIGRATIONS_UP[1] = lambda d: dict(d, upgraded=True)
        settings_mod.MIGRATIONS_DOWN[2] = lambda d: {k: v for k, v in d.items() if k != "upgraded"}
        schema.SCHEMA_VERSION = 2
        s2 = settings_mod.SettingsStore(root / "settings.json", root / "kg.json")
        s2.load()                                  # schema-1 file read by a schema-2 build
        self.assertEqual(s2.state["schema"], 2)
        s2.hold_schema = 1                         # trial boot: keep the old format on disk
        s2.save()
        self.assertEqual(json.loads((root / "settings.json").read_text())["schema"], 1)
        s2.hold_schema = None
        s2.save()
        self.assertEqual(json.loads((root / "settings.json").read_text())["schema"], 2)
        self.assertTrue(s2.write_schema_version(1))
        self.assertEqual(json.loads((root / "settings.json").read_text())["schema"], 1)
        settings_mod.MIGRATIONS_DOWN.clear()
        self.assertFalse(s2.write_schema_version(1))


class ManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.key, self.pem, self.kid = keypair()
        (self.root / "keys").mkdir()
        (self.root / "keys/dev.pub").write_bytes(self.pem)
        self.esp = self.root / "boot/efi"
        (self.esp / "grub/retroboot").mkdir(parents=True)
        (self.esp / "grub/grub.cfg").write_text(LEGACY_GRUB)
        make_root(self.root, "0.2.0", "0.2.0-20261011T153043Z-593ad875")
        (self.root / "etc/hostname").write_text("mini\n")
        self.slots = {s: self.root / "slots" / s for s in "ab"}
        for d in self.slots.values():
            d.mkdir(parents=True)
        # Slot a holds the running legacy release (on a device it *is* the running root).
        make_root(self.slots["a"], "0.2.0", "0.2.0-20261011T153043Z-593ad875", hostd_update=False)
        self.cmdline = self.root / "cmdline"
        self.cmdline.write_text("quiet root=PARTLABEL=RBROOT_A\n")
        self.new = make_root(self.root / "newroot")
        self.bundle = make_bundle(self.root / "u.rbu", self.new, self.key, self.kid)

    async def make_app(self, current="a"):
        helpers.make_package(self.root)
        cfg = helpers.make_config(self.root)
        cfg.update_esp = str(self.esp)
        cfg.update_keys_dir = str(self.root / "keys")
        cfg.update_layout = {"current": current, "a": str(self.slots["a"]), "b": str(self.slots["b"]),
                             "esp": "x", "data": "y"}
        cfg.cmdline_path = str(self.cmdline)
        cfg.update_panel_health_s = 1.0
        app = Hostd(cfg)
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.updates.ops = FakeOps()
        await app.updates.start()
        self.addAsyncCleanup(app.updates.stop)
        return app

    async def install(self, app):
        incoming = app.updates.new_incoming()
        shutil.copy(self.bundle, incoming)
        job = app.updates.install_job({"kind": "file", "path": str(incoming)})
        await job.done.wait()
        return job

    async def test_update_trial_commit_and_rollback(self):
        app = await self.make_app()
        self.assertEqual((app.updates.boot["kind"], app.updates.committed), ("normal", True))
        job = await self.install(app)
        self.assertEqual(job.state, "succeeded", job.error)
        self.assertFalse(list(app.updates.incoming.glob("*.rbu")))       # bundle removed after use
        self.assertEqual(app.updates.public()["staged"]["status"], "ready")
        job = app.updates.restart_job()
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual((env["rb_next"], env["rb_tries"]), ("b", "1"))
        self.assertTrue(helpers.events(app, "host_reboot"))
        # GRUB: try b once (sets rb_tries=0), boot it with retroboot.trial=1.
        slotenv.update_env(self.esp, rb_tries="0")
        self.cmdline.write_text("quiet retroboot.slot=b retroboot.trial=1\n")
        shutil.copy(self.new / "usr/lib/retroboot/release.json", self.root / "usr/lib/retroboot/release.json")
        shutil.copytree(self.new / "usr/lib/retroboot/boot", self.root / "usr/lib/retroboot/boot", dirs_exist_ok=True)
        app2 = await self.make_app(current="b")
        self.assertEqual(app2.updates.boot["kind"], "trial")
        self.assertFalse(app2.updates.committed)
        sup = app2.supervisor
        sup.content_seen, sup.state, sup.session = True, "running", "s1"
        await helpers.wait_for(lambda: app2.updates.committed, 5, 0.1, "commit")
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual(env, {"rb_active": "b", "rb_next": "", "rb_tries": "0", "rb_other_ok": "1"})
        self.assertTrue(slotenv.health_flag(str(app2.paths.run)).exists())
        self.assertEqual(app2.updates.state["last_result"]["result"], "installed")
        self.assertEqual((self.esp / "EFI/BOOT/BOOTX64.EFI").read_bytes(), b"grub efi 0.3.0")   # ESP after commit
        prev = app2.updates.public()["previous"]
        self.assertEqual(prev["version"], "0.2.0")
        sup.state = "stopped"          # no emulator in this test: nothing to shut down first
        job = app2.updates.rollback_job()
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual((env["rb_active"], env["rb_other_ok"], env["rb_next"]), ("a", "1", ""))

    async def test_failed_trial_falls_back(self):
        app = await self.make_app()
        await self.install(app)
        job = app.updates.restart_job()
        await job.done.wait()
        # Power cut during the trial boot: GRUB spent the try, next boot is slot a again.
        slotenv.update_env(self.esp, rb_tries="0")
        self.cmdline.write_text("quiet retroboot.slot=a\n")
        app.updates.state["armed"]["boot_id"] = "an-earlier-boot"
        app.updates.save()
        app2 = await self.make_app()
        self.assertEqual(app2.updates.boot["kind"], "fell-back")
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual(env["rb_next"], "")
        last = app2.updates.state["last_result"]
        self.assertEqual(last["result"], "failed")
        self.assertIn("went back to RetroBoot 0.2.0", last["message"])
        self.assertEqual(app2.updates.public()["staged"]["status"], "failed")
        self.assertTrue(any(n["id"] == "update-failed" for n in app2.notices()))
        self.assertTrue(app2.updates.committed)        # the old version may install again at once

    async def test_rejections_without_a_staged_update(self):
        app = await self.make_app()
        bad = make_bundle(self.root / "bad.rbu", self.new, *keypair()[::2])
        incoming = app.updates.new_incoming()
        shutil.copy(bad, incoming)
        job = app.updates.install_job({"kind": "file", "path": str(incoming)})
        await job.done.wait()
        self.assertEqual((job.state, job.error["code"]), ("failed", "untrusted-key"))
        self.assertIsNone(app.updates.staged())
        job = app.updates.restart_job()
        await job.done.wait()
        self.assertEqual(job.error["code"], "nothing-staged")
        job = app.updates.rollback_job()
        await job.done.wait()
        self.assertEqual(job.error["code"], "no-previous")

    async def test_feed_selection(self):
        app = await self.make_app()
        u = {"version": "0.3.0", "build_id": "0.3.0-20261012T010203Z-abcdef12", "flavor": "debug",
             "url": "https://updates.example/retroboot-update-0.3.0-debug.rbu", "sha256": "0" * 64, "bytes": 1000}
        feed = {"format": "retroboot-feed/1", "updates": [u, dict(u, flavor="product"),
                                                          dict(u, url="http://insecure/x.rbu", build_id="0.3.0-20261013T000000Z-1")]}
        self.assertEqual(app.updates.pick_from_feed(feed)["build_id"], u["build_id"])
        self.assertIsNone(app.updates.pick_from_feed({"format": "retroboot-feed/1", "updates": [dict(u, version="0.1.0")]}))


    async def test_feed_check_reads_fragmented_response_and_bounds_size(self):
        """An early network fragment is not the whole update list (as for catalogs); keep the bound."""
        import ssl
        from aiohttp import web
        from retroboot.update import manager as manager_mod
        from test_units import lab_ca_and_server_cert
        ca_pem, cert_pem, key_pem = lab_ca_and_server_cert("localhost")
        for name, data in (("ca.pem", ca_pem), ("srv.pem", cert_pem), ("srv.key", key_pem)):
            (self.root / name).write_bytes(data)
        app = await self.make_app()
        u = {"version": "9.0.0", "build_id": "9.0.0-20261017T010203Z-abcdef12", "flavor": app.updates.release["flavor"],
             "url": "https://updates.example/retroboot-update-9.0.0.rbu", "sha256": "0" * 64, "bytes": 1000,
             "notes": "x" * 2000}
        body = json.dumps({"format": "retroboot-feed/1", "updates": [u]}).encode()

        async def listing(request):
            response = web.StreamResponse(headers={"Content-Type": "application/json"})
            await response.prepare(request)
            await response.write(body[:19])
            await asyncio.sleep(0.03)
            await response.write(body[19:])
            await response.write_eof()
            return response
        wa = web.Application()
        wa.router.add_get("/feed.json", listing)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.root / "srv.pem", self.root / "srv.key")
        runner = web.AppRunner(wa)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ctx)
        await site.start()
        app.cfg.update_ca_file = str(self.root / "ca.pem")
        app.settings.applied["update.url"] = f"https://localhost:{site._server.sockets[0].getsockname()[1]}/feed.json"
        job = app.updates.check_job()
        await job.done.wait()
        self.assertEqual((job.state, app.updates.state["check"]["found"]["build_id"]), ("succeeded", u["build_id"]))
        with patch.object(manager_mod, "MAX_FEED", len(body) - 1):
            job = app.updates.check_job()
            await job.done.wait()
        self.assertEqual((job.state, job.error["code"]), ("failed", "invalid-feed"))

    async def test_panel_checks_for_updates_when_opened(self):
        """Software Update on the panel checks the update server when it opens (not again within
        ten minutes) and offers Download and Install as its default button."""
        import ssl
        from aiohttp import web
        from retroboot.panel.update import SoftwareUpdate
        from test_units import lab_ca_and_server_cert
        ca_pem, cert_pem, key_pem = lab_ca_and_server_cert("localhost")
        for name, data in (("ca.pem", ca_pem), ("srv.pem", cert_pem), ("srv.key", key_pem)):
            (self.root / name).write_bytes(data)
        app = await self.make_app()
        u = {"version": "9.0.0", "build_id": "9.0.0-20261017T010203Z-abcdef12", "flavor": app.updates.release["flavor"],
             "url": "https://updates.example/retroboot-update-9.0.0.rbu", "sha256": "0" * 64, "bytes": 1000,
             "notes": "Nine."}
        hits = []

        async def listing(request):
            hits.append(1)
            return web.json_response({"format": "retroboot-feed/1", "updates": [u]})
        wa = web.Application()
        wa.router.add_get("/feed.json", listing)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.root / "srv.pem", self.root / "srv.key")
        runner = web.AppRunner(wa)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ctx)
        await site.start()
        app.cfg.update_ca_file = str(self.root / "ca.pem")
        app.settings.applied["update.url"] = f"https://localhost:{site._server.sockets[0].getsockname()[1]}/feed.json"
        scr = SoftwareUpdate(app.panel)
        self.assertIsNotNone(scr.check)
        self.assertIn("Checking for updates", json.dumps(scr.doc()))
        await scr.check.done.wait()
        doc = scr.doc()
        self.assertIn("RetroBoot 9.0.0 is available.", json.dumps(doc))
        main = doc["items"][-1]["items"][-1]
        self.assertEqual((main["id"], main.get("default")), ("download", True))
        again = SoftwareUpdate(app.panel)
        self.assertIsNone(again.check)                  # checked a moment ago
        self.assertEqual(len(hits), 1)
        # Once that version runs here, the stored check no longer offers it.
        app.updates.release = dict(app.updates.release, version="9.0.0", build_id=u["build_id"])
        self.assertIsNone(app.updates.public()["check"]["found"])
        self.assertNotIn("is available", json.dumps(SoftwareUpdate(app.panel).doc()))

    async def test_lab_http_auth_on_update_server(self):
        """hostd.json lab_http_auth_file (LAB ONLY): feed and bundle fetches under the lab base send Basic auth."""
        import base64
        import ssl
        from aiohttp import web
        from retroboot import labauth
        from test_units import lab_ca_and_server_cert
        ca_pem, cert_pem, key_pem = lab_ca_and_server_cert("localhost")
        for name, data in (("ca.pem", ca_pem), ("srv.pem", cert_pem), ("srv.key", key_pem)):
            (self.root / name).write_bytes(data)
        seen = []

        async def handler(request):
            seen.append((request.path, request.headers.get("Authorization")))
            if request.path.startswith("/lab/") and request.headers.get("Authorization") != \
                    "Basic " + base64.b64encode(b"u:p").decode():
                return web.Response(status=401)
            return web.Response(text='{"format": "retroboot-feed/1", "updates": []}')
        wa = web.Application()
        wa.router.add_get("/{tail:.*}", handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.root / "srv.pem", self.root / "srv.key")
        runner = web.AppRunner(wa)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ctx)
        await site.start()
        self.addAsyncCleanup(runner.cleanup)
        base = f"https://localhost:{site._server.sockets[0].getsockname()[1]}"
        app = await self.make_app()
        app.cfg.update_ca_file = str(self.root / "ca.pem")
        with self.assertRaises(JobFailed):                        # no auth file: 401
            await app.updates._get(f"{base}/lab/feed.json", 1000)
        app.lab_auth = labauth.LabAuth(f"{base}/lab/", "u", "p")
        session, resp = await app.updates._get(f"{base}/lab/feed.json", 1000)
        resp.release()
        await session.close()
        session, resp = await app.updates._get(f"{base}/elsewhere/feed.json", 1000)
        resp.release()
        await session.close()
        self.assertEqual([a is not None for _, a in seen], [False, True, False])
        # Signed in to RetroBoot downloads with no update.url: Software Update uses the lab's list.
        self.assertEqual(app.updates.public()["url"], f"{base}/lab/feed.json")
        job = app.updates.check_job()
        await job.done.wait()
        self.assertEqual((job.state, seen[-1][0], seen[-1][1] is not None), ("succeeded", "/lab/feed.json", True))
        app.settings.applied["update.url"] = f"{base}/elsewhere/feed.json"   # the setting wins
        self.assertEqual(app.updates.public()["url"], f"{base}/elsewhere/feed.json")
        job = app.updates.check_job()
        await job.done.wait()
        self.assertEqual((job.state, seen[-1][0], seen[-1][1]), ("succeeded", "/elsewhere/feed.json", None))
        app.settings.applied["update.url"] = ""
        app.lab_auth = None                                       # not signed in: no update server
        self.assertEqual(app.updates.public()["url"], "")
        job = app.updates.check_job()
        await job.done.wait()
        self.assertEqual(job.error["code"], "no-url")


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_update_endpoints(self):
        from aiohttp.test_utils import TestClient, TestServer
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        helpers.make_package(root)
        app = Hostd(helpers.make_config(root))
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.web.tls()
        await app.updates.start()
        client = TestClient(TestServer(app.web.web_app, host="127.0.0.1"))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        code, _ = app.pairing.current_code()
        r = await client.post("/api/v1/pair", json={"code": code, "device_name": "t"})
        cookie = r.headers.getall("Set-Cookie")[0].split("rb_session=", 1)[1].split(";", 1)[0]
        csrf = (await r.json())["csrf"]
        hd = {"Cookie": f"rb_session={cookie}", "X-RetroBoot-CSRF": csrf}
        r = await client.get("/api/v1/update", headers=hd)
        body = await r.json()
        self.assertFalse(body["available"])               # a scratch root is not a slotted disk
        self.assertIn("reason", body)
        r = await client.post("/api/v1/update/bundle", data=b"x" * 20000, headers=hd)
        self.assertEqual(r.status, 409)
        r = await client.get("/api/v1/status", headers=hd)
        self.assertIn("update", await r.json())
        r = await client.post("/api/v1/update/restart", headers=hd)
        self.assertEqual(r.status, 409)
        settings = await (await client.get("/api/v1/settings", headers=hd)).json()
        url = next(s for s in settings["schema"] if s["key"] == "update.url")
        self.assertEqual((url["min_length"], url["max_length"], url["default"]), (0, 2048, ""))
        r = await client.patch("/api/v1/settings", json={"revision": settings["revision"],
                                                         "changes": {"update.url": "http://plain/feed.json"}},
                               headers=hd)
        self.assertEqual(r.status, 422)

    async def test_clean_update_api_params_and_validation(self):
        from aiohttp.test_utils import TestClient, TestServer
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        helpers.make_package(root)
        esp = root / "boot/efi"
        (esp / "grub/retroboot").mkdir(parents=True)
        (esp / "grub/grub.cfg").write_text(LEGACY_GRUB)
        make_root(root, "0.3.0", "0.3.0-20261012T010203Z-abcdef12")
        slots = {s: root / "slots" / s for s in "ab"}
        for d in slots.values():
            d.mkdir(parents=True)
        make_root(slots["a"], "0.3.0", "0.3.0-20261012T010203Z-abcdef12")
        cmdline = root / "cmdline"
        cmdline.write_text("quiet root=PARTLABEL=RBROOT_A\n")
        cfg = helpers.make_config(root)
        cfg.update_esp = str(esp)
        cfg.update_keys_dir = str(root / "keys")
        (root / "keys").mkdir()
        key, pem, kid = keypair()
        (root / "keys/dev.pub").write_bytes(pem)
        cfg.update_layout = {"current": "a", "a": str(slots["a"]), "b": str(slots["b"]), "esp": "x", "data": "y"}
        cfg.cmdline_path = str(cmdline)
        app = Hostd(cfg)
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.updates.ops = FakeOps()
        app.web.tls()
        await app.updates.start()
        self.addAsyncCleanup(app.updates.stop)
        client = TestClient(TestServer(app.web.web_app, host="127.0.0.1"))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        code, _ = app.pairing.current_code()
        r = await client.post("/api/v1/pair", json={"code": code, "device_name": "t"})
        cookie = r.headers.getall("Set-Cookie")[0].split("rb_session=", 1)[1].split(";", 1)[0]
        csrf = (await r.json())["csrf"]
        hd = {"Cookie": f"rb_session={cookie}", "X-RetroBoot-CSRF": csrf}

        # Non-boolean clean rejected with 422
        r = await client.post("/api/v1/update/install", json={"source": "server", "clean": "yes"}, headers=hd)
        self.assertEqual(r.status, 422)
        r = await client.post("/api/v1/update/restart", json={"clean": "yes"}, headers=hd)
        self.assertEqual(r.status, 422)

        # Same-version upload with ?clean=1 succeeds and stages clean=True
        same_bundle = make_bundle(root / "same.rbu", make_root(root / "new"), key, kid,
                                  version="0.3.0", build_id="0.3.0-20261012T010203Z-abcdef12")
        r = await client.post("/api/v1/update/bundle?clean=1", data=same_bundle.read_bytes(),
                              headers={**hd, "Content-Type": "application/octet-stream"})
        self.assertEqual(r.status, 202)
        job_id = (await r.json())["job"]["id"]
        job = app.jobs.get(job_id)
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        st = await (await client.get("/api/v1/update", headers=hd)).json()
        self.assertTrue(st["staged"]["clean"])

        from retroboot.panel.update import SoftwareUpdate
        old = st["staged"]["restart_id"]
        r = await client.post("/api/v1/update/mode", json={"clean": False, "restart_id": old}, headers=hd)
        self.assertEqual(r.status, 200)
        reloaded = await (await client.get("/api/v1/update", headers=hd)).json()
        self.assertFalse(reloaded["staged"]["clean"])
        self.assertFalse(app.updates._load_state()["staged"]["clean"])
        panel = SoftwareUpdate(app.panel)
        self.assertIn("Restart to Update", json.dumps(panel.doc()))
        for endpoint, flags in (("mode", {}), ("restart", {"erase": True})):
            r = await client.post("/api/v1/update/" + endpoint,
                                  json={"clean": True, "restart_id": old, **flags}, headers=hd)
            self.assertEqual(r.status, 409)
        self.assertFalse(app.updates.staged()["clean"])
        await panel.change("clean", True)
        st = await (await client.get("/api/v1/update", headers=hd)).json()
        self.assertTrue(st["staged"]["clean"])
        key = st["staged"]["restart_id"]
        self.assertNotEqual(old, key)
        for invalid in ({"clean": True}, {"clean": True, "restart_id": key},
                        {"restart_id": key, "confirm_force": True}, {"erase": True}):
            r = await client.post("/api/v1/update/restart", json=invalid, headers=hd)
            self.assertEqual(r.status, 422)
        r = await client.post("/api/v1/update/restart", json={"restart_id": "stale"}, headers=hd)
        self.assertEqual(r.status, 409)
        r = await client.post("/api/v1/update/restart",
                              json={"clean": True, "erase": True, "restart_id": key}, headers=hd)
        self.assertEqual(r.status, 202)
        rjob = app.jobs.get((await r.json())["job"]["id"])
        await rjob.done.wait()
        self.assertEqual(rjob.state, "succeeded", rjob.error)
        self.assertTrue(app.updates.state["armed"]["clean"])
        self.assertTrue(app.pairing.frozen)



class RestartToUpdateFinishedLate(Base):
    """A late shutdown must leave the update staged until a new explicit action."""

    def prepare_root(self):
        self.key, self.pem, self.kid = keypair()
        (self.root / "keys").mkdir()
        (self.root / "keys/dev.pub").write_bytes(self.pem)
        self.esp = self.root / "boot/efi"
        (self.esp / "grub/retroboot").mkdir(parents=True)
        (self.esp / "grub/grub.cfg").write_text(LEGACY_GRUB)
        make_root(self.root, "0.2.0", "0.2.0-20261011T153043Z-593ad875")
        slots = {s: self.root / "slots" / s for s in "ab"}
        for d in slots.values():
            d.mkdir(parents=True)
        make_root(slots["a"], "0.2.0", "0.2.0-20261011T153043Z-593ad875", hostd_update=False)
        cmdline = self.root / "cmdline"
        cmdline.write_text("quiet root=PARTLABEL=RBROOT_A\n")
        self.bundle = make_bundle(self.root / "u.rbu", make_root(self.root / "newroot"), self.key, self.kid)
        self.cfg_overrides = {"clean_stop_timeout": 1.5, "update_esp": str(self.esp),
                              "update_keys_dir": str(self.root / "keys"), "cmdline_path": str(cmdline),
                              "update_panel_health_s": 1.0,
                              "update_layout": {"current": "a", "a": str(slots["a"]), "b": str(slots["b"]),
                                                "esp": "x", "data": "y"}}

    def extra_conf(self):
        return {"shutdown_delay_s": 4.0}

    def before_start(self):
        self.app.updates.ops = FakeOps()

    async def blocked(self):
        await self.until_event("finder_detected")
        u = self.app.updates
        incoming = u.new_incoming()
        shutil.copy(self.bundle, incoming)
        job = await self.job(u.install_job({"kind": "file", "path": str(incoming)}))
        self.assertEqual(job.state, "succeeded", job.error)
        self.app.supervisor.qmp_ok = False
        job = await self.job(u.restart_job())
        self.assertEqual(job.state, "failed", job.public())
        self.assertFalse(slotenv.read_env(self.esp)[0]["rb_next"])
        return job.result["shutdown"]

    async def test_cancel_holds_late_shutdown_without_arming(self):
        await self.until_event("finder_detected")
        u = self.app.updates
        job = await self.job(u.install_job({"kind": "file", "path": str(self.bundle)}))
        self.assertEqual(job.state, "succeeded", job.error)
        job = await self.job(u.restart_job(), 60)
        self.assertEqual(job.state, "failed", job.public())
        self.assertTrue(u.cancel_force(job.result["shutdown"]["token"]))
        await self.until_event("late_stop_finished")
        self.assertEqual(u.staged()["status"], "ready")
        self.assertFalse(slotenv.read_env(self.esp)[0]["rb_next"])
        self.assertFalse(self.ev("host_reboot"))
        self.assertFalse(self.ev("poweroff"))

    async def test_force_bound_to_mode_machine_stage_and_cancel(self):
        u = self.app.updates
        offer = await self.blocked()
        token = offer["token"]
        for change in ("mode", "session", "stage", "cancel"):
            old = self.app.supervisor.session
            generation = u.staged()["generation"]
            if change == "session":
                self.app.supervisor.session = "replacement"
            if change == "stage":
                u.staged()["generation"] = "replacement"
            if change == "cancel":
                self.assertTrue(u.cancel_force(token))
            job = await self.job(u.restart_job(confirm_force=token, clean=change == "mode"))
            self.assertEqual(job.error["code"], "stale-confirmation")
            self.app.supervisor.session = old
            u.staged()["generation"] = generation
        self.assertFalse(self.ev("force_request"))
        self.assertFalse(self.ev("update_armed"))

    async def test_retry_after_clearing_erase_revokes_previous_force_offer(self):
        u = self.app.updates
        await self.blocked()
        self.assertTrue(u.set_staged_mode(u.restart_id(), True))
        attempt = await self.job(u.restart_job(clean=True))
        old = attempt.result["shutdown"]
        self.assertTrue(u.set_staged_mode(u.restart_id(), False))
        retry = await self.job(u.restart_job())
        self.assertFalse(retry.result["shutdown"]["clean"])
        stale = await self.job(u.restart_job(clean=True, restart_id=old["restart_id"], confirm_force=old["token"]))
        self.assertEqual(stale.error["code"], "stale-confirmation")
        self.assertFalse(self.ev("force_request"))
        current = await self.job(u.restart_job(confirm_force=retry.result["shutdown"]["token"]), 45)
        self.assertEqual(current.state, "succeeded", current.error)
        self.assertFalse(u.state["armed"]["clean"])
        self.assertTrue(self.app.supervisor.machine.disk.exists())

    async def test_paired_api_cancel_retry_and_force(self):
        from aiohttp.test_utils import TestClient, TestServer
        offer = await self.blocked()
        self.app.web.tls()
        client = TestClient(TestServer(self.app.web.web_app, host="127.0.0.1"))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        code, _ = self.app.pairing.current_code()
        r = await client.post("/api/v1/pair", json={"code": code, "device_name": "browser"})
        cookie = r.headers.getall("Set-Cookie")[0].split("rb_session=", 1)[1].split(";", 1)[0]
        hd = {"Cookie": f"rb_session={cookie}", "X-RetroBoot-CSRF": (await r.json())["csrf"]}

        async def restart(**fields):
            r = await client.post("/api/v1/update/restart", headers=hd,
                                  json={"restart_id": offer["restart_id"], "clean": False, **fields})
            self.assertEqual(r.status, 202)
            job_id = (await r.json())["job"]["id"]
            await self.job(self.app.jobs.get(job_id))
            return await (await client.get(f"/api/v1/jobs/{job_id}", headers=hd)).json()

        r = await client.post("/api/v1/update/cancel-force", headers=hd, json={"token": offer["token"]})
        self.assertTrue((await r.json())["cancelled"])
        denied = await restart(confirm_force=offer["token"])
        self.assertEqual(denied["error"]["code"], "stale-confirmation")
        self.app.supervisor.qmp_ok = False
        retry = await restart()
        self.assertEqual(retry["state"], "failed")
        self.assertFalse(self.ev("force_request"))
        forced = await restart(confirm_force=retry["result"]["shutdown"]["token"])
        self.assertEqual(forced["state"], "succeeded", forced)
        self.assertTrue(forced["result"]["exit"]["forced"])
        self.assertFalse(self.app.updates.state["armed"]["clean"])

    async def test_session_changes_during_evidence_capture(self):
        offer = await self.blocked()
        sup = self.app.supervisor
        original = sup.session

        async def replaced(*args, **kwargs):
            sup.session = "replacement"
            return "evidence"

        try:
            with patch.object(self.app.diagnostics, "capture_evidence", replaced):
                j = await self.job(self.app.updates.restart_job(confirm_force=offer["token"]))
            self.assertEqual(j.error["code"], "session_changed")
            self.assertFalse(self.ev("force_request"))
            self.assertFalse(self.ev("update_armed"))
        finally:
            sup.session = original

    async def test_signed_kernel_changed_before_force(self):
        offer = await self.blocked()
        (self.root / "slots/b/boot/vmlinuz").write_bytes(b"changed")
        j = await self.job(self.app.updates.restart_job(confirm_force=offer["token"]))
        self.assertEqual(j.error["code"], "slot-changed")
        self.assertFalse(self.ev("force_request"))
        self.assertFalse(self.ev("update_armed"))

    async def test_slot_changed_before_force(self):
        offer = await self.blocked()
        (self.root / "slots/b/usr/lib/retroboot/release.json").write_text("{}")
        j = await self.job(self.app.updates.restart_job(confirm_force=offer["token"]))
        self.assertEqual(j.error["code"], "slot-changed")
        self.assertFalse(self.ev("force_request"))
        self.assertFalse(self.ev("update_armed"))

    async def test_remote_reboot_failure_restores_local_controls(self):
        offer = await self.blocked()
        async def failed_reboot(why, arg=None):
            await self.app.show_scene("black")
            return False

        with patch.object(self.app.supervisor, "reboot_host", failed_reboot):
            j = await self.job(self.app.updates.restart_job(origin="web", confirm_force=offer["token"]))
        self.assertEqual(j.error["code"], "reboot-failed")
        self.assertTrue(self.app.panel.visible)
        self.assertIn("Software Update", json.dumps(self.app.panel.screen.doc()))
        self.assertTrue(self.app.supervisor.machine.disk.exists())

    async def test_disks_still_locked_after_exit(self):
        offer = await self.blocked()
        with patch.object(manager_mod, "check_disk_release", side_effect=BlockingIOError()):
            j = await self.job(self.app.updates.restart_job(confirm_force=offer["token"]), 45)
        self.assertEqual(j.error["code"], "disk-busy")
        self.assertFalse(self.ev("update_armed"))
        self.assertFalse(slotenv.read_env(self.esp)[0]["rb_next"])
        self.assertEqual(self.app.updates.staged()["status"], "ready")

    async def test_panel_requires_second_action_and_keeps_disks(self):
        from retroboot.panel.update import ConfirmRestartUpdate, UpdateBlocked
        offer = await self.blocked()
        panel = self.app.panel
        request = ConfirmRestartUpdate(panel, "test")
        screen = UpdateBlocked(panel, request, offer)
        await screen.action("force", {})
        self.assertFalse(self.ev("force_request"))
        doc = panel.screen.doc()
        self.assertIn(offer["guest"], json.dumps(doc))
        self.assertIn("recently saved changes", json.dumps(doc))
        self.assertTrue(doc["items"][-1]["items"][0]["default"])
        await panel.screen.action("confirm", {})
        job = await self.job(self.app.jobs.holder("update"), 45)
        self.assertEqual(job.state, "succeeded", job.error)
        self.assertTrue(job.result["evidence"])
        self.assertTrue(job.result["exit"]["forced"])
        self.assertFalse(job.result["exit"]["clean"])
        self.assertTrue(self.app.supervisor.machine.disk.is_file())
        self.assertEqual(slotenv.read_env(self.esp)[0]["rb_next"], "b")


class RpiTrybootTests(unittest.IsolatedAsyncioTestCase):
    """Raspberry Pi 4 / 5 A/B OTA updates using firmware ``tryboot.txt`` and ``0 tryboot``."""

    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.key, self.pem, self.kid = keypair()
        (self.root / "keys").mkdir()
        (self.root / "keys/dev.pub").write_bytes(self.pem)
        self.esp = self.root / "boot/efi"
        (self.esp / "retroboot").mkdir(parents=True)
        self.base_cfg = (
            "[all]\narm_64bit=1\nkernel=kernel8.img\ninitramfs initramfs8 followkernel\n"
            "include retroboot/display.txt\n"
        )
        (self.esp / "config.txt").write_text(self.base_cfg)
        (self.esp / "cmdline.txt").write_text("quiet root=PARTLABEL=RBROOT_A retroboot.slot=a\n")
        (self.esp / "retroboot/display.txt").write_text("hdmi_force_hotplug=1\n")
        (self.esp / "retroboot/installer-config.txt").write_text("# installer config\n")
        self.slots = {s: self.root / "slots" / s for s in "ab"}
        for d in self.slots.values():
            d.mkdir(parents=True)
        self._make_rpi_root(self.root, "0.2.0", "0.2.0-20261011T153043Z-abcdef01")
        self._make_rpi_root(self.slots["a"], "0.2.0", "0.2.0-20261011T153043Z-abcdef01", hostd_update=False)
        (self.root / "etc/hostname").write_text("pi-mac\n")
        self.cmdline = self.root / "cmdline"
        self.cmdline.write_text("quiet root=PARTLABEL=RBROOT_A retroboot.slot=a\n")
        self.new = self._make_rpi_root(self.root / "newroot", "0.3.0", "0.3.0-20261124T010203Z-abcdef02")
        self.bundle = self._make_rpi_bundle(self.root / "rpi.rbu", self.new)

    def _make_rpi_root(self, path: Path, version: str, build_id: str, hostd_update: bool = True,
                       *, model: str = "pi4-5") -> Path:
        import hashlib
        (path / "usr/lib/retroboot/boot/bootfs/overlays").mkdir(parents=True, exist_ok=True)
        (path / "etc").mkdir(parents=True, exist_ok=True)
        (path / "boot").mkdir(exist_ok=True)
        (path / "boot/vmlinuz").write_bytes(b"rpi-kernel-" + version.encode())
        (path / "etc/hostname").write_text("retroboot\n")
        (path / "etc/machine-id").write_text("")
        (path / "etc/fstab").write_text(
            "PARTLABEL=RBROOT_A / ext4 rw 0 1\n"
            "PARTLABEL=RBEFI /boot/firmware vfat defaults 0 2\n"
            "PARTLABEL=RBDATA /var/lib/retroboot xfs nofail 0 0\n"
        )
        (path / "usr/lib/retroboot/release.json").write_text(json.dumps(
            {"product": "RetroBoot", "version": version, "flavor": "debug", "build_id": build_id,
             "arch": "arm64", "board": "rpi", "model": model, "settings_schema": 1}))
        boot = path / "usr/lib/retroboot/boot"
        bfs = boot / "bootfs"
        (bfs / "kernel8.img").write_bytes(b"k8-" + version.encode())
        (bfs / "initramfs8").write_bytes(b"init-" + version.encode())
        (bfs / "bcm2712-rpi-5-b.dtb").write_bytes(b"dtb-" + version.encode())
        (bfs / "overlays/vc4-kms-v3d.dtbo").write_bytes(b"dtbo-" + version.encode())
        (bfs / "config.txt").write_text(self.base_cfg)
        if model == "zero2w":
            (bfs / "bootcode.bin").write_bytes(b"bootcode")
            (bfs / "start.elf").write_bytes(b"start")
            (bfs / "start_cd.elf").write_bytes(b"start_cd")
            (bfs / "fixup.dat").write_bytes(b"fixup")
            (bfs / "bcm2710-rpi-zero-2-w.dtb").write_bytes(b"zero-dtb-" + version.encode())
        files = {str(p.relative_to(bfs)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in bfs.rglob("*") if p.is_file()}
        (boot / "boot.json").write_text(json.dumps({
            "board": "rpi", "kernel_cmdline": "console=serial0,115200 root=PARTUUID=@ROOT_PARTUUID@ retroboot.slot=a",
            "config_txt_sha256": files["config.txt"], "bootfs_files_sha256": files,
        }))
        if hostd_update:
            (path / "usr/lib/retroboot/hostd/retroboot/update").mkdir(parents=True, exist_ok=True)
        return path

    def _make_rpi_bundle(self, out: Path, root: Path, *, model: str = "pi4-5",
                         build_id: str = "0.3.0-20261124T010203Z-abcdef02") -> Path:
        files = gzip.compress(json.dumps(tree.build(str(root))).encode())
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            tf.add(str(root), arcname=".")
        payload = buf.getvalue()
        import hashlib
        manifest = {
            "format": B.FORMAT, "product": "RetroBoot", "version": "0.3.0",
            "build_id": build_id, "flavor": "debug", "min_version": "0.2.0",
            "arch": "arm64", "board": "rpi", "model": model, "settings_schema": 1, "settings_schema_min": 1,
            "kernel": {"version": "6.12-rpi", "cmdline": "console=serial0,115200 root=PARTUUID=@ROOT_PARTUUID@ quiet"},
            "root": {"member": "root.sqfs", "format": "squashfs", "compression": "tar", "bytes": len(payload),
                     "sha256": hashlib.sha256(payload).hexdigest(), "installed_bytes": 4096, "files": 10},
            "files": {"member": "root-files.json.gz", "bytes": len(files),
                      "sha256": hashlib.sha256(files).hexdigest()},
            "notes": "Pi tryboot test update.",
        }
        mbytes = json.dumps(manifest).encode()
        sig = B.signature_document(self.kid, self.key.sign(mbytes))
        with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tf:
            for n, raw in (("manifest.json", mbytes), ("manifest.sig", sig),
                           ("root-files.json.gz", files), ("root.sqfs", payload)):
                ti = tarfile.TarInfo(n)
                ti.size = len(raw)
                tf.addfile(ti, io.BytesIO(raw))
        return out

    async def make_rpi_app(self, *, current="a", zero2w=False, layout=None):
        from types import SimpleNamespace
        helpers.make_package(self.root)
        cfg = helpers.make_config(self.root)
        cfg.update_esp = str(self.esp)
        cfg.update_keys_dir = str(self.root / "keys")
        cfg.cmdline_path = str(self.cmdline)
        cfg.update_panel_health_s = 1.0
        if layout is not None:
            cfg.update_layout = layout
        elif zero2w:
            cfg.update_layout = None
        else:
            cfg.update_layout = {"current": current, "a": str(self.slots["a"]), "b": str(self.slots["b"]),
                                 "esp": "x", "data": "y"}
        app = Hostd(cfg)
        app.platform = SimpleNamespace(
            has_grub=False, is_raspberry_pi=True, is_zero2w=zero2w, is_gemini=False,
            family="raspberrypi", board="zero2w" if zero2w else "pi5", model="", ram_mb=512 if zero2w else 4096,
            features={}, public=lambda: {},
        )
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.updates.ops = FakeOps()
        await app.updates.start()
        self.addAsyncCleanup(app.updates.stop)
        return app

    def test_boot_payload_is_streamed_and_verified_even_if_unchanged(self):
        base = self.new / "usr/lib/retroboot/boot"
        src = base / "bootfs/initramfs8"
        src.write_bytes(b"r" * (2 * 1024 * 1024 + 17))
        meta = json.loads((base / "boot.json").read_text())
        digest = B.sha256_file(src)
        meta["bootfs_files_sha256"][src.name] = digest
        (base / "boot.json").write_text(json.dumps(meta))
        dst = self.esp / "retroboot/slot-b/initramfs8"
        read_bytes = Path.read_bytes

        def no_whole_image(path):
            self.assertNotIn(path.name, ("kernel8.img", "initramfs8"))
            return read_bytes(path)

        with patch.object(Path, "read_bytes", no_whole_image):
            self.assertIn(src.name, sync_rpi_slot(self.esp, "b", self.new, "quiet"))
            self.assertEqual(sync_rpi_slot(self.esp, "b", self.new, "quiet"), [])
        self.assertEqual(B.sha256_file(dst), digest)
        src.write_bytes(b"corrupt")
        with self.assertRaises(WriteError):
            sync_rpi_slot(self.esp, "b", self.new, "quiet")
        self.assertEqual(B.sha256_file(dst), digest)
        dst.write_bytes(b"older")
        with self.assertRaises(WriteError):
            sync_rpi_slot(self.esp, "b", self.new, "quiet")
        self.assertEqual(dst.read_bytes(), b"older")
        self.assertFalse(dst.with_name("initramfs8.new").exists())

    async def test_failed_boot_copy_unmounts_verified_slot_and_leaves_fallback(self):
        app = await self.make_rpi_app()
        u = app.updates
        incoming = u.new_incoming()
        shutil.copy(self.bundle, incoming)
        write = slotenv.write_chunks_atomic
        opened = []
        open_path = Path.open

        def track_source(path, *args, **kwargs):
            f = open_path(path, *args, **kwargs)
            if path.name == "initramfs8" and f.mode == "rb" and u.work / "slot" in path.parents:
                opened.append(f)
            return f

        def fail_during_copy(path, chunks, mode=0o644):
            if path.name == "initramfs8":
                next(chunks)
                raise WriteError("interrupted")
            write(path, chunks, mode)

        with patch.object(slotenv, "write_chunks_atomic", fail_during_copy), patch.object(Path, "open", track_source):
            job = u.install_job({"kind": "file", "path": str(incoming)})
            await job.done.wait()
        self.assertEqual(job.state, "failed")
        self.assertTrue(opened and all(f.closed for f in opened))
        self.assertFalse((u.work / "boot").exists())
        slot = str(u.work / "slot")
        self.assertEqual(u.ops.calls[-2:], [("mount", str(self.slots["b"]), slot, True), ("umount", slot)])
        self.assertFalse(os.path.lexists(slot))
        self.assertIsNone(u.staged())
        env, _ = slotenv.read_env(self.esp)
        self.assertEqual((env["rb_active"], env["rb_next"], env["rb_other_ok"]), ("a", "", "0"))
        self.assertEqual((self.esp / "config.txt").read_text(), self.base_cfg)
        self.assertFalse((self.esp / "tryboot.txt").exists())
        self.assertEqual((self.esp / "retroboot/installer-config.txt").read_text(), "# installer config\n")

    async def test_rpi_tryboot_install_arm_commit_and_rollback(self):
        # Legacy 3-partition Zero 2 W SD card shows clear one-time reflash message.
        zapp = await self.make_rpi_app(zero2w=True)
        self.assertEqual(zapp.updates.unavailable, manager_mod.UNAVAILABLE_PI_LEGACY)

        app = await self.make_rpi_app()
        self.assertIsNone(app.updates.unavailable)
        self.assertEqual(app.updates.boot_mode, "rpi")
        incoming = app.updates.new_incoming()
        shutil.copy(self.bundle, incoming)
        job = app.updates.install_job({"kind": "file", "path": str(incoming)})
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        self.assertEqual(app.updates.public()["staged"]["slot"], "b")
        # User display tweaks untouched, config.txt still points to old slot until trial commits.
        self.assertEqual((self.esp / "retroboot/display.txt").read_text(), "hdmi_force_hotplug=1\n")
        self.assertEqual((self.esp / "config.txt").read_text(), self.base_cfg)
        self.assertTrue((self.esp / "retroboot/slot-b/kernel8.img").is_file())
        self.assertTrue((self.esp / "retroboot/slot-b/overlays/vc4-kms-v3d.dtbo").is_file())
        self.assertIn("root=PARTLABEL=RBROOT_B", (self.esp / "retroboot/slot-b/cmdline.txt").read_text())
        self.assertIn("retroboot.trial=1", (self.esp / "retroboot/slot-b/cmdline-trial.txt").read_text())

        # Restart arms tryboot.txt and reboots with "0 tryboot".
        rjob = app.updates.restart_job()
        await rjob.done.wait()
        self.assertEqual(rjob.state, "succeeded", rjob.error)
        tb = (self.esp / "tryboot.txt").read_text()
        self.assertIn("os_prefix=retroboot/slot-b/", tb)
        self.assertIn("cmdline=cmdline-trial.txt", tb)
        ev = helpers.events(app, "host_reboot")
        self.assertEqual(ev[-1].get("arg"), "0 tryboot")

        # Simulated trial boot into slot b commits config.txt and restores installer tryboot.txt.
        self.cmdline.write_text((self.esp / "retroboot/slot-b/cmdline-trial.txt").read_text())
        shutil.copy(self.new / "usr/lib/retroboot/release.json", self.root / "usr/lib/retroboot/release.json")
        app2 = await self.make_rpi_app(current="b")
        self.assertEqual(app2.updates.boot["kind"], "trial")
        app2.supervisor.content_seen, app2.supervisor.state, app2.supervisor.session = True, "running", "s1"
        await helpers.wait_for(lambda: app2.updates.committed, 5, 0.1, "rpi commit")
        cfg_txt = (self.esp / "config.txt").read_text()
        self.assertIn("os_prefix=retroboot/slot-b/", cfg_txt)
        self.assertIn("cmdline=cmdline.txt", cfg_txt)
        self.assertEqual((self.esp / "tryboot.txt").read_text(), "# installer config\n")
        env, _ = slotenv.read_env(self.esp, env_name=slotenv.RPI_ENV_NAME)
        self.assertEqual((env["rb_active"], env["rb_other_ok"]), ("b", "1"))

        # Rollback returns config.txt to slot a cleanly.
        app2.supervisor.state = "stopped"
        rb = app2.updates.rollback_job()
        await rb.done.wait()
        self.assertEqual(rb.state, "succeeded", rb.error)
        self.assertEqual((self.esp / "config.txt").read_text(), self.base_cfg)

    async def test_rpi_tryboot_failed_trial_falls_back(self):
        app = await self.make_rpi_app()
        incoming = app.updates.new_incoming()
        shutil.copy(self.bundle, incoming)
        ijob = app.updates.install_job({"kind": "file", "path": str(incoming)})
        await ijob.done.wait()
        self.assertEqual(ijob.state, "succeeded", ijob.error)
        rjob = app.updates.restart_job()
        await rjob.done.wait()
        # Tryboot failed and hardware booted config.txt (slot a) on a new boot_id (rb_tries still 1).
        self.cmdline.write_text("quiet root=PARTLABEL=RBROOT_A retroboot.slot=a\n")
        app.updates.state["armed"]["boot_id"] = "previous-boot-id"
        app.updates.save()
        app2 = await self.make_rpi_app(current="a")
        self.assertEqual(app2.updates.boot["kind"], "fell-back")
        self.assertEqual(app2.updates.public()["staged"]["status"], "failed")
        self.assertEqual((self.esp / "tryboot.txt").read_text(), "# installer config\n")

    def test_bundle_arch_and_board_mismatch(self):
        b = B.Bundle(self.bundle)
        m = b.verify(B.trusted_keys(self.root / "keys"))
        with self.assertRaises(B.BundleError) as e:
            B.compatibility(m, {"version": "0.2.0", "flavor": "debug", "arch": "amd64"}, 1)
        self.assertEqual(e.exception.code, "wrong-arch")
        with self.assertRaises(B.BundleError) as e2:
            B.compatibility(m, {"version": "0.2.0", "flavor": "debug", "arch": "arm64", "board": "pc"}, 1)
        self.assertEqual(e2.exception.code, "wrong-board")

    async def test_zero2w_mbr_tryboot_and_feed_selection(self):
        z_root_cur = self._make_rpi_root(self.root / "zcur", "0.2.0", "0.2.0-rpi-zero2w-20261011T153043Z-abcdef01", model="zero2w")
        shutil.copy(z_root_cur / "usr/lib/retroboot/release.json", self.root / "usr/lib/retroboot/release.json")
        z_new = self._make_rpi_root(self.root / "znew", "0.3.0", "0.3.0-rpi-zero2w-20261124T010203Z-abcdef02", model="zero2w")
        z_bundle = self._make_rpi_bundle(self.root / "zero2w.rbu", z_new, model="zero2w",
                                         build_id="0.3.0-rpi-zero2w-20261124T010203Z-abcdef02")
        mbr_lay = {
            "current": "a", "table": "dos", "a": str(self.slots["a"]), "b": str(self.slots["b"]),
            "esp": "p1", "data": "p4",
            "partuuids": {"a": "abcd1234-02", "b": "abcd1234-03", "esp": "abcd1234-01", "data": "abcd1234-04"},
        }
        app = await self.make_rpi_app(current="a", zero2w=True, layout=mbr_lay)
        self.assertIsNone(app.updates.unavailable)
        self.assertEqual(app.updates.boot_mode, "rpi")
        # Default feed URL used when update_default_feed_url is None
        app.cfg.update_default_feed_url = None
        self.assertEqual(app.updates.feed_url(), manager_mod.DEFAULT_FEED_URL)
        feed = {
            "format": "retroboot-feed/1",
            "updates": [{"version": "9.0.0", "build_id": "9.0.0-20261127T000000Z-x86", "flavor": "debug",
                         "url": "https://updates.example/x86.rbu", "sha256": "0" * 64, "bytes": 1000}],
            "platform_updates": [
                {"version": "9.1.0", "build_id": "9.1.0-rpi-20261127T000000Z-pi45", "flavor": "debug",
                 "arch": "arm64", "board": "rpi", "model": "pi4-5",
                 "url": "https://updates.example/pi45.rbu", "sha256": "1" * 64, "bytes": 1000},
                {"version": "0.3.0", "build_id": "0.3.0-rpi-zero2w-20261124T010203Z-abcdef02", "flavor": "debug",
                 "arch": "arm64", "board": "rpi", "model": "zero2w",
                 "url": "https://updates.example/zero2w.rbu", "sha256": "2" * 64, "bytes": 1000},
            ],
        }
        picked = app.updates.pick_from_feed(feed)
        self.assertEqual(picked["build_id"], "0.3.0-rpi-zero2w-20261124T010203Z-abcdef02")
        app.updates.release = {"version": "0.2.0", "build_id": "0.2.0-rpi-20261011T153043Z-abcdef01",
                               "flavor": "debug", "arch": "arm64", "board": "rpi", "model": "pi4-5"}
        self.assertEqual(app.updates.pick_from_feed(feed)["build_id"], "9.1.0-rpi-20261127T000000Z-pi45")
        app.updates.release = {"version": "0.2.0", "build_id": "0.2.0-20261011T153043Z-593ad875",
                               "flavor": "debug", "arch": "x86_64", "board": "pc"}
        self.assertEqual(app.updates.pick_from_feed(feed)["build_id"], "9.0.0-20261127T000000Z-x86")
        app.updates.release = json.loads((self.root / "usr/lib/retroboot/release.json").read_text())

        incoming = app.updates.new_incoming()
        shutil.copy(z_bundle, incoming)
        job = app.updates.install_job({"kind": "file", "path": str(incoming)})
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        self.assertFalse((self.esp / "retroboot/slot-b/bootcode.bin").exists())
        self.assertFalse((self.esp / "retroboot/slot-b/start.elf").exists())
        self.assertTrue((self.esp / "retroboot/slot-b/bcm2710-rpi-zero-2-w.dtb").is_file())
        self.assertIn("root=PARTUUID=abcd1234-03", (self.esp / "retroboot/slot-b/cmdline.txt").read_text())
        fstab = (self.slots["b"] / "etc/fstab").read_text()
        self.assertIn("PARTUUID=abcd1234-03 / ext4", fstab)
        self.assertIn("PARTUUID=abcd1234-01 /boot/firmware vfat", fstab)
        self.assertIn("PARTUUID=abcd1234-04 /var/lib/retroboot xfs", fstab)

        # sync_rpi_slot rejects bundles missing kernel8.img/initramfs8
        bad_boot = self.root / "bad_boot"
        (bad_boot / "usr/lib/retroboot/boot/bootfs").mkdir(parents=True)
        (bad_boot / "usr/lib/retroboot/boot/bootfs/config.txt").write_text("[all]\n")
        (bad_boot / "usr/lib/retroboot/boot/boot.json").write_text(json.dumps({"bootfs_files_sha256": {}}))
        with self.assertRaises(WriteError) as we:
            sync_rpi_slot(self.esp, "b", bad_boot, "quiet")
        self.assertEqual(we.exception.code, "boot-payload")


class CleanUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        self.key, self.pem, self.kid = keypair()
        (self.root / "keys").mkdir()
        (self.root / "keys/dev.pub").write_bytes(self.pem)
        self.esp = self.root / "boot/efi"
        (self.esp / "grub/retroboot").mkdir(parents=True)
        (self.esp / "grub/grub.cfg").write_text(NEW_GRUB)
        make_root(self.root, "3.2.0", "3.2.0-20261124T201102Z-6c89b03d")
        self.slots = {s: self.root / "slots" / s for s in "ab"}
        for d in self.slots.values():
            d.mkdir(parents=True)
        make_root(self.slots["a"], "3.2.0", "3.2.0-20261124T201102Z-6c89b03d")
        self.cmdline = self.root / "cmdline"
        self.cmdline.write_text("quiet retroboot.slot=a\n")
        self.new = make_root(self.root / "newroot", "3.2.0", "3.2.0-20261124T201102Z-6c89b03d",
                             keyfile_path="/var/lib/retroboot/network/connections")
        self.bundle = make_bundle(self.root / "same.rbu", self.new, self.key, self.kid,
                                  version="3.2.0", build_id="3.2.0-20261124T201102Z-6c89b03d")

    async def make_app(self, current="a"):
        helpers.make_package(self.root)
        cfg = helpers.make_config(self.root)
        cfg.update_esp = str(self.esp)
        cfg.update_keys_dir = str(self.root / "keys")
        cfg.update_layout = {"current": current, "a": str(self.slots["a"]), "b": str(self.slots["b"]),
                             "esp": "x", "data": "y"}
        cfg.cmdline_path = str(self.cmdline)
        cfg.update_panel_health_s = 0.2
        app = Hostd(cfg)
        app.loop = asyncio.get_running_loop()
        app.settings.store.load()
        app.updates.ops = FakeOps()
        await app.updates.start()
        self.addAsyncCleanup(app.updates.stop)
        return app

    def test_compatibility_and_carry_state_clean(self):
        m = B.Bundle(self.bundle).verify(B.trusted_keys(self.root / "keys"))
        m_newer_schema = dict(m, settings_schema_min=99)
        inst = {"version": "3.2.0", "flavor": "debug", "build_id": "3.2.0-20261124T201102Z-6c89b03d"}
        with self.assertRaises(B.BundleError) as e:
            B.compatibility(m, inst, 1)
        self.assertEqual(e.exception.code, "same-version")
        B.compatibility(m_newer_schema, inst, 1, clean=True)

        src = self.root / "src-clean"
        dst = self.root / "dst-clean"
        data = self.root / "data-clean"
        for d in (src / "etc/ssh", src / "var/lib/alsa", src / "var/lib/systemd/backlight",
                  src / "var/lib/systemd/rfkill", src / "var/lib/NetworkManager",
                  src / "etc/NetworkManager/system-connections", src / "root/.ssh",
                  dst / "etc", dst / "root/.ssh", data):
            d.mkdir(parents=True, exist_ok=True)
        (src / "etc/hostname").write_text("my-mac\n")
        (src / "etc/hosts").write_text("127.0.1.1 my-mac\n")
        (src / "etc/machine-info").write_text("PRETTY_HOSTNAME=MyMac\n")
        (src / "etc/machine-id").write_text("deadbeef\n")
        (src / "etc/timezone").write_text("America/New_York\n")
        os.symlink("/usr/share/zoneinfo/America/New_York", src / "etc/localtime")
        (src / "etc/ssh/ssh_host_ed25519_key").write_text("HOSTKEY")
        (src / "var/lib/alsa/asound.state").write_text("ALSA")
        (src / "var/lib/systemd/backlight/bl").write_text("50")
        (src / "var/lib/systemd/rfkill/rf").write_text("0")
        (src / "etc/NetworkManager/system-connections/Home.nmconnection").write_text("ssid=Home\n")
        (src / "root/.ssh/authorized_keys").write_text("ssh-ed25519 AAAAuser\n")
        (dst / "etc/machine-info").write_text("old\n")
        (dst / "var/lib/alsa").mkdir(parents=True)
        (dst / "var/lib/alsa/asound.state").write_text("old\n")
        (dst / "var/lib/systemd/backlight").mkdir(parents=True)
        (dst / "var/lib/systemd/backlight/old").write_text("1")
        (dst / "root/.ssh/authorized_keys").write_text("ssh-ed25519 AAAAlab\n")
        (dst / "etc/NetworkManager/conf.d").mkdir(parents=True)
        (dst / "etc/NetworkManager/conf.d/50.conf").write_text("[keyfile]\npath=/var/lib/retroboot/network/connections\n")

        carry_state(src, dst, data, clean=True)
        self.assertEqual((dst / "etc/hostname").read_text(), "retroboot\n")
        self.assertIn("127.0.1.1\tretroboot", (dst / "etc/hosts").read_text())
        self.assertFalse((dst / "etc/machine-info").exists())
        self.assertEqual((dst / "etc/machine-id").read_text(), "deadbeef\n")
        self.assertEqual((dst / "etc/timezone").read_text(), "Etc/UTC\n")
        self.assertEqual(os.readlink(dst / "etc/localtime"), "/usr/share/zoneinfo/Etc/UTC")
        self.assertFalse((dst / "var/lib/alsa/asound.state").exists())
        self.assertFalse((dst / "var/lib/systemd/backlight").exists())
        self.assertFalse((dst / "var/lib/systemd/rfkill").exists())
        self.assertEqual((dst / "etc/ssh/ssh_host_ed25519_key").read_text(), "HOSTKEY")
        self.assertTrue((data / "network/connections/Home.nmconnection").is_file())
        self.assertEqual((dst / "root/.ssh/authorized_keys").read_text().splitlines(),
                         ["ssh-ed25519 AAAAuser", "ssh-ed25519 AAAAlab"])

    def test_clean_reset_data_preserves_wifi_and_auth(self):
        data = self.root / "rbdata"
        esp = self.root / "esp-clean"
        for d in ("machines/mac1", "checkpoints/mac1/cp1", "share", "media", "roms", "downloads",
                  "assets/platinum", "cache/mesa-osx", "bluetooth/AA:BB", "logs/evidence/ev1",
                  "logs/bundles", "logs/journal", "update/settings/b1", "update/incoming",
                  "network/connections", "config", "state"):
            (data / d).mkdir(parents=True, exist_ok=True)
        (data / "machines/mac1/disk.img").write_bytes(b"disk")
        (data / "network/connections/Wifi.nmconnection").write_text("ssid=Home\n")
        (data / "config/settings.json").write_text("{}")
        (data / "config/settings.json.bak").write_text("{}")
        (data / "config/install-seed.applied.json").write_text("{}")
        (data / "config/lab-auth.env").write_text("RB_LAB_HTTP_USER=u\n")
        (data / "config/hostd.local.json").write_text("{}")
        (data / "config/hostd.local.migrated").write_text("hash\n")
        (data / "state/pairing.json").write_text("{}")
        (data / "state/tls-cert.pem").write_text("cert")
        (data / "state/known-good.json").write_text("{}")
        (data / "state/growdata.done").write_text("1")
        (data / "state/microcode.json").write_text("{}")
        (data / "state/boot-network.json").write_text("{}")
        (data / "update/state.json").write_text('{"armed": true}')
        (data / "logs/lifecycle.jsonl").write_text("{}\n")
        (data / "logs/journal/j1").write_text("j")

        rb = esp / "grub/retroboot"
        rb.mkdir(parents=True)
        (rb / "display.cfg").write_text("set rb_scale=2\n")
        (rb / "checker-default.png").write_bytes(b"def")
        (rb / "checker-default-s1.png").write_bytes(b"def1")
        (rb / "checker-1920x1080-s2.png").write_bytes(b"gen")
        (rb / "startup-mac.cpio").write_bytes(b"cpio")
        (rb / "startup-icon.rbi").write_bytes(b"rbi")
        (rb / "slots.env").write_bytes(b"env")
        (rb / "slot-a.cfg").write_text("a")

        summary = clean_reset_data(data, esp)
        self.assertIn("machines", summary["cleared_dirs"])
        self.assertFalse((data / "machines/mac1").exists())
        self.assertTrue((data / "machines").is_dir())
        self.assertTrue((data / "bluetooth").is_dir())
        self.assertFalse((data / "bluetooth/AA:BB").exists())
        self.assertTrue((data / "network/connections/Wifi.nmconnection").is_file())
        self.assertFalse((data / "config/settings.json").exists())
        self.assertTrue((data / "config/lab-auth.env").is_file())
        self.assertTrue((data / "config/hostd.local.json").is_file())
        self.assertFalse((data / "state/pairing.json").exists())
        self.assertTrue((data / "state/growdata.done").is_file())
        self.assertTrue((data / "state/microcode.json").is_file())
        self.assertTrue((data / "state/boot-network.json").is_file())
        self.assertTrue((data / "update/state.json").is_file())
        self.assertTrue((data / "logs/lifecycle.jsonl").is_file())
        self.assertTrue((data / "logs/journal/j1").is_file())
        self.assertFalse((rb / "display.cfg").exists())
        self.assertFalse((rb / "checker-1920x1080-s2.png").exists())
        self.assertFalse((rb / "startup-mac.cpio").exists())
        self.assertFalse((rb / "startup-icon.rbi").exists())
        self.assertTrue((rb / "checker-default.png").is_file())
        self.assertTrue((rb / "checker-default-s1.png").is_file())
        self.assertTrue((rb / "slots.env").is_file())
        self.assertTrue((rb / "slot-a.cfg").is_file())

    async def test_update_prompts_account_for_windows_and_all_disks(self):
        from retroboot.panel.update import ConfirmGoBack, ConfirmRestartUpdate, SoftwareUpdate
        from types import SimpleNamespace
        app = await self.make_app()
        for theme, family, noun in (("platinum", "winpc", "Windows"), ("win98", "powermac", "Mac OS")):
            app.supervisor.machine = SimpleNamespace(id=family, family=family)
            app.supervisor.state = "running"
            with self.subTest(theme=theme), patch.object(app, "active_ui_theme", return_value=theme):
                prev = ConfirmGoBack(app.panel, {"version": "3.1.0"})
                restart = ConfirmRestartUpdate(app.panel, "3.2.1")
                erase = ConfirmRestartUpdate(app.panel, "3.2.1", clean=True)
                for prompt in (prev, restart, erase):
                    text = json.dumps(prompt.doc())
                    self.assertIn(f"{noun} shuts down first", text)
                    self.assertNotIn("Special menu", text)
                    if family == "winpc":
                        self.assertNotIn("Mac", text)
                for clean in (False, True):
                    state = dict(app.updates.public(), staged={"status": "ready", "version": "3.2.1",
                                                              "clean": clean})
                    with patch.object(app.updates, "public", return_value=state):
                        doc = json.dumps(SoftwareUpdate(app.panel).doc())
                    self.assertIn("erase all machines", doc)
                    self.assertIn("Wi-Fi", doc)
                    self.assertNotIn("all Macs", doc)
                    if clean:
                        for msg in (doc, json.dumps(erase.doc())):
                            self.assertIn("all machines, disk images, shared files, checkpoints", msg)
                            self.assertIn("Wi-Fi networks are kept", msg)
                    else:
                        self.assertIn(f"{noun} shuts down first", doc)
                        self.assertIn("are kept", doc)

    async def test_same_version_clean_update_flow_and_panel(self):
        from retroboot.panel.update import ConfirmRestartUpdate, SoftwareUpdate
        app = await self.make_app()
        # Feed lists only the already-installed version -> found is None, latest is populated.
        same = {"version": "3.2.0", "build_id": "3.2.0-20261124T201102Z-6c89b03d", "flavor": "debug",
                "url": "https://updates.example/retroboot-update-3.2.0-debug.rbu", "sha256": "0" * 64, "bytes": 1000}
        feed = {"format": "retroboot-feed/1", "updates": [same]}
        self.assertIsNone(app.updates.pick_from_feed(feed))
        self.assertEqual(app.updates.pick_latest_from_feed(feed)["build_id"], same["build_id"])

        from retroboot.util import wall
        app.settings.applied["update.url"] = "https://updates.example/feed.json"
        app.updates.state["check"] = {"at": wall(), "url": "https://updates.example/feed.json",
                                      "found": None, "latest": app.updates.pick_latest_from_feed(feed)}
        app.updates.save()
        scr = SoftwareUpdate(app.panel)
        scr.scanning = False
        txt = json.dumps(scr.doc())
        self.assertIn("Clean Update (3.2.0)", txt)

        # Populate user data + Wi-Fi
        (app.paths.machines / "m1").mkdir(parents=True)
        (app.paths.machines / "m1/disk.img").write_bytes(b"user-mac")
        (app.paths.nm_connections / "Home.nmconnection").write_text("ssid=Home\n")
        _, tok = app.pairing.pair(app.pairing.current_code()[0], "browser", "127.0.0.1")
        dev = app.pairing.device_for_token(tok)
        self.assertTrue((app.paths.state / "pairing.json").is_file())

        incoming = app.updates.new_incoming()
        shutil.copy(self.bundle, incoming)
        job = app.updates.install_job({"kind": "file", "path": str(incoming)}, clean=True)
        await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        self.assertTrue(app.updates.public()["staged"]["clean"])

        confirm_scr = ConfirmRestartUpdate(app.panel, "3.2.0", clean=True)
        cdoc = confirm_scr.doc()
        self.assertEqual(cdoc["alert_icon"], "caution")
        cancel_btn = next(b for b in cdoc["items"][-1]["items"] if b["id"] == "cancel")
        self.assertTrue(cancel_btn.get("default"))

        rjob = app.updates.restart_job(origin="panel", clean=True)
        await rjob.done.wait()
        self.assertEqual(rjob.state, "succeeded", rjob.error)
        self.assertFalse((app.paths.machines / "m1").exists())
        self.assertFalse((app.paths.state / "pairing.json").exists())
        self.assertTrue((app.paths.nm_connections / "Home.nmconnection").is_file())
        # Touching a paired device after clean reset does not recreate pairing.json
        app.pairing.touch(dev)
        self.assertFalse((app.paths.state / "pairing.json").exists())

        # Trial boot commits with clean-updated history
        slotenv.update_env(self.esp, rb_tries="0")
        self.cmdline.write_text("quiet retroboot.slot=b retroboot.trial=1\n")
        app2 = await self.make_app(current="b")
        app2.supervisor.state = "stopped"
        app2.panel.visible = True
        app2.presenter.connected.set()
        await helpers.wait_for(lambda: app2.updates.committed, 5, 0.05, "clean commit")
        self.assertIn("clean-updated", app2.updates.state["last_result"]["message"])
        self.assertTrue(app2.updates.state["last_result"]["clean"])

    async def test_rpi_image_model_without_dt_uses_rpi_update_mode(self):
        from types import SimpleNamespace
        helpers.make_package(self.root)
        esp = self.root / "boot/efi"
        esp.mkdir(parents=True, exist_ok=True)
        (esp / "config.txt").write_text("arm_64bit=1\n")
        cmdline = self.root / "proc_cmdline"
        cmdline.write_text("quiet root=PARTUUID=deadbeef-02\n")
        cfg = helpers.make_config(self.root)
        cfg.update_esp = str(esp)
        cfg.cmdline_path = str(cmdline)

        # Profile-backed image_model (e.g., QEMU virt or newer Pi board) without Broadcom DT:
        # missing layout reports UNAVAILABLE_PI_LEGACY (not UNAVAILABLE_PI), and valid layout activates rpi mode.
        cfg.update_layout = None
        app_legacy = Hostd(cfg)
        app_legacy.platform = SimpleNamespace(
            has_grub=False, is_raspberry_pi=False, is_zero2w=True, is_gemini=False,
            image_model="zero2w", family="other", board=None, model="", ram_mb=512,
            features={}, public=lambda: {},
        )
        app_legacy.loop = asyncio.get_running_loop()
        app_legacy.settings.store.load()
        await app_legacy.updates.start()
        self.addAsyncCleanup(app_legacy.updates.stop)
        self.assertEqual(app_legacy.updates.unavailable, manager_mod.UNAVAILABLE_PI_LEGACY)

        cfg2 = helpers.make_config(self.root)
        cfg2.update_esp = str(esp)
        cfg2.cmdline_path = str(cmdline)
        cfg2.update_layout = {"current": "a", "a": "/dev/mmcblk0p2", "b": "/dev/mmcblk0p3",
                              "esp": "/dev/mmcblk0p1", "data": "/dev/mmcblk0p4", "table": "dos"}
        app_ok = Hostd(cfg2)
        app_ok.platform = SimpleNamespace(
            has_grub=False, is_raspberry_pi=False, is_zero2w=True, is_gemini=False,
            image_model="zero2w", family="other", board=None, model="", ram_mb=512,
            features={}, public=lambda: {},
        )
        app_ok.loop = asyncio.get_running_loop()
        app_ok.settings.store.load()
        await app_ok.updates.start()
        self.addAsyncCleanup(app_ok.updates.stop)
        self.assertIsNone(app_ok.updates.unavailable)
        self.assertEqual(app_ok.updates.boot_mode, "rpi")
        self.assertEqual(app_ok.updates.release.get("model"), "zero2w")


if __name__ == "__main__":
    unittest.main()


class PortableUpdateTests(unittest.TestCase):
    def setUp(self):
        from retroboot.update import portable
        td, root = helpers.scratch()
        self.addCleanup(td.cleanup)
        self.root = root
        self.base = root / "usb/.rb-system/test"
        self.ops = FakeOps()
        self.current = {"version": "0.2.0"}
        self.writer = portable.PortableWriter(self.base, "a", self.current, self.ops, root / "mnt")
        new = make_root(root / "new")
        for item in ("boot/initrd.img", "boot/microcode.cpio", "usr/lib/retroboot/bin/rb-usb-shift"):
            (new / item).parent.mkdir(exist_ok=True)
            (new / item).write_text(item)
        key, pem, kid = keypair()
        (root / "keys").mkdir()
        (root / "keys/dev.pub").write_bytes(pem)
        self.bundle = B.Bundle(make_bundle(root / "update.rbu", new, key, kid))
        self.bundle.verify(B.trusted_keys(root / "keys"))

    def write(self, **kwargs):
        return self.writer.write(self.bundle, lambda *_: None, **kwargs)

    def test_signed_usb_update_and_second_slot(self):
        result = self.write()
        self.assertEqual(result["slot"], "b")
        self.assertEqual(self.writer.slot_release("a"), self.current)
        self.assertEqual(self.writer.slot_release("b", boot_entries=result["boot_entries"])["version"], "0.3.0")
        self.assertEqual(slotenv.read_env(self.base, "slots.env")[0]["rb_active"], "a")
        self.assertFalse(any(op[0] in ("mkfs", "mount") for op in self.ops.calls))
        slotenv.update_env(self.base, "slots.env", rb_active="b")
        self.writer.current = "b"
        self.assertEqual(self.write()["slot"], "a")
        self.assertEqual(self.writer.slot_release("b", boot_entries=result["boot_entries"])["version"], "0.3.0")

    def test_reject_clean_wrong_slot_and_changed_files(self):
        with self.assertRaises(WriteError):
            self.write(clean=True)
        result = self.write()
        (self.base / "b/initrd.img").write_bytes(b"changed")
        self.assertFalse(self.writer.slot_release("b", boot_entries=result["boot_entries"]))
        slotenv.update_env(self.base, "slots.env", rb_next="b", rb_tries="1")
        with self.assertRaises(WriteError):
            self.write()

    def test_interruption_keeps_active_and_previous(self):
        self.write()
        with patch.object(self.ops, "mount_squashfs", side_effect=OSError), self.assertRaises(OSError):
            self.write()
        self.assertEqual(self.writer.slot_release("a"), self.current)
        self.assertEqual(self.writer.slot_release("b")["version"], "0.3.0")
        self.assertFalse(list(self.base.glob(".writing-*")))

    def test_wrong_disk_rejected_before_writing(self):
        from retroboot.update import portable
        (self.root / "iso-marker").write_text(".retroboot-installer-test")
        for device in ("/dev/nvme0n1", "/dev/sda4", "/dev/sda"):
            (self.root / "medium-device").write_text(device)
            with self.assertRaises((ValueError, OSError)):
                portable.storage(self.root, self.root)
        self.assertFalse(self.base.exists())
