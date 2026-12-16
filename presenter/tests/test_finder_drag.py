import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import finder_drag


class FinderDrag(unittest.TestCase):
    def setUp(self):
        self.motion = dict(start=3_000_000, end=3_100_000, moves=[(3_000_000, 1), (3_017_000, 2)],
                           size=[1920, 1080], y=80, step=12)
        self.trace = []
        for n, (ts, edge) in enumerate([(2_800_000, 1), (3_030_000, 2), (3_046_667, 2), (3_080_000, 3)]):
            key = dict(crtc=1, guest_pid=21, presenter_epoch_ms=10, output_epoch_ms=20, present=n)
            self.trace.extend([
                dict(stage="damage", us=ts - 9000, seq=n, guest_pid=21),
                dict(stage="submitted-samples", seq=n, us=ts - 3000, native_row=[0, 330, 12, 4],
                     geometry_qualified=True, flip_expected=True, format="XRGB8888", cursor_overlap=False, viewport=[0, 0, 1920, 1080],
                     rgb=["004488"] * edge + ["ffffff"] * (4 - edge), **key),
                dict(stage="submit", us=ts - 2900, seq=n, guest_pid=21, present=n),
                dict(stage="flip", us=ts + 400, kernel_sec=ts // 1000000, kernel_usec=ts % 1000000,
                     kernel_seq=[100, 114, 115, 117][n], **key),
            ])

    def report(self):
        return finder_drag.analyze(self.motion, ("RBPRESENT " + json.dumps(t) for t in self.trace))

    def test_counts_window_changes_and_uses_kernel_time(self):
        report = self.report()
        self.assertEqual(report["changes"], 2)
        self.assertEqual(report["repeats"], 1)
        self.assertEqual(report["longest_hold"], 3)
        self.assertEqual(report["holds_over_three_refreshes"], 0)
        self.assertEqual(report["refreshes_without_flip"], 1)
        self.assertEqual(report["input_to_flip_ms"]["p50"], 30)
        self.assertEqual(report["damage_to_flip_ms"]["p99"], 9)

    def test_right_edge(self):
        for row in self.trace[1::4]:
            pos = finder_drag.edge(row["rgb"])
            row["rgb"] = ["eeeeee"] * (pos + 1) + ["005588"] * (3 - pos)
        lines = ("RBPRESENT " + json.dumps(t) for t in self.trace)
        self.assertEqual(finder_drag.analyze(self.motion, lines, right=True)["changes"], 2)

    def test_ambiguous_position_omitted(self):
        self.motion["moves"].append((3_025_000, 1))
        self.assertEqual(self.report()["input_to_flip_ms"]["n"], 1)

    def test_wrong_output_or_cursor(self):
        for field, value in (("crtc", 2), ("seq", 65536), ("cursor_overlap", True),
                             ("viewport", [0, 0, 800, 600]), ("geometry_qualified", False),
                             ("format", "RGB565"), ("input_events", 1), ("flip_expected", False),
                             ("presenter_epoch_ms", 20), ("output_epoch_ms", 30)):
            with self.subTest(field), self.assertRaises(ValueError):
                self.setUp()
                self.trace[5][field] = value
                self.report()

    def test_wrong_clock_or_out_of_order_flip(self):
        self.trace[7]["us"] += 1_000_000
        with self.assertRaises(ValueError):
            self.report()
        self.trace[7]["us"] -= 1_000_000
        self.trace[11]["kernel_seq"] = 114
        with self.assertRaises(ValueError):
            self.report()

    def test_short_motion_does_not_validate_a_full_sweep(self):
        self.motion["moves"].append((3_090_000, 60))
        with self.assertRaises(ValueError):
            self.report()

    def test_missing_sample(self):
        del self.trace[5]
        with self.assertRaises(ValueError):
            self.report()

    def test_missing_reference(self):
        del self.trace[3]
        with self.assertRaises(ValueError):
            self.report()


if __name__ == "__main__":
    unittest.main()
