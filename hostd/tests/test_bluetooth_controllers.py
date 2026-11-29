"""Tests for Bluetooth controller hardening, udev rules, and gamepad reporting."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from retroboot import bluetooth


REPO_ROOT = Path(__file__).resolve().parents[2]


class BluetoothControllerHardeningTests(unittest.IsolatedAsyncioTestCase):
    def test_image_bluetooth_and_udev_controller_configs(self):
        input_conf = (REPO_ROOT / "image/rootfs/etc/bluetooth/input.conf").read_text()
        self.assertIn("UserspaceHID=true", input_conf)
        self.assertIn("ClassicBondedOnly=false", input_conf)

        udev_rules = (REPO_ROOT / "image/rootfs/etc/udev/rules.d/72-retroboot-gamepad.rules").read_text()
        self.assertIn('ENV{ID_INPUT_JOYSTICK}=="1"', udev_rules)
        self.assertIn('KERNEL=="uhid"', udev_rules)
        self.assertIn('GROUP="input"', udev_rules)
        self.assertIn('MODE="0660"', udev_rules)

    def test_controller_classification_and_public_gamepads(self):
        self.assertEqual(
            bluetooth.classify({"Name": "BLE Device", "Appearance": 0x03C4, "UUIDs": []}),
            "gamepad",
        )
        self.assertEqual(
            bluetooth.classify({"Name": "8BitDo Pro 2", "UUIDs": [bluetooth.HID_UUID]}),
            "gamepad",
        )
        self.assertEqual(
            bluetooth.classify({"Name": "DualSense Wireless Controller", "UUIDs": []}),
            "gamepad",
        )

    def test_sysfs_gamepad_scan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp_dir = root / "sys/class/input/input0"
            (inp_dir / "capabilities").mkdir(parents=True)
            (inp_dir / "id").mkdir(parents=True)
            (inp_dir / "name").write_text("Xbox Wireless Controller\n")
            (inp_dir / "uniq").write_text("aa:bb:cc:dd:ee:ff\n")
            (inp_dir / "id/bustype").write_text("0005\n")
            (inp_dir / "capabilities/ev").write_text("b\n")  # EV_SYN + EV_KEY
            key_words = [0] * 12
            key_words[bluetooth.BTN_GAMEPAD // 64] |= 1 << (bluetooth.BTN_GAMEPAD % 64)
            (inp_dir / "capabilities/key").write_text(" ".join(f"{w:x}" for w in reversed(key_words)) + "\n")
            (inp_dir / "capabilities/rel").write_text("0\n")
            (inp_dir / "capabilities/abs").write_text("3f\n")

            inp = bluetooth.InputDevices(sysfs=root / "sys")
            devs = inp.scan()
            self.assertEqual(len(devs), 1)
            self.assertTrue(devs[0]["gamepad"])
            pads = inp.gamepads(devs)
            self.assertEqual(len(pads), 1)
            self.assertEqual(pads[0]["name"], "Xbox Wireless Controller")
            self.assertEqual(pads[0]["bus"], "bluetooth")
            self.assertEqual(pads[0]["uniq"], "AA:BB:CC:DD:EE:FF")

    async def test_auto_trust_runs_for_paired_gamepad_and_public_reports_it(self):
        class FakeApp:
            cfg = type("C", (), {"sysfs_path": "/sys", "allow_bluetooth_tools": False})()
            settings = type("S", (), {"applied": {"bluetooth.enabled": "on"}, "desired": {"bluetooth.enabled": "on"}})()
            lifecycle = type("L", (), {"event": lambda self, *a, **k: None})()

        dev = bluetooth.FakeDevice(
            address="AA:BB:CC:DD:EE:FF",
            name="Nintendo Switch Pro Controller",
            appearance=0x03C4,
            paired=True,
            trusted=False,
            connected=True,
            battery=80,
            hid=True,
        )
        backend = bluetooth.FakeBackend(devices=[dev])
        bt = bluetooth.Bluetooth(FakeApp(), backend=backend)
        bt._backend_changed()
        await asyncio.sleep(0.05)

        self.assertTrue(dev.trusted)
        pub = bt.public()
        self.assertEqual(len(pub["gamepads"]), 1)
        self.assertEqual(pub["gamepads"][0]["name"], "Nintendo Switch Pro Controller")
        self.assertEqual(pub["gamepads"][0]["battery"], 80)

    async def test_usb_and_presenter_gamepads_reported_even_without_bluetooth_adapter(self):
        class FakeApp:
            cfg = type("C", (), {"sysfs_path": "/nonexistent-sysfs", "allow_bluetooth_tools": False})()
            settings = type("S", (), {"applied": {"bluetooth.enabled": "on"}, "desired": {"bluetooth.enabled": "on"}})()
            lifecycle = type("L", (), {"event": lambda self, *a, **k: None})()
            presenter = type("P", (), {"input": {
                "gamepads": [{"name": "RetroBoot Virtual Xbox Pad", "devnode": "/dev/input/event5", "bus": "usb"}]
            }})()

        backend = bluetooth.FakeBackend(adapter=False)
        bt = bluetooth.Bluetooth(FakeApp(), backend=backend)
        self.assertFalse(bt.capable())
        pub = bt.public("web")
        self.assertEqual(len(pub["gamepads"]), 1)
        self.assertEqual(pub["gamepads"][0]["name"], "RetroBoot Virtual Xbox Pad")
        self.assertEqual(pub["gamepads"][0]["bus"], "usb")
        self.assertEqual(pub["gamepads"][0]["devnode"], "/dev/input/event5")


if __name__ == "__main__":
    unittest.main()
