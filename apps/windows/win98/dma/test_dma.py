"""Media-free staging, guest utility and synthetic FAT disk checks."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import build
import stage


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
        self.config = {"id": "win-98-base-v3", "ramMB": 128, "other": "keep"}
        self.raw = json.dumps(self.config).encode()
        (self.source / "config.json").write_bytes(self.raw)
        self.new = "win-98-base-v4"

    def pins(self, disk):
        return mock.patch.dict(stage.FACTORY, {self.config["id"]: (sha(self.raw), sha(disk))})

    def test_registry_import_is_only_primary_master(self):
        self.assertEqual(stage.PRE_REG.split(b"\r\n"), [
            b"REGEDIT4", b"",
            br"[HKEY_LOCAL_MACHINE\System\CurrentControlSet\Services\Class\hdc\0001]",
            b'"IDEDMADRIVE0"=hex:01', b"", b""])

    def test_game_editions_remove_only_the_gta2_audio_debug_flag(self):
        self.assertEqual(stage.first_boot("win-98-base-v4"), stage.PRE_REG)
        for edition in ("win-98-deluxe-v9", "win-98-mega-deluxe-v5"):
            with self.subTest(edition=edition):
                self.assertEqual(stage.first_boot(edition), stage.PRE_REG + (
                    br"[HKEY_LOCAL_MACHINE\SOFTWARE\DMA Design Ltd\GTA2\Debug]"
                    b'\r\n"skip_audio"=-\r\n\r\n'))

    def test_reject_unknown_config_wrong_edition_or_reused_id(self):
        for raw in (self.raw, b"{}", b"[]", b'{"id": []}'):
            with self.assertRaisesRegex(ValueError, "Unknown"):
                stage.prepare_config(raw, self.new)
        with self.pins(b""):
            for other in ("win-98-mega-deluxe-v9", "win-98-base-v3", "win-98-base-v04",
                          "win-98-base-v1", "win-98-base-v4/"):
                with self.subTest(other=other), self.assertRaisesRegex(ValueError, "edition"):
                    stage.prepare_config(self.raw, other)
            data, pin = stage.prepare_config(self.raw, self.new)
            self.assertEqual(json.loads(data), dict(self.config, id=self.new))
            self.assertEqual(pin, sha(b""))

    def test_no_in_place_or_existing_destination(self):
        with self.pins(b""):
            with self.assertRaisesRegex(ValueError, "outside"):
                stage.stage(self.source, self.source / "new", self.root, self.new)
            self.output.mkdir()
            with self.assertRaises(FileExistsError):
                stage.stage(self.source, self.output, self.root, self.new)

    @unittest.skipUnless(os.environ.get("RB_DMA_FAKETIME") and shutil.which("mformat"),
                         "Linux builder with GNU cp, mtools and libfaketime")
    def test_copy_and_reject_changed_disk(self):
        faketime = Path(os.environ["RB_DMA_FAKETIME"])
        disk = self.source / "disk.img"
        with disk.open("wb") as f:
            f.truncate(17 << 20)

        def fat(command, *args, folder=self.source, data=None):
            image = str(folder / "disk.img") + "@@1048576"
            return subprocess.check_output([command, "-i", image, *args], input=data)

        fat("mformat", "-T", "32768", "::")
        autoexec = b"@echo off\r\nrem synthetic startup\r\n"
        keep = b"preserved"
        fat("mcopy", "-", "::/AUTOEXEC.BAT", data=autoexec)
        fat("mcopy", "-", "::/OTHER.TXT", data=keep)
        original = disk.read_bytes()
        with self.pins(original):
            with self.assertRaisesRegex(ValueError, "one-shot"):
                stage.stage(self.source, self.root / "wrong-hook", faketime, self.new)
            with mock.patch.object(stage, "AUTOEXEC_SHA", sha(autoexec)):
                stage.stage(self.source, self.output, faketime, self.new)
                self.assertEqual(disk.read_bytes(), original)
                self.assertEqual((self.source / "config.json").read_bytes(), self.raw)
                for path, data in (("RBQA/PRE.REG", stage.PRE_REG), ("AUTOEXEC.BAT", autoexec),
                                   ("OTHER.TXT", keep)):
                    self.assertEqual(fat("mtype", "::/" + path, folder=self.output), data)
                fat("mcopy", "-", "::/ADDED.TXT", data=b"user files")
                changed = disk.read_bytes()
                with self.assertRaisesRegex(ValueError, "unbooted"):
                    stage.stage(self.source, self.root / "changed", faketime, self.new)
                self.assertEqual(disk.read_bytes(), changed)
                self.assertFalse((self.root / "changed").exists())


@unittest.skipUnless(all(shutil.which("i686-w64-mingw32-" + tool) for tool in ("gcc", "objdump")),
                     "32-bit MinGW required")
class UtilityTests(unittest.TestCase):
    def test_reproducible_windows_9x_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "tool"
            second = Path(tmp) / "repeat"
            build.build(out)
            build.build(second)
            exe = out / "RBDMA.EXE"
            self.assertEqual(exe.read_bytes(), (second / exe.name).read_bytes())
            info = subprocess.check_output(["i686-w64-mingw32-objdump", "-p", exe], text=True)
            self.assertIn("pei-i386", info)
            self.assertRegex(info, r"MajorSubsystemVersion\s+4\b")
            self.assertRegex(info, r"MinorSubsystemVersion\s+0\b")
            self.assertEqual({line.split()[-1].lower() for line in info.splitlines()
                              if "DLL Name:" in line}, {"kernel32.dll", "user32.dll", "advapi32.dll"})


if __name__ == "__main__":
    unittest.main()
