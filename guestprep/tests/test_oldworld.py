"""Factory Power Mac disks only. Use synthetic HFS records and resources."""
import os
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rbguestprep import hfs, hfsplus, oldworld, prep68k  # noqa: E402


class FactoryDiskTests(unittest.TestCase):
    def setUp(self):
        self.vol = Mock(clean=True)
        self.mock(hfs, "Volume").return_value.__enter__.return_value = self.vol
        self.mock(prep68k, "_system_folder")
        self.version = self.mock(prep68k, "os_version", return_value="8.1")
        self.fsck = self.mock(prep68k, "fsck", return_value=(True, ""))
        self.remove = self.mock(prep68k, "remove_shutdown_check", return_value="removed")
        self.write = self.mock(prep68k, "_write_file")
        self.supported = self.mock(oldworld, "_supported", return_value=True)
        self.marker = Mock(is_file=True, type_creator=(b"pref", b"MACS"))
        self.marker.fork.return_value.logical_size = 0
        self.factory_records()
        self.resources = [("STR ", -16397, "", bytes(231)), ("wnkl", 300, "", bytes(122))]
        self.prefs = hfsplus.build_resource_fork(self.resources)
        ext_data = hfsplus.build_resource_fork(self.resources + [("TEST", 123, "", b"unrelated")])
        self.vol.read_fork.side_effect = [ext_data, self.prefs]

    def mock(self, *args, **kwargs):
        p = patch.object(*args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_81_copies_only_defaults_and_checks_repaired_disk(self):
        self.assertTrue(oldworld.prepare("disk", "8.1"))
        self.assertEqual(self.fsck.call_args_list, [call("disk", repair=True), call("disk", repair=False)])
        self.remove.assert_called_once_with("disk")
        self.write.assert_called_once_with("disk", ["System Folder", "Preferences"],
                                           "Energy Saver Preferences", self.prefs,
                                           b"espfdmes" + bytes(8), replace=False)

    def test_761_only_repairs(self):
        self.version.return_value = "7.6.1"
        self.assertTrue(oldworld.prepare("disk", "7.6.1"))
        self.assertEqual(self.fsck.call_args_list, [call("disk", repair=True), call("disk", repair=False)])
        self.remove.assert_not_called()
        self.write.assert_not_called()

    def test_missing_tools_skip_before_open(self):
        self.supported.return_value = False
        self.assertFalse(oldworld.prepare("disk", "8.1"))
        hfs.Volume.assert_not_called()
        self.fsck.assert_not_called()

    def test_unsupported_or_wrong_os_never_repairs(self):
        for version in ("7.5.5", "7.6.1"):
            with self.assertRaises(prep68k.PrepError):
                oldworld.prepare("disk", version)
        self.fsck.assert_not_called()

    def test_existing_prefs_stop_before_repair(self):
        self.vol.lookup.side_effect = [Mock()]
        with self.assertRaisesRegex(prep68k.PrepError, "already exist"):
            oldworld.prepare("disk", "8.1")
        self.fsck.assert_not_called()

    def test_nonempty_marker_stops_before_repair(self):
        self.marker.fork.return_value.logical_size = 1
        with self.assertRaisesRegex(prep68k.PrepError, "Shutdown Check"):
            oldworld.prepare("disk", "8.1")
        self.fsck.assert_not_called()

    def test_missing_defaults_stop_before_repair(self):
        self.vol.read_fork.side_effect = [hfsplus.build_resource_fork(self.resources[:1])]
        with self.assertRaisesRegex(prep68k.PrepError, "resources"):
            oldworld.prepare("disk", "8.1")
        self.fsck.assert_not_called()

    def factory_records(self):
        ext = Mock(is_file=True, type_creator=(b"INIT", b"wnke"))
        ext.fork.return_value.logical_size = 4096
        self.vol.lookup.side_effect = [FileNotFoundError(), self.marker, ext, Mock(), FileNotFoundError()]

    def test_repair_failure_blocks_marker_removal(self):
        self.fsck.return_value = (False, "corruption")
        with self.assertRaisesRegex(prep68k.PrepError, "repair failed"):
            oldworld.prepare("disk", "8.1")
        self.remove.assert_not_called()
        self.write.assert_not_called()

    def test_missing_marker_after_repair_blocks_preference_write(self):
        self.remove.return_value = "absent"
        with self.assertRaisesRegex(prep68k.PrepError, "shutdown marker"):
            oldworld.prepare("disk", "8.1")
        self.write.assert_not_called()

    def test_failed_verification_rejects_staging(self):
        self.fsck.side_effect = [(True, ""), (False, "bad")]
        with self.assertRaisesRegex(prep68k.PrepError, "verification failed"):
            oldworld.prepare("disk", "8.1")

    def test_dirty_volume_rejects_staging(self):
        self.vol.clean = False
        with self.assertRaisesRegex(prep68k.PrepError, "cleanly unmounted"):
            oldworld.prepare("disk", "8.1")

    def test_mismatched_readback_rejects_staging(self):
        self.vol.read_fork.side_effect = [self.prefs, b"wrong"]
        with self.assertRaisesRegex(prep68k.PrepError, "verification failed"):
            oldworld.prepare("disk", "8.1")
