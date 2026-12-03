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

    @staticmethod
    def _write_input(root: Path, n: int, name: str, bus: str, ev: int, keys: list[int], abs_: list[int],
                     props: list[int] = (), rel: list[int] = ()) -> None:
        d = root / f"sys/class/input/input{n}"
        (d / "capabilities").mkdir(parents=True)
        (d / "id").mkdir(parents=True)
        (d / "name").write_text(name + "\n")
        (d / "uniq").write_text("\n")
        (d / "id/bustype").write_text(bus + "\n")

        def words(bits, n_words):
            w = [0] * n_words
            for b in bits:
                w[b // 64] |= 1 << (b % 64)
            return " ".join(f"{x:x}" for x in reversed(w)) + "\n"

        (d / "capabilities/ev").write_text(f"{ev:x}\n")
        (d / "capabilities/key").write_text(words(keys, 12))
        (d / "capabilities/abs").write_text(words(abs_, 1))
        (d / "capabilities/rel").write_text(words(rel, 1))
        (d / "properties").write_text(words(props, 1))

    def test_controller_layout_matches_presenter_rules(self):
        b = bluetooth
        ev_key_abs = (1 << b.EV_KEY) | (1 << b.EV_ABS)

        def bits(*nums):
            v = 0
            for n in nums:
                v |= 1 << n
            return v

        dual_action_keys = bits(*range(0x120, 0x12C))
        sticks_hat = bits(0, 1, 2, 5, 0x10, 0x11)
        self.assertEqual(b.controller_layout(ev_key_abs, dual_action_keys, sticks_hat), "joystick")
        self.assertEqual(b.controller_layout(ev_key_abs, dual_action_keys, bits(0x10, 0x11)), "joystick")
        self.assertIsNone(b.controller_layout(ev_key_abs, dual_action_keys, 0))          # no stick or hat
        self.assertIsNone(b.controller_layout(1 << b.EV_KEY, dual_action_keys, sticks_hat))  # no EV_ABS
        xbox = bits(0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E)
        self.assertEqual(b.controller_layout(ev_key_abs, xbox, bits(0, 1, 2, 3, 4, 5, 0x10, 0x11)), "gamepad")
        self.assertEqual(b.controller_layout(1 << b.EV_KEY, bits(0x220), 0), "gamepad")
        # mice (even with more than 16 buttons), keyboards, touch, pens, accelerometers
        many_button_mouse = bits(*range(0x110, 0x124))
        self.assertIsNone(b.controller_layout(ev_key_abs | (1 << b.EV_REL), many_button_mouse, bits(0, 1)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(0x110, 0x111), bits(0, 1)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(*range(1, 58), 0x120), bits(0, 1)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(0x14A, 0x120), bits(0, 1, 0x35, 0x36)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(0x120), bits(0, 1), bits(b.INPUT_PROP_DIRECT)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(0x140, 0x14B, 0x120), bits(0, 1)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(0x145, 0x120), bits(0, 1)))
        self.assertIsNone(b.controller_layout(ev_key_abs, bits(0x120), bits(0, 1, 2),
                                              bits(b.INPUT_PROP_ACCELEROMETER)))
        self.assertIsNone(b.controller_layout(0, xbox, 0))

    def test_sysfs_scan_lists_dual_action_and_skips_pointers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev = (1 << bluetooth.EV_KEY) | (1 << bluetooth.EV_ABS) | 1
            self._write_input(root, 0, "Logitech Logitech Dual Action", "0003", ev,
                              list(range(0x120, 0x12C)), [0, 1, 2, 5, 0x10, 0x11])
            self._write_input(root, 1, "QEMU USB Tablet", "0003", ev, [0x110, 0x111, 0x112], [0, 1])
            self._write_input(root, 2, "ELAN Touchscreen", "0018", ev, [0x14A], [0, 1, 0x35, 0x36], props=[1])
            self._write_input(root, 3, "Wacom Pen", "0003", ev, [0x140, 0x14A, 0x14B], [0, 1])
            inp = bluetooth.InputDevices(sysfs=root / "sys")
            devs = inp.scan()
            self.assertEqual([d["gamepad"] for d in devs], [True, False, False, False])
            self.assertEqual(devs[0]["layout"], "joystick")
            pads = inp.gamepads(devs)
            self.assertEqual(pads, [{"name": "Logitech Logitech Dual Action", "bus": "usb", "uniq": "",
                                     "layout": "joystick"}])

    async def test_presenter_list_is_authoritative_over_sysfs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ev = (1 << bluetooth.EV_KEY) | (1 << bluetooth.EV_ABS) | 1
            self._write_input(root, 0, "Logitech Logitech Dual Action", "0003", ev,
                              list(range(0x120, 0x12C)), [0, 1, 2, 5, 0x10, 0x11])

            class FakeApp:
                cfg = type("C", (), {"sysfs_path": str(root / "sys"), "allow_bluetooth_tools": False})()
                settings = type("S", (), {"applied": {"bluetooth.enabled": "on"},
                                          "desired": {"bluetooth.enabled": "on"}})()
                lifecycle = type("L", (), {"event": lambda self, *a, **k: None})()
                presenter = type("P", (), {"input": None})()

            bt = bluetooth.Bluetooth(FakeApp(), backend=bluetooth.FakeBackend(adapter=False))
            # No presenter report yet: the kernel's list stands in.
            self.assertEqual([p["name"] for p in bt.public("web")["gamepads"]], ["Logitech Logitech Dual Action"])
            # A presenter that does not read the pad: it is not listed as connected.
            FakeApp.presenter.input = {"gamepads": []}
            self.assertEqual(bt.public("web")["gamepads"], [])
            # A presenter that reads it: listed once, with its layout.
            FakeApp.presenter.input = {"gamepads": [{"name": "Logitech Logitech Dual Action",
                                                     "devnode": "/dev/input/event7", "bus": "usb",
                                                     "layout": "joystick"}]}
            pads = bt.public("web")["gamepads"]
            self.assertEqual(len(pads), 1)
            self.assertEqual(pads[0]["layout"], "joystick")
            self.assertEqual(pads[0]["devnode"], "/dev/input/event7")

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
