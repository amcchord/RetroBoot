"""Exercise Program Manager binary layout on synthetic data only."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows.win311 import build


class ProgramManagerTests(unittest.TestCase):
    def test_groups_round_trip(self):
        names = " ".join(build.PACKS).split()
        self.assertEqual(len(names), 29)
        self.assertEqual(len(set(names)), len(names))
        for number, pack in enumerate(build.PACKS, 1):
            entries = pack.split()
            icons = {name: (name.encode(), [b"abc", bytes(i), b"mask"])
                     for i, name in enumerate(entries)}
            group = build.make_group(number, entries, icons)
            self.assertEqual(list(build.items(group)), [(n, *icons[n]) for n in entries])
            for name in entries:
                # Command and icon path both point to the same, explicit Win16 executable.
                target = build.WEP + name.encode() + b".EXE\0"
                self.assertEqual(group.count(target), 2)
            self.assertEqual(group.count(build.WEP + b"\0"), len(entries))
            with self.assertRaises(ValueError):
                list(build.items(group[:-1] + b"\1"))

    def test_reject_unknown_archive_before_extracting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "unknown.tar.gz"
            src.write_bytes(b"unknown")
            with self.assertRaisesRegex(ValueError, "original win-311"):
                build.unpack(src, "win-311-deluxe-v2", root)
            self.assertEqual(list(root.iterdir()), [src])
