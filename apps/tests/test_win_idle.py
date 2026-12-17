"""Synthetic Windows idle driver staging checks. No Windows media needed."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows.idle import stage


INI = (b"[boot]\r\nshell=progman.exe\r\n[386Enh]\r\n"
       b"device=winvbe.386\r\ndevice=*vmpoll\r\n; note \x82\r\n"
       b"[drivers]\r\ntimer=timer.drv\r\n")


class IdleTests(unittest.TestCase):
    def test_add_one_device(self):
        for original in [INI, INI.rstrip(), INI.upper()]:
            updated = stage.enable_idle(original)
            self.assertIn(b"]\r\ndevice=RBIDLE.386\r\n", updated)
            self.assertEqual(updated.replace(b"device=RBIDLE.386\r\n", b"", 1), original)
            with self.assertRaises(ValueError):
                stage.enable_idle(updated)

    def test_reject_conflicts_or_wrong_profile(self):
        for data in [INI + INI, INI.replace(b"[386Enh]", b"[other]"),
                     INI.replace(b"winvbe.386", b"something.vxd"),
                     INI.replace(b"*vmpoll", b"*mouse") + b"device=*vmpoll\r\n",
                     INI + b"device=c:\\windows\\system\\rBiDle.386\r\n",
                     INI.replace(b"\r\n", b"\n")]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                stage.enable_idle(data)

    def test_wrong_binary_never_publishes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            invalid = root / "bad"
            invalid.write_bytes(b"bad")
            with patch.dict(os.environ, FAKETIME_LIB=__file__), self.assertRaisesRegex(
                ValueError, "Unexpected RBIDLE"
            ):
                stage.stage(root / "absent", root / "output", invalid)
            self.assertEqual(list(root.iterdir()), [invalid])

    @unittest.skipUnless(
        all(shutil.which(t) for t in ("nasm", "wlink", "mformat", "mmd")) and
        os.environ.get("FAKETIME_LIB"), "needs Linux helper build tools"
    )
    def test_build_transfer_and_stage_synthetic_disk(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            kit = root / "kit"
            build = Path(stage.__file__).with_name("build.sh")
            subprocess.run(["sh", build, kit], check=True)
            driver = kit / "RBIDLE.386"
            contents = stage.verified_driver(driver)
            # Use the transfer disk as a small blank FAT partition.
            source = kit / "RBIDLE.img"
            fat = stage.Fat(source)
            self.assertEqual(fat.read("RBIDLE.386"), contents)
            for folder in ("WINDOWS", "WINDOWS/SYSTEM"):
                subprocess.run(["mmd", *fat.drive, "::/" + folder], env=fat.env, check=True)
            fat.write("WINDOWS/SYSTEM.INI", INI)
            fat.write("WINDOWS/WIN.INI", b"untouched")
            output = root / "output.img"
            stage.stage(source, output, driver)
            result = stage.Fat(output)
            self.assertEqual(fat.read("WINDOWS/SYSTEM.INI"), INI)
            self.assertEqual(result.read("WINDOWS/SYSTEM.INI"), stage.enable_idle(INI))
            self.assertEqual(result.read("WINDOWS/WIN.INI"), b"untouched")
            self.assertEqual(result.read("WINDOWS/SYSTEM/RBIDLE.386"), contents)
            with self.assertRaises(FileExistsError):
                stage.stage(source, output, driver)
            fat.write("WINDOWS/SYSTEM/RBIDLE.386", b"keep")
            with self.assertRaisesRegex(ValueError, "already present"):
                stage.stage(source, root / "conflict.img", driver)
            self.assertFalse((root / "conflict.img").exists())
            self.assertEqual(fat.read("WINDOWS/SYSTEM/RBIDLE.386"), b"keep")
