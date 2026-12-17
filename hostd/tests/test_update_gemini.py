"""Gemini PDA A/B Software Update unit tests (slotenv, bundle, writer, manager, guard)."""
import asyncio
import gzip
import hashlib
import io
import json
import os
import shutil
import tarfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import helpers
from retroboot import schema
from retroboot.jobs import JobManager
from retroboot.update import bundle as B, guard, manager as manager_mod, slotenv, tree
from retroboot.update.writer import (SlotWriter, WriteError, carry_state, clean_reset_data,
                                     read_gemini_env, reset_gemini_boot_attempts, sync_gemini_bootimg,
                                     update_gemini_env)

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


def make_gemini_root(path: Path, version="6.2.0", build_id="6.2.0-gemini-20261211T000000Z-deadbeef",
                     flavor="debug", bootimg_bytes=b"ANDROID!gemini-boot-img", hostd_update=True) -> Path:
    (path / "usr/lib/retroboot/gemini/boot").mkdir(parents=True, exist_ok=True)
    (path / "usr/lib/retroboot/boot").mkdir(parents=True, exist_ok=True)
    (path / "etc/ssh").mkdir(parents=True, exist_ok=True)
    (path / "var/lib/retroboot").mkdir(parents=True, exist_ok=True)
    (path / "usr/sbin").mkdir(parents=True, exist_ok=True)
    (path / "usr/lib/systemd/system").mkdir(parents=True, exist_ok=True)
    (path / "usr/sbin/init").write_text("#!/bin/sh\n")
    bootimg = path / "usr/lib/retroboot/gemini/boot/boot.img"
    bootimg.write_bytes(bootimg_bytes)
    boot_sha = hashlib.sha256(bootimg_bytes).hexdigest()
    (path / "usr/lib/retroboot/gemini/boot/kernel.json").write_text(json.dumps({
        "build_id": "k-6.6.157",
        "kernel_release": "6.6.157",
        "boot_img": {"file": "boot.img", "sha256": boot_sha},
    }))
    (path / "usr/lib/retroboot/boot/boot.json").write_text(json.dumps({
        "board": "gemini",
        "arch": "arm64",
        "kernel_cmdline": "gemini",
        "gemini_bootimg_sha256": boot_sha,
    }))
    (path / "usr/lib/retroboot/release.json").write_text(json.dumps({
        "product": "RetroBoot",
        "version": version,
        "flavor": flavor,
        "build_id": build_id,
        "settings_schema": 1,
        "arch": "arm64",
        "board": "gemini",
    }))
    (path / "etc/hostname").write_text("retroboot-gemini\n")
    (path / "etc/hosts").write_text("127.0.0.1\tlocalhost\n127.0.1.1\tretroboot-gemini\n")
    (path / "etc/machine-id").write_text("")
    if hostd_update:
        (path / "usr/lib/retroboot/hostd/retroboot/update").mkdir(parents=True, exist_ok=True)
    return path


def make_gemini_bundle(out: Path, root: Path, *, version="6.3.0",
                       build_id="6.3.0-gemini-20261211T010203Z-cafebabe", flavor="debug",
                       min_version="0.2.0", key=None, kid="testkey012345678") -> Path:
    files = gzip.compress(json.dumps(tree.build(str(root))).encode())
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        tf.add(str(root), arcname=".")
    payload = buf.getvalue()
    boot_json = json.loads((root / "usr/lib/retroboot/boot/boot.json").read_text())
    manifest = {
        "format": B.FORMAT,
        "product": "RetroBoot",
        "arch": "arm64",
        "board": "gemini",
        "version": version,
        "build_id": build_id,
        "flavor": flavor,
        "min_version": min_version,
        "settings_schema": 1,
        "settings_schema_min": 1,
        "kernel": {"version": "6.6.157", "cmdline": boot_json["kernel_cmdline"]},
        "boot": {"files_sha256": None, "grub": None,
                 "gemini_bootimg_sha256": boot_json["gemini_bootimg_sha256"]},
        "root": {"member": "root.sqfs", "format": "squashfs", "compression": "xz",
                 "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                 "installed_bytes": 4096, "files": 10},
        "files": {"member": "root-files.json.gz", "bytes": len(files),
                  "sha256": hashlib.sha256(files).hexdigest()},
        "notes": "Gemini update.",
    }
    mbytes = json.dumps(manifest).encode()
    if key is not None:
        sig = B.signature_document(kid, key.sign(mbytes))
    else:
        sig = B.signature_document(kid, b"\x00" * 64)
    members = {"manifest.json": mbytes, "manifest.sig": sig, "root-files.json.gz": files, "root.sqfs": payload}
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tf:
        for n in B.MEMBERS:
            ti = tarfile.TarInfo(n)
            ti.size = len(members[n])
            tf.addfile(ti, io.BytesIO(members[n]))
    return out


class FakeGeminiOps:
    def __init__(self, corrupt: bool = False, free_limit: int | None = None):
        self.corrupt = corrupt
        self.free_limit = free_limit
        self.calls: list[tuple] = []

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
        elif os.path.isdir(path):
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
            Path(dst, "usr/lib/retroboot/gemini/boot/boot.img").write_bytes(b"corrupted")
        progress(1.0)

    def verify_tree(self, list_file, root, progress):
        return tree.verify(tree.load(list_file), root, progress)

    def sync(self):
        self.calls.append(("sync",))

    def free_bytes(self, mnt):
        return self.free_limit


class _FakeStore:
    def __init__(self):
        self.hold_schema = None

    def load(self):
        pass

    def save_now(self):
        pass

    def write_schema_version(self, target_schema: int) -> bool:
        return True


class _FakeApp:
    def __init__(self, cfg, *, is_gemini=True):
        self.cfg = cfg
        self.paths = cfg.paths
        self.paths.ensure()
        self.mode = "normal"
        self.platform = SimpleNamespace(
            has_grub=False, is_raspberry_pi=False, is_zero2w=False, is_gemini=is_gemini,
            image_model=None, family="gemini" if is_gemini else "pc", board="gemini-pda" if is_gemini else None,
            model="Gemini PDA", ram_mb=4096, features={}, public=lambda: {},
        )
        self.events: list[tuple[str, dict]] = []
        self.lifecycle = SimpleNamespace(
            boot_id="boot-1",
            event=lambda name, **kw: self.events.append((name, kw)),
        )
        self.store = _FakeStore()
        self.settings = SimpleNamespace(applied={})
        self.jobs = JobManager()
        self.reboot_calls: list[tuple[str, str | None]] = []

        async def _job_clean(job, action, poweroff=False, purpose="", resume=None):
            return None

        async def _reboot_host(why, arg=None):
            self.reboot_calls.append((why, arg))
            return True

        self.supervisor = SimpleNamespace(
            active=False, state="stopped", session=None, content_seen=False, failure=None,
            machine=None, handle=None, relaunching=False, launch_pending=False, launch_lock=asyncio.Lock(),
            job_clean=_job_clean, reboot_host=_reboot_host,
        )
        self.panel = SimpleNamespace(
            visible=False,
            show_update_progress=lambda *a, **kw: asyncio.sleep(0),
        )
        self.presenter = SimpleNamespace(connected=asyncio.Event())
        self.archives = SimpleNamespace(removable_partitions=lambda: asyncio.sleep(0, result=[]))
        self.pairing = SimpleNamespace(frozen=False)
        self.lab_auth = None


class GeminiSlotEnvTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)

    def test_read_gemini_initrd_state(self):
        state_file = self.root / "state"
        self.assertEqual(slotenv.read_gemini_initrd_state(state_file), {})
        state_file.write_text(
            "# comment\n"
            "RB_LINUX_DEV=/dev/mmcblk0p29\n"
            "RB_SLOT='b'\n"
            'RB_TRIAL="1"\n'
            "RB_DATA_SUBDIR=retroboot-data\n"
            "RB_SLOTS_ENV=/.retroboot-slots.env\n"
        )
        parsed = slotenv.read_gemini_initrd_state(state_file)
        self.assertEqual(parsed["RB_LINUX_DEV"], "/dev/mmcblk0p29")
        self.assertEqual(parsed["RB_SLOT"], "b")
        self.assertEqual(parsed["RB_TRIAL"], "1")
        self.assertEqual(parsed["RB_DATA_SUBDIR"], "retroboot-data")
        self.assertEqual(parsed["RB_SLOTS_ENV"], "/.retroboot-slots.env")

    def test_gemini_layout_discovery_and_missing(self):
        sysfs = self.root / "sys"
        for disk_name, parts in (
            ("sda", ((1, "linux"), (2, "boot"))),
            ("mmcblk0", ((2, "para"), (22, "boot"), (29, "linux"))),
        ):
            d = sysfs / "block" / disk_name
            for num, pname in parts:
                p = d / f"{disk_name}p{num}" if disk_name.startswith("mmcblk") else d / f"{disk_name}{num}"
                p.mkdir(parents=True)
                (p / "partition").write_text(f"{num}\n")
                (p / "uevent").write_text(f"DEVNAME={p.name}\nPARTNAME={pname}\n")
        state = self.root / "initrd-state"
        state.write_text("RB_SLOT=b\nRB_TRIAL=1\nRB_ROOT_SUBDIR=retroboot-b\n")
        lay = slotenv.gemini_layout(str(sysfs), state)
        self.assertEqual(lay["mode"], "gemini")
        self.assertEqual(lay["disk"], "/dev/mmcblk0")
        self.assertEqual(lay["linux_dev"], "/dev/mmcblk0p29")
        self.assertEqual(lay["boot_dev"], "/dev/mmcblk0p22")
        self.assertEqual(lay["para_dev"], "/dev/mmcblk0p2")
        self.assertEqual(lay["current"], "b")
        self.assertTrue(lay["trial"])
        self.assertEqual(lay["a"], "retroboot")
        self.assertEqual(lay["b"], "retroboot-b")

        # Explicit RB_LINUX_DEV selects that disk first.
        state.write_text("RB_SLOT=a\nRB_TRIAL=0\nRB_LINUX_DEV=/dev/sda1\n")
        lay2 = slotenv.gemini_layout(str(sysfs), state)
        self.assertEqual(lay2["linux_dev"], "/dev/sda1")
        self.assertEqual(lay2["boot_dev"], "/dev/sda2")
        self.assertEqual(lay2["current"], "a")

        with self.assertRaises(slotenv.SlotError):
            slotenv.gemini_layout(str(self.root / "empty-sys"), state)

    def test_gemini_env_roundtrip_and_boot_states(self):
        linux_mnt = self.root / "linux"
        linux_mnt.mkdir()
        val = slotenv.write_env(linux_mnt, {"rb_active": "a", "rb_next": "b", "rb_tries": "1", "rb_other_ok": "0"},
                                env_name=slotenv.GEMINI_ENV_NAME)
        self.assertEqual(len((linux_mnt / slotenv.GEMINI_ENV_NAME).read_bytes()), 1024)
        self.assertEqual(slotenv.read_env(linux_mnt, env_name=slotenv.GEMINI_ENV_NAME), (val, "primary"))
        (linux_mnt / slotenv.GEMINI_ENV_NAME).write_bytes(b"corrupt")
        self.assertEqual(slotenv.read_env(linux_mnt, env_name=slotenv.GEMINI_ENV_NAME), (val, "backup"))

        env_trial = {"rb_active": "a", "rb_next": "b", "rb_tries": "0", "rb_other_ok": "0"}
        st = slotenv.boot_state(env_trial, {}, "b", True, mode="gemini", initrd_state={"RB_TRIAL": "1"})
        self.assertEqual(st, {"kind": "trial", "slot": "b", "active": "a"})

        st_fb = slotenv.boot_state(env_trial, {}, "a", True, mode="gemini", initrd_state={"RB_TRIAL": "0"})
        self.assertEqual(st_fb, {"kind": "fell-back", "slot": "a", "active": "a", "failed": "b"})

        env_nt = {"rb_active": "a", "rb_next": "b", "rb_tries": "1", "rb_other_ok": "0"}
        st_nt = slotenv.boot_state(env_nt, {}, "a", True, mode="gemini", initrd_state={"RB_TRIAL": "0"})
        self.assertEqual(st_nt, {"kind": "not-tried", "slot": "a", "active": "a", "pending": "b"})

        env_norm = {"rb_active": "b", "rb_next": "", "rb_tries": "0", "rb_other_ok": "1"}
        st_norm = slotenv.boot_state(env_norm, {}, "b", True, mode="gemini", initrd_state={"RB_TRIAL": "0"})
        self.assertEqual(st_norm, {"kind": "normal", "slot": "b", "active": "b"})


class GeminiBundleTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)

    def test_manifest_and_compatibility(self):
        r = make_gemini_root(self.root / "r")
        boot_sha = json.loads((r / "usr/lib/retroboot/boot/boot.json").read_text())["gemini_bootimg_sha256"]
        m = {
            "format": B.FORMAT, "product": "RetroBoot", "arch": "arm64", "board": "gemini",
            "version": "6.3.0", "build_id": "6.3.0-gemini-20261211T010203Z-cafebabe",
            "flavor": "debug", "min_version": "0.2.0", "settings_schema": 1, "settings_schema_min": 1,
            "kernel": {"version": "6.6.157", "cmdline": "gemini"},
            "boot": {"gemini_bootimg_sha256": boot_sha},
            "root": {"member": "root.sqfs", "format": "squashfs", "bytes": 100, "installed_bytes": 200,
                     "sha256": "a" * 64},
            "files": {"member": "root-files.json.gz", "bytes": 50, "sha256": "b" * 64},
        }
        B.check_manifest(m)
        bad_m = dict(m, boot={})
        with self.assertRaises(B.BundleError):
            B.check_manifest(bad_m)

        inst = {"version": "6.2.0", "build_id": "6.2.0-gemini-20261210T000000Z-deadbeef",
                "flavor": "debug", "arch": "arm64", "board": "gemini"}
        B.compatibility(m, inst, 1)
        with self.assertRaises(B.BundleError) as e_board:
            B.compatibility(m, dict(inst, board="rpi"), 1)
        self.assertEqual(e_board.exception.code, "wrong-board")
        with self.assertRaises(B.BundleError) as e_arch:
            B.compatibility(m, dict(inst, arch="x86_64"), 1)
        self.assertEqual(e_arch.exception.code, "wrong-arch")

    @unittest.skipUnless(HAS_CRYPTO, "cryptography module not installed")
    def test_signed_bundle_verify(self):
        key = Ed25519PrivateKey.generate()
        pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        kid = B.key_id(B.raw_public(key.public_key()))
        keys_dir = self.root / "keys"
        keys_dir.mkdir()
        (keys_dir / "dev.pub").write_bytes(pem)
        r = make_gemini_root(self.root / "r")
        rbu = make_gemini_bundle(self.root / "g.rbu", r, key=key, kid=kid)
        b = B.Bundle(rbu)
        verified = b.verify(B.trusted_keys(keys_dir))
        self.assertEqual(verified["board"], "gemini")
        self.assertEqual(verified["arch"], "arm64")


class GeminiWriterTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)

    def test_sync_gemini_bootimg(self):
        slot_root = make_gemini_root(self.root / "slot", bootimg_bytes=b"BOOTIMG-V2" * 512)
        boot_dev = self.root / "boot.dev"
        boot_dev.write_bytes(b"\x00" * (len(b"BOOTIMG-V2" * 512) + 4096))
        want_sha = hashlib.sha256(b"BOOTIMG-V2" * 512).hexdigest()

        # First write updates boot_dev and returns True
        self.assertTrue(sync_gemini_bootimg(boot_dev, slot_root, want_sha))
        self.assertEqual(boot_dev.read_bytes()[:len(b"BOOTIMG-V2" * 512)], b"BOOTIMG-V2" * 512)
        # Second call skips write and returns False
        self.assertFalse(sync_gemini_bootimg(boot_dev, slot_root, want_sha))

        # Hash mismatch refused
        with self.assertRaises(WriteError) as e_sha:
            sync_gemini_bootimg(boot_dev, slot_root, "0" * 64)
        self.assertEqual(e_sha.exception.code, "boot-payload")

        # Boot partition smaller than boot.img refused
        tiny_dev = self.root / "tiny.dev"
        tiny_dev.write_bytes(b"\x00" * 64)
        with self.assertRaises(WriteError) as e_sz:
            sync_gemini_bootimg(tiny_dev, slot_root, want_sha)
        self.assertEqual(e_sz.exception.code, "too-large")

    def test_read_dev_head_direct_releases_mmap(self):
        # Verify the O_DIRECT mmap+memoryview read path releases all exported pointers before buf.close().
        from unittest import mock
        from retroboot.update.writer import _read_dev_head

        payload = b"DIRECT-BOOTIMG-DATA-" * 300
        dev = self.root / "direct.dev"
        dev.write_bytes(payload)

        real_open = os.open

        def fake_open(path, flags, *args):
            return real_open(path, flags & ~getattr(os, "O_DIRECT", 0), *args)

        def fake_readv(fd, buffers):
            total = 0
            for buf in buffers:
                chunk = os.read(fd, len(buf))
                buf[:len(chunk)] = chunk
                total += len(chunk)
                if len(chunk) < len(buf):
                    break
            return total

        with (
            mock.patch("os.O_DIRECT", 0x4000, create=True),
            mock.patch("os.open", side_effect=fake_open),
            mock.patch("os.readv", side_effect=fake_readv),
        ):
            self.assertEqual(_read_dev_head(dev, len(payload)), payload)

    def test_slot_writer_gemini_write_resync_release_and_clean(self):
        linux_fs = self.root / "linux_fs"
        slot_a = make_gemini_root(linux_fs / "retroboot", version="6.2.0",
                                  build_id="6.2.0-gemini-20261210T000000Z-aaaa1111")
        data_dir = linux_fs / "retroboot-data"
        (data_dir / "machines/mac1").mkdir(parents=True)
        (data_dir / "machines/mac1/disk.img").write_bytes(b"mac")
        (data_dir / "network/connections").mkdir(parents=True)
        (data_dir / "network/connections/Home.nmconnection").write_text("ssid=Home\n")
        (data_dir / "gemini").mkdir(parents=True)
        (data_dir / "gemini/audio-output").write_text("speaker\n")
        (data_dir / "config").mkdir(parents=True)
        (data_dir / "config/settings.json").write_text("{}")
        (data_dir / "config/lab-auth.env").write_text("RB_LAB_HTTP_USER=u\n")

        # Per-device root state on running slot a
        (slot_a / "etc/hostname").write_text("my-gemini\n")
        (slot_a / "etc/hosts").write_text("127.0.1.1 my-gemini\n")
        (slot_a / "etc/machine-id").write_text("11112222333344445555666677778888\n")
        (slot_a / "etc/timezone").write_text("America/New_York\n")
        os.symlink("/usr/share/zoneinfo/America/New_York", slot_a / "etc/localtime")
        (slot_a / "etc/adjtime").write_text("0.0 0 0.0\n0\nUTC\n")
        (slot_a / "etc/ssh/ssh_host_ed25519_key").write_text("DEVICE_PRIV_KEY")
        (slot_a / "var/lib/bluetooth/AA:BB").mkdir(parents=True)
        (slot_a / "var/lib/bluetooth/AA:BB/info").write_text("bt")
        (slot_a / "var/lib/gemini-gauge").mkdir(parents=True)
        (slot_a / "var/lib/gemini-gauge/soc").write_text("88")
        (slot_a / "var/lib/NetworkManager").mkdir(parents=True)
        (slot_a / "var/lib/NetworkManager/seen-bssids").write_text("seen")
        (slot_a / "root/.ssh").mkdir(parents=True)
        (slot_a / "root/.ssh/authorized_keys").write_text("ssh-ed25519 USERKEY\n")

        # Stale target directories that must be safely replaced
        (linux_fs / "retroboot-b/stale").mkdir(parents=True)
        (linux_fs / "retroboot-b.new/stale").mkdir(parents=True)
        slotenv.write_env(linux_fs, {"rb_active": "a", "rb_next": "b", "rb_tries": "1", "rb_other_ok": "1"},
                          env_name=slotenv.GEMINI_ENV_NAME)

        new_src = make_gemini_root(self.root / "new_src", version="6.3.0",
                                   build_id="6.3.0-gemini-20261211T010203Z-bbbb2222",
                                   bootimg_bytes=b"NEW-BOOT-IMG" * 256)
        (new_src / "root/.ssh").mkdir(parents=True)
        (new_src / "root/.ssh/authorized_keys").write_text("ssh-ed25519 LABKEY\n")
        (new_src / "var/lib/retroboot/should_be_cleared").mkdir(parents=True)
        rbu = make_gemini_bundle(self.root / "g.rbu", new_src)
        b = B.Bundle(rbu)
        b.manifest = json.loads(b.manifest_bytes)

        boot_dev = self.root / "boot_dev"
        boot_dev.write_bytes(b"\x00" * 8192)
        lay = {"mode": "gemini", "current": "a", "linux_dev": str(linux_fs), "boot_dev": str(boot_dev),
               "a": "retroboot", "b": "retroboot-b", "data": "retroboot-data"}
        ops = FakeGeminiOps()
        w = SlotWriter(self.root / "no-esp", lay, self.root / "work", ops=ops, running_root=slot_a, mode="gemini")
        res = w.write(b, lambda *_: None)

        self.assertEqual(res["slot"], "b")
        self.assertFalse(res["converted_grub"])
        slot_b = linux_fs / "retroboot-b"
        self.assertTrue(slot_b.is_dir())
        self.assertFalse((linux_fs / "retroboot-b.new").exists())
        self.assertFalse((linux_fs / "retroboot-b.old").exists())
        self.assertFalse((slot_b / "stale").exists())
        self.assertEqual((slot_b / "var/lib/retroboot").iterdir().__next__() if list((slot_b / "var/lib/retroboot").iterdir()) else None, None)

        # Environment cleared before touch
        env, _ = read_gemini_env(ops, lay, self.root / "work")
        self.assertEqual(env, {"rb_active": "a", "rb_next": "", "rb_tries": "0", "rb_other_ok": "0"})

        # Carried per-device root state
        self.assertEqual((slot_b / "etc/machine-id").read_text(), "11112222333344445555666677778888\n")
        self.assertEqual((slot_b / "etc/hostname").read_text(), "my-gemini\n")
        self.assertEqual((slot_b / "etc/hosts").read_text(), "127.0.1.1 my-gemini\n")
        self.assertEqual((slot_b / "etc/timezone").read_text(), "America/New_York\n")
        self.assertEqual(os.readlink(slot_b / "etc/localtime"), "/usr/share/zoneinfo/America/New_York")
        self.assertEqual((slot_b / "etc/adjtime").read_text(), "0.0 0 0.0\n0\nUTC\n")
        self.assertEqual((slot_b / "etc/ssh/ssh_host_ed25519_key").read_text(), "DEVICE_PRIV_KEY")
        self.assertEqual((slot_b / "var/lib/bluetooth/AA:BB/info").read_text(), "bt")
        self.assertEqual((slot_b / "var/lib/gemini-gauge/soc").read_text(), "88")
        self.assertEqual((slot_b / "var/lib/NetworkManager/seen-bssids").read_text(), "seen")
        self.assertEqual((slot_b / "root/.ssh/authorized_keys").read_text().splitlines(),
                         ["ssh-ed25519 USERKEY", "ssh-ed25519 LABKEY"])

        # resync_state updates slot_b when running root changes
        (slot_a / "etc/hostname").write_text("renamed-gemini\n")
        w.resync_state("b")
        self.assertEqual((slot_b / "etc/hostname").read_text(), "renamed-gemini\n")

        # slot_release reads slot b metadata
        rel_b = w.slot_release("b")
        self.assertEqual(rel_b["version"], "6.3.0")
        self.assertEqual(rel_b["kernel_cmdline"], "gemini")
        self.assertTrue(rel_b["update_capable"])
        self.assertEqual(rel_b["gemini_bootimg_sha256"],
                         hashlib.sha256(b"NEW-BOOT-IMG" * 256).hexdigest())

        # clean_reset_data for gemini preserves Wi-Fi and lab-auth, clears machines and gemini/
        summary = clean_reset_data(data_dir, boot_mode="gemini")
        self.assertIn("machines", summary["cleared_dirs"])
        self.assertIn("gemini", summary["cleared_dirs"])
        self.assertTrue((data_dir / "network/connections/Home.nmconnection").is_file())
        self.assertTrue((data_dir / "config/lab-auth.env").is_file())
        self.assertFalse((data_dir / "config/settings.json").exists())

        # Too-large check rejects bundle before touching target
        small_writer = SlotWriter(self.root / "no-esp", lay, self.root / "work-small",
                                  ops=FakeGeminiOps(free_limit=1024), running_root=slot_a, mode="gemini")
        with self.assertRaises(WriteError) as e_sz:
            small_writer.write(b, lambda *_: None)
        self.assertEqual(e_sz.exception.code, "too-large")

        # Corrupt copy fails verify_tree and cleans up .new
        bad_writer = SlotWriter(self.root / "no-esp", lay, self.root / "work-bad",
                                ops=FakeGeminiOps(corrupt=True), running_root=slot_a, mode="gemini")
        with self.assertRaises(WriteError) as e_ver:
            bad_writer.write(b, lambda *_: None)
        self.assertEqual(e_ver.exception.code, "verify-failed")
        self.assertFalse((linux_fs / "retroboot-b.new").exists())


class GeminiManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)
        helpers.make_package(self.root)
        self.linux_fs = self.root / "linux_fs"
        self.slot_a = make_gemini_root(self.linux_fs / "retroboot", version="6.2.0",
                                       build_id="6.2.0-gemini-20261210T000000Z-aaaa1111",
                                       bootimg_bytes=b"BOOTIMG-A" * 512)
        (self.linux_fs / "retroboot-data").mkdir(parents=True, exist_ok=True)
        slotenv.write_env(self.linux_fs, slotenv.DEFAULTS, env_name=slotenv.GEMINI_ENV_NAME)
        self.boot_dev = self.root / "boot_dev"
        self.boot_dev.write_bytes((b"BOOTIMG-A" * 512) + b"\x00" * 4096)
        self.state_file = self.root / "initrd-state"
        self.cmdline = self.root / "cmdline"
        self.cmdline.write_text("console=ttyS0\n")
        self.new_src = make_gemini_root(self.root / "new_src", version="6.3.0",
                                        build_id="6.3.0-gemini-20261211T010203Z-cafebabe",
                                        bootimg_bytes=b"BOOTIMG-B" * 512)
        if HAS_CRYPTO:
            self.key = Ed25519PrivateKey.generate()
            pem = self.key.public_key().public_bytes(serialization.Encoding.PEM,
                                                     serialization.PublicFormat.SubjectPublicKeyInfo)
            self.kid = B.key_id(B.raw_public(self.key.public_key()))
            (self.root / "keys").mkdir()
            (self.root / "keys/dev.pub").write_bytes(pem)
            self.bundle = make_gemini_bundle(self.root / "update.rbu", self.new_src, key=self.key, kid=self.kid)
        else:
            (self.root / "keys").mkdir()
            self.bundle = make_gemini_bundle(self.root / "update.rbu", self.new_src)

    def make_cfg(self, slot_root: Path, *, layout=None):
        cfg = helpers.make_config(slot_root)
        cfg.update_keys_dir = str(self.root / "keys")
        cfg.cmdline_path = str(self.cmdline)
        cfg.update_panel_health_s = 0.05
        cfg.update_layout = layout
        cfg.gemini_initrd_state = str(self.state_file)
        cfg.update_mode = "gemini"
        return cfg

    async def start_mgr(self, slot: str, trial: bool = False):
        slot_root = self.linux_fs / slotenv.GEMINI_SLOT_DIR[slot]
        self.state_file.write_text(
            f"RB_SLOT={slot}\nRB_TRIAL={'1' if trial else '0'}\n"
            f"RB_ROOT_SUBDIR={slotenv.GEMINI_SLOT_DIR[slot]}\n"
            f"RB_DATA_SUBDIR=retroboot-data\n"
            f"RB_SLOTS_ENV=/.retroboot-slots.env\n"
            f"RB_LINUX_DEV={self.linux_fs}\n"
        )
        lay = {"mode": "gemini", "current": slot, "linux_dev": str(self.linux_fs),
               "boot_dev": str(self.boot_dev), "a": "retroboot", "b": "retroboot-b", "data": "retroboot-data"}
        cfg = self.make_cfg(slot_root, layout=lay)
        app = _FakeApp(cfg, is_gemini=True)
        mgr = manager_mod.UpdateManager(app)
        mgr.ops = FakeGeminiOps()
        await mgr.start()
        self.addAsyncCleanup(mgr.stop)
        return app, mgr

    async def test_pre620_initrd_unavailable(self):
        # No RB_SLOT in initrd state -> clear UNAVAILABLE_GEMINI message
        self.state_file.write_text("RB_LINUX_DEV=/dev/mmcblk0p29\n")
        cfg = self.make_cfg(self.slot_a, layout=None)
        app = _FakeApp(cfg, is_gemini=True)
        mgr = manager_mod.UpdateManager(app)
        await mgr.start()
        self.addAsyncCleanup(mgr.stop)
        self.assertEqual(mgr.unavailable, manager_mod.UNAVAILABLE_GEMINI)
        self.assertIn("gemini-install.sh --keep-data --activate", mgr.unavailable)

    async def test_install_arm_commit_and_rollback(self):
        app, mgr = await self.start_mgr("a", trial=False)
        self.assertIsNone(mgr.unavailable)
        self.assertEqual(mgr.boot_mode, "gemini")
        self.assertEqual(mgr.boot["kind"], "normal")

        incoming = mgr.new_incoming()
        shutil.copy(self.bundle, incoming)
        if HAS_CRYPTO:
            job = mgr.install_job({"kind": "file", "path": str(incoming)})
            await job.done.wait()
        else:
            with mock.patch("retroboot.update.bundle.verify_signature", return_value="testkey012345678"):
                job = mgr.install_job({"kind": "file", "path": str(incoming)})
                await job.done.wait()
        self.assertEqual(job.state, "succeeded", job.error)
        self.assertEqual(mgr.staged()["slot"], "b")

        # Simulate stale counter before arming
        (self.linux_fs / slotenv.GEMINI_COUNTER_NAME).write_text("2\n")
        rjob = mgr.restart_job(origin="web")
        await rjob.done.wait()
        self.assertEqual(rjob.state, "succeeded", rjob.error)
        # boot.img for slot b written and counter reset to 0
        self.assertEqual(self.boot_dev.read_bytes()[:len(b"BOOTIMG-B" * 512)], b"BOOTIMG-B" * 512)
        self.assertEqual((self.linux_fs / slotenv.GEMINI_COUNTER_NAME).read_text(), "0\n")
        env, _ = read_gemini_env(mgr.ops, mgr.layout, mgr.work)
        self.assertEqual(env, {"rb_active": "a", "rb_next": "b", "rb_tries": "1", "rb_other_ok": "0"})
        self.assertEqual(app.reboot_calls[-1], ("update to 6.3.0", None))

        # Initrd clears rb_tries=0 before booting trial on slot b
        update_gemini_env(mgr.ops, mgr.layout, mgr.work, rb_tries="0")
        (self.linux_fs / slotenv.GEMINI_COUNTER_NAME).write_text("1\n")
        app2, mgr2 = await self.start_mgr("b", trial=True)
        self.assertEqual(mgr2.boot["kind"], "trial")
        self.assertTrue(mgr2.trial)
        self.assertFalse(mgr2.committed)
        app2.supervisor.state = "running"
        app2.supervisor.session = object()
        app2.supervisor.content_seen = True
        await helpers.wait_for(lambda: mgr2.committed, 5, 0.05, "gemini commit")
        self.assertEqual((self.linux_fs / slotenv.GEMINI_COUNTER_NAME).read_text(), "0\n")
        self.assertTrue(slotenv.health_flag(str(app2.paths.run)).is_file())
        env2, _ = read_gemini_env(mgr2.ops, mgr2.layout, mgr2.work)
        self.assertEqual(env2, {"rb_active": "b", "rb_next": "", "rb_tries": "0", "rb_other_ok": "1"})
        self.assertEqual(mgr2.other["version"], "6.2.0")

        # Explicit rollback from slot b back to slot a restores slot a boot.img
        (self.linux_fs / slotenv.GEMINI_COUNTER_NAME).write_text("2\n")
        rb_job = mgr2.rollback_job(origin="panel")
        await rb_job.done.wait()
        self.assertEqual(rb_job.state, "succeeded", rb_job.error)
        self.assertEqual(self.boot_dev.read_bytes()[:len(b"BOOTIMG-A" * 512)], b"BOOTIMG-A" * 512)
        self.assertEqual((self.linux_fs / slotenv.GEMINI_COUNTER_NAME).read_text(), "0\n")
        env3, _ = read_gemini_env(mgr2.ops, mgr2.layout, mgr2.work)
        self.assertEqual(env3, {"rb_active": "a", "rb_next": "", "rb_tries": "0", "rb_other_ok": "1"})

    async def test_fell_back_restores_bootimg_and_counter(self):
        # Trial on b failed -> boot_dev still held BOOTIMG-B; initrd booted slot a with rb_next=b, rb_tries=0
        self.boot_dev.write_bytes((b"BOOTIMG-B" * 512) + b"\x00" * 4096)
        (self.linux_fs / slotenv.GEMINI_COUNTER_NAME).write_text("2\n")
        slotenv.write_env(self.linux_fs, {"rb_active": "a", "rb_next": "b", "rb_tries": "0", "rb_other_ok": "0"},
                          env_name=slotenv.GEMINI_ENV_NAME)
        app, mgr = await self.start_mgr("a", trial=False)
        self.assertEqual(mgr.boot["kind"], "fell-back")
        self.assertTrue(mgr.committed)
        self.assertEqual(self.boot_dev.read_bytes()[:len(b"BOOTIMG-A" * 512)], b"BOOTIMG-A" * 512)
        self.assertEqual((self.linux_fs / slotenv.GEMINI_COUNTER_NAME).read_text(), "0\n")
        env, _ = read_gemini_env(mgr.ops, mgr.layout, mgr.work)
        self.assertEqual(env["rb_next"], "")
        self.assertEqual(mgr.state["last_result"]["result"], "failed")


class GeminiGuardTests(unittest.TestCase):
    def setUp(self):
        self.td, self.root = helpers.scratch()
        self.addCleanup(self.td.cleanup)

    def test_guard_gemini_modes(self):
        linux_fs = self.root / "linux_fs"
        linux_fs.mkdir()
        state_file = self.root / "state"
        cmdline_file = self.root / "cmdline"
        cmdline_file.write_text("console=ttyS0\n")
        run_dir = self.root / "run"

        # Non-trial boot returns 0 immediately
        state_file.write_text(f"RB_SLOT=a\nRB_TRIAL=0\nRB_LINUX_DEV={linux_fs}\n")
        self.assertEqual(guard.main(["--mode", "gemini", "--cmdline", str(cmdline_file),
                                     "--initrd-state", str(state_file), "--run-dir", str(run_dir)]), 0)

        # Trial boot with health flag exits 0
        state_file.write_text(f"RB_SLOT=b\nRB_TRIAL=1\nRB_LINUX_DEV={linux_fs}\n")
        slotenv.mark_healthy(str(run_dir), {"slot": "b"})
        with mock.patch.object(guard, "boottime", return_value=10.0):
            self.assertEqual(guard.main(["--mode", "auto", "--deadline", "300", "--cmdline", str(cmdline_file),
                                         "--initrd-state", str(state_file), "--run-dir", str(run_dir)]), 0)

        # committed_gemini checks .retroboot-slots.env
        slotenv.write_env(linux_fs, {"rb_active": "a", "rb_next": "b", "rb_tries": "0", "rb_other_ok": "0"},
                          env_name=slotenv.GEMINI_ENV_NAME)
        self.assertFalse(guard.committed_gemini({"RB_LINUX_DEV": str(linux_fs)}, "b"))
        slotenv.write_env(linux_fs, {"rb_active": "b", "rb_next": "", "rb_tries": "0", "rb_other_ok": "1"},
                          env_name=slotenv.GEMINI_ENV_NAME)
        self.assertTrue(guard.committed_gemini({"RB_LINUX_DEV": str(linux_fs)}, "b"))

        # Trial boot committed via .retroboot-slots.env after 30s exits 0 without health flag
        (slotenv.health_flag(str(run_dir))).unlink()
        with mock.patch.object(guard, "boottime", return_value=35.0), \
             mock.patch.object(guard.time, "sleep"):
            self.assertEqual(guard.main(["--mode", "gemini", "--deadline", "300", "--cmdline", str(cmdline_file),
                                         "--initrd-state", str(state_file), "--run-dir", str(run_dir)]), 0)

        # Unconfirmed trial times out and reboots back to committed slot
        slotenv.write_env(linux_fs, {"rb_active": "a", "rb_next": "b", "rb_tries": "0", "rb_other_ok": "0"},
                          env_name=slotenv.GEMINI_ENV_NAME)
        with mock.patch.object(guard, "boottime", side_effect=[301.0, 301.0, 301.0]), \
             mock.patch.object(guard.time, "sleep"), \
             mock.patch.object(guard.subprocess, "run") as m_run:
            rc = guard.main(["--mode", "gemini", "--deadline", "300", "--cmdline", str(cmdline_file),
                             "--initrd-state", str(state_file), "--run-dir", str(run_dir)])
        self.assertEqual(rc, 1)
        cmds = [c.args[0] for c in m_run.call_args_list]
        self.assertIn(["sync"], cmds)
        self.assertIn(["systemctl", "reboot"], cmds)


if __name__ == "__main__":
    unittest.main()
