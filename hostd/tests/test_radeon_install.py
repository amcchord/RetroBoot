"""Exercise new Radeon disk preparation without guest files."""
import hashlib
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from retroboot import display, guestprep, radeon_install as ri, radeon_modes as rm


def synthetic(windows):
    count, flags = rm.PROFILES[windows]
    offset = ri.PROFILES[windows][2]
    # Use synthetic driver data with the same table lengths, list sizes and
    # reference counts. No Windows files are required for the checks.
    buf = bytearray(offset)
    if windows == "95":
        for pos, n in ((0x3E267, 93), (0x3E2A8, 93), (0x3E2F0, 19)):
            struct.pack_into("<H", buf, pos, n * 8)
        for i, (w, h, hz) in enumerate(((720, 480, 90), (720, 480, 100), (720, 576, 59),
                                         (720, 576, 60), (720, 576, 75),
                                         (720, 576, 100), (800, 480, 60), (800, 600, 47),
                                         (800, 600, 56))):
            pos = offset + (i - 9) * rm.TIMING.size
            buf[pos:pos + rm.TIMING.size] = rm.timing(w, h, flags)
            struct.pack_into("<I", buf, pos + rm.KEY_OFFSET + 12, hz)
        ptr = 0x3E500
        for index, n in enumerate((3, 2, 3, 6, 8)):
            for _ in range(n):
                struct.pack_into("<h", buf, ptr, -0x3E8 - 21 * 8 - 2 * index)
                ptr += 4
    else:
        buf[0x489C2] = 93
        struct.pack_into("<H", buf, 0x80 + 0x40 + 79 * 8 + 6, 0xE104 + 8 + 93 * 8)

    stock = sorted(ri.STOCK + rm.STANDARD)
    rows = []
    for index, (w, h) in enumerate(stock):
        row = rm.timing(w, h, flags)
        rows.append(row)
        if index < count - len(stock):
            copy = bytearray(row)
            struct.pack_into("<I", copy, rm.KEY_OFFSET + 12, 85 if index < (5 if windows == "95" else 9) else 75)
            rows.append(bytes(copy))
    assert len(rows) == count
    return bytes(buf) + b"".join(rows) + b"suffix"


class PanelInstallTests(unittest.TestCase):
    def test_desktop_targets(self):
        self.assertEqual(len(set(ri.STOCK + rm.STANDARD)), 104)
        self.assertEqual(len(ri.DAL), 93)
        self.assertEqual(ri.panel_timings(1920, 1080), ())
        self.assertEqual(ri.panel_timings(3696, 2310), ((920, 577), (1848, 1155),
                                                      (1232, 770), (768, 1232), (1152, 1848),
                                                      (1155, 1848), (770, 1232)))
        for w, h in [(2944, 1856), (3440, 1440), (2256, 1504), (3000, 2000), (640, 480),
                     (1366, 768), (3072, 1920), (3840, 2160), (7680, 4320), (3200, 2600),
                     (2160, 2160), (1080, 2400), (5120, 2880), (3200, 1800),
                     (3648, 2720), (2624, 2560), (3712, 2784), (5120, 2160)]:
            for panel in ((w, h), (h, w)):
                extra = ri.panel_timings(*panel)
                self.assertLessEqual(len(extra), ri.SPARE)
                self.assertEqual(len(extra), len(set(extra)))
                self.assertFalse(set(extra).intersection(ri.STOCK + rm.STANDARD))
                for mode in extra:
                    rm.timing(*mode, 4, panel=True)
                for scale in ("auto", *display.PIXEL_SCALES):
                    size = display.guest_geometry({"mode": panel}, "auto", scale, "winpc")
                    self.assertIn(size, ri.STOCK + rm.STANDARD + extra, (panel, scale))
        for invalid in ((0, 1000), (None, 1080), ("1920", 1080), (True, 500), (800, 1000000)):
            self.assertEqual(ri.panel_timings(*invalid), ())

    @patch("retroboot.radeon_install.platform.machine", return_value="x86_64")
    def test_verified_import_only(self, arch):
        app = SimpleNamespace(presenter=SimpleNamespace(display={"mode": [2944, 1856, 60]}))
        for template, digest in ri.ARCHIVES.items():
            source = dict(type="catalog", template_id=template, archive_sha256=digest)
            for valid in (source, dict(type="usb", archive_sha256=digest)):
                with patch.object(ri, "_install") as apply:
                    result = guestprep.catalog_disk_defaults(app, valid)(Path("disk.img"))
                    self.assertEqual(result, rm.PreparedPanel(ri.panel_timings(2944, 1856),
                                                             large_gl=True))
                    apply.assert_called_once_with(Path("disk.img"), "rbguest", template[4:6],
                                                  ri.panel_timings(2944, 1856))
            for change in ({"archive_sha256": None}, {"archive_sha256": "0" * 64},
                           {"template_id": "win-98-base-v4"}, {"type": "upload"},
                           {"type": "usb", "archive_sha256": None}):
                self.assertIsNone(guestprep.catalog_disk_defaults(app, {**source, **change}))
        arch.return_value = "aarch64"
        self.assertIsNone(guestprep.catalog_disk_defaults(app, source))
        arch.return_value = "x86_64"
        for screen in (None, {}, {"mode": []}, {"mode": (1920, 1080)}):
            app.presenter.display = screen
            self.assertIsNone(guestprep.catalog_disk_defaults(app, source))

    def test_extended_panel_clock_and_geometry(self):
        for size in ((3840, 2160), (2160, 3840), (3440, 1440), (3200, 1800),
                     (2880, 1080), (2048, 2048), (1920, 1920), (1080, 3440)):
            extra = ri.panel_timings(*size)
            self.assertIn(size, extra)
            record = rm.TIMING.unpack(rm.timing(*size, 4, panel=True))
            self.assertEqual(record[17:21], (*size, 0, 60))
            self.assertEqual((record[1], record[5]), size)
            self.assertEqual(record[8], min(26088, (record[0] * record[4] * 60 + 5000) // 10000))
            with self.assertRaises(ValueError):
                rm.timing(*size, 4)
            mode = {"mode": size}
            self.assertEqual(display.guest_geometry(mode, "auto", "1", "winpc", panel_modes=extra), size)
            self.assertNotEqual(display.guest_geometry(mode, "auto", "1", "winpc"), size)
            self.assertIsNone(display.unavailable_reason(*size, 1, "winpc", panel_modes=extra))
        for size in ((639, 768), (3848, 2160), (2160, 3841), (2168, 2168), (640, 479)):
            with self.assertRaises(ValueError):
                rm.timing(*size, 4, panel=True)
        for size in ri.STOCK:
            self.assertEqual(rm.timing(*size, 4), rm.timing(*size, 4, panel=True))

    def test_partial_characters(self):
        for remainder in range(1, 8):
            width = 1360 + remainder
            extra = ri.panel_timings(width, 768)
            self.assertIn((width, 768), extra)
            record = rm.TIMING.unpack(rm.timing(width, 768, 4, panel=True))
            self.assertEqual(record[1], width)
            self.assertEqual(record[0] // 8 - 1360 // 8, 18 + remainder)
            self.assertEqual(record[4], 805)
            self.assertEqual(record[17:21], (width, 768, 0, 60))
            with self.assertRaises(ValueError):
                rm.timing(width, 768, 4)
            self.assertEqual(display.guest_geometry({"mode": (width, 768)}, "auto", "auto", "winpc",
                                                    panel_modes=extra), (width, 768))
            self.assertEqual(display.guest_geometry({"mode": (width, 768)}, "auto", "1", "winpc"),
                             (1360, 768))
        extra = ri.panel_timings(2732, 1536)
        self.assertIn((1366, 768), extra)
        self.assertEqual(display.guest_geometry({"mode": (2732, 1536)}, "auto", "2", "winpc",
                                                panel_modes=extra), (1366, 768))
        self.assertEqual(display.pixel_scale_choices(2732, 1536, "winpc", panel_modes=extra)[1]["size"],
                         [1366, 768])

    def test_rotated_full_size_and_secondary_scales(self):
        for panel in ((3024, 1964), (3839, 2159)):
            sizes = ri.panel_timings(*panel)
            self.assertIn(panel[::-1], sizes)
            if panel == (3024, 1964):
                self.assertEqual(len(sizes), 7)
                self.assertEqual(sizes[-1], (982, 1512))
                self.assertEqual(display.guest_geometry({"mode": panel[::-1]}, "auto", "2", "winpc",
                                                         panel_modes=sizes), sizes[-1])
            for output in (panel, panel[::-1]):
                self.assertEqual(display.guest_geometry({"mode": output}, "auto", "1", "winpc",
                                                         panel_modes=sizes), output)

    def test_recover_superseded_automatic_size(self):
        sizes = ri.panel_timings(3828, 2148)
        self.assertNotIn((1272, 716), sizes)
        self.assertIn((716, 1276), sizes)
        self.assertIn((2148, 3828), sizes)
        for scale, target in zip(("auto", *display.PIXEL_SCALES),
                                 ((1276, 716), (3828, 2148), (1914, 1074), (1276, 716), (957, 537))):
            self.assertIn(target, sizes)
            self.assertEqual(display.guest_geometry({"mode": (3828, 2148)}, "auto", scale, "winpc",
                                                     panel_modes=sizes), target)

    def test_recover_superseded_fallback_size(self):
        sizes = ri.panel_timings(1926, 1497)
        self.assertEqual(sizes, ((960, 748), (1926, 1497), (642, 499), (744, 963), (1497, 1926)))
        for panel, scale, expected in (((1926, 1497), "4", (642, 499)),
                                       ((1497, 1926), "auto", (744, 963)),
                                       ((1497, 1926), "1", (1497, 1926))):
            self.assertEqual(display.guest_geometry({"mode": panel}, "auto", scale, "winpc",
                                                     panel_modes=sizes), expected)

    def test_secondary_scales_after_rotation(self):
        available = set(ri.STOCK + rm.STANDARD)
        for panel in ((3024, 1964), (1920, 2727), (3828, 2148), (3444, 2064)):
            sizes = ri.panel_timings(*panel)
            self.assertEqual(len(sizes), 7)
            for output in (panel, panel[::-1]):
                for scale in ("auto", *display.PIXEL_SCALES):
                    target = display.guest_geometry({"mode": output}, "auto", scale, "winpc",
                                                    panel_modes=sizes)
                    self.assertIn(target, available.union(sizes), (output, scale))

    def test_scaled_modes_above_native_range(self):
        # Automatic can use a fifth or sixth scale on these panels.
        # The two orientations can each need four distinct new modes.
        available = set(ri.STOCK + rm.STANDARD)
        for panel in ((6016, 3384), (4096, 2732), (2556, 4092), (2562, 2733),
                      (4032, 3024), (4096, 2880), (5120, 3414), (7680, 4320)):
            for connected in (panel, panel[::-1]):
                sizes = ri.panel_timings(*connected)
                for w, h in (panel, panel[::-1]):
                    for s in ("auto", *display.PIXEL_SCALES):
                        target = display.guest_geometry({"mode": (w, h)}, "auto", s, "winpc",
                                                        panel_modes=sizes)
                        self.assertIn(target, available.union(sizes), (connected, w, h, s))
                        if (s != "auto" and w % s == h % s == 0 and rm.panel_size(w // s, h // s)):
                            self.assertEqual(target, (w // s, h // s))
        self.assertEqual(ri.panel_timings(6016, 3384)[7], (846, 1504))

    def test_windows_95_extra_refresh_guard(self):
        _, _, table, adapter, pending = ri.PROFILES["95"]
        extra = ri.panel_timings(6016, 3384)
        for slots in (6, 7, 8):
            with self.subTest(slots=slots):
                data = bytearray(synthetic("95"))
                data[table - (slots + 1) * rm.TIMING.size + rm.KEY_OFFSET] ^= 1
                broken = bytes(data)
                fake = (hashlib.sha256(broken).hexdigest(), hashlib.sha256(b"startup").hexdigest(),
                        table, adapter, pending)
                with patch.dict(ri.PROFILES, {"95": fake}):
                    ri.prepare_files("95", broken, b"startup", extra[:slots - 1])
                    with self.assertRaisesRegex(ValueError, "refresh timings"):
                        ri.prepare_files("95", broken, b"startup", extra[:slots])

    def test_driver_and_registry_agree(self):
        for win in ("95", "98"):
            driver = synthetic(win)
            _, _, table, adapter, pending = ri.PROFILES[win]
            fake = (hashlib.sha256(driver).hexdigest(), hashlib.sha256(b"startup").hexdigest(),
                    table, adapter, pending)
            with patch.dict(ri.PROFILES, {win: fake}):
                for slots in range(1, ri.SPARE + 1):
                    extra = ri.panel_timings(6016, 3384)[:slots]
                    self.assertEqual(len(extra), slots)
                    updated, reg = ri.prepare_files(win, driver, b"startup", extra)
                    self.assertEqual(len(driver), len(updated))
                    self.assertTrue(updated.endswith(b"suffix"))
                    count, flags = rm.PROFILES[win]

                    preceding = slots + 1 if win == "95" and slots >= 6 else 0

                    def keys(buf):
                        return [rm.KEY.unpack_from(buf, table + rm.KEY_OFFSET + i * rm.TIMING.size)
                                for i in range(-preceding, count)]

                    new = keys(updated)
                    if preceding:
                        self.assertNotIn((720, 576, 0, 100), new)
                        if slots >= 7:
                            self.assertNotIn((720, 480, 0, 100), new)
                        if slots == 8:
                            self.assertNotIn((720, 480, 0, 90), new)
                        self.assertEqual({key[:2] for key in new}, {k[:2] for k in keys(driver)} | set(extra))
                    else:
                        self.assertEqual(new, sorted(new))
                        self.assertEqual(updated[table - 7 * rm.TIMING.size:table],
                                         driver[table - 7 * rm.TIMING.size:table])
                    self.assertTrue(all(k in new for k in keys(driver) if k[3] <= 75))
                    for w, h in extra:
                        self.assertIn(rm.timing(w, h, flags, panel=True), updated)
                        for depth in (8, 16, 32):
                            self.assertIn(fr"\MODES\{depth}\{w},{h}]".encode(), reg)
                    lists = [line.split(b"=hex:")[1] for line in reg.splitlines()
                             if line.startswith(b'"DALNonStandardModesBCD9"')]
                    self.assertEqual(len(lists), 2)
                    for block in lists:
                        payload = bytes.fromhex(block.replace(b",", b"").decode())
                        self.assertEqual(payload, b"".join(bytes.fromhex(f"{w:04d}{h:04d}00000060")
                                                           for w, h in ri.DAL[-5:] + extra))
                    if win == "95":
                        self.assertEqual(struct.unpack_from("<H", updated, 0x3E267)[0], (93 + slots) * 8)
                        self.assertEqual(struct.unpack_from("<H", updated, 0x3E2F0)[0], (19 - slots) * 8)
                    else:
                        self.assertEqual(updated[0x489C2], 93 + slots)
                native, reg = ri.prepare_files(win, driver, b"startup", ((1366, 768),))
                self.assertIn(rm.timing(1366, 768, flags, panel=True), native)
                self.assertIn(b"13,66,07,68,00,00,00,60", reg)
                for bad in ((), extra + extra, ((1024, 768),), ((1366, 479),)):
                    with self.assertRaises(ValueError):
                        ri.prepare_files(win, driver, b"startup", bad)
                with self.assertRaises(ValueError):
                    ri.prepare_files(win, driver, b"modified", extra)
                with self.assertRaises(ValueError):
                    ri.prepare_files(win, driver[:-1], b"startup", extra)

    def test_large_opengl_files(self):
        extra = ((3840, 2160), (2160, 3840))
        for mode in extra:
            self.assertTrue(rm.large_gl_mode((mode,)))
        for panel in ((2731, 1537), (1537, 2731)):
            self.assertTrue(rm.large_gl_mode(ri.panel_timings(*panel)))
        for mode in ((2560, 1600), (2160, 2160), (2731, 479), (3848, 2160), ("3440", 1440)):
            self.assertFalse(rm.large_gl_mode((mode,)))
        for windows, offset in (("95", 0x16094D), ("98", 0xDBB4B)):
            with self.subTest(windows=windows):
                self.check_large_opengl(windows, offset, extra)

    def check_large_opengl(self, windows, offset, extra):
        self.assertEqual(ri.OPENGL_PROFILES[windows][0], offset)
        original = bytes(offset) + struct.pack("<II", 2560, 2048)
        expected = bytes(offset) + struct.pack("<II", 3840, 2048)
        files = {ri.DRIVER: b"original", "::/AUTOEXEC.BAT": b"startup",
                 "::/WINDOWS/WIN.INI": b"Wallpaper=(None)", ri.OPENGL: original}

        def fat(tool, *args, data=None):
            if tool == "mtype":
                return files[args[0]]
            files[args[-1]] = data

        with patch.object(ri, "prepare_files", return_value=(b"driver", b"settings")):
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                ri._write_files(fat, windows, extra)
            self.assertEqual(files[ri.DRIVER], b"original")
            self.assertNotIn(ri.PROFILES[windows][-1], files)
            with patch.dict(ri.OPENGL_PROFILES, {windows: (offset, hashlib.sha256(original).hexdigest())}):
                ri._write_files(fat, windows, extra)
                self.assertEqual(files[ri.OPENGL], expected)
                files[ri.OPENGL] = original

                def ignore_icd(tool, *args, data=None):
                    if tool != "mcopy" or args[-1] != ri.OPENGL:
                        return fat(tool, *args, data=data)

                with self.assertRaisesRegex(ValueError, "verify Windows OpenGL"):
                    ri._write_files(ignore_icd, windows, extra)
            with patch.dict(ri.OPENGL_PROFILES, {windows: (offset, hashlib.sha256(expected).hexdigest())}):
                with self.assertRaisesRegex(ValueError, "Unexpected"):
                    ri._large_opengl(windows, expected)
            del files[ri.OPENGL]
            ri._write_files(fat, windows, ((2160, 2160),))
            ri._write_files(fat, windows, ((2560, 1600),))

    def test_readback_and_pending_import(self):
        pending = ri.PROFILES["98"][-1]
        files = {ri.DRIVER: b"original", "::/AUTOEXEC.BAT": b"startup", pending: b"user changes",
                 "::/WINDOWS/WIN.INI": b"Wallpaper=(None)"}

        def fat(tool, *args, data=None):
            if tool == "mtype":
                return files[args[0]]
            if args[0] == "-Ds":
                files.setdefault(args[-1], data)
            else:
                files[args[-1]] = data

        with patch.object(ri, "prepare_files", return_value=(b"driver", b"settings")):
            with self.assertRaises(ValueError):
                ri._write_files(fat, "98", ())
            self.assertEqual(files[ri.DRIVER], b"original")
            self.assertEqual(files.pop(pending), b"user changes")
            ri._write_files(fat, "98", ())
            self.assertEqual(files[ri.DRIVER], b"driver")
            self.assertEqual(files.pop(pending), b"settings")

            from retroboot import winpc_defaults as defaults
            files["::/WINDOWS/WIN.INI"] = (b"Wallpaper=C:\\WINDOWS\\PLUS98~1.BMP\r\n"
                                          b"TileWallpaper=0\r\nWallpaperStyle=2\r\n")
            files[defaults.BITMAP] = b"bitmap"
            with self.assertRaisesRegex(ValueError, "bitmap"):
                ri._write_files(fat, "98", ())
            self.assertNotIn(pending, files)
            with patch.object(defaults, "PLUS98", hashlib.sha256(b"bitmap").hexdigest()):
                ri._write_files(fat, "98", ())
            self.assertEqual(files[pending], b"settings" + defaults.CENTER)
            self.assertEqual(files[defaults.BITMAP], b"bitmap")

    def test_skip_linked_disk(self):
        with tempfile.TemporaryDirectory() as temp:
            disk = Path(temp) / "disk.img"
            with disk.open("wb") as output:
                output.truncate(2 * 1048576)
            (disk.parent / "second.img").hardlink_to(disk)
            with patch.object(guestprep, "_fat_partition_range", return_value=(1048576, 1048576)), \
                    patch.object(ri, "_write_files") as write:
                with self.assertRaises(ValueError):
                    ri._install(disk, "rbguest", "95", ((1472, 928),))
                write.assert_not_called()


class InstallerTests(unittest.IsolatedAsyncioTestCase):
    @patch("retroboot.radeon_install.platform.machine", return_value="x86_64")
    async def test_usb_verifies_archive_before_selecting_modes(self, _arch):
        from retroboot.panel import installer

        app = SimpleNamespace(presenter=SimpleNamespace(display={"mode": [2944, 1856, 60]}))
        state = SimpleNamespace(target={"mode": "install"}, results={"pc": {}})
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "Windows.tar.gz"
            archive.write_bytes(b"test archive")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            choice = SimpleNamespace(kind="archive", path=archive, origin="usb:RBUSB",
                                     name="Windows", sha256=digest)
            plan = {"choice": choice, "key": "pc", "id": "pc"}

            async def install():
                await installer.install_remote(app, state, plan, Path(temp), lambda *_: None)

            with patch.dict(ri.ARCHIVES, {"win-95-base-v5": digest}), \
                    patch.object(installer, "install_machine") as extract, \
                    patch.object(ri, "_install") as apply:
                await install()
                extract.await_args.kwargs["prepare_disk"](Path("disk.img"))
                apply.assert_called_once_with(Path("disk.img"), "rbguest", "95",
                                              ri.panel_timings(2944, 1856))
                extract.reset_mock()
                archive.write_bytes(b"changed")
                with self.assertRaises(installer.ImportError_):
                    await install()
                extract.assert_not_awaited()
                choice.sha256 = None
                await install()
                self.assertIsNone(extract.await_args.kwargs["prepare_disk"])
