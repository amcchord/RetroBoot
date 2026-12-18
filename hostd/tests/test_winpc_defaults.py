"""Exercise game setup with synthetic data only."""
import asyncio
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, call, patch

from retroboot import winpc_defaults as game


def digest(value):
    return hashlib.sha256(value).hexdigest()


class GameSetup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = "::/GAMES/SCORCH/"
        self.menu = game.MENU + "CLASSI~1/"
        self.pif = self.menu + "Scorched Earth.pif"
        self.keen = self.menu + "Commander Keen 4.pif"
        self.backup = self.folder + "RBORIG.PIF"
        self.cfg = self.folder + "SCORCH.CFG"
        self.files = {self.pif: b"factory", self.keen: bytes(967), self.folder + "SCORCH.EXE": b"game"}
        self.writes = 0
        self.fail = None
        for mock in [patch.object(game, "EXE", digest(b"game")),
                     patch.dict(game.SHORTCUTS, {"98": (digest(b"factory"), digest(bytes(967)))})]:
            mock.start()
            self.addCleanup(mock.stop)

    async def fat(self, tool, *args, data=None):
        if tool == "mtype":
            return self.files.get(args[0])
        self.assertEqual(args[:2], ("-D", "s"))
        old, new = args[2:]
        self.assertNotIn(new, self.files)
        if new == self.fail:
            self.fail = None
            raise OSError("disk full")
        self.writes += 1
        self.files[new] = self.files.pop(old) if tool == "mmove" else data

    def wallpaper(self):
        for key in ("AUTOEXEC", "PRESET", "PLUS98"):
            mock = patch.object(game, key, digest(key.encode()))
            mock.start()
            self.addCleanup(mock.stop)
        self.files.update({
            "::/AUTOEXEC.BAT": b"AUTOEXEC",
            "::/RBQA/PRE.REG": b"PRESET",
            game.BITMAP: b"PLUS98",
            "::/WINDOWS/WIN.INI": b"[Desktop]\r\nWallpaper=C:\\WINDOWS\\PLUS98~1.BMP\r\n"
                                   b"TileWallpaper=0\r\nWallpaperStyle=2\r\n",
            "::/WINDOWS/USER.DAT": b"WallpaperC:\\WINDOWS\\Plus98_Wallpaper.bmp\0"
                                    b"TileWallpaper0\0\nWallpaperStyle2",
        })

    async def test_fresh_wallpaper_keeps_other_imports_and_only_runs_once(self):
        self.wallpaper()
        await game._center_wallpaper(self.fat)
        self.assertEqual(self.files["::/RBQA/RBWALL.OLD"], b"PRESET")
        self.assertEqual(self.files.pop("::/RBQA/PRE.REG"), b"PRESET" + game.CENTER)
        # A later choice of Stretch must stick, even with factory art.
        self.writes = 0
        await game._center_wallpaper(self.fat)
        self.assertEqual(self.writes, 0)

    async def test_installed_wallpaper_and_customizations(self):
        self.wallpaper()
        for path in list(self.files):
            if path in (self.pif, self.keen) or path.startswith(self.folder):
                continue
            with self.subTest(custom=path):
                old = self.files[path]
                self.files[path] = b"user override"
                await game._center_wallpaper(self.fat)
                self.assertEqual(self.writes, 0)
                self.files[path] = old
        del self.files["::/RBQA/PRE.REG"]
        await game._center_wallpaper(self.fat)
        self.assertEqual(self.files.pop("::/RBQA/PRE.REG"), b"REGEDIT4\r\n" + game.CENTER)
        self.writes = 0
        await game._center_wallpaper(self.fat)
        self.assertEqual(self.writes, 0)

    async def test_wallpaper_restore_on_error_and_resume_after_interruption(self):
        self.wallpaper()
        self.fail = "::/RBQA/PRE.REG"
        with self.assertRaises(OSError):
            await game._center_wallpaper(self.fat)
        self.assertEqual(self.files["::/RBQA/PRE.REG"], b"PRESET")
        self.files["::/RBQA/RBWALL.OLD"] = self.files.pop("::/RBQA/PRE.REG")
        await game._center_wallpaper(self.fat)
        self.assertEqual(self.files["::/RBQA/PRE.REG"], b"PRESET" + game.CENTER)

    def test_eligibility(self):
        machine = SimpleNamespace(meta={"source": {}}, guest_os="win98")
        src = machine.meta["source"]
        for name in ("win-98-base-v4", "win-95-deluxe-v5", "my-deluxe"):
            src.update(type="catalog", template_id=name)
            self.assertIsNone(game.profile_for(machine))
        for name in ("win-98-mega-deluxe-v5", "win-98-deluxe-v9"):
            src.update(type="catalog", catalog="internet", template_id=name)
            self.assertEqual(game.profile_for(machine), "98")
        src.update(type="upload")
        self.assertIsNone(game.profile_for(machine))
        src.update(type="usb", archive_sha256=next(k for k, v in game.ARCHIVES.items() if v == "98"))
        self.assertEqual(game.profile_for(machine), "98")

    async def test_first_start_and_restart(self):
        await game._apply("98", self.fat)
        self.assertEqual(self.files[self.backup], b"factory")
        self.assertIn(b"GRAPHICS_MODE=320x240\r\nPOINTER=mouse\r\n", self.files[self.cfg])
        self.assertNotIn(b"VBMOUSE", self.files[self.folder + "RBSTART.BAT"])
        data = self.files[self.pif]
        self.assertEqual(len(data), 967)
        self.assertEqual(sum(data[1:369]) % 256, 0)
        self.assertTrue(data[432] & 4)
        self.assertTrue(data[99] & 0x10)
        self.assertTrue(data[36:].startswith(b"C:\\GAMES\\SCORCH\\RBSTART.BAT\0"))
        self.writes = 0
        await game._apply("98", self.fat)
        self.assertEqual(self.writes, 0)

    async def test_95_only_uses_known_dos_mouse(self):
        menu = game.MENU + "Scorched Earth.pif"
        self.files[menu] = self.files.pop(self.pif)
        self.files[game.MENU + "Commander Keen 4.pif"] = self.files.pop(self.keen)
        with patch.dict(game.SHORTCUTS, {"95": game.SHORTCUTS["98"]}), patch.object(
                game, "VBMOUSE", digest(b"driver")):
            await game._apply("95", self.fat)
            self.assertEqual(self.files[menu], b"factory")
            self.files["::/DRIVERS/VBMOUSE/VBMOUSE.EXE"] = b"driver"
            await game._apply("95", self.fat)
            self.assertTrue(self.files[menu][431] & 0x80)
            self.assertIn(b"VBMOUSE.EXE", self.files[self.folder + "RBSTART.BAT"])

    async def test_never_overwrite_personal_files(self):
        self.files.update({self.pif: b"custom", self.cfg: b"", self.folder + "TEST.SAV": b"saved"})
        await game._apply("98", self.fat)
        self.assertEqual(self.writes, 0)

    async def test_skip_unknown_binary(self):
        self.files[self.folder + "SCORCH.EXE"] = b"different"
        await game._apply("98", self.fat)
        self.assertEqual(self.writes, 0)

    async def test_rollback_and_interrupted_move(self):
        self.fail = self.pif
        with self.assertRaises(OSError):
            await game._apply("98", self.fat)
        self.assertEqual(self.files[self.pif], b"factory")
        self.files[self.backup] = self.files.pop(self.pif)
        await game._apply("98", self.fat)
        self.assertEqual(self.files[self.backup], b"factory")
        self.assertIn(b"RBSTART.BAT", self.files[self.pif])
        del self.files[self.pif]
        self.writes = 0
        await game._apply("98", self.fat)
        self.assertEqual(self.writes, 0)

    async def test_311_only_adds_missing_config(self):
        path = "::/GAMES/DOS/SCORCH/"
        self.files[path + "SCORCH.EXE"] = b"game"
        await game._apply("311", self.fat)
        self.assertEqual(self.writes, 1)
        self.files[path + "SCORCH.CFG"] = b"saved preferences"
        await game._apply("311", self.fat)
        self.assertEqual(self.writes, 1)


class GameMouse(unittest.IsolatedAsyncioTestCase):
    async def test_button_selection_for_game_only(self):
        tablet = dict(name="QEMU HID Tablet", index=14, current=True)
        ps2 = dict(name="QEMU PS/2 Mouse", index=8, current=False)
        q = SimpleNamespace(closed=asyncio.Event(), execute=AsyncMock(return_value=[tablet, ps2]),
                            hmp=AsyncMock())
        self.assertIn(b"ECHO RBSCORCH1>COM1\r\nSCORCH.EXE\r\nECHO RBSCORCH0>COM1", game._launcher("98"))
        self.assertNotIn(b"COM1", game._launcher("95"))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "serial"
            path.write_bytes(b"RBSCORCH1;reset\r\nRBSCORCH1\r")
            steps = iter([b"\n", b"", b"RBSCORCH0\r\n", None])

            async def advance(_):
                data = next(steps)
                if data is None:
                    q.closed.set()
                else:
                    with path.open("ab") as f:
                        f.write(data)
                    if data == b"":
                        tablet["current"], ps2["current"] = False, True

            with patch.object(game.asyncio, "sleep", advance):
                await game.watch_buttons(q, path)
        self.assertEqual(q.hmp.await_args_list, [call("mouse_set 8"), call("mouse_set 14")])
        self.assertEqual(q.execute.await_count, 2)

    async def test_leave_unrelated_pointer_alone(self):
        q = SimpleNamespace(execute=AsyncMock(return_value=[
            dict(name="External mouse", index=14, current=True),
            dict(name="QEMU PS/2 Mouse", index=8, current=False)]), hmp=AsyncMock())
        await game._route_buttons(q, True)
        q.hmp.assert_not_awaited()
