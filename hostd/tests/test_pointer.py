"""Tests for hostd pointer routing, tap_to_click apply/schema, and trackpad initramfs modules."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from retroboot import pointer, schema  # noqa: E402
from retroboot.apply import ApplyEngine  # noqa: E402
from retroboot.hostd import Hostd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class PointerRoutingTests(unittest.TestCase):
    def test_scene_input_flags_across_mac_families(self):
        # OS X 10.2: relative mouse only, wheel supported, no ctrl_right_click
        m102 = SimpleNamespace(osx=True, g5=False, guest_os="macosx-10.2", meta={"os_version": "10.2.8"})
        self.assertEqual(pointer.scene_input_flags(m102),
                         {"absolute_pointer": False, "scroll_supported": True, "ctrl_right_click": False})

        # OS X 10.3 / 10.4 (G4 & G5): absolute usb-tablet + scroll + native right-click
        m104 = SimpleNamespace(osx=True, g5=False, guest_os="macosx-10.4", meta={"os_version": "10.4.11"})
        mg5 = SimpleNamespace(osx=True, g5=True, guest_os="macosx-10.4", meta={"os_version": "10.4.11"})
        self.assertEqual(pointer.scene_input_flags(m104),
                         {"absolute_pointer": True, "scroll_supported": True, "ctrl_right_click": False})
        self.assertEqual(pointer.scene_input_flags(mg5),
                         {"absolute_pointer": True, "scroll_supported": True, "ctrl_right_click": False})

        # New World PowerMac OS 9.2.2: absolute tablet + scroll when usb_mouse active, dropped when absent
        os9 = SimpleNamespace(osx=False, family="powermac", guest_os="macos-9.2.2", meta={"os_version": "9.2.2"})
        self.assertEqual(pointer.scene_input_flags(os9, usb_mouse=True),
                         {"absolute_pointer": True, "scroll_supported": True, "ctrl_right_click": False})
        self.assertEqual(pointer.scene_input_flags(os9, usb_mouse=False),
                         {"absolute_pointer": True, "scroll_supported": False, "ctrl_right_click": False})

        # Old World PowerMac 8.6 vs 7.5.5: relative ADB mouse, no scroll, Control-click only on 8+
        ow86 = SimpleNamespace(osx=False, oldworld=True, family="oldworld", guest_os="classic",
                               meta={"os_version": "8.6"})
        ow75 = SimpleNamespace(osx=False, oldworld=True, family="oldworld", guest_os="classic",
                               meta={"os_version": "7.5.5"})
        self.assertEqual(pointer.scene_input_flags(ow86),
                         {"absolute_pointer": False, "scroll_supported": False, "ctrl_right_click": True})
        self.assertEqual(pointer.scene_input_flags(ow75),
                         {"absolute_pointer": False, "scroll_supported": False, "ctrl_right_click": False})

        # Compact 68k System 6/7: relative mouse, no scroll, pure single-button
        c68k = SimpleNamespace(osx=False, compact68k=True, family="compact68k", guest_os="classic",
                               meta={"os_version": "6.0.8"})
        self.assertEqual(pointer.scene_input_flags(c68k),
                         {"absolute_pointer": False, "scroll_supported": False, "ctrl_right_click": False})

        # Pippin: relative AppleJack mouse, no scroll, no ctrl_right_click
        pip = SimpleNamespace(osx=False, pippin=True, family="pippin", guest_os="classic", meta={})
        self.assertEqual(pointer.scene_input_flags(pip),
                         {"absolute_pointer": False, "scroll_supported": False, "ctrl_right_click": False})

        # Quadra 800 running 8.1 vs 7.5.5: absolute QFB tablet, no scroll, ctrl_right_click only on 8.1
        q81 = SimpleNamespace(osx=False, quadra=True, family="quadra800", guest_os="classic",
                              meta={"os_version": "8.1"})
        q75 = SimpleNamespace(osx=False, quadra=True, family="quadra800", guest_os="classic",
                              meta={"os_version": "7.5.5"})
        self.assertEqual(pointer.scene_input_flags(q81),
                         {"absolute_pointer": True, "scroll_supported": False, "ctrl_right_click": True})
        self.assertEqual(pointer.scene_input_flags(q75),
                         {"absolute_pointer": True, "scroll_supported": False, "ctrl_right_click": False})

    def test_hostd_show_scene_forwards_relative_scroll_and_ctrl_flags(self):
        app = Hostd.__new__(Hostd)
        app.presenter = SimpleNamespace(try_request=AsyncMock(return_value={}))
        app.lifecycle = SimpleNamespace(event=lambda *a, **k: None)

        cases = [
            (SimpleNamespace(osx=False, oldworld=True, family="oldworld", guest_os="classic",
                             meta={"os_version": "8.6"}),
             None,
             {"classic_guest": True, "absolute_pointer": False, "scroll_supported": False, "ctrl_right_click": True}),
            (SimpleNamespace(osx=False, compact68k=True, family="compact68k", guest_os="classic",
                             meta={"os_version": "7.1"}),
             None,
             {"classic_guest": True, "absolute_pointer": False, "scroll_supported": False}),
            (SimpleNamespace(osx=False, pippin=True, family="pippin", guest_os="classic", meta={}),
             None,
             {"classic_guest": True, "absolute_pointer": False, "scroll_supported": False}),
            (SimpleNamespace(osx=False, family="powermac", guest_os="macos-9.2.2", meta={"os_version": "9.2.2"}),
             True,
             {"classic_guest": True}),
        ]
        for machine, usb_mouse, expected in cases:
            app.supervisor = SimpleNamespace(machine=machine, usb_mouse=usb_mouse)
            asyncio.run(app.show_scene("guest", reveal="now"))
            app.presenter.try_request.assert_awaited_with("set_scene", scene="guest", reveal="now", **expected)

    def test_tap_to_click_schema_and_apply_input_config(self):
        self.assertIn("input.tap_to_click", schema.BY_KEY)
        spec = schema.BY_KEY["input.tap_to_click"]
        self.assertEqual(spec.type, "bool")
        self.assertTrue(spec.default)
        self.assertEqual(spec.group, "input")

        settings = SimpleNamespace(applied=schema.defaults())
        app = SimpleNamespace(settings=settings, cfg=SimpleNamespace())
        eng = ApplyEngine(app)
        self.assertTrue(eng.input_config()["tap_to_click"])
        settings.applied["input.tap_to_click"] = False
        self.assertFalse(eng.input_config()["tap_to_click"])

    def test_initramfs_hook_includes_laptop_trackpad_drivers(self):
        hook = (ROOT / "image/rootfs/etc/initramfs-tools/hooks/retroboot-modules").read_text()
        for mod in ("i2c-hid", "i2c-hid-acpi", "hid-multitouch", "psmouse",
                    "elan_i2c", "synaptics_i2c", "bcm5974", "appletouch",
                    "applespi", "intel-lpss-pci", "intel-lpss-acpi"):
            self.assertIn(mod, hook)


if __name__ == "__main__":
    unittest.main()
