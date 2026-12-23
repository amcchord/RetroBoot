"""Synthetic traces for physical and virtual gameplay frame measurements."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from game_frames import measure


def frame(n, stamp, color, virtual=False):
    common = dict(guest_pid=90, present=n)
    grid = dict(stage="game-grid", seq=n, crtc=5, guest=[640, 480], viewport=[0, 0, 640, 480],
                hash=color, hash_us=35, us=stamp-1300, **common)
    submit = dict(stage="submit", seq=n, pending=1, scene=1, us=stamp-1200, **common)
    if virtual:
        flip = dict(stage="virtual-flip", due_us=stamp, period_us=16666, us=stamp+5, **common)
    else:
        flip = dict(stage="flip", us=stamp+5, kernel_sec=stamp//1000000,
                    kernel_usec=stamp%1000000, kernel_seq=stamp//16666,
                    presenter_epoch_ms=2, output_epoch_ms=8, crtc=5, **common)
    return [grid, submit, flip]


def replay(events):
    return measure(["RBPRESENT " + json.dumps(e) for e in events], 1000000, 1100000)


class GameFramesTest(unittest.TestCase):
    def test_repeats_and_missed_refreshes(self):
        for virtual in [False, True]:
            events = (frame(1, 990000, "A", virtual) + frame(2, 1006666, "A", virtual)
                      + frame(3, 1023332, "B", virtual) + frame(4, 1056664, "A", virtual)
                      + frame(5, 1073330, "C", virtual) + frame(6, 1089996, "C", virtual))
            result = replay(events)
            self.assertEqual(result["flips"], 5)
            self.assertEqual(result["changed"], 3)
            self.assertEqual(result["repeated_with_damage"], 2)
            self.assertEqual(result["repeated_without_damage"], 0)
            self.assertEqual(result["changed_per_second"], 30)
            self.assertEqual(result["skipped_between_flips"], 1)
            self.assertEqual(result["max_gap_ms"], 33.332)

    def test_repeated_frame_with_no_new_damage_message(self):
        events = frame(1, 990000, "A") + frame(2, 1006666, "A")
        events[3]["seq"] = events[4]["seq"] = 1
        result = replay(events)
        self.assertEqual(result["repeated_without_damage"], 1)
        self.assertEqual(result["repeated_with_damage"], 0)

    def test_reject_missing_or_different_pixels(self):
        for change in [{"guest_pid": 42}, {"seq": 8}, {"guest": [800, 600]}, {"crtc": 6}]:
            events = frame(1, 990000, "A") + frame(2, 1006666, "B")
            events[3].update(change)
            with self.assertRaises(ValueError):
                replay(events)
        with self.assertRaises(ValueError):
            replay(frame(1, 990000, "A") + frame(2, 1006666, "B")[1:])

    def test_include_stalls_at_window_edges(self):
        result = replay(frame(1, 990000, "A") + frame(2, 1006666, "A"))
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["max_gap_ms"], 100)

    def test_reject_unmatched_clocks(self):
        events = frame(1, 990000, "A") + frame(2, 1006666, "B")
        events[-1]["us"] += 20000
        with self.assertRaises(ValueError):
            replay(events)


if __name__ == "__main__":
    unittest.main()
