"""Battery-saving defaults apply only to new, verified catalog disks."""
import hashlib
from types import SimpleNamespace
import unittest

import helpers
from retroboot.catalog import ExtractLimits, ImportError_, install_machine
from retroboot.guestprep import _AFTER_DARK_IMAGES, laptop_disk_defaults
from test_image_picker import archive_bytes


class LaptopImages(unittest.IsolatedAsyncioTestCase):
    def test_only_known_factory_downloads_on_battery_equipped_hosts(self):
        app = SimpleNamespace(laptop=SimpleNamespace(power={"batteries": 1, "ac": True}),
                              guestprep=SimpleNamespace(disable_factory_saver=object()))
        for image, digest in _AFTER_DARK_IMAGES.items():
            source = {"type": "catalog", "template_id": image, "archive_sha256": digest}
            self.assertIs(laptop_disk_defaults(app, source), app.guestprep.disable_factory_saver)
            for change in ({"type": "upload"}, {"type": "usb"}, {"archive_sha256": "0" * 64},
                           {"template_id": "my-mac"}, {"template_id": None, "archive_sha256": None}):
                self.assertIsNone(laptop_disk_defaults(app, {**source, **change}))
            app.laptop.power["batteries"] = 0
            self.assertIsNone(laptop_disk_defaults(app, source))
            app.laptop.power["batteries"] = 1

    async def test_only_staging_copy_is_modified_and_failure_discards_it(self):
        tmp, root = helpers.scratch()
        self.addCleanup(tmp.cleanup)
        archive = root / "machine.tar.gz"
        payload, size = archive_bytes("Test Mac")
        archive.write_bytes(payload)
        machines = root / "machines"
        source = {"type": "catalog", "archive_sha256": hashlib.sha256(payload).hexdigest()}

        def prepare(disk):
            self.assertTrue(disk.parent.name.startswith(".staging-"))
            self.assertFalse((disk.parent / "machine.json").exists())
            with disk.open("r+b") as f:
                f.write(b"OFF")

        def fail(disk):
            prepare(disk)
            raise OSError("verification failed")

        async def install(callback):
            return await install_machine(archive, None, "Test Mac", "9.2.2", source, ExtractLimits(size, None),
                                         lambda *a: None, machines_dir=machines, prepare_disk=callback)

        first = await install(None)
        second = await install(prepare)
        with self.assertRaises(ImportError_) as failure:
            await install(fail)
        self.assertEqual(failure.exception.code, "disk_preparation")
        self.assertEqual({p.name for p in machines.iterdir()}, {first, second})
        self.assertEqual((machines / first / "disk.img").read_bytes()[:3], bytes(3))
        self.assertEqual((machines / second / "disk.img").read_bytes()[:3], b"OFF")
        self.assertEqual(archive.read_bytes(), payload)
