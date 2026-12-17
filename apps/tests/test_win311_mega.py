"""Synthetic tests only. Licensed inputs are never required by this suite."""

import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows.win311.mega import build_mega as mega, stage_mega as stage


def bitmap():
    data = bytearray(744)
    struct.pack_into("<IIIHH", data, 0, 40, 32, 64, 1, 4)
    data[44:48] = bytes([0, 0, 255, 0])
    data[48:52] = bytes([128, 0, 0, 0])
    data[600] = 0x12
    data[740] = 0xAA
    return bytes(data)


class MegaTests(unittest.TestCase):
    def test_dos_names_and_layout(self):
        for bad in ("", "AUX.EXE", "CON", "X.ZIPX", "123456789", "../OTHER", "a b", "LPT1"):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                mega.short_name(bad)
        for title, shortcuts in mega.GROUPS.values():
            self.assertLessEqual(len(shortcuts), 10)
            entries = []
            for caption, command, _ in shortcuts:
                self.assertLessEqual(len(caption), 13)
                for filename in command.split():
                    for token in filename.split("/"):
                        self.assertEqual(mega.short_name(token), token)
                exe = mega.path(command.split()[0])
                entries.append(
                    (
                        caption,
                        b" ".join(map(mega.path, command.split())),
                        exe,
                        mega.dib_icon(bitmap()),
                    )
                )
            data = mega.group(title, entries)
            self.assertEqual([i[1].decode() for i in mega.items(data)], [i[0] for i in shortcuts])
            positions = set()
            for i, (_, command, exe, _) in enumerate(entries):
                offset = struct.unpack_from("<H", data, 34 + i * 2)[0]
                x, y = struct.unpack_from("<HH", data, offset)
                self.assertLess(x + 32, 598)
                self.assertLess(y + 50, 172)
                positions.add((x, y))
                self.assertIn(command + b"\0", data)
                cwd = exe.rsplit(b"\\", 1)[0] + b"\\\0"
                self.assertIn(struct.pack("<HHH", 0x8101, i, 6 + len(cwd)) + cwd, data)
            self.assertEqual(len(positions), len(shortcuts))
            with self.assertRaisesRegex(ValueError, "Bad Program Manager"):
                list(mega.items(data[:-1] + b"\1"))

    def test_icon_uses_256_color_system_slots_and_top_down_mask(self):
        _, mask, pixels = mega.dib_icon(bitmap())
        self.assertEqual(len(mask), 128)
        self.assertEqual(mask[0], 0xAA)
        self.assertEqual(len(pixels), 1024)
        self.assertEqual(pixels[:2], bytes([249, 4]))
        with self.assertRaises(ValueError):
            mega.dib_icon(bitmap()[:-1])
        with self.assertRaises(ValueError):
            mega.native_icon(bytes(64))

    def test_startup_reclaims_conventional_memory_without_changing_power_or_network(self):
        cache = b"LH C:\\DOS\\SMARTDRV.EXE 2048\r\n"
        start = b"@ECHO OFF\r\n"
        commands = b"C:\\DOS\\RBNETCHK.COM\r\nC:\\WINDOWS\\WIN.COM\r\nC:\\DOS\\APM_OFF.COM\r\n"
        result = mega.startup(start + cache + commands)
        self.assertEqual(result, start + b"SET TZ=GMT0\r\n" + commands)
        for invalid in (start + commands, start + cache * 2, cache + commands):
            with self.assertRaisesRegex(ValueError, "startup script"):
                mega.startup(invalid)

    def test_desktop_does_not_overwrite_pack_groups(self):
        self.assertEqual(set(mega.GROUPS), {14, 18, 19})
        self.assertEqual(mega.GROUPS[18][0], "Start Here")
        self.assertNotEqual(mega.EDITION, mega.BASE)
        self.assertFalse(
            any("KEEN4" in cmd for _, group in mega.GROUPS.values() for _, cmd, _ in group)
        )

    def test_unknown_inputs_cannot_replace_an_existing_build(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source"
            source.write_bytes(b"wrong edition")
            with self.assertRaisesRegex(ValueError, "Deluxe v3"):
                mega.build(source, root, {}, root / "result")
            with self.assertRaises(FileExistsError):
                mega.build(source, root, {}, root / "result")
            self.assertEqual(source.read_bytes(), b"wrong edition")
            with self.assertRaisesRegex(ValueError, "manifest"):
                mega.validate_media(root, {})
            with patch.object(mega, "MANIFEST_SHA", hashlib.sha256(b"{}").hexdigest()):
                with self.assertRaisesRegex(ValueError, "complete"):
                    mega.validate_media(root, {})

    def test_proposal_is_distinct_and_private(self):
        thin = dict(
            format="retroboot-thin-1",
            archiveBytes=80000000,
            sha256="a" * 64,
            archiveURL=f"https://staging.invalid/files/{mega.EDITION}.thin.tar.gz",
        )
        facts = dict(
            thinArchive=thin,
            verify={"ok": True},
            installedBytes=1073742017,
            diskCapacityBytes=1073741824,
            requiredStorageBytes=465567744,
        )
        record = stage.proposal(facts)
        self.assertEqual(record["id"], mega.EDITION)
        self.assertEqual(record["minimumAppVersion"], "7.3.0")
        self.assertEqual(record["guestOS"], "win311")
        [entry] = stage.catalog.validate_catalog({"schemaVersion": 1, "machines": [record]})
        self.assertEqual(stage.catalog.download_of(entry), thin)
        with self.assertRaises(ValueError):
            stage.proposal(dict(facts, verify={"ok": False}))
        with self.assertRaises(ValueError):
            stage.proposal(
                dict(facts, thinArchive=dict(thin, archiveURL="https://example.org/live"))
            )
