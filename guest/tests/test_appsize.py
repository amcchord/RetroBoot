import contextlib
import importlib.util
import io
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location('appsize', Path(__file__).parents[1] / 'build/appsize.py')
appsize = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appsize)


def size(rid, preferred, minimum=8700, flags=0):
    return ('SIZE', rid, '', struct.pack('>HII', flags, preferred * 1024, minimum * 1024))


def fork(*records):
    return appsize.hfsplus.build_resource_fork(list(records))


def apply(before, **options):
    changes, report = appsize.size_changes(before, **options)
    result = bytearray(before)
    for offset, data in changes:
        result[offset:offset + len(data)] = data
    return bytes(result), report


class AppSizeTests(unittest.TestCase):
    def test_suggested_copies_both_finder_overrides_only(self):
        suggested = size(-1, 15000)
        other = ('TEXT', 0, '', b'test')
        data = fork(suggested, size(1, 9000, flags=12), other, size(0, 9000, 8192), size(2, 9000))
        updated, report = apply(data, use_suggested=True)
        self.assertEqual(updated, fork(suggested, size(1, 15000, flags=12), other,
                                       size(0, 15000, 8192), size(2, 9000)))
        self.assertEqual(report['override_preferred_k'], {0: [9000, 15000], 1: [9000, 15000]})
        self.assertEqual(appsize.size_changes(updated, use_suggested=True)[0], [])

    def test_one_override_and_non_integral_kibibytes(self):
        raw = struct.pack('>HII', 2, 9000001, 8192000)
        suggested = ('SIZE', -1, '', raw)
        for rid in (0, 1):
            with self.subTest(rid=rid):
                before = fork(suggested, size(rid, 8200, 8000, 2))
                self.assertEqual(apply(before, use_suggested=True)[0], fork(suggested, ('SIZE', rid, '', raw)))

    def test_bad_overrides_rejected_before_any_write(self):
        base = size(-1, 15000)
        for records in [(base,), (size(0, 9000),), (base, size(0, 9000), size(1, 17000, 16000)),
                        (base, size(0, 9000), ('SIZE', 1, '', b'short')),
                        (base, size(0, 9000), size(0, 9000))]:
            with self.subTest(records=records), self.assertRaises(ValueError):
                appsize.size_changes(fork(*records), use_suggested=True)

    def test_explicit_sizes_keep_legacy_size_minus_one_behavior(self):
        overrides = (size(0, 9000), size(1, 9000))
        before = fork(size(-1, 15000), *overrides)
        updated, report = apply(before, preferred_k=16000, min_k=8500)
        self.assertEqual(updated, fork(size(-1, 16000, 8500), *overrides))
        self.assertEqual(report, {'preferred_k': [15000, 16000], 'min_k': [8700, 8500]})
        with self.assertRaisesRegex(ValueError, 'minimum above preferred'):
            apply(before, preferred_k=8192)

    def test_conflicting_modes_fail_before_opening_disk(self):
        for flag in ('--preferred-k', '--min-k'):
            argv = ['appsize.py', 'disk.img', 'App', '--use-suggested', flag, '10000']
            with mock.patch.object(sys, 'argv', argv), mock.patch.object(appsize.hfsplus, 'Volume') as volume:
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    appsize.main()
                volume.assert_not_called()


if __name__ == '__main__':
    unittest.main()
