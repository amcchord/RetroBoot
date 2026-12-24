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


def comparison(n, before, after, pairs, virtual=False):
    grid, submit, flip = frame(n, 990000 + n * 16666, None, virtual)
    del grid["hash"], grid["hash_us"]
    submit["pending"] = n % 2
    grid.update(stage="game-compare", before=before, after=after, pairs=pairs,
                compare_us=4, front=1 - n % 2, pending=n % 2)
    return [grid, submit, flip]


class GameFramesTest(unittest.TestCase):
    def test_compared_buffers_keep_repeats_and_last_pixel_changes(self):
        for virtual in (False, True):
            events = (comparison(0, 4, 5, 1, virtual) + comparison(1, 5, 5, 512, virtual)
                      + comparison(2, 5, 3, 1, virtual) + comparison(3, 3, 4, 512, virtual))
            report = replay(events)
            self.assertTrue(report["first_frame"]["repeated"])
            self.assertEqual(report["changed"], 2)
            self.assertEqual(report["repeated_with_damage"], 1)
            self.assertEqual(report["sample_method"], "compare")
            self.assertEqual(report["median_pairs"], 512)
            self.assertEqual(report["max_sample_us"], 4)

    def test_adaptive_comparison_requires_an_extra_display_pair(self):
        events = []
        pair = [640 * 61 // 480, 480 * 39 // 300, 0xff, 0x400]
        for n in range(7):
            rows = comparison(n, 6, 6 if n in (1, 2) else 7, 512)
            rows[0].update(localized=pair if n == 1 else [], source_changes=0 if n < 3 else 1)
            events += rows
        report = replay(events)
        self.assertEqual(report["sample_method"], "adaptive")
        self.assertEqual(report["changed"], 5)
        self.assertEqual(report["fixed_grid_repeats"], 2)
        self.assertEqual(report["localized_changes"], 1)
        self.assertEqual(report["first_changed_with_same_source"],
                         dict(x=pair[0], y=pair[1], before=255, after=1024,
                              flip_offset_us=6666, pairs=512))
        with self.assertRaises(ValueError):
            check_play(report, every_refresh=True)
        events[6]["localized"] = pair
        check_play(replay(events), every_refresh=True)
        for invalid in (None, 1, {}, [1], [0, 0, 0, 1], pair[:2] + [1, 1],
                        pair[:2] + [True, 1], pair[:2] + [0, 1 << 24]):
            events[6]["localized"] = invalid
            with self.assertRaisesRegex(ValueError, "localized"):
                replay(events)
        events[6]["localized"] = pair
        events[9]["localized"] = pair
        with self.assertRaisesRegex(ValueError, "localized"):
            replay(events)
        del events[9]["localized"]
        with self.assertRaisesRegex(ValueError, "sampling changed"):
            replay(events)
        events[9]["localized"] = []
        events[3]["compare_us"] = 1001
        with self.assertRaisesRegex(ValueError, "Incomplete RGB"):
            replay(events)

    def test_source_samples_explain_repeats_without_changing_results(self):
        events = comparison(0, 6, 7, 1)
        for n, source in enumerate((0, 512, -1, None, 1), 1):
            rows = comparison(n, 7, 7 if n < 5 else 9, 512)
            if source is not None:
                rows[0]["source_changes"] = source
            events += rows
        result = replay(events)
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["source_pairs"], 3)
        self.assertEqual(result["source_changed"], 2)
        self.assertIsNone(result["max_source_gap_ms"])
        self.assertEqual(result["changed_with_same_source"], 0)
        self.assertIsNone(result["first_changed_with_same_source"])
        self.assertEqual(result["repeated_with_same_source"], 1)
        self.assertEqual(result["repeated_with_changed_source"], 1)
        self.assertEqual(result["repeated_unknown_source"], 2)
        self.assertEqual(result["repeated_with_damage"], 4)
        with self.assertRaises(ValueError):
            check_play(result, every_refresh=True)
        for invalid in (-2, 513, False, "0", None):
            events[3]["source_changes"] = invalid
            with self.assertRaisesRegex(ValueError, "guest grid"):
                replay(events)

    def test_one_filtered_pixel_with_identical_source_samples(self):
        events = comparison(0, 4, 5, 1)
        for n in range(1, 7):
            rows = comparison(n, 0x3f1b0b, 0x3e1b0b, 511 if n == 3 else 1)
            rows[0]["source_changes"] = 0 if n == 3 else 100
            events += rows
        report = replay(events)
        self.assertEqual(report["changed"], 6)
        self.assertEqual(report["source_changed"], 5)
        self.assertEqual(report["changed_with_same_source"], 1)
        self.assertEqual(report["max_source_gap_ms"], 33.332)
        self.assertEqual(report["first_changed_with_same_source"],
                         dict(flip_offset_us=39998, pairs=511, before=0x3f1b0b, after=0x3e1b0b))
        check_play(report, every_refresh=True)

    def test_incomplete_or_unrelated_comparisons_fail(self):
        for index, change in ((3, {"pairs": 511}), (3, {"pairs": 513}), (3, {"before": -1}),
                              (3, {"after": 1 << 24}), (3, {"compare_us": 1001}),
                              (3, {"front": 1}), (4, {"pending": 0}), (1, {"pending": 1}),
                              (2, {"output_epoch_ms": 7}), (2, {"crtc": 8})):
            events = comparison(0, 4, 5, 1) + comparison(1, 5, 5, 512)
            events[index].update(change)
            with self.assertRaises(ValueError):
                replay(events)
        for prior in (frame(0, 990000, "hash"), comparison(0, 1, 2, 2)):
            with self.assertRaises(ValueError):
                replay(prior + comparison(3, 2, 3, 1))

    def test_damage_messages_include_coalesced_updates_from_this_guest(self):
        events = frame(0, 990000, "A")
        for seq, (us, pid) in enumerate(((999999, 90), (1000000, 90), (1000001, 89),
                                          (1002000, 90), (1003300, 90))):
            events.append(dict(stage="damage", us=us, guest_pid=pid, seq=seq))
        events += frame(4, 1006666, "B")
        events.append(dict(stage="damage", us=1100000, guest_pid=90, seq=5))
        result = replay(events)
        self.assertEqual(result["damage_messages"], 3)
        self.assertEqual(result["flips"], 1)

    def test_refresh_estimate_counts_skipped_ticks(self):
        events = [e for n in (0, 1, 3, 4) for e in frame(n, 990000 + n * 16666, str(n))]
        result = replay(events)
        self.assertEqual(result["observed_refresh_hz"], 60.002)
        self.assertEqual(result["skipped_between_flips"], 1)
        self.assertIsNone(result["fewest_flips_in_second"])
        self.assertIsNone(replay(events[:6])["observed_refresh_hz"])

    def test_fractional_refresh_can_have_59_changes_without_skips(self):
        events = []
        for n in range(130):
            records = frame(n, 990000 + n * 16683, str(n))
            records[-1]["kernel_seq"] = n
            events.extend(records)
        result = measure(["RBPRESENT " + json.dumps(e) for e in events], 1000000, 3100000)
        self.assertEqual(result["observed_refresh_hz"], 59.941)
        self.assertEqual(result["fewest_flips_in_second"], 59)
        self.assertEqual(result["fewest_changes_in_second"], 59)
        check_play(result, every_refresh=True)

    def test_first_flip_can_already_be_pending_at_start(self):
        for virtual in (False, True):
            a = frame(1, 983834, "A", virtual)
            b = frame(2, 1000500, "A", virtual)
            c = frame(3, 1017166, "B", virtual)
            result = replay(a + b + c)
            self.assertEqual(result["first_frame"], dict(
                submit_offset_us=-700, flip_offset_us=500, repeated=True))
            self.assertEqual((result["changed"], result["flips"]), (1, 2))
            with self.assertRaisesRegex(ValueError, "repeated samples 1"):
                check_play(result, every_refresh=True)
            later = replay(a + frame(2, 1006666, "B", virtual))
            self.assertEqual(later["first_frame"], dict(
                submit_offset_us=5466, flip_offset_us=6666, repeated=False))

    def test_damage_while_flip_pending_belongs_to_next_submission(self):
        a = frame(1, 990000, "A")
        b = frame(2, 1006666, "B")
        c = frame(3, 1023332, "C")
        first = dict(stage="damage", us=1001000, guest_pid=90, seq=2)
        second = dict(stage="damage", us=1006100, guest_pid=90, seq=3)
        result = replay(a + [first] + b[:2] + [second, b[2]] + c)
        # B waits on an update, C waits on the previous flip callback.
        ready = result["ready_to_submit_ms"]
        self.assertEqual(ready["count"], 2)
        self.assertEqual(ready["maximum"], (1022132 - 1006671) / 1000)
        self.assertEqual(ready["median"], (4466 + 15461) / 2000)
        self.assertEqual(result["damage_to_flip_ms"]["maximum"], 17.232)

    def test_output_costs_exclude_sampling_and_follow_the_completed_frame(self):
        prior = frame(1, 990000, "A")
        current = frame(2, 1006666, "B")
        damage = dict(stage="damage", us=1001000, seq=2, guest_pid=90)
        events = prior + [damage] + current
        self.assertIsNone(replay(events)["scale_ms"])
        current[0].update(us=1005470, hash_us=750)
        current[1].update(scale_us=1200, flush_us=610)
        result = replay(events)
        self.assertEqual(result["ready_to_submit_ms"]["median"], 4.466)
        self.assertEqual(result["scale_ms"]["median"], 1.2)
        self.assertEqual(result["flush_ms"]["median"], 0.61)
        damage["seq"] = 1
        self.assertIsNone(replay(events)["flush_ms"])
        damage["seq"] = 2
        for cost in (-1, True, None):
            current[1]["scale_us"] = cost
            with self.assertRaises(ValueError):
                replay(events)

    def test_missing_or_unrelated_damage_has_no_timing(self):
        for virtual in (False, True):
            for seq, pid in [(1, 90), (2, 51), (2, 90)]:
                if not virtual and (seq, pid) == (2, 90):
                    continue
                damage = dict(stage="damage", us=1001000, seq=seq, guest_pid=pid)
                result = replay(frame(1, 990000, "A", virtual) + [damage] +
                                frame(2, 1006666, "B", virtual))
                self.assertIsNone(result["ready_to_submit_ms"])
                self.assertIsNone(result["damage_to_flip_ms"])
                self.assertEqual(result["changed"], 1)
        result = replay(frame(1, 990000, "A") + frame(2, 1006666, "B"))
        self.assertIsNone(result["ready_to_submit_ms"])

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
