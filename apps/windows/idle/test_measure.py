"""Run with python3 -m unittest discover -s apps/windows/idle."""
import unittest

from measure import rates


class TestRates(unittest.TestCase):
    def test_workers_are_matched_by_id_and_wait_is_separate(self):
        old = {"9": (3, 2), "12": (5, 0)}
        new = {"12": (5.5, 1), "9": (4, 2.5)}
        self.assertEqual(rates(old, new, 2), dict(
            tcg=0.75, per_thread={"9": 0.5, "12": 0.25}, wait=0.75))

    def test_changed_or_missing_workers_and_reset_counters(self):
        for end in ({}, {"11": (4, 2)}, {"9": (1, 0)}):
            with self.assertRaises(RuntimeError):
                rates({"9": (3, 2)}, end, 2)
