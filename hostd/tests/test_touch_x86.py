"""Tests for x86 touch/tablet settings, apply payload, panel/web UI, and initramfs modules."""
from __future__ import annotations

import asyncio
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from retroboot import schema  # noqa: E402
from retroboot.apply import ApplyEngine, INPUT_KEYS  # noqa: E402
from retroboot.panel.controller import DisplaySound  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _walk_items(node):
    if isinstance(node, dict):
        yield node
        for k in ("items", "cols", "left", "right", "children", "rows"):
            if k in node:
                yield from _walk_items(node[k])
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _walk_items(item)


class TouchTransformSchemaTests(unittest.TestCase):
    def test_schema_count_and_touch_transform_contract(self):
        self.assertEqual(len(schema.SETTINGS), 85)
        self.assertEqual(len(schema.BY_KEY), 85)
        spec = schema.BY_KEY["input.touch_transform"]
        self.assertEqual(spec.type, "enum")
        self.assertEqual(spec.default, "none")
        self.assertEqual(spec.apply, schema.LIVE)
        self.assertEqual(spec.capability, "touch")
        self.assertEqual(spec.group, "input")
        expected_choices = (
            "none",
            "swap-xy",
            "invert-x",
            "invert-y",
            "invert-x,invert-y",
            "swap-xy,invert-x",
            "swap-xy,invert-y",
            "swap-xy,invert-x,invert-y",
        )
        self.assertEqual(spec.choices, expected_choices)
        self.assertEqual(set(spec.choice_labels), set(expected_choices))
        for val, lbl in spec.choice_labels.items():
            self.assertTrue(lbl and not re.search(r"#\d+", lbl), f"bad label for {val}: {lbl!r}")
        self.assertFalse(re.search(r"#\d+", spec.help))
        self.assertIn("three fingers", schema.BY_KEY["input.touch_gestures"].help.lower())

    def test_touch_transform_capability_and_validation(self):
        no_touch = schema.ValidationContext(capabilities={"touch": False})
        with self.assertRaises(schema.ValidationError) as err:
            schema.validate_changes(schema.defaults(), {"input.touch_transform": "swap-xy"}, no_touch)
        self.assertIn("input.touch_transform", err.exception.fields)
        described = {d["key"]: d for d in schema.describe(no_touch)}
        self.assertFalse(described["input.touch_transform"]["available"])

        has_touch = schema.ValidationContext(capabilities={"touch": True})
        for choice in schema.TOUCH_TRANSFORMS:
            out = schema.validate_changes(schema.defaults(), {"input.touch_transform": choice}, has_touch)
            self.assertEqual(out["input.touch_transform"], choice)
        for bad in ("rotate-90", "", None, True, 0, "swap-xy,bogus"):
            with self.subTest(bad=bad), self.assertRaises(schema.ValidationError):
                schema.validate_changes(schema.defaults(), {"input.touch_transform": bad}, has_touch)


class TouchApplyTests(unittest.TestCase):
    def test_input_config_always_sends_touch_transform(self):
        self.assertIn("input.touch_transform", INPUT_KEYS)
        settings = SimpleNamespace(applied=schema.defaults())
        app = SimpleNamespace(
            settings=settings,
            cfg=SimpleNamespace(touch_transform=""),
            platform=SimpleNamespace(is_gemini=False),
            presenter=SimpleNamespace(try_request=AsyncMock(return_value={})),
        )
        eng = ApplyEngine(app)
        self.assertEqual(eng.input_config()["touch_transform"], "none")

        settings.applied["input.touch_transform"] = "swap-xy,invert-x"
        self.assertEqual(eng.input_config()["touch_transform"], "swap-xy,invert-x")

        # Reverting to "none" must send "none" so presenter resets p->touch_transform = 0.
        settings.applied["input.touch_transform"] = "none"
        self.assertEqual(eng.input_config()["touch_transform"], "none")

        # Non-empty cfg.touch_transform overrides settings.applied.
        app.cfg.touch_transform = "invert-y"
        self.assertEqual(eng.input_config()["touch_transform"], "invert-y")

        res = asyncio.run(eng.apply_live_keys(["input.touch_transform"]))
        self.assertTrue(res["input"])
        app.presenter.try_request.assert_awaited_once()
        _, kwargs = app.presenter.try_request.call_args
        self.assertEqual(kwargs["touch_transform"], "invert-y")


class TouchPanelAndWebTests(unittest.TestCase):
    def _make_panel_screen(self, *, touch_cap: bool, touch_devices: list[dict]):
        values = schema.defaults()
        app = SimpleNamespace(
            machines={},
            settings=SimpleNamespace(desired=dict(values), applied=dict(values),
                                     pending_by_policy=lambda *, win311_native=False: {schema.GUEST_RESTART: []}),
            rpi_display=SimpleNamespace(enabled=False, public=lambda: {"available": False}),
            speakers=None,
            capabilities=lambda: {"touch": touch_cap, "audio": True, "display_modes": True},
            presenter=SimpleNamespace(input={"touch_devices": touch_devices}, display={}),
            supervisor=SimpleNamespace(active=True, active_machine=lambda: None),
            laptop=None,
        )
        panel = SimpleNamespace(app=app, refresh=AsyncMock())
        return DisplaySound(panel, page="keyboard")

    def test_panel_keyboard_page_hides_touch_without_capability(self):
        scr = self._make_panel_screen(touch_cap=False, touch_devices=[])
        nodes = list(_walk_items(scr.doc()))
        ids = {n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")}
        self.assertNotIn("input.touch_gestures", ids)
        self.assertNotIn("input.touch_transform", ids)

    def test_panel_keyboard_page_shows_touch_devices_3fg_and_orientation(self):
        devs = [
            {"name": "Goodix Capacitive TouchScreen", "kind": "touchscreen", "direct": True, "output": "eDP-1"},
            {"name": "Wacom Intuos S", "kind": "pen", "direct": False},
        ]
        scr = self._make_panel_screen(touch_cap=True, touch_devices=devs)
        doc = scr.doc()
        nodes = list(_walk_items(doc))
        by_id = {n["id"]: n for n in nodes if isinstance(n, dict) and "id" in n}
        self.assertIn("input.touch_gestures", by_id)
        self.assertIn("input.touch_transform", by_id)
        texts = [n.get("text", "") for n in nodes if isinstance(n, dict) and n.get("text")]
        joined = "\n".join(texts)
        self.assertIn("Goodix Capacitive TouchScreen (Touchscreen) on eDP-1", joined)
        self.assertIn("Wacom Intuos S (Graphics tablet)", joined)
        self.assertIn("3-finger tap", joined)
        self.assertFalse(re.search(r"#\d+", joined))
        popup_vals = [opt["id"] if isinstance(opt, dict) else opt[0] for opt in by_id["input.touch_transform"]["options"]]
        self.assertEqual(tuple(popup_vals), schema.TOUCH_TRANSFORMS)

        # Changing input.touch_transform marks screen unapplied cleanly.
        asyncio.run(scr.change("input.touch_transform", "swap-xy"))
        self.assertEqual(scr.values["input.touch_transform"], "swap-xy")
        self.assertTrue(scr._unapplied())

    def test_web_display_js_has_touch_devices_and_no_issue_numbers(self):
        js = (ROOT / "web/js/pages/display.js").read_text()
        self.assertIn("Graphics tablet", js)
        self.assertIn("Display pen", js)
        self.assertIn("three fingers", js)
        self.assertFalse(re.search(r"#\d+", js))


class TouchImagePackagingTests(unittest.TestCase):
    def test_initramfs_hook_includes_x86_touch_and_vbox_modules(self):
        hook = (ROOT / "image/rootfs/etc/initramfs-tools/hooks/retroboot-modules").read_text()
        # Extract the modinfo-guarded loop body so we confirm modules are inside it.
        m = re.search(r"for module in (?P<body>.*?); do\s+if modinfo", hook, re.S)
        self.assertIsNotNone(m)
        body = m.group("body")
        for mod in (
            "vboxguest",
            "wacom",
            "usbtouchscreen",
            "goodix_ts",
            "elants_i2c",
            "silead",
            "atmel_mxt_ts",
            "surface_hid",
            "surface_aggregator",
            "surface_aggregator_registry",
            "i2c_designware_core",
            "i2c_designware_platform",
            "i2c_designware_pci",
            "hid_sensor_hub",
            "hid_sensor_accel_3d",
            "amd_sfh",
        ):
            self.assertIn(mod, body)

    def test_packages_common_includes_libwacom_common(self):
        lines = [
            line.strip()
            for line in (ROOT / "image/config/packages.common").read_text().splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertIn("libinput10", lines)
        self.assertIn("libwacom-common", lines)
        self.assertEqual(lines.index("libwacom-common"), lines.index("libinput10") + 1)


if __name__ == "__main__":
    unittest.main()
