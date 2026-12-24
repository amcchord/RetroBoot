"""Synthetic timing tables only. These tests require no Windows or ATI files."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import panel_modes
import prepare
import stage


def synthetic(windows):
    count, flags = prepare.PROFILES[windows]
    rows = []
    for i in range(count):
        # Enough redundant high-rate entries for both table sizes.
        w, h = (2048, 1536) if i == 1 else (800, 600)
        values = list(prepare.TIMING.unpack(prepare.timing(w, h, flags)))
        values[20] = 60 if i < 2 else 120
        if i == 1:
            values[8] = 27000
        rows.append(prepare.TIMING.pack(*values))
    return b"MZ-test" + b"".join(rows) + bytes(prepare.TIMING.size) + b"end"


class RadeonTest(unittest.TestCase):
    def test_archive_profile_matches_staged_driver(self):
        def fake_stage(windows, output, **options):
            self.assertEqual(options, {"adapter": "0002" if windows == "95" else "0001"})
            output.write_bytes(windows.encode())

        with tempfile.TemporaryDirectory() as tmp, patch.object(stage, "stage", side_effect=fake_stage):
            for windows, adapter in (("95", "0002"), ("98", "0001")):
                target = Path(tmp) / windows
                stage.stage_machine(target, windows, adapter=adapter)
                self.assertEqual((target / "disk.img").read_bytes(), windows.encode())
                cfg = json.loads((target / "config.json").read_text())
                self.assertEqual(cfg["guestOS"], "win" + windows)
                self.assertEqual(cfg["machineFamily"], "windowsPC")
                self.assertEqual(cfg["win9xDisplay"], "radeon7000")
                with self.assertRaises(ValueError):
                    stage.stage_machine(target, windows, adapter=adapter)
            target = Path(tmp) / "failed"
            with patch.object(stage, "stage", side_effect=ValueError("readback")):
                with self.assertRaisesRegex(ValueError, "readback"):
                    stage.stage_machine(target, "98", adapter="0001")
                self.assertFalse(target.exists())

    def test_private_queue_storage(self):
        # Synthetic contents are deliberately unrelated to any real DLL.
        data = b"MZ" + bytes([0xAA]) * 0x13000
        with self.assertRaisesRegex(ValueError, "queue library"):
            stage.queue_storage_9138(data)
        with patch.object(stage, "QUEUE_9138_SHA256", hashlib.sha256(data).hexdigest()):
            result = stage.queue_storage_9138(data)
            self.assertEqual(len(data), len(result))
            self.assertEqual([i for i, (a, b) in enumerate(zip(data, result)) if a != b],
                             [0x4537, 0x4538, 0x4539, 0x11FB1, 0x11FCE, 0x120C3])
            with self.assertRaisesRegex(ValueError, "queue library"):
                stage.queue_storage_9138(result)
        here = Path(__file__)
        for version in ("95", "98"):
            with self.assertRaisesRegex(ValueError, "--queue-storage"):
                stage.stage(here, "", "", here, version, "0001", here.with_suffix(".img"),
                            queue_storage=True)

    def test_local_args_panel_limits(self):
        for w, h in ((3840, 2160), (2160, 3840), (3440, 1440), (1366, 768),
                     (2731, 1536), (1537, 2731)):
            args = stage.local_args((w, h), fit_menus=True)
            self.assertIn(f"+set r_customwidth {w} +set r_customheight {h}", args)
            self.assertIn("+set r_glDriver rbq3gl ", args)
        for size in ((3848, 2160), (639, 768), (2168, 2168)):
            with self.assertRaises(ValueError):
                stage.local_args(size)

    def test_opengl_mode_limit(self):
        data = bytes(0xDBB4B) + struct.pack("<II", 2048, 2048)
        expected = bytes(0xDBB4B) + struct.pack("<II", 2560, 2048)
        self.assertEqual(stage._pixel_format_limit(data), expected)
        for bad in (data[:-5], expected):
            with self.assertRaisesRegex(ValueError, "pixel format limit"):
                stage._pixel_format_limit(bad)
        # A matching limit and file size do not identify the library.
        for unknown in (data, data.ljust(6582272, b"\0")):
            with self.assertRaisesRegex(ValueError, "OpenGL driver layout"):
                stage.wide_opengl_9165(unknown)

    def test_opengl_9031_limit(self):
        pos = 0x16094D
        data = bytes(pos) + struct.pack("<II", 2048, 2048)
        result = stage._pixel_format_limit(data, pos)
        self.assertEqual(result, bytes(pos) + struct.pack("<II", 2560, 2048))
        for bad in (result, data[:pos+3]):
            with self.assertRaisesRegex(ValueError, "pixel format limit"):
                stage._pixel_format_limit(bad, pos)
        with self.assertRaisesRegex(ValueError, "9031 OpenGL driver layout"):
            stage.wide_opengl_9031(data.ljust(2568272, b"\0"))

    def test_opengl_profile(self):
        here = Path(__file__)
        for version in ("95", "98"):
            with self.assertRaisesRegex(ValueError, "--wide-opengl"):
                stage.stage(here, "", "", here, version, "0001", here.with_suffix(".img"),
                            wide_opengl=True)

    def test_panel_substitutions(self):
        self.assertEqual(panel_modes.substitutions(["3840x2160", "3440x1440"]), [])
        panels = ["3200x2000", "3440x1440", "2160x2160"]
        pairs = panel_modes.substitutions(panels)
        self.assertEqual(panel_modes.substitutions(panels[::-1]), pairs)
        self.assertEqual(len(pairs), 3)
        for win in ("95", "98"):
            modes = prepare.desktop_modes(win, pairs, display_9138=win == "98", scaled_modes=True)
            self.assertEqual(len(modes), 74)
            self.assertTrue(set(prepare.MODES) <= set(modes))
            self.assertTrue({(1720, 720), (1144, 480), (1064, 666), (720, 720),
                             (1080, 1080)} <= set(modes))
        for bad in [[""], ["640x0"], ["1440x2560"], [f"{x}x704" for x in range(792, 1096, 8)]]:
            with self.assertRaises(ValueError):
                panel_modes.substitutions(bad)

    def test_generated_timings(self):
        for win, (count, flags) in prepare.PROFILES.items():
            original = synthetic(win)
            result = prepare.add_modes(original, win)
            self.assertEqual(len(result), len(original))
            self.assertEqual(result[:7], original[:7])
            self.assertEqual(result[-55:], original[-55:])
            rows = list(prepare.TIMING.iter_unpack(result[7:7 + count * prepare.TIMING.size]))
            by_key = {r[17:21]: r for r in rows}
            for w, h in prepare.MODES:
                r = by_key[w, h, 0, 60]
                self.assertEqual((r[1], r[5], r[16]), (w, h, flags))
                self.assertLess(r[8], 26500)
                self.assertAlmostEqual(r[8] * 10000 / r[0] / r[4], 60, delta=0.03)
            self.assertIn((800, 600, 0, 60), by_key)

    def test_scaled_profile(self):
        for win in ("95", "98"):
            profile = dict(scaled_modes=True, display_9138=win == "98")
            modes = prepare.driver_modes(win, (), **profile)
            self.assertEqual(modes, prepare.MODES + prepare.SCALED_MODES)
            self.assertEqual(len(set(modes) | set(prepare.STANDARD)), 83)
            reg = prepare.registry("0001", win, **profile)
            blocks = [line.split(b"hex:")[1] for line in reg.splitlines()
                      if line.startswith(b'"DALNonStandardModesBCD')]
            self.assertEqual(len(blocks), 18)
            self.assertEqual(blocks[:9], blocks[9:])
            self.assertTrue(all(len(line.split(b",")) == 64 for line in blocks))
            entries = bytes.fromhex(b",".join(blocks[:9]).replace(b",", b"").decode())
            decoded = {(int(entries[i:i+2].hex()), int(entries[i+2:i+4].hex()))
                       for i in range(0, len(entries), 8)}
            self.assertEqual(decoded, set(modes) - prepare.NATIVE_LIMITED)
            for x, y in modes:
                for depth in (8, 16, 32):
                    self.assertIn(rf"\MODES\{depth}\{x},{y}]".encode(), reg)
            custom = prepare.driver_modes(win, ["1720x720=1472x928"], **profile)
            self.assertIn((1472, 928), custom)
            self.assertNotIn((1720, 720), custom)
            with self.assertRaises(ValueError):
                prepare.desktop_modes(win, ["896x1440=1720x720"], **profile)
        with self.assertRaises(ValueError):
            prepare.registry("0001", "98", scaled_modes=True)

    def test_combined_profile(self):
        panels = ["3200x2000", "3440x1440", "2160x2160", "1152x2048", "1536x2048",
                  "1440x2160", "1440x2560", "1600x2560", "1800x3200"]
        self.assertEqual(panel_modes.substitutions(panels, combined_modes=True), [])
        for win in ("95", "98"):
            profile = dict(combined_modes=True, display_9138=win == "98")
            modes = prepare.driver_modes(win, (), **profile)
            self.assertEqual(modes, prepare.MODES + prepare.SCALED_MODES + prepare.EXTRA_GRIDS)
            self.assertEqual(len(set(modes + prepare.STANDARD)), 104)
            reg = prepare.registry("0001", win, **profile)
            self.assertIn(b'"DALOPTION_MaxResBCD"=hex:25,60,25,60', reg)
            self.assertIn((1360, 2400), prepare.desktop_modes(win, ["720x720=1360x2400"], **profile))
            blocks = [line for line in reg.splitlines() if line.startswith(b'"DALNonStandardModesBCD')]
            self.assertEqual(len(blocks), 18)
            self.assertEqual(blocks[:9], blocks[9:])
            entries = []
            for i, block in enumerate(blocks[:9], 1):
                key, values = block.split(b"=hex:")
                self.assertEqual(key, f'"DALNonStandardModesBCD{i}"'.encode())
                data = bytes.fromhex(values.replace(b",", b"").decode())
                self.assertEqual(len(data), 88 if i < 9 else 40)
                entries.extend(struct.iter_unpack(">HHI", data))
            self.assertEqual(entries, [(int(str(w), 16), int(str(h), 16), 0x60)
                                       for w, h in modes if (w, h) not in prepare.NATIVE_LIMITED])
            for w, h in prepare.EXTRA_GRIDS:
                for depth in (8, 16, 32):
                    self.assertIn(fr"\MODES\{depth}\{w},{h}]".encode(), reg)
            custom = prepare.desktop_modes(win, ["1440x810=1472x928"], **profile)
            self.assertIn((1472, 928), custom)
            self.assertNotIn((1440, 810), custom)
            for flag in ("expand_modes", "scaled_modes"):
                with self.assertRaises(ValueError):
                    prepare.registry("0001", win, **profile, **{flag: True})
        with self.assertRaises(ValueError):
            prepare.registry("0001", "98", combined_modes=True)

    def test_combined_refresh_budget(self):
        for win, (count, _) in prepare.PROFILES.items():
            table = prepare.TIMING
            original = bytearray(synthetic(win))
            for i in range(2, count):
                pos = 7 + i * table.size
                vals = list(table.unpack_from(original, pos))
                vals[20] = 80 if i < 12 else 85
                table.pack_into(original, pos, *vals)
            modes = prepare.MODES + prepare.SCALED_MODES + prepare.EXTRA_GRIDS
            with self.assertRaisesRegex(ValueError, "spare refresh"):
                prepare.add_modes(bytes(original), win, modes, scaled_modes=True)
            result = prepare.add_modes(bytes(original), win, modes, combined_modes=True)
            self.assertEqual(len(result), len(original))
            rows = list(table.iter_unpack(result[7:7+count*table.size]))
            self.assertEqual(sum(r[20] == 80 for r in rows), 10)
            self.assertTrue(set(modes) <= {r[17:19] for r in rows if r[20] == 60})

    def test_scaled_profile_preserves_lower_rates(self):
        for win, (count, _) in prepare.PROFILES.items():
            table = prepare.TIMING
            original = bytearray(synthetic(win))
            end = 7 + count * table.size
            # Reclaim 90 Hz entries only when the scaled profile requests it.
            for i in range(2, count):
                pos = 7 + i * table.size
                vals = list(table.unpack_from(original, pos))
                vals[20] = 85 if i < 12 else 90
                table.pack_into(original, pos, *vals)
            modes = prepare.MODES + prepare.SCALED_MODES
            with self.assertRaises(ValueError):
                prepare.add_modes(bytes(original), win, modes)
            result = prepare.add_modes(bytes(original), win, modes, scaled_modes=True)
            self.assertEqual(len(original), len(result))
            rows = list(table.iter_unpack(result[7:end]))
            self.assertEqual(sum(r[20] == 85 for r in rows), 10)
            self.assertTrue(set(modes) <= {r[17:19] for r in rows if r[20] == 60})
            self.assertEqual(result[end:], original[end:])

    def test_structure_and_bounds(self):
        table = synthetic("95")
        for invalid in (table[:-55], table + table, table.replace(b"\x20\x03", b"\0\0")):
            with self.assertRaises(ValueError):
                prepare.add_modes(invalid, "95")
        for size in ((1366, 768), (320, 200), (2560, 1800), (1440, 2561), (1608, 2560)):
            with self.assertRaises(ValueError):
                prepare.timing(*size, 0)
        with self.assertRaises(ValueError):
            prepare.add_modes(table, "98")

    def test_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            driver = Path(temp) / "input.dll"
            out = Path(temp) / "private"
            original = synthetic("98")
            driver.write_bytes(original)
            with self.assertRaises(ValueError):
                prepare.prepare(driver, "wrong", "98", "0001", out)
            self.assertFalse(out.exists())
            digest = hashlib.sha256(original).hexdigest()
            prepare.prepare(driver, digest, "98", "0001", out)
            self.assertEqual(driver.read_bytes(), original)
            self.assertNotEqual((out / "ATI2I9AG.DLL").read_bytes(), original)
            with self.assertRaises(ValueError):
                prepare.prepare(driver, digest, "98", "0001", out)

    def test_registry(self):
        self.assertEqual(len(set(prepare.MODES)), 48)
        reg = prepare.registry("0002", "95")
        self.assertEqual(reg.count(b"DALNonStandardModesBCD"), 10)
        self.assertIn(b"25,60,16,00,00,00,00,60", reg)
        self.assertIn(br"Display\0002\MODES\32\1152,870", reg)
        self.assertEqual(reg.count(b"DALRestrictedModesBCD1"), 1)
        reg98 = prepare.registry("0001", "98")
        self.assertNotIn(b"DALRestricted", reg98)
        self.assertEqual(reg98.count(b"DALNonStandardModesBCD"), 12)
        self.assertNotIn(b"1600,1024", reg)
        self.assertIn(b"1600,1024", reg98)
        with self.assertRaises(ValueError):
            prepare.registry("0001\n", "95")

    def test_9138_registry(self):
        stock = prepare.registry("0001", "98")
        ext = prepare.registry("0001", "98", display_9138=True)
        self.assertNotIn(b"MinResBCD", stock)
        self.assertEqual(ext.count(b'"DALNonStandardModesBCD'), 10)
        self.assertIn(b"2048,1152", ext)
        self.assertIn(b"2048,1536", ext)
        self.assertNotIn(b"1280,854", ext)
        self.assertNotIn(b"19,20,10,80,00,00,00,60", ext)
        self.assertIn(b"1920,1080", ext)
        self.assertEqual(ext.count(b'"DALOPTION_MinResBCD"=hex:03,20,02,00'), 2)
        self.assertEqual(ext.count(b'"DALRULE_ALLOWLOWRESAT60FORDDCCRT"'), 2)
        for depth in (8, 16, 32):
            for w, h in prepare.GAME_MODES:
                self.assertIn(fr"0001\MODES\{depth}\{w},{h}]".encode(), ext)
        with self.assertRaises(ValueError):
            prepare.registry("0002", "95", display_9138=True)
        swap = ["896x1440=1280x854"]
        reg = prepare.registry("0001", "98", swap, display_9138=True)
        selected = prepare.driver_modes("98", swap, display_9138=True)
        self.assertIn((1280, 854), selected)
        self.assertNotIn((896, 1440), selected)
        self.assertIn(b"1280,854", reg)
        self.assertNotIn(b"896,1440", reg)
        self.assertIn(b"320,200", reg)

    def test_expanded_registry(self):
        profile = dict(display_9138=True, expand_modes=True)
        reg = prepare.registry("0001", "98", **profile)
        self.assertEqual(reg.count(b'"DALNonStandardModesBCD'), 12)
        self.assertEqual(reg.count(b'"DALOPTION_MinResBCD"'), 2)
        self.assertEqual(prepare.driver_modes("98", (), **profile), prepare.MODES)
        for w, h in (*prepare.MODES, *prepare.GAME_MODES):
            for depth in (8, 16, 32):
                self.assertIn(fr"0001\MODES\{depth}\{w},{h}]".encode(), reg)
        swap = ["1280x854=1472x928"]
        self.assertIn((1472, 928), prepare.driver_modes("98", swap, **profile))
        self.assertNotIn(b"1280,854", prepare.registry("0001", "98", swap, **profile))
        with self.assertRaises(ValueError):
            prepare.registry("0001", "98", expand_modes=True)

    def test_expanded_9031(self):
        reg = prepare.registry("0002", "95", expand_modes=True)
        self.assertEqual(reg.count(b'"DALNonStandardModesBCD'), 12)
        self.assertEqual(reg.count(b'"DALRestrictedModesBCD1"'), 1)
        self.assertNotIn(b"MinResBCD", reg)
        self.assertEqual(prepare.driver_modes("95", (), expand_modes=True), prepare.MODES)
        for w, h in prepare.MODES:
            for depth in (8, 16, 32):
                self.assertIn(fr"0002\MODES\{depth}\{w},{h}]".encode(), reg)
        custom = prepare.registry("0002", "95", ["1600x1000=1720x720"], expand_modes=True)
        self.assertIn(b"1720,720", custom)
        self.assertNotIn(b"1600,1000", custom)

    def test_9031_partition(self):
        # Synthetic list capacities and offsets only.
        original = bytearray(0x40000)
        limits = (0x3E159, 0x3E18E, 0x3E267, 0x3E2A8)
        for pos in limits:
            struct.pack_into("<H", original, pos, 320)
        start = 0x3E500
        offsets = [-(0x2A0 + 2 * i) for i, n in enumerate((7, 10, 12, 8, 8)) for _ in range(n)]
        for i, off in enumerate(offsets):
            struct.pack_into("<h", original, start + 4 * i, off)
        with self.assertRaises(ValueError):
            stage.expand_9031(original)
        result = stage._partition_9031(bytes(original))
        self.assertEqual(len(result), len(original))
        for p, size in zip(limits, (256, 256, 384, 384)):
            self.assertEqual(struct.unpack_from("<H", result, p)[0], size)
            self.assertEqual(struct.unpack_from("<H", original, p)[0], 320)
        for i, off in enumerate(offsets):
            self.assertEqual(struct.unpack_from("<h", result, start + 4 * i)[0], off + 64)
        scaled = stage._partition_9031(bytes(original), scaled_modes=True)
        for p, size in zip(limits, (64, 64, 576, 576)):
            self.assertEqual(struct.unpack_from("<H", scaled, p)[0], size)
        for i, off in enumerate(offsets):
            self.assertEqual(struct.unpack_from("<h", scaled, start + 4 * i)[0], off + 256)
        extra = 0x3E700
        custom = [-(0x3E8 + 2 * i) for i, n in enumerate((3, 2, 3, 6, 8)) for _ in range(n)]
        for i, off in enumerate(custom):
            struct.pack_into("<h", original, extra + 4 * i, off)
        struct.pack_into("<H", original, 0x3E2F0, 320)
        combined = stage._partition_9031(bytes(original), combined_modes=True)
        self.assertEqual(len(combined), len(original))
        for pos, slots in zip((*limits, 0x3E2F0), (8, 8, 93, 93, 19)):
            self.assertEqual(struct.unpack_from("<H", combined, pos)[0], slots * 8)
        for i, off in enumerate(offsets):
            self.assertEqual(struct.unpack_from("<h", combined, start + 4 * i)[0], off + 256)
        for i, off in enumerate(custom):
            self.assertEqual(struct.unpack_from("<h", combined, extra + 4 * i)[0], off - 168)
        for pos in (0x3E2F0, extra):
            wrong = original.copy()
            wrong[pos] ^= 1
            with self.assertRaises(ValueError):
                stage._partition_9031(wrong, combined_modes=True)
        for pos in (*limits, start):
            wrong = original.copy()
            wrong[pos] ^= 1
            with self.assertRaises(ValueError):
                stage._partition_9031(wrong)
        with self.assertRaises(ValueError):
            stage._partition_9031(original[:start])

    def test_9138_partition(self):
        # Synthetic parameter block. No executable instructions or driver files.
        original = bytearray(0x60000)
        original[0x489A3] = original[0x489C2] = 40
        positions = (0x489BB, 0x5E147, 0x5E402)
        for pos in positions:
            struct.pack_into("<H", original, pos, 0x6D5E)
        with self.assertRaises(ValueError):
            stage.expand_9138(original)
        result = stage._partition_modes(bytes(original))
        self.assertEqual((result[0x489A3], result[0x489C2]), (32, 48))
        for pos in positions:
            offset = struct.unpack_from("<H", result, pos)[0]
            self.assertEqual(0x6EA6 - offset, 8 + 32 * 8)
            self.assertEqual(offset - (8 + 48 * 8), 0x6D5E - (8 + 40 * 8))
        self.assertEqual(len(result), len(original))
        self.assertEqual(sum(a != b for a, b in zip(result, original)), 5)
        scaled = stage._partition_modes(bytes(original), scaled_modes=True)
        self.assertEqual((scaled[0x489A3], scaled[0x489C2]), (8, 72))
        for pos in positions:
            offset = struct.unpack_from("<H", scaled, pos)[0]
            self.assertEqual(0x6EA6 - offset, 8 + 8 * 8)
            self.assertEqual(offset - (8 + 72 * 8), 0x6D5E - (8 + 40 * 8))
        for pos in (*positions, 0x489A3, 0x489C2):
            wrong = original.copy()
            wrong[pos] ^= 1
            with self.assertRaises(ValueError):
                stage._partition_modes(wrong)
        with self.assertRaises(ValueError):
            stage._partition_modes(result)

    def test_combined_9138(self):
        ne, last = 0x80, 0x338
        original = bytearray(0x100000)
        struct.pack_into("<I", original, 60, ne)
        original[ne:ne+2] = b"NE"
        for field, value in ((14, 80), (28, 80), (34, 0x40), (50, 9)):
            struct.pack_into("<H", original, ne + field, value)
        struct.pack_into("<4H", original, last, 0xED200 >> 9, 0xA3ED, 0xD61, 0xE102)
        original[0x489A3] = original[0x489C2] = 40
        positions = (0x489BB, 0x5E147, 0x5E402)
        for pos in positions:
            struct.pack_into("<H", original, pos, 0x6D5E)
        with self.assertRaisesRegex(ValueError, "driver layout"):
            stage.expand_9138(original, combined_modes=True)
        result = stage._combined_9138(original)
        self.assertEqual(len(result), len(original))
        self.assertEqual((result[0x489A3], result[0x489C2]), (40, 93))
        self.assertEqual(struct.unpack_from("<H", result, last+6)[0], 0xE104 + 8 + 93 * 8)
        self.assertEqual(result[0x5E406:], original[0x5E406:])
        for pos in positions:
            self.assertEqual(struct.unpack_from("<H", result, pos)[0], 0xE104)
        for pos in (60, ne, ne+14, ne+16, ne+18, ne+28, ne+34, ne+50,
                    last, last+6, 0x489C2, *positions):
            wrong = original.copy()
            wrong[pos] ^= 1
            with self.assertRaises(ValueError):
                stage._combined_9138(wrong)
        with self.assertRaises(ValueError):
            stage._combined_9138(original[:last])
        with self.assertRaises(ValueError):
            stage._combined_9138(result)

    def test_9138_files(self):
        self.assertEqual(stage.display_files("98", None, None), {})
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = b""
            for name in ("ati2cqag.dll", "ati2drag.drv", "ati2i9ag.dll", "ati2vxag.vxd",
                         "setup.inf", "atio9xxx.dll"):
                data = (b"DriverVer=4.14.01.9138\r\nPCI\\VEN_1002&DEV_5159"
                        if name == "setup.inf" else b"MZ" + name.encode())
                (root / name).write_bytes(data)
                if name != "atio9xxx.dll":
                    manifest += hashlib.sha256(data).hexdigest().encode() + b"  " + name.encode() + b"\n"
            digest = hashlib.sha256(manifest).hexdigest()
            files = stage.display_files("98", root, digest)
            self.assertEqual(len(files), 4)
            self.assertEqual(files[stage.DRIVER], b"MZati2i9ag.dll")
            self.assertNotIn("/WINDOWS/SYSTEM/ATIO9XXX.DLL", files)
            for args in (("95", root, digest), ("98", root, None), ("98", None, digest),
                         ("98", root, "wrong")):
                with self.assertRaises(ValueError):
                    stage.display_files(*args)
            path = root / "ati2drag.drv"
            path.rename(root / "moved")
            path.symlink_to(root / "moved")
            with self.assertRaises(ValueError):
                stage.display_files("98", root, digest)

    def test_display_specific_profiles(self):
        pairs = ["896x1440=1472x928", "1128x752=1720x720", "640x960=832x1280"]
        for win, (count, _) in prepare.PROFILES.items():
            modes = prepare.driver_modes(win, pairs)
            reg = prepare.registry("0001", win, pairs)
            data = prepare.add_modes(synthetic(win), win, modes)
            keys = {row[17:21] for row in prepare.TIMING.iter_unpack(
                data[7:7 + count * prepare.TIMING.size])}
            self.assertEqual(len(modes), len(prepare.desktop_modes(win)))
            for w, h in ((1472, 928), (1720, 720), (832, 1280)):
                self.assertIn((w, h, 0, 60), keys)
                self.assertIn(f"{w},{h}".encode(), reg)
            self.assertNotIn(b"896,1440", reg)
            self.assertIn(b"17,20,07,20,00,00,00,60", reg)

    def test_reject_mode_conflicts_and_bad_geometry(self):
        for pair in ("invalid", "896x1440=1366x768", "896x1440=640x480",
                     "1152x870=1720x720", "896x1440=2560x1440", "896x1440=1776x1776",
                     "1920x1080=1720x720", "896x1440=1200x1960", "896x1440=3840x2160"):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                prepare.desktop_modes("98", [pair])
        with self.assertRaises(ValueError):
            prepare.desktop_modes("95", ["896x1440=1720x720", "896x1440=1472x928"])
        with self.assertRaises(ValueError):
            prepare.desktop_modes("95", ["896x1440=1720x720", "1128x752=1720x720"])

    def test_boot_import(self):
        auto = b"@ECHO OFF\r\nSET EXAMPLE=1\r\n"
        reg = prepare.registry("0002", "95")
        files = stage.boot_files("95", auto, reg, False)
        self.assertEqual(files["/RBATI.REG"], reg)
        self.assertIn(b"IF EXIST", files["/AUTOEXEC.BAT"])
        self.assertTrue(files["/AUTOEXEC.BAT"].endswith(b"SET EXAMPLE=1\r\n"))
        with self.assertRaises(ValueError):
            stage.boot_files("98", auto, reg, False)
        with self.assertRaises(ValueError):
            stage.boot_files("95", auto, reg, True)
        self.assertIn("cg_forceModel 1", stage.quake3_args(True))
        self.assertNotIn("cg_forceModel", stage.quake3_args(False))
        self.assertIn("opengl32", stage.QUAKE3)
        self.assertNotIn("timedemo", stage.QUAKE3)

    def test_local_bot_match(self):
        files = stage.bot_match_files(b"::/Q3ADEMO/DEMOQ3/PAK0.PK3\r\n")
        self.assertLess(len(stage.BOT_ARGS), 128)
        self.assertIn("+set net_ip 127.0.0.1 +exec rb3bots.cfg", stage.BOT_ARGS)
        self.assertNotIn("rb3bots", stage.quake3_args(False))
        for contents in files.values():
            self.assertLess(len(contents), 2048)
            self.assertEqual(contents, b"\r\n".join(contents.splitlines()) + b"\r\n")
            self.assertNotIn(b"logfile", contents)
        match = files[stage.DEMO + "rb3bots.cfg"].decode().splitlines()
        self.assertEqual(match[-2:], ['set activeAction "exec rb3warm.cfg"', "map q3dm7"])
        for setting in ("cg_deferPlayers", "cg_forceModel", "timedemo", "bot_minplayers"):
            self.assertIn("set " + setting + " 0", match)
        warm = files[stage.DEMO + "rb3warm.cfg"].decode().splitlines()
        expected = ["writeconfig rb3prefs.cfg", "wait"]
        for name in ("grunt", "grunt/stripe", "major", "major/daemia", "visor", "sarge"):
            expected += ["set model " + name] + ["wait"] * 20
        self.assertEqual(warm, expected + ["exec rb3prefs.cfg"] + ["wait"] * 20
                         + ["set bot_minplayers 4"])

    def test_local_play_keeps_menu_and_saved_resolution(self):
        listing = b"::/Q3ADEMO/DEMOQ3/PAK0.PK3\r\n"
        files = stage.local_play_files(listing)
        self.assertFalse(files.keys() & stage.bot_match_files(listing).keys())
        self.assertEqual(set(files), {stage.DEMO + "rb3local.cfg", stage.DEMO + "rb3load.cfg"})
        self.assertNotIn("r_mode", stage.LOCAL_ARGS)
        self.assertLess(len(stage.LOCAL_ARGS), 128)
        self.assertIn("+set r_glDriver opengl32", stage.LOCAL_ARGS)
        self.assertIn("+set net_ip 127.0.0.1 +exec rb3local.cfg", stage.LOCAL_ARGS)
        self.assertNotIn("rb3local", stage.QUAKE3)
        arm = 'set activeAction "exec rb3load.cfg"'
        init = files[stage.DEMO + "rb3local.cfg"].decode().splitlines()
        self.assertEqual(init, ["set cg_forceModel 0", "set cg_deferPlayers 0",
                                "set com_maxfps 125", "set timedemo 0", arm])
        warm = files[stage.DEMO + "rb3load.cfg"].decode().splitlines()
        self.assertEqual(warm, stage.warm_settings() + [arm])
        self.assertLess(warm.index("exec rb3prefs.cfg"), warm.index(arm))
        for data in files.values():
            self.assertLess(len(data), 2048)
            self.assertEqual(data, b"\r\n".join(data.splitlines()) + b"\r\n")
            for command in (b"r_mode", b"addbot", b"bot_minplayers", b"map ", b"logfile"):
                self.assertNotIn(command, data)

    def test_local_play_install_preserves_the_other_shortcuts(self):
        listing = b"::/Q3ADEMO/DEMOQ3/PAK0.PK3\r\n"
        regular = stage.quake3_files(b"", single_model=True)
        self.assertEqual(len(regular), 1)
        bots = stage.quake3_files(listing, single_model=True, bot_match=True)
        both = stage.quake3_files(listing, single_model=True, bot_match=True, local_play=True)
        self.assertLess(regular.items(), bots.items())
        self.assertLess(bots.items(), both.items())
        self.assertEqual(len(both), 7)
        shortcut = stage.GAMES + "/Quake III Local Play (Radeon).lnk"
        self.assertNotIn(shortcut, bots)
        self.assertIn(stage.LOCAL_ARGS.encode("ascii"), both[shortcut])
        self.assertNotIn(b"cg_forceModel 1", both[shortcut])
        self.assertNotIn(b"r_mode", both[shortcut])

    @unittest.skipUnless(shutil.which("cc"), "host C compiler required")
    def test_menu_layout(self):
        sizes = prepare.STANDARD + prepare.MODES + prepare.SCALED_MODES + prepare.EXTRA_GRIDS
        self.assertEqual(len(sizes), 104)
        with tempfile.TemporaryDirectory() as tmp:
            check = Path(tmp) / "menu"
            subprocess.run(["cc", "-std=c99", "-Wall", "-Wextra", "-Werror",
                            Path(__file__).with_name("test_menu_gl.c"), "-o", check, "-lm"], check=True)
            result = subprocess.check_output([check], text=True,
                                             input="".join(f"{w} {h}\n" for w, h in sizes))
            # Cross the compact buffer limit and the 4:3 menu threshold independently.
            large = subprocess.check_output([check], text=True, input=(
                "2048 3840\n2049 2733\n2160 3840\n2160 1620\n3840 2160\n"
            ))
        self.assertEqual(result.strip(), "modes=104 draws=335 clears=23 rectangles=0")
        self.assertEqual(large.strip(), "modes=5 draws=18 clears=1 rectangles=2")

    @unittest.skipUnless(all(shutil.which("i686-w64-mingw32-" + tool)
                             for tool in ("gcc", "nm", "objdump")), "i686 MinGW required")
    def test_menu_driver_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll = Path(tmp) / stage.menu_gl.DLL
            dll.write_bytes(stage.menu_gl.build())
            info = subprocess.check_output(["i686-w64-mingw32-objdump", "-p", dll], text=True)
        self.assertEqual({line.split()[-1].lower() for line in info.splitlines() if "DLL Name:" in line},
                         {"gdi32.dll", "opengl32.dll", "kernel32.dll", "user32.dll"})
        self.assertRegex(info, r"MajorSubsystemVersion\s+4\b")
        exports = info.split("Export Address Table --")[-1]
        for name in stage.menu_gl.WRAPPED | stage.menu_gl.GDI | {"glBegin", "wglGetProcAddress"}:
            self.assertRegex(exports, rf"(?m)\s{name}$")
        with self.assertRaises(ValueError):
            stage.menu_gl.exports("00000000 T _glBegin@4")

    @patch("stage.menu_gl.build", return_value=b"test GL driver")
    def test_panel_and_fixed_local_play(self, build_gl):
        profile = dict(display_9138=True, expand_modes=False, scaled_modes=False, combined_modes=True)
        panels = ["2944x1856", "1440x2560", "3440x1440"]
        # Reserve both a non-panel game size and every available display scale.
        modes, pairs, size = stage.display_plan("98", profile, (), panels, "1472x960", None, True)
        self.assertEqual(size, (1472, 960))
        self.assertTrue({size, (1472, 928), (1440, 2560), (1720, 720)} <= set(modes))
        self.assertEqual(len(set(modes + prepare.STANDARD)), 104)
        self.assertEqual(stage.display_plan("98", profile, (), panels[::-1], "1472x960", None, True),
                         (modes, pairs, size))
        reg = prepare.registry("0001", "98", pairs, **profile)
        for pair in pairs:
            old, new = (v.replace("x", ",") for v in pair.split("="))
            self.assertNotIn(fr"\MODES\32\{old}]".encode(), reg)
            self.assertIn(fr"\MODES\32\{new}]".encode(), reg)
        win95 = dict(profile, display_9138=False)
        self.assertIn((1472, 928), stage.display_plan("95", win95, (), panels, None, None, False)[0])
        for w, h in prepare.STANDARD + prepare.MODES + prepare.SCALED_MODES + prepare.EXTRA_GRIDS:
            mode = f"{w}x{h}"
            _, _, direct = stage.display_plan("98", profile, (), (), mode, None, True)
            files = stage.quake3_files(b"pak0.pk3\n", local_play=True, size=direct)
            link = files[stage.GAMES + "/Quake III Local Play (Radeon).lnk"]
            self.assertIn(f"+set r_customwidth {w} +set r_customheight {h} ".encode(), link)
            self.assertIn(b"+set r_fullscreen 1 ", link)
            expected = stage.LOCAL_ARGS
            if 3 * w < 4 * h:
                expected = expected.replace("opengl32", "rbq3gl")
                self.assertEqual(files["/Q3ADEMO/RBQ3GL.DLL"], build_gl.return_value)
            else:
                self.assertNotIn("/Q3ADEMO/RBQ3GL.DLL", files)
            self.assertIn(b"+set r_mode -1 " + expected.encode(), link)
            self.assertNotIn(stage.DEMO + "rb3wide.cfg", files)
            self.assertNotIn(b"vid_restart", b"".join(files.values()))

    @patch("stage.menu_gl.build", return_value=b"test GL driver")
    def test_fit_menus_preserves_other_shortcuts_and_saved_size(self, build_gl):
        listing = b"pak0.pk3\n"
        opts = dict(local_play=True, bot_match=True)
        ordinary = stage.quake3_files(listing, **opts)
        build_gl.assert_not_called()
        fitted = stage.quake3_files(listing, fit_menus=True, **opts)
        build_gl.assert_called_once_with()
        self.assertEqual(fitted.pop("/Q3ADEMO/RBQ3GL.DLL"), build_gl.return_value)
        shortcut = stage.GAMES + "/Quake III Local Play (Radeon).lnk"
        self.assertIn(b"+set r_glDriver rbq3gl ", fitted[shortcut])
        self.assertNotIn(b"r_mode", fitted.pop(shortcut))
        ordinary.pop(shortcut)
        self.assertEqual(fitted, ordinary)
        for args in ({}, dict(local_play=True, wide=(2560, 1440))):
            with self.assertRaisesRegex(ValueError, "fit-menus"):
                stage.quake3_files(listing, fit_menus=True, **args)

    def test_bad_panel_or_local_size(self):
        profile = dict(display_9138=True, expand_modes=False, scaled_modes=False, combined_modes=True)
        for size in ("1472x928", "1080x1921", "1366x768", "1920x1080 +quit", "2560x1920",
                     "1600x2560", "2560x1600", "3840x2160", "320x240"):
            with self.assertRaises(ValueError):
                stage.display_plan("98", profile, (), (), size, None, False)
        with self.assertRaisesRegex(ValueError, "absent"):
            stage.display_plan("98", profile, ["720x720=1472x928"], (), "720x720", None, True)
        with self.assertRaisesRegex(ValueError, "Choose"):
            stage.display_plan("98", profile, (), (), "640x480", "2560x1600", True)
        with self.assertRaisesRegex(ValueError, "omit"):
            stage.display_plan("98", profile, ["720x720=1472x928"], ["1600x900"], None, None, False)
        with self.assertRaisesRegex(ValueError, "requires --local-play"):
            here = Path(__file__)
            stage.stage(here, "", "", here, "98", "0001", here.with_suffix(".img"),
                        quake3=True, local_size="1600x900")

    def test_wide_local_play(self):
        listing = b"pak0.pk3\n"
        wide = (2560, 1600)
        files = stage.quake3_files(listing, local_play=True, wide=wide)
        shortcut = files[stage.GAMES + "/Quake III Local Play (Radeon).lnk"]
        self.assertIn(b"+set r_mode 6 +exec rb3wide.cfg", shortcut)
        self.assertIn(stage.WIDE_ARGS.encode("ascii"), shortcut)
        script = files[stage.DEMO + "rb3wide.cfg"].splitlines()
        self.assertEqual(script, [b"exec rb3local.cfg"] + [b"wait"] * 20 +
                         [b"set r_customwidth 2560", b"set r_customheight 1600",
                          b"set r_customaspect 1", b"set r_mode -1", b"vid_restart"])
        self.assertLess(stage.local_play_files(listing).items(), files.items())
        with self.assertRaises(ValueError):
            stage.local_play_files(listing + b"RB3WIDE.CFG\n", wide)
        for size in [(2048, 1152), (2257, 1504), (2560, 1920)]:
            with self.assertRaises(ValueError):
                stage.local_play_files(listing, size)
        here = Path(__file__)
        with self.assertRaisesRegex(ValueError, "requires --local-play"):
            stage.stage(here, "", "", here, "98", "0001", here.with_suffix(".img"),
                        quake3=True, local_wide="2560x1600")
        with self.assertRaisesRegex(ValueError, "expanded 9138"):
            stage.stage(here, "", "", here, "98", "0001", here.with_suffix(".img"),
                        quake3=True, local_play=True, local_wide="2560x1600")

    def test_local_play_needs_new_files_and_quake3(self):
        for name in (b"rb3prefs.cfg", b"RB3LOCAL.CFG", b"Rb3Load.cfg"):
            with self.assertRaises(ValueError):
                stage.local_play_files(b"pak0.pk3\n::/demoq3/" + name + b"\n")
        with self.assertRaises(ValueError):
            stage.local_play_files(b"pak1.pk3\n")
        here = Path(__file__)
        with self.assertRaisesRegex(ValueError, "requires --quake3"):
            stage.stage(here, "", "", here, "98", "0001", here.with_suffix(".img"), local_play=True)

    def test_bot_match_requires_unused_paths(self):
        for name in (b"rb3prefs.cfg", b"RB3BOTS.CFG", b"Rb3Warm.cfg"):
            with self.assertRaises(ValueError):
                stage.bot_match_files(b"pak0.pk3\n::/demoq3/" + name + b"\n")
        with self.assertRaises(ValueError):
            stage.bot_match_files(b"pak1.pk3\n")
        here = Path(__file__)
        with self.assertRaisesRegex(ValueError, "requires --quake3"):
            stage.stage(here, "", "", here, "98", "0001", here.with_suffix(".img"), bot_match=True)


if __name__ == "__main__":
    unittest.main()
