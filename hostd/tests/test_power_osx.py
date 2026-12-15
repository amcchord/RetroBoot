"""Native OS X power navigation must never confirm unknown UI."""
import asyncio
import hashlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from retroboot import power_osx
from retroboot.qmp import QMPError
from retroboot.supervisor import Supervisor


class Masks(unittest.TestCase):
    def test_theme_fallback_still_requires_the_three_menu_labels(self):
        key = ("macosx-10.4", "10.4.11", "8S165")
        rgb = bytes(800 * 600 * 3)
        self.assertFalse(power_osx.menu_labels_match(*key, 800, 600, rgb, highlighted=False))
        self.assertFalse(power_osx.menu_labels_match(*power_osx.JAGUAR_6R73, 800, 600, rgb, highlighted=True))
        self.assertFalse(power_osx.menu_labels_match(*key[:2], "unknown", 800, 600, rgb, highlighted=True))
        _, shared, selected, _ = power_osx.REFERENCES[key]
        for highlighted, label in ((False, power_osx.MENU_VARIANTS[key]), (True, selected[0])):
            with patch.object(power_osx, "_matches", return_value=True) as matches:
                self.assertTrue(power_osx.menu_labels_match(*key, 800, 600, rgb, highlighted=highlighted))
                matches.assert_called_once_with(800, 600, rgb, (shared[1], shared[2], label))

    def test_panther_pulse_masks_are_profile_specific(self):
        ref = power_osx.REFERENCES[("macosx-10.3", "10.3.9", "7W98")]
        shut, cancel = ref[3]
        self.assertEqual(shut[:2], power_osx.BUTTONS[0][:2])
        self.assertEqual(shut[2][0], power_osx.BUTTONS[0][2])
        self.assertEqual(len(set(shut[2])), 3)
        self.assertEqual(cancel[2], "81181007aa2a9836039635e99ea607dc04d4f1898e1a3d2386629a082b02e418")
        # A different profile never gets Panther's set of accepted labels.
        for key, other in power_osx.REFERENCES.items():
            if key[0] != "macosx-10.3":
                self.assertNotEqual(other[3][0][2], shut[2])

    def test_alternate_label_masks_cannot_replace_missing_cancel_or_changed_text(self):
        # Two synthetic phases of one button, followed by a static Cancel.
        dark = b"\x01\x00\x00"
        pulse = b"\x01\x01\x00"
        phases = tuple(hashlib.sha256(mask).hexdigest() for mask in (dark, pulse))
        checks = (((0, 0, 3, 1), "dark", phases),
                  ((3, 0, 6, 1), "dark", hashlib.sha256(dark).hexdigest()))
        for mask in (dark, pulse):
            pixels = b"".join(b"\0\0\0" if bit else b"\xff\xff\xff" for bit in mask + dark)
            self.assertTrue(power_osx._matches(6, 1, pixels, checks))
            self.assertFalse(power_osx._matches(6, 1, pixels[:9] + b"\xff" * 9, checks))
            self.assertFalse(power_osx._matches(6, 1, pixels[:6] + b"\0\0\0" + pixels[9:], checks))

    def test_dark_stripe_matches_per_pixel_threshold_and_exact_bounds(self):
        # Exercise edges at 95 and 96 in each channel, clipped columns,
        # repeated rows and a non-byte-aligned count of pixels.
        colors = [(0, 0, 0), (95, 95, 95), (255, 255, 255)]
        for channel in range(3):
            for value in range(256):
                pixel = [1, 90, 95]
                pixel[channel] = value
                colors.append(tuple(pixel))
        colors += [(0, 0, 96), (255, 255, 255)]
        w = len(colors)
        row = b"".join(map(bytes, colors))
        rgb = row * 4
        box = (1, 1, w - 1, 3)
        expected = bytes(max(pixel) < 96 for pixel in colors[1:-1]) * 2
        self.assertEqual(power_osx._mask(w, 4, rgb, box, "dark"), expected)
        self.assertIsNone(power_osx._mask(w, 4, rgb[:-1], box, "dark"))
        self.assertIsNone(power_osx._mask(w, 4, rgb, (2, 1, 1, 3), "dark"))

    def test_menu_diff_counts_all_pixels_but_only_changes_over_threshold(self):
        width, height = 1440, 900
        base = bytes([100]) * (width * height * 3)
        changed = bytearray(base)
        for x, y, color in ((299, 40, (255, 255, 255)), (300, 22, (90, 110, 104)),
                            (340, 41, (90, 110, 105)), (1439, 899, (100, 125, 100))):
            offset = (y * width + x) * 3
            changed[offset:offset + 3] = bytes(color)
        box = (300, 22, width, height)
        self.assertEqual(power_osx._box_diff_stats(width, height, base, bytes(changed), box),
                         (2, (width - 300) * (height - 22)))
        self.assertFalse(power_osx.detect_menu_opened(width, height, base, bytes(changed)))
        self.assertFalse(power_osx.detect_menu_selection_moved(width, height, base, bytes(changed)))
        # Full-screen changes include the menu region but must never
        # authorize an automatic Return.
        blank = bytes(len(base))
        self.assertFalse(power_osx.detect_menu_opened(width, height, base, blank))
        self.assertFalse(power_osx.detect_menu_selection_moved(width, height, base, blank))

    def test_sleep_reference_variant_is_restricted_to_exact_tiger_build(self):
        rgb = bytes(640 * 480 * 3)
        for profile, version, build in (("macosx-10.4", "10.4.11", "8S165"),
                                        ("macosx-10.4", "10.4.6", "8I128"),
                                        ("macosx-10.3", "10.3.9", "7W98")):
            with self.subTest(build=build), patch.object(power_osx, "_matches", side_effect=[True, False, True]) as matches:
                self.assertEqual(power_osx.state(profile, version, 640, 480, rgb, build=build), "apple-menu")
                shared = matches.call_args_list[0].args[-1]
                self.assertEqual(shared[1][0:2], power_osx.SHARED[1][0:2])
                expected = power_osx.SHARED[1][2]
                if build == "8S165":
                    expected = (expected, "71e0136e77a064924b2e13b48421b18b8af0f3b044adf1187d56b3e3a4216e97")
                self.assertEqual(shared[1][2], expected)
                self.assertEqual(shared[2], power_osx.SHARED[2])

    def test_unrecognized_sleep_label_does_not_authorize_a_menu(self):
        rgb = bytes(640 * 480 * 3)
        with patch.object(power_osx, "_matches", return_value=False) as matches:
            self.assertIsNone(power_osx.state("macosx-10.4", "10.4.11", 640, 480, rgb, build="8S165"))
            self.assertEqual(matches.call_count, 1)

    def test_post_wake_menu_reference_is_restricted_to_exact_tiger_build(self):
        rgb = bytes(640 * 480 * 3)
        cases = (
            ("macosx-10.4", "10.4.11", "8S165", power_osx.MENU_VARIANTS[("macosx-10.4", "10.4.11", "8S165")]),
            ("macosx-10.4", "10.4.6", "8I128", power_osx.MENU),
            ("macosx-10.3", "10.3.9", "7W98", power_osx.MENU),
        )
        for profile, version, build, menu in cases:
            with self.subTest(build=build), patch.object(power_osx, "_matches", side_effect=[True, False, True]) as matches:
                self.assertEqual(power_osx.state(profile, version, 640, 480, rgb, build=build), "apple-menu")
                self.assertEqual(matches.call_args.args[-1], (menu,))
        with patch.object(power_osx, "_matches") as matches:
            self.assertIsNone(power_osx.state("macosx-10.4", "10.4.11", 640, 480, rgb, build="unknown"))
            matches.assert_not_called()

    def test_one_rounding_sensitive_pixel_keeps_the_known_complete_shape(self):
        box = (0, 0, 3, 1)
        cases = (
            # Observed native ATI label-edge colors cross their threshold by one.
            ("dark", bytes((94, 95, 96, 255, 255, 255, 255, 255, 255)), b"\1\0\0"),
            ("black", bytes((14, 15, 16, 255, 255, 255, 255, 255, 255)), b"\1\0\0"),
            ("blue", bytes((162, 189, 233, 255, 255, 255, 255, 255, 255)), b"\0\0\0"),
            ("light", bytes((220, 221, 221, 0, 0, 0, 0, 0, 0)), b"\1\0\0"),
        )
        for kind, rgb, known_mask in cases:
            with self.subTest(kind=kind):
                digest = hashlib.sha256(known_mask).hexdigest()
                self.assertTrue(power_osx._matches(3, 1, rgb, ((box, kind, digest),)))

    def test_rounding_does_not_accept_changed_shape_or_two_pixels(self):
        box = (0, 0, 3, 1)
        digest = hashlib.sha256(b"\1\0\0").hexdigest()
        checks = ((box, "dark", digest),)
        for rgb in (bytes((94, 95, 98, 255, 255, 255, 255, 255, 255)),
                    bytes((94, 95, 96, 95, 95, 95, 255, 255, 255)),
                    bytes((255, 255, 255, 0, 0, 0, 255, 255, 255))):
            self.assertFalse(power_osx._matches(3, 1, rgb, checks))

    def test_profile_and_exact_frame_length_fail_closed(self):
        rgb = bytes(640 * 480 * 3)
        for profile, version, data in (("macosx-10.3", "10.3.9", rgb),
                                       ("macosx-10.4", "10.4.11", rgb),
                                       ("macosx-10.4", "10.4.6", rgb[:-1])):
            self.assertIsNone(power_osx.state(profile, version, 640, 480, data))
        self.assertIsNone(power_osx.state("macosx-10.4", "10.4.6", 640, 480, rgb))

    def test_mask_requires_the_whole_measured_region(self):
        rgb = bytearray(b"\xc0\xc0\xc0" * (640 * 480))
        rgb[(10 * 640 + 10) * 3:(10 * 640 + 10) * 3 + 3] = b"\x00\x00\x00"
        box = (8, 8, 14, 14)
        expected = hashlib.sha256(power_osx._mask(640, 480, rgb, box, "dark")).hexdigest()
        checks = ((box, "dark", expected),)
        self.assertTrue(power_osx._matches(640, 480, rgb, checks))
        rgb[(11 * 640 + 11) * 3] = 0
        rgb[(11 * 640 + 11) * 3 + 1:(11 * 640 + 11) * 3 + 3] = b"\x00\x00"
        self.assertFalse(power_osx._matches(640, 480, rgb, checks))


class JaguarAlert(unittest.TestCase):
    """Measured Jaguar 6R73: only its own Shut Down alert counts; it has no Apple-menu states."""
    W, H = 800, 600

    def frame(self, top=180, shut_down=5):
        rgb = bytearray(b"\xd0\xd0\xd0" * (self.W * self.H))
        x0 = self.W // 2 - 123

        def dot(x, y, v):
            rgb[(y * self.W + x) * 3:(y * self.W + x) * 3 + 3] = bytes((v, v, v))
        for i in range(0, 300, 7):
            dot(x0 + i, top + 4 + i % 25, 0)          # question text
        for i in range(0, 40, 5):
            dot(x0 + 160 + i, top + 78, 60)           # Cancel: dark, not black
        for i in range(0, 60, 6):
            dot(x0 + 250 + i, top + 80, shut_down)    # Shut Down label's core
        return bytes(rgb)

    def reference(self):
        """The real Jaguar boxes and kinds, with hashes of the synthetic alert at top=180."""
        name, shared, selected, buttons, _ = power_osx.REFERENCES[power_osx.JAGUAR_6R73]
        rgb, x0, top = self.frame(), self.W // 2 - 123, 180
        stripe = power_osx._mask(self.W, self.H, rgb, (x0, top, x0 + 310, top + 34), "dark")
        checks = tuple((box, kind, hashlib.sha256(power_osx._mask(
            self.W, self.H, rgb, (x0 + box[0], top + box[1], x0 + box[2], top + box[3]), kind)).hexdigest())
            for box, kind, _ in buttons)
        return (name, shared, selected, checks, hashlib.sha256(stripe).hexdigest())

    def test_measured_reference_is_power_key_alert_only(self):
        name, shared, selected, buttons, question = power_osx.REFERENCES[power_osx.JAGUAR_6R73]
        self.assertEqual(name, "jaguar-6R73-en")
        self.assertIsNone(shared)
        self.assertIsNone(selected)
        self.assertNotEqual(question, power_osx.QUESTION)
        # Cancel is static; the default Shut Down button pulses, so only its label's near-black core.
        self.assertEqual([kind for _, kind, _ in buttons], ["dark", "black"])
        self.assertTrue(power_osx.power_key("macosx-10.2", "10.2.8", "6R73"))
        for key in (("macosx-10.2", "10.2.8", "6R65"), ("macosx-10.3", "10.3.9", "7W98"),
                    ("macosx-10.4", "10.4.11", "8S165")):
            self.assertFalse(power_osx.power_key(*key))
        self.assertEqual(power_osx.reference("macosx-10.2", "10.2.8", "6R73"), "jaguar-6R73-en")

    def test_alert_is_found_at_any_height_and_only_for_jaguar_6r73(self):
        with patch.dict(power_osx.REFERENCES, {power_osx.JAGUAR_6R73: self.reference()}):
            for top in (180, 97, 300):
                with self.subTest(top=top):
                    self.assertEqual(power_osx.state("macosx-10.2", "10.2.8", self.W, self.H, self.frame(top),
                                                     build="6R73"), "shutdown-confirmation")
            self.assertIsNone(power_osx.state("macosx-10.2", "10.2.8", self.W, self.H, self.frame(), build="6R65"))
            # Tiger's question is not Jaguar's: its reference never sees this alert.
            self.assertIsNone(power_osx.state("macosx-10.4", "10.4.6", self.W, self.H, self.frame(), build="8I128"))

    def test_a_dark_but_not_black_default_label_is_not_shut_down(self):
        with patch.dict(power_osx.REFERENCES, {power_osx.JAGUAR_6R73: self.reference()}):
            self.assertIsNone(power_osx.state("macosx-10.2", "10.2.8", self.W, self.H, self.frame(shut_down=40),
                                              build="6R73"))

    def test_no_apple_menu_checks_run(self):
        with patch.object(power_osx, "_matches", return_value=False) as matches:
            self.assertIsNone(power_osx.state("macosx-10.2", "10.2.8", self.W, self.H, self.frame(), build="6R73"))
        for call in matches.call_args_list:
            self.assertNotIn(call.args[-1], (power_osx.SHARED, power_osx.SELECTED, (power_osx.MENU,)))


class Navigation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sup = Supervisor.__new__(Supervisor)
        self.sup.session = "native-test"
        self.sup.machine = SimpleNamespace(guest_os="macosx-10.4", meta={"os_version": "10.4.6", "os_build": "8I128"})
        self.sup.qmp = SimpleNamespace(send_key=AsyncMock(), key_event=AsyncMock(), execute=AsyncMock(side_effect=[[{"current": True, "absolute": True}], {}]))
        self.sup.log = SimpleNamespace(event=Mock())
        self.sup.restart_by_shutdown = None
        self.sup._session_alive = Mock(return_value=True)
        self.sup._osx_power_state = AsyncMock(return_value=None)
        self.sup._osx_wait_power_state = AsyncMock(side_effect=["apple-menu", "shutdown-selected",
                                                               "shutdown-confirmation"])

    async def run_ui(self, **kwargs):
        with patch("retroboot.supervisor.asyncio.sleep", new=AsyncMock()):
            return await self.sup._osx_shutdown_ui("test", **kwargs)

    def keys(self):
        return [call.args for call in self.sup.qmp.send_key.await_args_list]

    async def test_two_returns_require_selected_menu_then_confirmation(self):
        self.assertTrue(await self.run_ui(restart_by_shutdown=True))
        self.assertEqual(self.keys(), [("down",), ("end",), ("up",), ("ret",), ("ret",)])
        self.assertEqual([c.args for c in self.sup.qmp.key_event.await_args_list],
                         [("ctrl", True), ("f2", True), ("f2", False), ("ctrl", False)])
        self.assertEqual(self.sup.restart_by_shutdown["session"], "native-test")
        self.assertIsNone(self.sup.power_failure)

    async def test_relative_pointer_never_receives_automatic_navigation(self):
        self.sup.qmp.execute.side_effect = [[{"current": True, "absolute": False}]]
        self.assertFalse(await self.run_ui())
        self.assertEqual(self.keys(), [])
        self.assertEqual(self.sup.qmp.execute.await_count, 1)

    async def test_cancelled_tablet_click_releases_left_button(self):
        with patch("retroboot.supervisor.asyncio.sleep", side_effect=asyncio.CancelledError):
            with self.assertRaises(asyncio.CancelledError):
                await self.sup._osx_click_apple(800, 600)
        clicks = [event["data"]["down"] for call in self.sup.qmp.execute.await_args_list
                  for event in call.args[1]["events"] if event["type"] == "btn"]
        self.assertEqual(clicks, [True, False])

    async def test_g5_window_redraw_cannot_authorize_typeahead_or_return(self):
        self.sup.machine.g5 = True
        self.sup.qmp.execute.side_effect = [[{"current": True, "absolute": True}], {}, {}, {}, {}]
        width, height = 800, 600
        base = bytes([200]) * (width * height * 3)
        changed = bytearray(base)
        for y in range(58, 360):
            offset = (y * width + 100) * 3
            changed[offset:offset + 190 * 3] = bytes([255]) * (190 * 3)
        changed = bytes(changed)
        self.assertTrue(power_osx.detect_menu_opened(width, height, base, changed))
        self.sup.dump_frame = AsyncMock(side_effect=[(width, height, base), (width, height, changed)])
        with patch("retroboot.supervisor.mono", side_effect=[0, 9]):
            self.assertFalse(await self.run_ui(restart_by_shutdown=True))
        self.assertEqual(self.keys(), [])
        self.assertIsNone(self.sup.restart_by_shutdown)

    async def test_pointer_moves_without_clicking_before_menu_navigation(self):
        self.assertTrue(await self.run_ui())
        calls = self.sup.qmp.execute.await_args_list
        self.assertEqual(calls[0].args, ("query-mice",))
        self.assertEqual(calls[1].args[0], "input-send-event")
        self.assertEqual({e["type"] for e in calls[1].args[1]["events"]}, {"abs"})

    async def test_unknown_menu_never_receives_return(self):
        self.sup._osx_wait_power_state.side_effect = [None]
        self.assertFalse(await self.run_ui(restart_by_shutdown=True))
        self.assertEqual(self.keys(), [("down",)])
        self.assertIsNone(self.sup.restart_by_shutdown)

    async def test_unrecognized_selection_never_receives_return(self):
        self.sup._osx_wait_power_state.side_effect = ["apple-menu", None]
        self.assertFalse(await self.run_ui())
        self.assertNotIn(("ret",), self.keys())

    async def test_unrecognized_alert_is_never_confirmed(self):
        self.sup._osx_wait_power_state.side_effect = ["apple-menu", "shutdown-selected", None]
        self.assertFalse(await self.run_ui())
        self.assertEqual(self.keys().count(("ret",)), 1)

    async def test_power_button_leaves_native_confirmation_to_the_user(self):
        self.assertTrue(await self.run_ui(confirm=False))
        self.assertEqual(self.keys().count(("ret",)), 1)
        self.assertIsNone(self.sup.restart_by_shutdown)

    async def test_unknown_version_has_no_input(self):
        self.sup.machine.meta["os_version"] = "10.3.9"
        self.assertFalse(await self.run_ui())
        self.assertEqual(self.keys(), [])

    async def test_panther_uses_its_own_measured_reference(self):
        self.sup.machine.guest_os = "macosx-10.3"
        self.sup.machine.meta.update(os_version="10.3.9", os_build="7W98")
        self.assertTrue(await self.run_ui())
        self.assertEqual(self.sup.log.event.call_args.kwargs["reference"], "panther-7W98-en")
        self.assertIsNone(power_osx.reference("macosx-10.3", "10.3.8"))

    async def test_final_tiger_update_has_its_own_measured_reference(self):
        self.sup.machine.meta.update(os_version="10.4.11", os_build="8S165")
        self.assertTrue(await self.run_ui())
        self.assertEqual(self.sup.log.event.call_args.kwargs["reference"], "tiger-8S165-en")

    async def test_adopted_content_does_not_wait_for_a_past_content_event(self):
        self.sup.machine.osx = True
        self.sup.content_seen = True
        self.sup.content_event = asyncio.Event()
        self.sup.paused = False
        self.sup.state = "running"
        self.assertTrue(await Supervisor.wait_ready(self.sup, None))
        self.assertFalse(self.sup.content_event.is_set())

    async def test_session_change_stops_navigation(self):
        self.sup._session_alive.side_effect = [True, False]
        self.assertFalse(await self.run_ui())
        self.assertEqual(self.keys(), [])

    async def test_failed_final_send_clears_restart_intent(self):
        self.sup._osx_power_state.return_value = "shutdown-confirmation"
        self.sup._osx_wait_power_state.side_effect = ["shutdown-confirmation"]
        self.sup.qmp.send_key.side_effect = QMPError("disconnected")
        with self.assertRaises(QMPError):
            await self.run_ui(restart_by_shutdown=True)
        self.assertIsNone(self.sup.restart_by_shutdown)

    def jaguar(self, current=None, alert="shutdown-confirmation"):
        self.sup.machine = SimpleNamespace(guest_os="macosx-10.2", meta={"os_version": "10.2.8", "os_build": "6R73"})
        self.sup.qmp = SimpleNamespace(send_key=AsyncMock(), key_event=AsyncMock(), execute=AsyncMock(return_value={}))
        self.sup._osx_power_state = AsyncMock(return_value=current)
        self.sup._osx_wait_power_state = AsyncMock(return_value=alert)

    async def test_jaguar_power_key_opens_then_confirms_its_measured_alert(self):
        self.jaguar()
        self.assertTrue(await self.run_ui(restart_by_shutdown=True))
        self.assertEqual(self.keys(), [("power",), ("ret",)])
        self.sup.qmp.key_event.assert_not_awaited()          # no Control-F2: Full Keyboard Access is off
        calls = self.sup.qmp.execute.await_args_list
        self.assertEqual(len(calls), 1)                      # no query-mice, no click
        self.assertEqual(calls[0].args, ("input-send-event", {"events": [
            {"type": "rel", "data": {"axis": "x", "value": -2000}}]}))
        self.assertEqual(self.sup._osx_wait_power_state.await_args.args[1], {"shutdown-confirmation"})
        self.assertEqual(self.sup._osx_wait_power_state.await_args.kwargs, {"timeout": 12.0})
        self.assertEqual(self.sup.restart_by_shutdown["session"], "native-test")
        self.assertIsNone(self.sup.power_failure)
        self.assertEqual(self.sup.log.event.call_args.kwargs["reference"], "jaguar-6R73-en")

    async def test_jaguar_unrecognized_alert_never_receives_return(self):
        self.jaguar(alert=None)
        self.assertFalse(await self.run_ui(restart_by_shutdown=True))
        self.assertEqual(self.keys(), [("power",)])
        self.assertEqual(self.sup.power_failure, "osx-ui")
        self.assertIsNone(self.sup.restart_by_shutdown)

    async def test_jaguar_open_alert_gets_no_second_power_key(self):
        self.jaguar(current="shutdown-confirmation")
        self.assertTrue(await self.run_ui())
        self.assertEqual(self.keys(), [("ret",)])

    async def test_jaguar_power_button_leaves_pointer_and_alert_to_the_user(self):
        self.jaguar()
        self.assertTrue(await self.run_ui(confirm=False))
        self.assertEqual(self.keys(), [("power",)])
        self.sup.qmp.execute.assert_not_awaited()
        self.assertIsNone(self.sup.power_failure)

    async def test_jaguar_session_change_sends_nothing(self):
        self.jaguar()
        self.sup._session_alive.return_value = False
        self.assertFalse(await self.run_ui())
        self.assertEqual(self.keys(), [])

    async def test_jaguar_wait_timeout_is_bounded(self):
        clock = iter(range(0, 100))
        self.sup._osx_power_state = AsyncMock(return_value=None)
        with patch("retroboot.supervisor.mono", side_effect=lambda: next(clock)), \
                patch("retroboot.supervisor.asyncio.sleep", new=AsyncMock()):
            result = await Supervisor._osx_wait_power_state(self.sup, "native-test", {"shutdown-confirmation"},
                                                            timeout=12.0)
        self.assertIsNone(result)
        # One clock reading sets the 12 s deadline; each poll then advances it by one second.
        self.assertEqual(self.sup._osx_power_state.await_count, 11)

    async def test_unmeasured_jaguar_and_graphite_keyboard_fallback_verifies_menu_and_modal(self):
        # Baseline 640x480 desktop, menu opened box, menu selection moved, and centered modal box.
        w, h = 640, 480
        base = bytearray([210] * (w * h * 3))

        def paint(buf, x0, y0, x1, y1, r, g, b):
            out = bytearray(buf)
            for y in range(y0, y1):
                for x in range(x0, x1):
                    off = (y * w + x) * 3
                    out[off:off + 3] = bytes((r, g, b))
            return bytes(out)

        menu_open = paint(base, 12, 22, 160, 290, 245, 245, 245)
        menu_sel = paint(menu_open, 14, 244, 156, 266, 130, 140, 150)  # Graphite highlight
        modal = paint(base, 150, 150, 490, 290, 240, 240, 240)
        self.assertTrue(power_osx.detect_menu_opened(w, h, bytes(base), menu_open))
        self.assertTrue(power_osx.detect_menu_selection_moved(w, h, menu_open, menu_sel))
        self.assertTrue(power_osx.detect_confirmation_dialog(w, h, bytes(base), modal))
        # Finder windows, an Apple menu and small alerts also cover the center.
        for box in [(30, 50, 610, 410), (10, 45, 390, 200), (210, 200, 360, 230)]:
            changed = paint(base, *box, 240, 240, 240)
            self.assertFalse(power_osx.detect_confirmation_dialog(w, h, bytes(base), changed))
        self.assertFalse(power_osx.detect_confirmation_dialog(w, h, bytes(base), menu_open))
        self.assertFalse(power_osx.detect_menu_opened(w, h, bytes(base), bytes(base)))

        # An unmeasured Jaguar build (usb-mouse -> absolute=False) may use the verified visual diff
        # fallback (#45) when Full Keyboard Access is on; measured 6R73 uses its power key instead.
        self.sup.machine = SimpleNamespace(guest_os="macosx-10.2", meta={"os_version": "10.2.8", "os_build": "6R65"})
        self.sup.qmp = SimpleNamespace(send_key=AsyncMock(), key_event=AsyncMock(),
                                       execute=AsyncMock(return_value=[{"current": True, "absolute": False}]))
        self.sup.dump_frame = AsyncMock(side_effect=[
            (w, h, bytes(base)),
            (w, h, menu_open),
            (w, h, menu_sel),
            (w, h, modal),
            None,  # a missing frame breaks the pair
            (w, h, modal),
            (w, h, modal),
        ])
        self.assertTrue(await self.run_ui())
        self.assertEqual(self.sup.dump_frame.await_count, 7)
        self.assertEqual(self.keys(), [("down",), ("end",), ("up",), ("ret",), ("ret",)])
        self.assertIsNone(self.sup.power_failure)

        # Unchanged frames fail closed without pressing Return.
        self.sup.dump_frame = AsyncMock(side_effect=[(w, h, bytes(base)), (w, h, bytes(base))])
        self.sup.qmp.send_key.reset_mock()
        self.assertFalse(await self.run_ui())
        self.assertNotIn(("ret",), self.keys())

    async def test_ui_wait_requires_consecutive_positive_frames(self):
        self.sup._osx_power_state.side_effect = ["shutdown-selected", None, "shutdown-selected", "shutdown-selected"]
        with patch("retroboot.supervisor.asyncio.sleep", new=AsyncMock()):
            result = await Supervisor._osx_wait_power_state(self.sup, "native-test", {"shutdown-selected"})
        self.assertEqual(result, "shutdown-selected")
        self.assertEqual(self.sup._osx_power_state.await_count, 4)

    async def test_tiger_8s165_tablet_fallback_when_ctrl_f2_fails(self):
        w, h = 800, 600
        base = bytearray([210] * (w * h * 3))

        def paint(buf, x0, y0, x1, y1, r, g, b):
            out = bytearray(buf)
            for y in range(y0, y1):
                for x in range(x0, x1):
                    off = (y * w + x) * 3
                    out[off:off + 3] = bytes((r, g, b))
            return bytes(out)

        menu_open = paint(base, 12, 22, 180, 290, 245, 245, 245)
        menu_sel = paint(menu_open, 14, 244, 176, 266, 60, 120, 210)
        modal = paint(base, 200, 180, 600, 320, 240, 240, 240)

        self.sup.machine = SimpleNamespace(
            guest_os="macosx-10.4", meta={"os_version": "10.4.11", "os_build": "8S165"}, g5=False
        )
        self.sup.qmp = SimpleNamespace(
            send_key=AsyncMock(),
            key_event=AsyncMock(),
            execute=AsyncMock(side_effect=[[{"current": True, "absolute": True}], {}, {}, {}, {}]),
        )
        # Real _osx_power_state / _osx_wait_power_state against mocked power_osx.state and dump_frame:
        self.sup._osx_power_state = Supervisor._osx_power_state.__get__(self.sup, Supervisor)
        self.sup._osx_wait_power_state = Supervisor._osx_wait_power_state.__get__(self.sup, Supervisor)
        # Initial check -> None, Ctrl+F2 wait frames -> None, click poll -> menu_open,
        # End+Up -> menu_sel, Ret -> modal
        self.sup.dump_frame = AsyncMock(side_effect=[
            (w, h, bytes(base)),   # initial _osx_power_state
            (w, h, bytes(base)),   # Ctrl+F2 poll 1
            (w, h, bytes(base)),   # Ctrl+F2 poll 2
            (w, h, menu_open),     # click poll
            (w, h, menu_sel),      # End+Up poll
            (w, h, modal),         # Ret confirmation poll
            (w, h, modal),         # second measured confirmation
        ])
        clock2 = iter([0.0, 0.0, 9.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0])
        with patch("retroboot.supervisor.mono", side_effect=lambda: next(clock2)), \
                patch("retroboot.power_osx.menu_labels_match", side_effect=lambda *a, highlighted:
                      a[-1] == (menu_sel if highlighted else menu_open)), \
                patch("retroboot.power_osx.state", side_effect=lambda *a, **kw:
                      "shutdown-confirmation" if a[4] == modal else None):
            ok = await self.run_ui()
        self.assertTrue(ok)
        self.assertIsNone(self.sup.power_failure)
        self.assertEqual(self.keys(), [("down",), ("esc",), ("end",), ("up",), ("ret",), ("ret",)])
        # Verify click (22, 10) + pointer reset back to (24575, 24575)
        exec_calls = self.sup.qmp.execute.await_args_list
        self.assertEqual(len(exec_calls), 5)
        self.assertEqual(exec_calls[2].args[1]["events"][2], {"type": "btn", "data": {"down": True, "button": "left"}})
        self.assertEqual(exec_calls[4].args, ("input-send-event", {"events": [
            {"type": "abs", "data": {"axis": "x", "value": 24575}},
            {"type": "abs", "data": {"axis": "y", "value": 24575}},
        ]}))

    async def test_tiger_8s165_tablet_fallback_fails_closed_when_click_fails(self):
        w, h = 800, 600
        base = bytes([210] * (w * h * 3))
        self.sup.machine = SimpleNamespace(
            guest_os="macosx-10.4", meta={"os_version": "10.4.11", "os_build": "8S165"}, g5=False
        )
        self.sup.qmp = SimpleNamespace(
            send_key=AsyncMock(),
            key_event=AsyncMock(),
            execute=AsyncMock(side_effect=[[{"current": True, "absolute": True}], {}, {}, {}, {}]),
        )
        self.sup._osx_power_state = Supervisor._osx_power_state.__get__(self.sup, Supervisor)
        self.sup._osx_wait_power_state = Supervisor._osx_wait_power_state.__get__(self.sup, Supervisor)
        self.sup.dump_frame = AsyncMock(return_value=(w, h, base))
        clock = iter([0.0, 0.0, 9.0, 9.0, 12.0])
        with patch("retroboot.supervisor.mono", side_effect=lambda: next(clock)), \
                patch("retroboot.power_osx.state", return_value=None):
            ok = await self.run_ui()
        self.assertFalse(ok)
        self.assertEqual(self.sup.power_failure, "osx-ui")
        self.assertEqual(self.keys(), [("down",), ("esc",)])
        self.assertNotIn(("ret",), self.keys())
