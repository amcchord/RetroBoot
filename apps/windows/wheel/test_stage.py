"""Exercise staging with synthetic FAT disks and marker files only."""
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage import stage, startup_ini


class StartupTest(unittest.TestCase):
    def test_only_windows_run_is_updated(self):
        original = b"[Windows]\r\nload=other.exe\r\nRun =\r\n[Other]\r\nrun=keep\r\n;\xe9\r\n"
        expected = original.replace(b"Run =", b"Run =C:\\WINDOWS\\RBWH16.EXE")
        self.assertEqual(startup_ini(original), expected)

    def test_ambiguous_or_used_slot_is_rejected(self):
        for data in (b"", b"[other]\nrun=", b"[windows]\nrun=mine",
                     b"[windows]\nrun=\nRun=", b"[windows]\nrun=\n[WINDOWS]\nrun="):
            with self.subTest(data=data), self.assertRaises(ValueError):
                startup_ini(data)


@unittest.skipUnless(shutil.which("mformat"), "mtools required")
class DiskTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / "source.img"
        self.output = self.root / "output.img"
        with self.source.open("wb") as f:
            f.truncate(32256 * 512)
            f.seek(446)
            f.write(struct.pack("<8BII", 0, 1, 1, 0, 6, 15, 63, 31, 63, 32193))
            f.seek(510)
            f.write(b"\x55\xaa")
        self.tools("mformat", "-T", "32193", "-h", "16", "-s", "63", "-H", "63", "-c", "2", "::")
        self.startup = "::/WINDOWS/Start Menu/Programs/StartUp"
        for path in ("::/WINDOWS", "::/WINDOWS/Start Menu", "::/WINDOWS/Start Menu/Programs", self.startup):
            self.tools("mmd", path)
        self.tools("mcopy", "-", "::/KEEP.TXT", data=b"unchanged")
        for name in ("RBWH16.EXE", "RBWH9X.EXE"):
            (self.root / name).write_bytes(name.encode())

    def tools(self, program, *args, data=None, disk=None):
        return subprocess.check_output([program, "-i", f"{disk or self.source}@@32256", *args], input=data)

    def test_stages_verified_copy_without_replacing_any_disk(self):
        ini = b"[windows]\r\nrun=\r\n"
        self.tools("mcopy", "-", "::/WINDOWS/WIN.INI", data=ini)
        original = self.source.read_bytes()
        for profile in ("win311", "win95", "win98"):
            with self.subTest(profile=profile):
                output = self.root / f"{profile}.img"
                stage(profile, self.source, output, self.root)
                helper = "::/WINDOWS/RBWH16.EXE" if profile == "win311" else self.startup + "/RBWH9X.EXE"
                self.assertEqual(self.tools("mtype", helper, disk=output), Path(helper).name.encode())
                expected = startup_ini(ini) if profile == "win311" else ini
                self.assertEqual(self.tools("mtype", "::/WINDOWS/WIN.INI", disk=output), expected)
                self.assertEqual(self.tools("mtype", "::/KEEP.TXT", disk=output), b"unchanged")
                with self.assertRaises(ValueError):
                    stage(profile, output, self.output, self.root)
                self.assertFalse(self.output.exists())
        self.output.write_bytes(b"already here")
        with self.assertRaises(FileExistsError):
            stage("win311", self.source, self.output, self.root)
        self.assertEqual(self.output.read_bytes(), b"already here")
        self.assertEqual(self.source.read_bytes(), original)

    def test_refuses_existing_startup(self):
        self.tools("mcopy", "-", "::/WINDOWS/WIN.INI", data=b"[windows]\nrun=mine")
        with self.assertRaises(ValueError):
            stage("win311", self.source, self.output, self.root)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
