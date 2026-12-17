"""Replay Linux presenter logs against synthetic QMP counter samples."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from windows_frames import report


def sample(i):
    return [10 + i / 4, dict(swaps=55 + i * 20, readbacks=60 + i * 25)]


def frame(n, stamp, seq=None, **changes):
    submit = dict(stage="submit", scene=1, guest_pid=91, pending=0, us=stamp - 600,
                  present=n, seq=n if seq is None else seq)
    sec, usec = divmod(stamp, 1_000_000)
    flip = dict(stage="flip", guest_pid=91, present=n, us=stamp + 100, crtc=40,
                kernel_sec=sec, kernel_usec=usec, presenter_epoch_ms=2, output_epoch_ms=4)
    flip.update(changes)
    return [submit, flip]


def replay(events):
    return report([sample(i) for i in range(9)],
                  ["RBPRESENT " + json.dumps(e) for e in events])


class WindowsFramesTest(unittest.TestCase):
    def test_render_vs_display(self):
        events = (frame(1, 9_999_999) + frame(2, 10_000_000) +
                  frame(3, 10_016_650, seq=2) + frame(4, 10_033_300) +
                  frame(5, 10_049_950) + frame(6, 12_000_000))
        result = replay(events)
        self.assertEqual(result["swaps_per_second"], 80)
        self.assertEqual(result["swaps_per_interval"], [80, 80])
        self.assertEqual(result["readbacks"], 200)
        self.assertEqual(result["page_flip"]["count"], 3)
        self.assertEqual(result["page_flip"]["updates_per_second"], 1.5)
        self.assertEqual(result["page_flip"]["p95_ms"], 33.3)

    def test_unmatched_ignored(self):
        s, f = frame(1, 10_000_000)
        for group in [[f], [s], [dict(s, scene=0), f], [dict(s, pending=-1), f],
                      [s, dict(f, present=3)], [dict(s, guest_pid=92), f]]:
            self.assertEqual(replay(group + frame(2, 10_100_000))["page_flip"]["count"], 1)

    def test_invalid_clock_or_output(self):
        for change in [dict(crtc=44), dict(output_epoch_ms=55), dict(us=10_580_000),
                       dict(kernel_usec=496000)]:
            with self.assertRaises(ValueError):
                replay(frame(1, 10_000_000) + frame(2, 10_500_000, **change))
        with self.assertRaises(ValueError):
            replay([])

    def test_reset_gap_or_short_window(self):
        for indexes in ([1], [1, 2, 3, 4, 6], [1, 2, 3, 4, 2]):
            with self.assertRaises(ValueError):
                report([sample(i) for i in indexes])
        rows = [sample(i) for i in range(5)]
        rows[-1][1]["swaps"] = 0
        with self.assertRaises(ValueError):
            report(rows)


if __name__ == "__main__":
    unittest.main()
