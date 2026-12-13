"""Shared local/web settings must follow the selected guest family."""
import unittest

import helpers  # noqa: F401
from retroboot import schema


class WindowsControls(unittest.TestCase):
    def test_switching_to_windows_keeps_mac_preferences_but_hides_mac_controls(self):
        values = {**schema.defaults(), "machine.active": "pc", "input.legacy_mouse": True}
        ctx = schema.ValidationContext(
            machines={"pc", "mac"}, values=values,
            machine_families={"pc": "winpc", "mac": "powermac"},
            machine_guest_os={"pc": "win98", "mac": "classic"},
        )
        pc = {d["key"]: d for d in schema.describe(ctx)}
        self.assertEqual(pc["startup.autostart"]["label"], "Start Windows automatically")
        for key in ("input.legacy_mouse", "input.swap_command_option", "printer.mac_auto_setup",
                    "audio.startup_chime", "input.pippin_stick_mode"):
            self.assertNotIn(key, pc)
        for key in ("display.rotation", "display.primary", "input.recovery_chord", "network.guest",
                    "startup.progress_indicator", "remote.screen", "machine.active"):
            self.assertNotIn("Mac", pc[key]["help"])
        values["machine.active"] = "mac"
        mac = {d["key"]: d for d in schema.describe(ctx)}
        self.assertEqual(mac["startup.autostart"]["label"], "Start Mac OS automatically")
        self.assertIn("input.legacy_mouse", mac)
        self.assertTrue(values["input.legacy_mouse"])
