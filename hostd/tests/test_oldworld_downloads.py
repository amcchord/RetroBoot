"""Only a verified Power Mac catalog archive may use the staging hook."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from retroboot import guestprep


class NewPowerMacTests(unittest.TestCase):
    def test_matching_download_only(self):
        app = SimpleNamespace(guestprep=Mock())
        disk = Path(".staging-test/disk.img")
        for name, (digest, version) in guestprep._OLDWORLD_IMAGES.items():
            source = {"type": "catalog", "template_id": name, "archive_sha256": digest}
            guestprep.catalog_disk_defaults(app, source)(disk)
            app.guestprep.prepare_oldworld_download.assert_called_with(disk, version)
            for change in ({"type": "usb"}, {"type": "upload"}, {"template_id": "custom"},
                           {"template_id": "mac-os-7-5-5-ppc-v1"}, {"archive_sha256": "0" * 64}):
                self.assertIsNone(guestprep.catalog_disk_defaults(app, {**source, **change}))

    def test_catalog_laptop_defaults_still_apply(self):
        app = SimpleNamespace(guestprep=Mock(), laptop=SimpleNamespace(power={"batteries": 1}))
        for name, digest in guestprep._AFTER_DARK_IMAGES.items():
            source = {"type": "catalog", "template_id": name, "archive_sha256": digest}
            self.assertIs(guestprep.catalog_disk_defaults(app, source), app.guestprep.disable_factory_saver)

    def test_no_installed_machines_or_other_files(self):
        prep = guestprep.GuestPrep(Path("."), module=Mock())
        with patch.object(guestprep.importlib, "import_module") as load:
            for path in ("machine/disk.img", ".staging-test/other.img"):
                with self.assertRaises(RuntimeError):
                    prep.prepare_oldworld_download(Path(path), "8.1")
            load.assert_not_called()
            load.return_value.prepare.return_value = False
            with self.assertLogs("retroboot.guestprep", "WARNING"):
                prep.prepare_oldworld_download(Path(".staging-test/disk.img"), "8.1")
            load.return_value.prepare.assert_called_once_with(".staging-test/disk.img", "8.1")
