"""Media-free builder tests and optional checks on two unbooted private imports."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

import prepare


class TestQuake3(unittest.TestCase):
    def test_arguments_in_shell_link(self):
        data = prepare.base.link("/Q3ADEMO/quake3.exe", prepare.FOLDER, arguments=prepare.ARGS)
        self.assertEqual(struct.unpack_from("<I", data, 20), (0x3a,))
        size, _, _, _, target, _, suffix = struct.unpack_from("<7I", data, 76)
        self.assertEqual(data[76 + target:76 + suffix], b"C:\\Q3ADEMO\\quake3.exe\0")
        pos = 76 + size
        for value in (r"..\..\..\..\..\Q3ADEMO\quake3.exe", r"C:\Q3ADEMO", prepare.ARGS):
            length, = struct.unpack_from("<H", data, pos)
            self.assertEqual(data[pos + 2:pos + 2 + length].decode("ascii"), value)
            pos += 2 + length
        self.assertEqual(data[pos:], bytes(4))
        self.assertIn("+set r_glDriver 3dfxvgl", prepare.ARGS)
        self.assertNotIn("+demo", prepare.ARGS)
        self.assertIn("/Games/3dfx 3D Games/", prepare.LINK)

    def test_wrong_parent_cannot_create_an_output(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)
            (source / "config.json").write_bytes(b"{}")
            for edition in prepare.EDITIONS:
                with self.assertRaisesRegex(ValueError, "unbooted"):
                    prepare.build(edition, source, source, source / edition, source / "unused")
                self.assertFalse((source / edition).exists())

    def test_reject_incomplete_or_linked_install(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp)
            (media / "quake3.exe").write_bytes(b"test")
            with self.assertRaisesRegex(ValueError, "fresh"):
                prepare.verify(media)
            (media / "Extras").symlink_to(media, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlink"):
                prepare.verify(media)

    @unittest.skipUnless(os.environ.get("RB_Q3_IMPORTS"), "needs both unbooted demo imports")
    def test_installed_demos(self):
        for edition, (_, new, _, _) in prepare.EDITIONS.items():
            with self.subTest(edition=edition), tempfile.TemporaryDirectory() as temp:
                folder = Path(os.environ["RB_Q3_IMPORTS"]) / edition / "installed" / new
                config = json.loads((folder / "config.json").read_bytes())
                self.assertEqual(config["id"], new)
                self.assertEqual(config["ramMB"], 128)
                self.assertEqual(config["winpc3D"], "auto")
                image = str(folder / "disk.img") + "@@1048576"
                data = subprocess.check_output(["mtype", "-i", image, "::" + prepare.LINK])
                self.assertEqual(data, prepare.base.link("/Q3ADEMO/quake3.exe", prepare.FOLDER,
                                                        arguments=prepare.ARGS))
                subprocess.run(["mcopy", "-i", image, "-s", "::" + prepare.GAME, temp], check=True)
                tree = Path(temp) / "Q3ADEMO"
                self.assertFalse((tree / "uninstal.log").exists())
                self.assertIn("Extras/Help/Q3A Eula.htm", prepare.verify(tree))
                listing = subprocess.check_output(["mdir", "-b", "-i", image, "::" + prepare.FOLDER])
                self.assertIn(b"Quake II Test", listing)
                self.assertIn(b"LEGO Island", listing)
                if edition == "mega":
                    menu = subprocess.check_output(["mdir", "-b", "-s", "-i", image,
                                                    "::" + prepare.base.KIDS])
                    self.assertNotIn(b"Quake III", menu)


if __name__ == "__main__":
    unittest.main()
