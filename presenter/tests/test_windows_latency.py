"""Trace replay for the physical Windows pointer test."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from windows_latency import flip_times, summarize


def frame(start, **changes):
    damage = dict(stage="damage", us=start + 900, guest_pid=81, seq=9)
    submit = dict(stage="submit", us=start + 1300, guest_pid=81, seq=9, present=6, pending=0)
    sec, usec = divmod(start + 4100, 1_000_000)
    flip = dict(stage="flip", us=start + 4300, guest_pid=81, present=6, crtc=42,
                kernel_sec=sec, kernel_usec=usec, presenter_epoch_ms=100, output_epoch_ms=140)
    flip.update(changes)
    return [damage, submit, flip]


def replay(moves, events):
    return flip_times(moves, ["RBPRESENT " + json.dumps(e) for e in events])


class WindowsLatencyTest(unittest.TestCase):
    def test_kernel_clock_across_second(self):
        self.assertEqual(replay([(999000, 1000600)], frame(999000)), [4.1])

    def test_incomplete_or_ambiguous(self):
        d, s, f = frame(0)
        for group in ([s, f], [d, s], [d, d, s, f], [d, dict(s, pending=-1), f],
                      [d, dict(s, seq=10), f], [d, s, dict(f, present=7)],
                      [d, s, dict(f, guest_pid=80)], [d, s, dict(f, kernel_sec=99)],
                      [d, s, dict(f, kernel_usec=1000)], [dict(d, us=1700), s, f]):
            with self.subTest(group=group):
                self.assertEqual(replay([(0, 1600)], group), [None])
        self.assertIsNone(summarize([None])["median_ms"])
        self.assertEqual(summarize([None, 4, 6])["median_ms"], 5)

    def test_late_flip_cannot_attach_to_another_move(self):
        self.assertEqual(replay([(0, 1600), (4000, 5600)], frame(0)), [None, None])

    def test_output_changes(self):
        with self.assertRaises(ValueError):
            replay([(0, 1600), (6000, 7600)], frame(0) + frame(6000, crtc=77))


if __name__ == "__main__":
    unittest.main()
