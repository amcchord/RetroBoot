"""Only the factory screen saver switch may change."""

import hashlib
import os
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rbguestprep import afterdark, hfsplus, prep  # noqa: E402


def preferences(switch=1, module=b"example", copies=1):
    # Synthetic resources. Place another resource before ADpr to exercise the map.
    data = bytes(14) + bytes([0, 30, 0, switch]) + bytes(106)
    return hfsplus.build_resource_fork([("CPrf", 7, "", module)] +
                                       [("ADpr", 128, "AD 3.0 Preferences", data)] * copies)


class AfterDarkTests(unittest.TestCase):
    def setUp(self):
        self.panel = Mock(is_file=True, type_creator=(b"cdev", b"ADr3"))
        self.prefs = Mock(is_file=True, type_creator=(b"pref", b"ADr3"))
        self.prefs.fork.return_value.logical_size = len(preferences())
        files = {
            ("System Folder", "Control Panels", "After Dark 4.94"): self.panel,
            ("System Folder", "Preferences", "After Dark Preferences", "Preferences"): self.prefs,
        }
        self.volume = Mock(clean=True)
        self.volume.lookup.side_effect = lambda path: files[tuple(path)]
        self.volume.read_fork.return_value = preferences()
        self.open = self._patch(hfsplus, "Volume")
        self.open.return_value.__enter__.return_value = self.volume
        self._patch(prep, "_system_folder", return_value=["System Folder"])
        self._patch(afterdark, "_FACTORY_ON", new={hashlib.sha256(preferences()).hexdigest()})

    def _patch(self, *args, **kwargs):
        p = patch.object(*args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_inspect_is_read_only(self):
        self.assertEqual(afterdark.prepare("copy"), {"after_dark": "on", "changed": False})
        self.open.assert_called_once_with("copy", writable=False)
        self.volume.write_fork_in_place.assert_not_called()

    def test_off_changes_one_byte_once(self):
        self.volume.read_fork.side_effect = [preferences(), preferences(0), preferences(0)]
        self.assertEqual(afterdark.prepare("copy", off=True), {"after_dark": "off", "changed": True})
        self.assertEqual(afterdark.prepare("copy", off=True), {"after_dark": "off", "changed": False})
        pos, = [i for i, (a, b) in enumerate(zip(preferences(), preferences(0))) if a != b]
        self.volume.write_fork_in_place.assert_called_once_with(self.prefs, "rsrc", pos, b"\0")
        self.volume.flush.assert_called_once_with()

    def test_custom_or_malformed_forks_unchanged(self):
        for fork in (preferences(module=b"custom"), preferences(2), preferences(copies=0),
                     preferences(copies=2), preferences()[:-1], bytes(16)):
            self.volume.read_fork.return_value = fork
            with self.assertRaises(prep.PrepError):
                afterdark.prepare("copy", off=True)
        self.volume.write_fork_in_place.assert_not_called()

    def test_dirty_or_unrecognized_disk_unchanged(self):
        for obj, field, value in [(self.volume, "clean", False), (self.panel, "is_file", False),
                                  (self.prefs, "type_creator", (b"pref", b"test"))]:
            with patch.object(obj, field, value), self.assertRaises(prep.PrepError):
                afterdark.prepare("copy", off=True)
        self.volume.lookup.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            afterdark.prepare("copy", off=True)
        self.volume.write_fork_in_place.assert_not_called()

    def test_verify_checks_other_resources_too(self):
        self.volume.read_fork.side_effect = [preferences(), preferences(0, module=b"changed")]
        with self.assertRaisesRegex(prep.PrepError, "verification failed"):
            afterdark.prepare("copy", off=True)
