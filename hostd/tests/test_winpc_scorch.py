"""Exercise game setup with synthetic data only."""
import hashlib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from retroboot import winpc_scorch as game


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

    def test_eligibility(self):
        machine = SimpleNamespace(meta={"source": {}}, guest_os="win98")
        src = machine.meta["source"]
        for name in ("win-98-base-v4", "win-95-deluxe-v5", "my-deluxe"):
            src.update(type="catalog", template_id=name)
            self.assertIsNone(game._profile(machine))
        for name in ("win-98-mega-deluxe-v5", "win-98-deluxe-v9"):
            src.update(type="catalog", catalog="internet", template_id=name)
            self.assertEqual(game._profile(machine), "98")
        src.update(type="upload")
        self.assertIsNone(game._profile(machine))
        src.update(type="usb", archive_sha256=next(k for k, v in game.ARCHIVES.items() if v == "98"))
        self.assertEqual(game._profile(machine), "98")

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
