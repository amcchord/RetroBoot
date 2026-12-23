"""Exercise the Windows power policy using a temporary DRM tree."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from retroboot import winpc_gpu as gpu


class RadeonGPU(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.marker = self.root / "saved"
        self.card = self.root / "class/drm/card0"
        self.dev = self.card / "device"
        self.ac = self.root / "class/power_supply/AC"
        self.dev.mkdir(parents=True)
        self.ac.mkdir(parents=True)
        self.node = self.card.parent / "renderD128"
        self.node.mkdir()
        (self.node / "device").symlink_to(self.dev)
        (self.dev / "driver").symlink_to("i915")
        (self.dev / "vendor").write_text("0x8086")
        (self.dev / "device").write_text("0x5917")
        (self.ac / "online").write_text("1")
        (self.ac / "type").write_text("Mains")
        self.low = self.card / "gt_min_freq_mhz"
        self.high = self.card / "gt_max_freq_mhz"
        self.low.write_text("300")
        self.high.write_text("1100")
        self.proc = SimpleNamespace(returncode=None)

    def test_only_radeon_device(self):
        rv = "ati-vga,id=rv,model=rv100,vgamem_mb=64"
        self.assertTrue(gpu.radeon(["-device", rv]))
        self.assertFalse(gpu.radeon(["-name", rv, "-device", "voodoo2,gl=on"]))
        self.assertFalse(gpu.radeon(["-device", "ati-vga,model=rv100,agp=on"]))

    async def test_power_transition_and_exit(self):
        samples = []

        async def poll(_):
            samples.append((int(self.low.read_text()), self.marker.exists()))
            if len(samples) == 3:
                self.proc.returncode = 0
            (self.ac / "online").write_text("0" if len(samples) == 1 else "1")

        with patch.object(gpu.asyncio, "sleep", poll):
            await gpu.during_guest(self.proc, self.root, self.marker)
        self.assertEqual(samples, [(gpu.PLAY, True), (300, False), (gpu.PLAY, True)])
        self.assertEqual(int(self.low.read_text()), 300)
        self.assertEqual(int(self.high.read_text()), 1100)
        self.assertFalse(self.marker.exists())

    async def test_cancellation_restores_policy(self):
        task = asyncio.create_task(gpu.during_guest(self.proc, self.root, self.marker))
        await asyncio.sleep(0)
        self.assertEqual(int(self.low.read_text()), gpu.PLAY)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(int(self.low.read_text()), 300)
        self.assertFalse(self.marker.exists())

    async def test_unsupported_or_owned_by_another_manager(self):
        async def stop(_):
            self.assertFalse(self.marker.exists())
            self.proc.returncode = 0

        with patch.object(gpu.asyncio, "sleep", stop):
            for path, value in ((self.low, "500"), (self.low, "950"), (self.high, "400"),
                                (self.dev / "device", "0x1234"), (self.dev / "vendor", "0x1002"),
                                (self.ac / "type", "Battery"), (self.ac / "online", "0"),
                                (self.ac / "online", None)):
                with self.subTest(path=path.name, value=value):
                    orig = path.read_text()
                    self.proc.returncode = None
                    if value is None:
                        path.unlink()
                    else:
                        path.write_text(value)
                    await gpu.during_guest(self.proc, self.root, self.marker)
                    self.assertEqual(self.low.read_text(), value if path == self.low else "300")
                    self.assertFalse(self.marker.exists())
                    path.write_text(orig)

    def test_forced_stop_restores_only_our_setting(self):
        self.low.write_text(str(gpu.PLAY))
        gpu.restore(self.root, self.marker)
        self.assertEqual(int(self.low.read_text()), gpu.PLAY)
        for current, expected in ((gpu.PLAY, 300), (700, 700)):
            self.low.write_text(str(current))
            self.marker.touch()
            gpu.restore(self.root, self.marker)
            self.assertEqual(int(self.low.read_text()), expected)
            self.assertFalse(self.marker.exists())
