import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import period
from stage import propose
from retroboot import catalogs


class PeriodTests(unittest.TestCase):
    def test_each_upgrade_supersedes_only_its_own_disk(self):
        source = period.HERE.parents[3] / "hostd/tests/data/retroboot-public.json"
        doc = json.loads(source.read_bytes())
        names = {p[1] for p in period.EDITIONS.values()}
        doc["machines"] = [row for row in doc["machines"] if row["id"] not in names]
        old = json.dumps(doc)
        additions = []
        for n, (edition, (parent, new, _, _)) in enumerate(period.EDITIONS.items()):
            original = next(row for row in doc["machines"] if row["id"] == parent)
            thin = original["thinArchive"]
            facts = dict(original, verify={"ok": True}, thinArchive=dict(
                thin, archiveURL=thin["archiveURL"].replace(parent, new), sha256=str(n + 1) * 64))
            entry = propose(doc, facts, edition)
            self.assertEqual(entry["id"], new)
            self.assertIn("Microsoft Encarta", entry["summary"])
            self.assertEqual(entry["tags"], original["tags"])
            self.assertEqual(json.dumps(doc), old)
            additions.append(entry)
            for changed in (dict(verify={"ok": False}), dict(thinArchive=thin),
                            dict(diskCapacityBytes=0)):
                with self.assertRaises(ValueError):
                    propose(doc, dict(facts, **changed), edition)
            with self.assertRaises(ValueError):
                propose(dict(doc, machines=doc["machines"] + additions), facts, edition)
        result = [("internet", doc["machines"] + additions)]
        for parent, new, _, _ in period.EDITIONS.values():
            items = catalogs.arrange(result, *catalogs.known_from([parent]))
            by_id = {i.entry["id"]: i for i in items}
            self.assertTrue(by_id[parent].known)
            self.assertTrue(by_id[parent].older)
            self.assertFalse(by_id[new].older or by_id[new].known)

    def test_menu_and_hash_coverage(self):
        pins = json.loads((period.HERE / "packages.json").read_text())
        self.assertEqual(len(period.TITLES), 12)
        self.assertEqual(len(pins), len(period.TITLES))
        self.assertEqual(set(pins), {row[2] for row in period.TITLES})
        self.assertEqual(len({t[1].casefold() for t in period.TITLES}), len(pins))
        for digest in pins.values():
            self.assertRegex(digest, "^[0-9a-f]{64}$")
        self.assertEqual({"Maxis", "MECC", "LucasArts"}, {g for g, *_ in period.TITLES})

    def test_pins_cover_names_contents_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "TEST.EXE"
            path.write_bytes(b"test")
            first = period.fingerprint(root)
            path.write_bytes(b"changed")
            second = period.fingerprint(root)
            self.assertNotEqual(first, second)
            path.rename(root / "OTHER.EXE")
            self.assertNotEqual(second, period.fingerprint(root))
            path.symlink_to(root / "OTHER.EXE")
            with self.assertRaises(ValueError):
                period.fingerprint(root)

    @unittest.skipUnless(os.getenv("PERIOD_IMAGES"), "requires private unbooted imports")
    def test_installed_games(self):
        for edition, (_, new, _, _) in period.EDITIONS.items():
            folder = Path(os.environ["PERIOD_IMAGES"]) / edition / "installed" / new
            image = str(folder / "disk.img") + "@@1048576"

            def read(path):
                return subprocess.check_output(["mtype", "-i", image, "::" + path])

            roots = [period.GAMES]
            if edition == "mega":
                roots.append(period.base.KIDS)
                self.assertIn(read("/PLAY/PLAY.TXT"), read("/KIDS/GUIDE.TXT"))
                self.assertTrue(read(period.base.KIDS + "/Adventures/LEGO Island.lnk"))
            for root in roots:
                for group, title, code, exe in period.TITLES:
                    dest = f"/PLAY/{code}/{exe}"
                    parent = root + "/" + group
                    self.assertEqual(read(parent + "/" + title + ".lnk"),
                                     period.base.link(dest, parent))
                    self.assertEqual(read(dest)[:2], b"MZ")
                self.assertTrue(read(root + "/Maxis/SimCity 2000.lnk"))
            self.assertTrue(read("/GAMES/SC2K/DATA/DATA_USA.DAT"))
            self.assertTrue(read(period.GAMES + "/Classic DOS Games/The Oregon Trail.pif"))
            for dll in ("WING.DLL", "WAVMIX16.DLL"):
                self.assertEqual(read("/WINDOWS/SYSTEM/" + dll)[:2], b"MZ")
