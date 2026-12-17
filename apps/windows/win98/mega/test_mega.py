import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

import build
from stage import propose
from retroboot import catalogs
from retroboot.platform import Platform


class TestMega(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).resolve().parents[4] / "hostd/tests/data/retroboot-public.json"
        self.original = json.loads(fixture.read_text())
        # Simulate the catalog immediately before adding this edition.
        self.original["machines"] = [
            m for m in self.original["machines"] if m["id"] != build.EDITION
        ]
        parent = next(e for e in self.original["machines"] if e["id"] == build.PARENT)
        self.facts = dict(parent, verify={"ok": True}, thinArchive=dict(
            parent["thinArchive"], archiveURL=parent["archiveURL"].replace(build.PARENT, build.EDITION),
            sha256="2" * 64))

    def test_media_pins_and_groups(self):
        rows = json.loads((build.HERE / "collection.json").read_text())
        pins = json.loads((build.HERE / "inputs.json").read_text())
        self.assertEqual(set(pins), {r[-1] for r in rows if len(r) == 5})
        self.assertEqual(len(rows), len({r[1].casefold() for r in rows}))
        self.assertEqual(len(pins), len({r[2].casefold() for r in rows if len(r) == 5}))
        for row in rows:
            self.assertIn(len(row), (3, 5))
            if len(row) == 5:
                self.assertRegex(pins[row[4]], "^[a-f0-9]{64}$")
                self.assertRegex(row[2], "^[A-Z]{1,8}$")

    def test_reject_bad_zip(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.zip"
            with ZipFile(path, "w") as media:
                media.writestr("../WINDOWS/WIN.INI", b"not content")
            with self.assertRaisesRegex(ValueError, "hash"):
                list(build.members(path, "0" * 64))
            with self.assertRaisesRegex(ValueError, "path"):
                list(build.members(path, build.sha(path)))

    def test_shell_link(self):
        link = build.link("/KIDS/TYPE/GAME.EXE", build.KIDS + "/Learning")
        header, = struct.unpack_from("<I", link)
        self.assertEqual(header, 76)
        length, size, flags, volume, base, net, suffix = struct.unpack_from("<7I", link, header)
        self.assertEqual((size, flags, volume, net, suffix), (28, 1, 28, 0, length - 1))
        self.assertEqual(link[header + base:header + suffix], b"C:\\KIDS\\TYPE\\GAME.EXE\0")
        self.assertTrue(link.endswith(b"C:\\KIDS\\TYPE" + bytes(4)))

    @unittest.skipUnless(os.environ.get("RB_MEGA_DISK"), "needs an unbooted imported v2 disk")
    def test_installed_simcity_resources(self):
        disk = os.environ["RB_MEGA_DISK"] + "@@1048576"

        def read(path):
            return subprocess.check_output(["mtype", "-i", disk, "::" + path])

        source = "/Program Files/Maxis/SimCity 2000/"
        target = "/GAMES/SC2K/"
        listing = subprocess.check_output(["mdir", "-b", "-s", "-i", disk, "::" + source])
        files = {name.removeprefix("::" + source) for name in listing.decode("cp850").splitlines()
                 if not name.endswith("/")}
        required = {"default.sc2", "data/data_usa.dat", "scenario/chicago.scn"}
        self.assertTrue(required.issubset({f.lower() for f in files}))
        self.assertTrue(any(f.lower().startswith("sounds/") for f in files))
        for name in files:
            if "/" in name or name.lower() == "default.sc2":
                self.assertEqual(read(target + name), read(source + name), name)

    def test_separate_edition_and_platforms(self):
        before = json.dumps(self.original)
        entry = propose(self.original, self.facts)
        self.assertEqual(before, json.dumps(self.original))
        results = [("internet", self.original["machines"] + [entry])]
        items = catalogs.arrange(results, *catalogs.known_from([build.PARENT]))
        match = [i for i in items if i.entry["id"] == build.EDITION]
        self.assertEqual(len(match), 1)
        self.assertFalse(match[0].older or match[0].known)
        for board in ("pc", "pi4", "pi400", "cm4", "pi5", "pi500", "cm5", "gemini-pda", "zero2w"):
            family = {"pc": "pc", "gemini-pda": "gemini"}.get(board, "raspberrypi")
            plat = Platform(family=family, board=board)
            shown = catalogs.runnable(results, plat.machine_families, plat)[0][1]
            self.assertEqual(entry in shown, board != "zero2w", board)

    def test_unverified_and_duplicate_archives_rejected(self):
        with self.assertRaises(ValueError):
            propose(self.original, dict(self.facts, verify={"ok": False}))
        self.original["machines"].append(propose(self.original, self.facts))
        with self.assertRaises(ValueError):
            propose(self.original, self.facts)
