"""Run with python3 -m unittest discover -s apps/windows/win95/dma."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage95


def sha(data):
    return hashlib.sha256(data).hexdigest()


class FactoryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.output = self.root / "output"
        self.raw = b'{"id":"win-95-base-v3","keep":true}'
        (self.source / "config.json").write_bytes(self.raw)

    def pins(self, disk=b""):
        return patch.dict(stage95.FACTORY, {
            "win-95-base-v3": (sha(self.raw), sha(disk), "win-95-base-v4")})

    def test_primary_master_only(self):
        self.assertEqual(stage95.POLICY.split(b"\r\n"), [
            b"REGEDIT4", b"",
            br"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\Class\hdc\0003]",
            b'"IDEDMADRIVE0"=hex:01', b"", b""])
        self.assertEqual({k: pin[2] for k, pin in stage95.FACTORY.items()}, {
            "win-95-base-v3": "win-95-base-v4",
            "win-95-deluxe-v4": "win-95-deluxe-v5"})

    def test_startup_is_guarded_and_restores_the_original(self):
        original = b"@ECHO OFF\r\nSET BLASTER=sample\r\nCALL IDLE.BAT\r\n"
        with self.assertRaisesRegex(ValueError, "AUTOEXEC"):
            stage95.startup(original)
        with patch.object(stage95, "AUTOEXEC_SHA", sha(original)):
            lines = stage95.startup(original).splitlines()
        self.assertEqual(lines[0], b"@ECHO OFF")
        self.assertTrue(lines[1].startswith(br"IF EXIST C:\RB95DMA.REG C:\WINDOWS\REGEDIT.EXE"))
        self.assertEqual(lines[2], br"IF EXIST C:\RB95DMA.REG DEL C:\RB95DMA.REG")
        self.assertEqual(lines[3:5], original.splitlines()[1:])
        self.assertTrue(lines[-1].endswith(br"MOVE.EXE /Y C:\RB95DMA.SAV C:\AUTOEXEC.BAT > NUL"))
        self.assertTrue(all(len(line) < 127 for line in lines))

    def test_wrong_config_nested_output_and_existing_path_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "configuration"):
            stage95.stage(self.source, self.output, self.root)
        with self.pins():
            alias = self.root / "alias"
            alias.symlink_to(self.source)
            for bad in (self.source, self.source / "nested", alias / "nested"):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "outside"):
                    stage95.stage(self.source, bad, self.root)
            self.output.mkdir()
            with self.assertRaises(FileExistsError):
                stage95.stage(self.source, self.output, self.root)

    @unittest.skipUnless(os.environ.get("RB_DMA_FAKETIME") and shutil.which("mformat"),
                         "Linux with GNU cp, mtools and RB_DMA_FAKETIME")
    def test_private_copy_readback_reproducibility_and_changed_disk(self):
        fake = Path(os.environ["RB_DMA_FAKETIME"])
        disk = self.source / "disk.img"
        with disk.open("wb") as f:
            f.truncate(17 << 20)

        def fat(command, *args, folder=self.source, data=None):
            image = str(folder / "disk.img") + "@@1048576"
            return subprocess.check_output([command, "-i", image, *args], input=data)

        fat("mformat", "-T", "32768", "::")
        auto = b"@ECHO OFF\r\nREM original\r\n"
        fat("mcopy", "-", "::/AUTOEXEC.BAT", data=auto)
        fat("mcopy", "-", "::/KEEP.TXT", data=b"untouched")
        original = disk.read_bytes()
        with self.pins(original):
            with self.assertRaisesRegex(ValueError, "AUTOEXEC"):
                stage95.stage(self.source, self.root / "bad-hook", fake)
            with patch.object(stage95, "AUTOEXEC_SHA", sha(auto)):
                stage95.stage(self.source, self.output, fake)
                repeat = self.root / "repeat"
                stage95.stage(self.source, repeat, fake)
                self.assertEqual(disk.read_bytes(), original)
                self.assertEqual((self.source / "config.json").read_bytes(), self.raw)
                self.assertEqual(json.loads((self.output / "config.json").read_bytes()),
                                 {"id": "win-95-base-v4", "keep": True})
                self.assertEqual((self.output / "disk.img").read_bytes(),
                                 (repeat / "disk.img").read_bytes())
                for name, value in [("RB95DMA.SAV", auto), ("RB95DMA.REG", stage95.POLICY),
                                    ("AUTOEXEC.BAT", stage95.startup(auto)),
                                    ("KEEP.TXT", b"untouched")]:
                    self.assertEqual(fat("mtype", "::/" + name, folder=self.output), value)
            fat("mcopy", "-", "::/CHANGED.TXT", data=b"user data")
            changed = disk.read_bytes()
            with self.assertRaisesRegex(ValueError, "unbooted"):
                stage95.stage(self.source, self.root / "bad-disk", fake)
            self.assertEqual(disk.read_bytes(), changed)
            self.assertFalse((self.root / "bad-disk/disk.img").exists())


if __name__ == "__main__":
    unittest.main()
