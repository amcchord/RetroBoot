"""The fourth GPT partition is available only after the direct-written PC ISO."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

INSTALLER = Path(__file__).resolve().parents[1] / 'rootfs/usr/lib/retroboot/installer'
sys.path.insert(0, str(INSTALLER))
import usb_layout as usb  # noqa: E402


class USBLayoutTests(unittest.TestCase):
    def setUp(self):
        self.size = 24 << 30
        self.kernel = {}
        self.table = {'label': 'gpt', 'id': 'installer', 'firstlba': 64,
                      'table-length': '248', 'sectorsize': 512, 'partitions': []}
        self.add('Gap0', usb.BASIC, 64, 64)
        self.add('EFI boot partition', usb.EFI, 128, 73728)
        self.add('Gap1', usb.BASIC, 73856, 1602052)

    def add(self, label, kind, start, sectors):
        n = len(self.kernel) + 1
        self.kernel[n] = dict(name=f'sdb{n}', start=start * 512, size=sectors * 512)
        self.table['partitions'].append(dict(name=label, node=f'/dev/sdb{n}', type=kind.upper(),
                                              start=start, size=sectors))

    def plan(self):
        return usb.plan(self.table, self.kernel, '/dev/sdb', self.size)

    def test_direct_iso_and_reuse(self):
        before = copy.deepcopy(self.table)
        fresh = self.plan()
        self.assertFalse(fresh['existing'])
        self.assertEqual(self.table, before)
        self.assertEqual(fresh['start'], 1677312)
        self.assertEqual(fresh['last'], 50331584)
        self.add('RBUSB', usb.LINUX, fresh['start'], fresh['bytes'] // 512)
        self.assertEqual(self.plan(), dict(fresh, existing=True))
        self.size += 4096
        with self.assertRaises(ValueError):
            self.plan()

    def test_other_partition_never_replaced(self):
        self.add('Documents', usb.BASIC, 1677312, 48654273)
        with self.assertRaises(ValueError):
            self.plan()

    def test_too_small_or_stale_kernel_geometry(self):
        self.size = 2 << 30
        with self.assertRaises(ValueError):
            self.plan()
        self.size = 24 << 30
        self.kernel[2]['size'] += 512
        with self.assertRaises(ValueError):
            self.plan()

    def test_wrong_device_and_non_usb_are_rejected_before_partitioning(self):
        for disk in ('/dev/nvme0n1', '/dev/sdb4', '/dev/sda'):
            with patch.object(Path, 'read_text', return_value='/dev/sdb\n'), self.assertRaises(ValueError):
                usb.identity(disk)

    def test_existing_storage_must_belong_to_this_iso_and_be_unconfigured(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, patch.object(usb, 'LIVE', Path(d)):
            p = Path(d)
            (p / 'iso-marker').write_text('current')
            (p / '.rb-usb').write_text('other')
            with self.assertRaises(ValueError):
                usb.verify_volume(p)
            (p / '.rb-usb').write_text('current')
            usb.verify_volume(p)
            (p / '.rb-start').touch()
            with self.assertRaises(ValueError):
                usb.verify_volume(p)
