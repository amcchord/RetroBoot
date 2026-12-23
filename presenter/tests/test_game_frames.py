"""Synthetic traces for physical and virtual gameplay frame measurements."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from game_frames import check_play, fewest_changes_in_second, measure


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
    def test_rolling_second_includes_quiet_edges_and_crosses_whole_seconds(self):
        self.assertIsNone(fewest_changes_in_second([], 0, 999999))
        self.assertEqual(fewest_changes_in_second([], 0, 1000000), 0)
        self.assertEqual(fewest_changes_in_second([1, 1000000], 1, 1000001), 2)
        self.assertEqual(fewest_changes_in_second([1000000, 1500000], 0, 2000000), 0)
        self.assertEqual(fewest_changes_in_second([10, 999999], 0, 2000000), 0)
        self.assertEqual(fewest_changes_in_second([100000, 1200000], 0, 2000000), 0)
        self.assertEqual(fewest_changes_in_second([100000, 1100000], 0, 2000000), 1)

    def test_reject_fallback_despite_smooth_play(self):
        events = [event for i in range(7) for event in frame(i, 990000 + i * 16666, str(i))]
        report = replay(events)
        check_play(report, (640, 480), True)
        with self.assertRaisesRegex(ValueError, "640x480, expected 320x240"):
            check_play(report, (320, 240))

    def test_require_every_refresh(self):
        events = [event for i in range(7) for event in frame(i, 990000 + i * 16666, str(i))]
        for missing in (1, 4, 6):
            truncated = events[:missing * 3] + events[(missing + 1) * 3:]
            with self.assertRaisesRegex(ValueError, "longest gap"):
                check_play(replay(truncated), every_refresh=True)
        events[6]["hash"] = events[3]["hash"]
        with self.assertRaisesRegex(ValueError, "repeated samples 1"):
            check_play(replay(events), every_refresh=True)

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
            self.assertEqual(result["max_gap_start_ms"], 23.332)
            self.assertEqual(result["max_gap_skipped_between_flips"], 1)
            self.assertEqual(result["max_gap_repeats"], 0)

    def test_longest_hold_is_separate_from_earlier_repeats(self):
        for virtual in [False, True]:
            events = [event for i, color in enumerate("AABBBBC")
                      for event in frame(i, 990000 + i * 16666, color, virtual)]
            # The first B after the change received no guest update.
            events[9]["seq"] = events[10]["seq"] = 2
            result = replay(events)
            self.assertEqual(result["max_gap_start_ms"], 23.332)
            self.assertEqual(result["max_gap_ms"], 66.664)
            self.assertEqual(result["max_gap_skipped_between_flips"], 0)
            self.assertEqual(result["max_gap_repeats"], 3)
            self.assertEqual(result["max_gap_repeats_with_damage"], 2)
            self.assertEqual(result["repeated_with_damage"], 3)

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
        self.assertEqual(result["max_gap_start_ms"], 0)
        self.assertEqual(result["max_gap_repeats_with_damage"], 1)

    def test_reject_unmatched_clocks(self):
        events = frame(1, 990000, "A") + frame(2, 1006666, "B")
        events[-1]["us"] += 20000
        with self.assertRaises(ValueError):
            replay(events)


if __name__ == "__main__":
    unittest.main()
