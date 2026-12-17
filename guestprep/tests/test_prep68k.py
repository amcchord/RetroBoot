"""68k (HFS) guest preparation tests.

    python3 -m unittest discover -s tests -v

Template and classification tests need nothing.  The HFS reader tests build a
small volume with hfsutils (``hformat``/``hmkdir``/``hcopy``; skipped when
absent).  RB_TEST_LINUX_HFS=1 (root, Linux with the hfs module, fsck.hfs and
hfsutils) writes files into copies of that volume through the Linux driver.
RB_FIXTURE_68K_IMAGE=/copy/disk.img (root, Linux with the hfs module and
fsck.hfs) runs prep68k.apply twice on a disposable copy.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rbguestprep import hfs, hfsplus, pram68k, prep68k  # noqa: E402

# Installer defaults found on fresh 7.5.3 and 8.1 installs (TCP/IP inactive:
# 'unld' 3, port name "enet" without its unit number)
INSTALLER_IITF = bytes.fromhex(
    "0001030000000000000000012a05656e65740000000000000000000000000000000000000000000000000000"
    "000000000008656e657444525652000000000000000000000000000000000000000000000000000001")


def fork(resources):
    return hfsplus.build_resource_fork(resources)


class TemplateTests(unittest.TestCase):
    def test_tcpip_template_is_the_panels_output(self):
        res = {(t, i): d for t, i, _n, d in prep68k.TCPIP_68K_RESOURCES}
        self.assertEqual(res[("dtyp", 128)], b"\x00\x0a")       # Using DHCP Server
        self.assertEqual(res[("unld", 128)], b"\x00\x01")       # active, load only when needed
        self.assertEqual(res[("port", 128)], b"\x08Ethernet")
        self.assertIn(b"\x05enet0", res[("iitf", 128)])
        self.assertIn(b"\x08enetDRVR", res[("iitf", 128)])
        self.assertEqual(prep68k.classify_tcpip(fork(prep68k.TCPIP_68K_RESOURCES)), "retroboot-dhcp")

    def test_tcpip_ownership(self):
        base = prep68k.TCPIP_68K_RESOURCES
        # the 7.5.3 and 8.0 'vers' stamps and a moved window do not decide ownership
        stamped = base + [("vers", 2, "", bytes.fromhex("08008000000003382e30"))]
        stamped = [(t, i, n, b"\x00\x40\x00\x40" if t == "wpos" else d) for t, i, n, d in stamped]
        self.assertEqual(prep68k.classify_tcpip(fork(stamped)), "retroboot-dhcp")
        installer = [(t, i, n, b"\x00\x03" if t == "unld" else (INSTALLER_IITF if t == "iitf" else d))
                     for t, i, n, d in base]
        self.assertEqual(prep68k.classify_tcpip(fork(installer)), "user")
        manual = [(t, i, n, b"\x00\x00" if t == "dtyp" else d) for t, i, n, d in base]
        self.assertEqual(prep68k.classify_tcpip(fork(manual)), "user")
        self.assertEqual(prep68k.classify_tcpip(fork(base + [("cnam", 129, "Office", b"")])), "user")
        self.assertEqual(prep68k.classify_tcpip(b"junk" * 8), "user")

    def test_appletalk_templates(self):
        for major, template in prep68k.APPLETALK_68K_TEMPLATES.items():
            res = {(t, i): d for t, i, _n, d in template}
            self.assertEqual(len(res[("atpf", 128)]), 274)
            self.assertEqual(res[("atpf", 128)][92], 0)          # inactive
            self.assertEqual(res[("neta", -16400)][4:], b"OTOn")
            self.assertEqual(prep68k.classify_appletalk(fork(template)), "retroboot-inactive", major)

    def test_appletalk_ownership_ignores_pointers_and_hints_only(self):
        template = prep68k.APPLETALK_68K_TEMPLATES["8"]

        def with_atpf(fn):
            return [(t, i, n, fn(bytearray(d)) if t == "atpf" else d) for t, i, n, d in template]

        def scribble(b, lo, hi):
            for k in range(lo, hi):
                b[k] ^= 0x5A
            return bytes(b)
        # a later save: new in-memory pointers and node/network hint
        self.assertEqual(prep68k.classify_appletalk(fork(with_atpf(lambda b: scribble(b, 12, 44)))),
                         "retroboot-inactive")
        self.assertEqual(prep68k.classify_appletalk(fork(with_atpf(lambda b: scribble(b, 93, 96)))),
                         "retroboot-inactive")
        self.assertEqual(prep68k.classify_appletalk(fork(with_atpf(lambda b: scribble(b, 124, 148)))),
                         "retroboot-inactive")
        # AppleTalk made active again (byte 92 as on the installer's file): the user's
        self.assertEqual(prep68k.classify_appletalk(fork(with_atpf(lambda b: scribble(b, 92, 93)))), "user")
        self.assertEqual(prep68k.classify_appletalk(fork(with_atpf(lambda b: scribble(b, 60, 61)))), "user")
        other_port = [(t, i, n, b"\x0cPrinter Port" if t == "port" else d) for t, i, n, d in template]
        self.assertEqual(prep68k.classify_appletalk(fork(other_port)), "user")
        self.assertEqual(prep68k.classify_appletalk(b"junk" * 8), "user")


def macbinary(name: str, type_: bytes, creator: bytes, data: bytes = b"", rsrc: bytes = b"", flags: int = 0) -> bytes:
    """A MacBinary II file (hfsutils' hcopy -m input)."""
    h = bytearray(128)
    raw = name.encode("mac_roman")
    h[1] = len(raw)
    h[2:2 + len(raw)] = raw
    h[65:69], h[69:73] = type_, creator
    h[73] = flags >> 8
    h[83:87] = struct.pack(">I", len(data))
    h[87:91] = struct.pack(">I", len(rsrc))
    h[101] = flags & 0xFF
    h[122] = h[123] = 129
    crc = 0
    for byte in h[:124]:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    h[124:126] = struct.pack(">H", crc)

    def pad(b):
        return b + bytes(-len(b) % 128)
    return bytes(h) + pad(data) + pad(rsrc)


HFSUTILS = all(shutil.which(t) for t in ("hformat", "hmount", "hmkdir", "hcopy", "humount"))


def build_volume(directory: str, extra_files=None) -> str:
    """A 4 MB HFS volume with a System Folder like a 68k Mac's (hfsutils)."""
    image = os.path.join(directory, "vol.img")
    # hfsutils keeps its state in ~/.hcwd (RetroBoot's isolated build: $RB_HFS_STATE)
    env = dict(os.environ, HOME=directory, RB_HFS_STATE=directory)
    with open(image, "wb") as f:
        f.truncate(4 << 20)

    def run(*cmd):
        subprocess.run(cmd, check=True, capture_output=True, env=env)
    run("hformat", "-l", "Macintosh HD", image)
    try:
        for d in ("System Folder", "System Folder:Preferences", "System Folder:Extensions",
                  "System Folder:Extensions (Disabled)"):
            run("hmkdir", ":" + d)
        files = {
            "System Folder:Preferences:General Controls Prefs": macbinary(
                "General Controls Prefs", b"pref", b"MACS",
                rsrc=fork([("Smrt", 0, "", bytes.fromhex("00000042"))])),
            "System Folder:System": macbinary(
                "System", b"zsys", b"MACS",
                rsrc=fork([("vers", 1, "", bytes.fromhex("081080000000") + b"\x038.1\x0aMac OS 8.1"),
                           ("vm  ", 0, "", bytes.fromhex("00000000"))])),
            "Shutdown Check": macbinary("Shutdown Check", b"pref", b"MACS", flags=0x4000),
            "System Folder:Preferences:TCP/IP Preferences": macbinary(
                "TCP/IP Preferences", b"pref", b"ztcp", rsrc=fork(prep68k.TCPIP_68K_RESOURCES)),
        }
        files.update(extra_files or {})
        for i, (dest, blob) in enumerate(files.items()):
            src = os.path.join(directory, f"f{i}.bin")
            with open(src, "wb") as f:
                f.write(blob)
            run("hcopy", "-m", src, ":" + dest)
    finally:
        subprocess.run(["humount"], capture_output=True, env=env)
    # bless the System Folder (drFndrInfo[0]) as Mac OS does
    with hfs.Volume(image) as vol:
        sysf = vol.lookup(["System Folder"])
    with open(image, "r+b") as f:
        f.seek(1024 + 0x5C)
        f.write(struct.pack(">I", sysf.cnid))
    return image


def catalog_facts(image: str) -> dict:
    """{file name: filFlags}, drNxtCNID and the highest catalog node ID in use."""
    with hfs.Volume(image) as vol:
        recs = list(vol.records())
        return {"flags": {r.name: r.data[hfs.F_FLAGS] for r in recs if r.is_file},
                "next_cnid": vol.next_cnid, "top": max(r.cnid for r in recs)}


def alternate_next_cnid(image: str) -> int:
    with open(image, "rb") as f:
        f.seek((4 << 20) - 1024)
        mdb = f.read(0x22)
    assert mdb[:2] == b"BD"
    return struct.unpack(">I", mdb[0x1E:0x22])[0]


@unittest.skipUnless(HFSUTILS, "needs hfsutils to build a test volume")
class HFSVolumeTests(unittest.TestCase):
    """A 4 MB HFS volume with a System Folder like a 68k Mac's."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="rbprep68k-test-")
        cls.image = build_volume(cls.dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_idle_upgrade_preserves_disabled_and_unrelated_files(self):
        self.assertGreater(prep68k.PREP_VERSION, 3)  # Existing 7.4 disks need the upgrade.
        for folder, creator, expected in (
                ("Extensions", b"RBid", "updated"),
                ("Extensions (Disabled)", b"RBid", "disabled-by-user"),
                ("Extensions", b"TEST", "foreign-file")):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                path = f"System Folder:{folder}:RetroBoot Idle"
                old = macbinary("RetroBoot Idle", b"INIT", creator, rsrc=b"old")
                image = build_volume(tmp, {path: old})
                with mock.patch.object(prep68k, "idle_tree", return_value="tree"), \
                        mock.patch.object(prep68k, "_idle_files", return_value=(b"new", b"info")), \
                        mock.patch.object(prep68k, "_write_file") as write:
                    self.assertEqual(prep68k.install_idle(image), expected)
                if expected == "updated":
                    write.assert_called_once_with(image, ["System Folder", "Extensions"],
                                                  "RetroBoot Idle", b"new", b"info", replace=True)
                else:
                    write.assert_not_called()

    def test_reader(self):
        self.assertEqual(hfs.locate_volume(self.image), (0, 4 << 20))
        with hfs.Volume(self.image) as vol:
            self.assertEqual(vol.name, "Macintosh HD")
            self.assertTrue(vol.clean)
            rec = vol.lookup(["system folder", "preferences", "TCP/IP PREFERENCES"])   # case-insensitive
            self.assertEqual(rec.type_creator, (b"pref", b"ztcp"))
            self.assertEqual(vol.read_fork(rec, "rsrc"), fork(prep68k.TCPIP_68K_RESOURCES))
            check = vol.lookup(["Shutdown Check"])
            self.assertEqual(check.finder_flags & 0x4000, 0x4000)

    def test_inspect(self):
        r = prep68k.inspect(self.image, "none")
        self.assertEqual(r["filesystem"], "hfs")
        self.assertEqual(r["system_folder"], ["System Folder"])
        self.assertEqual(r["os_version"], "8.1")
        self.assertEqual(r["shutdown_check"], "present")
        self.assertEqual(r["shutdown_warning"], "on")
        self.assertEqual(r["virtual_memory"], "off")
        self.assertEqual(r["retroboot_idle"], "absent")
        self.assertEqual(r["network_stack"], "open-transport")        # Mac OS 8
        self.assertEqual(r["tcpip"], "retroboot-dhcp")
        self.assertEqual(r["appletalk"], "missing")
        self.assertEqual(r["catalog"], {"reserved_file_flags": [], "next_cnid": "ok"})

    def test_repair_catalog_flags_and_next_cnid(self):
        """What the Linux hfs driver leaves (file flag 0x80, a next node ID already in use)
        is put back in place: the thread-exists bit stays, forks and other records do not change."""
        copy = os.path.join(self.dir, "catalog.img")
        shutil.copyfile(self.image, copy)
        before = catalog_facts(copy)
        tcp_flags, sys_flags = before["flags"]["TCP/IP Preferences"], before["flags"]["System"]
        with hfs.Volume(copy, writable=True) as vol:
            index = vol.index()
            tcp = vol.lookup(["System Folder", "Preferences", "TCP/IP Preferences"], index)
            vol.set_file_flags(tcp, tcp_flags | 0x80)       # as the driver leaves RetroBoot Idle
            vol.set_file_flags(vol.lookup(["System Folder", "System"], index), sys_flags | 0x40)
            vol.set_next_cnid(before["top"])                # as the 7.0 kernel's driver left it
            vol.flush()
        r = prep68k.inspect(copy, "none")["catalog"]
        self.assertEqual(r, {"reserved_file_flags": ["System", "TCP/IP Preferences"], "next_cnid": "in-use"})

        res = prep68k.repair_catalog(copy)
        self.assertEqual(res, {"file_flags_cleared": [f"System (0x{sys_flags | 0x40:02x})",
                                                      f"TCP/IP Preferences (0x{tcp_flags | 0x80:02x})"],
                               "next_cnid": [before["top"], before["top"] + 1]})
        after = catalog_facts(copy)
        self.assertEqual(after["flags"], before["flags"])        # locked/thread bits kept
        self.assertEqual(after["next_cnid"], before["top"] + 1)
        self.assertEqual(alternate_next_cnid(copy), before["top"] + 1)
        with hfs.Volume(copy) as vol:
            rec = vol.lookup(["System Folder", "Preferences", "TCP/IP Preferences"])
            self.assertEqual(vol.read_fork(rec, "rsrc"), fork(prep68k.TCPIP_68K_RESOURCES))
        self.assertEqual(prep68k.inspect(copy, "none")["catalog"], {"reserved_file_flags": [], "next_cnid": "ok"})
        self.assertEqual(prep68k.repair_catalog(copy), {"file_flags_cleared": [], "next_cnid": None})

    def test_repair_catalog_never_lowers_next_cnid(self):
        copy = os.path.join(self.dir, "nextid.img")
        shutil.copyfile(self.image, copy)
        with hfs.Volume(copy, writable=True) as vol:
            vol.set_next_cnid(5000)
            vol.flush()
        self.assertEqual(prep68k.repair_catalog(copy), {"file_flags_cleared": [], "next_cnid": None})
        self.assertEqual(catalog_facts(copy)["next_cnid"], 5000)

    def test_shutdown_warning_off_in_place_and_idempotent(self):
        copy = os.path.join(self.dir, "warn.img")
        shutil.copyfile(self.image, copy)
        self.assertEqual(prep68k.disable_shutdown_warning(copy), "disabled (0x00000042 -> 0x00000002)")
        self.assertEqual(prep68k.disable_shutdown_warning(copy), "already-disabled")
        self.assertEqual(prep68k.inspect(copy, "none")["shutdown_warning"], "off")

    def test_volume_attributes_written_to_both_mdbs(self):
        copy = os.path.join(self.dir, "attr.img")
        shutil.copyfile(self.image, copy)
        with hfs.Volume(copy, writable=True) as vol:
            vol.set_attributes(vol.attributes & ~hfs.ATRB_UNMOUNTED)
            vol.flush()
        with hfs.Volume(copy) as vol:
            self.assertFalse(vol.clean)
        with open(copy, "rb") as f:
            f.seek((4 << 20) - 1024 + 0x0A)
            self.assertEqual(struct.unpack(">H", f.read(2))[0] & hfs.ATRB_UNMOUNTED, 0)

    def test_hfs_plus_wrapper_is_not_a_68k_disk(self):
        wrapped = os.path.join(self.dir, "wrapped.img")
        shutil.copyfile(self.image, wrapped)
        with open(wrapped, "r+b") as f:
            f.seek(1024 + 0x7C)
            f.write(b"H+")
        self.assertFalse(hfs.is_hfs_standard(wrapped))
        with self.assertRaises(prep68k.PrepError):
            prep68k.apply(wrapped)


class PramTests(unittest.TestCase):
    def test_ensure_32bit(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "pram.img")
            p = bytearray(256)
            p[0x0C:0x10] = b"NuMc"
            p[0x8A] = 0x40                        # 7.5.5's Memory panel: 32-bit addressing off
            p[0x78:0x7C] = bytes.fromhex("ffffffdc")
            with open(path, "wb") as f:
                f.write(p)
            r = pram68k.inspect(path)
            self.assertFalse(r["addressing_32bit"])
            self.assertEqual(r["startup_device"]["scsi_id"], 3)
            self.assertEqual(pram68k.ensure_32bit(path), "turned-on (0x40 -> 0x45)")
            self.assertEqual(pram68k.ensure_32bit(path), "already-on")
            self.assertTrue(pram68k.inspect(path)["addressing_32bit"])
            with open(path, "wb") as f:
                f.write(bytes(256))
            self.assertEqual(pram68k.ensure_32bit(path), "not-initialized")

    def test_ensure_32bit_never_through_a_link(self):
        """The Mac's directory belongs to the guest user: a pram.img link is refused and its
        target never written, and no temporary file is left behind."""
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "victim")
            p = bytearray(256)
            p[0x0C:0x10] = b"NuMc"
            p[0x8A] = 0x40
            with open(target, "wb") as f:
                f.write(p)
            link = os.path.join(d, "pram.img")
            os.symlink(target, link)
            with self.assertRaises(OSError):
                pram68k.ensure_32bit(link)
            with open(target, "rb") as f:
                self.assertEqual(f.read(), bytes(p))
            self.assertEqual(sorted(os.listdir(d)), ["pram.img", "victim"])


LINUX_HFS = (os.environ.get("RB_TEST_LINUX_HFS") == "1" and sys.platform.startswith("linux")
             and hasattr(os, "geteuid") and os.geteuid() == 0 and HFSUTILS and bool(shutil.which("fsck.hfs")))


@unittest.skipUnless(LINUX_HFS, "set RB_TEST_LINUX_HFS=1 (root, Linux hfs module, fsck.hfs, hfsutils)")
class LinuxDriverTests(unittest.TestCase):
    """Files prep68k writes through the Linux hfs driver leave a catalog Mac OS accepts."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="rbprep68k-driver-")
        cls.image = build_volume(cls.dir)
        # hfsutils leaves reserved catalog fields that hfsprogs repairs (as install68k does)
        ok, out = prep68k.fsck(cls.image, repair=True)
        assert ok, out[-400:]
        ok, out = prep68k.fsck(cls.image, repair=False)
        assert ok, out[-400:]
        cls.rsrc = fork([("INIT", 128, "", bytes.fromhex("4e75"))])
        cls.finfo = b"INITRBid" + bytes(8)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def copy(self, name):
        path = os.path.join(self.dir, name)
        shutil.copyfile(self.image, path)
        return path

    def assertCatalogClean(self, image):
        facts = catalog_facts(image)
        self.assertEqual({k: hex(v) for k, v in facts["flags"].items() if v & ~hfs.FILE_FLAGS_MAC}, {})
        self.assertGreater(facts["next_cnid"], facts["top"])
        self.assertEqual(prep68k.inspect(image, "none")["catalog"], {"reserved_file_flags": [], "next_cnid": "ok"})
        ok, out = prep68k.fsck(image, repair=False)
        self.assertTrue(ok, out[-400:])

    def test_driver_flag_without_repair(self):
        """Records what the driver itself writes (the reason for repair_catalog)."""
        image = self.copy("raw.img")
        with mock.patch.object(prep68k, "repair_catalog"):
            prep68k._write_file(image, ["System Folder", "Extensions"], "RetroBoot Idle", self.rsrc,
                                self.finfo, replace=False)
        facts = catalog_facts(image)
        print(json.dumps({"driver_flags": hex(facts["flags"]["RetroBoot Idle"]),
                          "next_cnid": facts["next_cnid"], "top": facts["top"], "kernel": os.uname().release}))
        self.assertIn(facts["flags"]["RetroBoot Idle"] & ~hfs.FILE_FLAGS_MAC, (0x00, 0x80))

    def test_write_file_and_replace_leave_a_clean_catalog(self):
        image = self.copy("write.img")
        prep68k._write_file(image, ["System Folder", "Extensions"], "RetroBoot Idle", self.rsrc,
                            self.finfo, replace=False)
        self.assertCatalogClean(image)
        newer = fork([("INIT", 128, "", bytes.fromhex("4e714e75"))])
        prep68k._write_file(image, ["System Folder", "Extensions"], "RetroBoot Idle", newer,
                            self.finfo, replace=True)
        self.assertCatalogClean(image)
        with hfs.Volume(image) as vol:
            rec = vol.lookup(["System Folder", "Extensions", "RetroBoot Idle"])
            self.assertEqual(vol.read_fork(rec, "rsrc"), newer)
            self.assertEqual(rec.data[hfs.F_FINFO:hfs.F_FINFO + 16], self.finfo)

    def test_apply_without_driver_writes_still_repairs(self):
        """apply's own final pass repairs a disk where nothing needed the driver."""
        image = self.copy("apply-nowrite.img")
        prep68k.apply(image, idle=False)                    # Shutdown Check, AppleTalk done
        with hfs.Volume(image, writable=True) as vol:
            rec = vol.lookup(["System Folder", "Preferences", "TCP/IP Preferences"])
            old = rec.data[hfs.F_FLAGS]
            vol.set_file_flags(rec, old | 0x80)
            vol.flush()
        report = prep68k.apply(image, idle=False)
        self.assertEqual(report["shutdown_check"], "absent")
        self.assertEqual(report["catalog"], {"file_flags_cleared": [f"TCP/IP Preferences (0x{old | 0x80:02x})"],
                                             "next_cnid": None})
        self.assertCatalogClean(image)

    def test_apply_repairs_a_disk_prepared_earlier(self):
        """A file left with the driver's flag by an earlier preparation is repaired by apply,
        which also installs AppleTalk Preferences through the driver."""
        image = self.copy("apply.img")
        with hfs.Volume(image, writable=True) as vol:
            rec = vol.lookup(["System Folder", "Preferences", "TCP/IP Preferences"])
            old = rec.data[hfs.F_FLAGS]
            vol.set_file_flags(rec, old | 0x80)
            vol.flush()
        report = prep68k.apply(image, idle=False)
        self.assertEqual(report["prep_version"], 3)
        self.assertEqual(report["shutdown_check"], "removed")     # a driver mount: repaired after it
        self.assertEqual(report["appletalk"], "installed")
        self.assertEqual(report["fsck_after"], "ok")
        self.assertEqual(catalog_facts(image)["flags"]["TCP/IP Preferences"], old)
        self.assertCatalogClean(image)
        self.assertEqual(prep68k.apply(image, idle=False)["catalog"],
                         {"file_flags_cleared": [], "next_cnid": None})


@unittest.skipUnless(os.environ.get("RB_FIXTURE_68K_IMAGE") and hasattr(os, "geteuid") and os.geteuid() == 0,
                     "set RB_FIXTURE_68K_IMAGE to a disposable 68k disk copy (root, Linux)")
class FixtureApplyTests(unittest.TestCase):
    def test_apply_twice(self):
        image = os.environ["RB_FIXTURE_68K_IMAGE"]
        first = prep68k.apply(image)
        print(json.dumps(first))
        self.assertEqual(first["fsck_after"], "ok")
        self.assertIn(first["retroboot_idle"], ("installed", "updated", "present", "disabled-by-user"))
        second = prep68k.apply(image)
        self.assertEqual(second["shutdown_check"], "absent")
        self.assertIn(second["shutdown_warning"], ("already-disabled", "smrt-resource-missing"))
        self.assertIn(second["retroboot_idle"], ("present", "disabled-by-user"))
        for key in ("tcpip", "appletalk"):
            if key in second:
                self.assertIn(second[key], ("kept-retroboot", "existing-configuration-kept"))
        self.assertEqual(second["catalog"], {"file_flags_cleared": [], "next_cnid": None})
        r = prep68k.inspect(image)
        self.assertTrue(r["clean"])
        self.assertEqual(r["shutdown_check"], "absent")
        self.assertEqual(r["catalog"], {"reserved_file_flags": [], "next_cnid": "ok"})


if __name__ == "__main__":
    unittest.main()
