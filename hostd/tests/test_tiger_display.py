"""Tiger display policy at the host, presenter and firmware boundaries."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from retroboot import display, schema
from retroboot.apply import ApplyEngine
from retroboot.hostd import Hostd


class TigerDisplay(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mac = SimpleNamespace(osx=True, guest_os="macosx-10.4", family="powermac-g5")
        self.values = schema.defaults()
        self.presenter = SimpleNamespace(display=None, try_request=AsyncMock())
        self.app = SimpleNamespace(
            settings=SimpleNamespace(applied=self.values), presenter=self.presenter,
            supervisor=SimpleNamespace(active_machine=lambda: self.mac),
            lifecycle=SimpleNamespace(event=Mock()), lidsleep=SimpleNamespace(on_display=AsyncMock()),
            rotation=SimpleNamespace(on_presenter_display=Mock(), sync=AsyncMock(), target=lambda: 0),
            _start_boot=Mock())
        self.app.apply_engine = ApplyEngine(self.app)

    def test_active_timing_not_grid_edid_or_mirror(self):
        for mode, expected in (
            ((1920, 1080), (1920, 1080)), ((1920, 1200), (1920, 1200)),
            ((2560, 1440), (1280, 720)), ((3840, 2160), (1920, 1080)),
            ((2560, 1600), (1280, 800)), ((1366, 768), (1360, 768)),
            ((1280, 1024), (1280, 1024)), ((1024, 768), (1024, 768)),
            ((800, 600), (800, 600)), ((800, 480), (640, 480)),
            ((0, 0), (1024, 768)),
        ):
            with self.subTest(mode=mode):
                self.presenter.display = dict(mode=[*mode, 60], scale=2, native_mode=[3840, 2160, 60],
                                              outputs=[dict(role="mirror", mode=[640, 480])])
                cfg = self.app.apply_engine.display_config()
                self.assertEqual(cfg["guest_size"], list(expected))
                self.assertEqual(cfg["pixel_scale"], "auto")
                self.assertTrue(cfg["osx_auto"])
                self.assertFalse(display.supports_extension(self.mac))

    async def test_headless_late_monitor_and_changed_primary(self):
        engine = self.app.apply_engine
        await engine.push_display()
        self.assertEqual(engine.pushed_display["guest_size"], [1024, 768])
        for w, h in ((1920, 1080), (1280, 800)):
            self.presenter.display = dict(device="virtual", mode=[w, h, 60], user_rotation=0)
            await Hostd._on_display(self.app, self.presenter.display)
            self.assertEqual(engine.pushed_display["guest_size"], [w, h])
            await Hostd._on_display(self.app, self.presenter.display)
        # A repeated display event must not reprogram a mode chosen in Displays.
        self.assertEqual(self.presenter.try_request.await_count, 3)
        self.assertEqual(self.values, schema.defaults())

    def test_explicit_and_earlier_guest_choices(self):
        self.presenter.display = dict(mode=[1920, 1080, 60])
        for profile in ("macosx-10.2", "macosx-10.3", "macosx-10.5"):
            self.mac.guest_os = profile
            self.assertEqual(self.app.apply_engine.display_config()["guest_size"], [1920, 1080])
        self.mac.osx = False
        self.assertIsNone(self.app.apply_engine.display_config()["guest_size"])
        self.mac.osx = True
        self.mac.guest_os = "macosx-10.4"
        self.values["display.pixel_scale"] = "2"
        self.assertIsNone(self.app.apply_engine.display_config()["guest_size"])
        self.assertNotIn("osx_auto", self.app.apply_engine.display_config())
        self.values["display.guest_size"] = "800x600"
        self.assertEqual(self.app.apply_engine.display_config()["guest_size"], [800, 600])

    def test_settings_do_not_promise_panel_grid_as_desktop(self):
        ctx = schema.ValidationContext(display_mode=(1920, 1080), machine_guest_os={"m": "macosx-10.4"},
                                       values={"machine.active": "m"})
        auto = schema.pixel_scale_choices(ctx)[0]
        self.assertIn("1920 × 1080", auto["label"])
        self.assertNotIn("960", auto["label"])
