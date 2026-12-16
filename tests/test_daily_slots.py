"""Backup clock: jobs started every 15 minutes run only when a UK slot is due and not done."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import daily_slots as d  # noqa: E402


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


SOFT = ('08:15', '14:15', '20:15')


class DueSlot(unittest.TestCase):
    def test_before_first_slot_nothing_due_after_yesterdays_grace(self):
        self.assertIsNone(d.due_slot(utc(2026, 12, 16, 7, 0), SOFT, [], grace_hours=5))

    def test_slot_passed_and_not_done_is_due(self):
        self.assertEqual(d.due_slot(utc(2026, 12, 16, 8, 17), SOFT, [], grace_hours=5), utc(2026, 12, 16, 8, 15))

    def test_slot_done_is_not_due(self):
        self.assertIsNone(d.due_slot(utc(2026, 12, 16, 8, 32), SOFT, [utc(2026, 12, 16, 8, 16)], grace_hours=5))

    def test_done_before_the_slot_does_not_count(self):
        done = [utc(2026, 12, 15, 21, 57)]
        self.assertEqual(d.due_slot(utc(2026, 12, 16, 8, 30), SOFT, done, grace_hours=5), utc(2026, 12, 16, 8, 15))

    def test_missed_slot_past_grace_is_dropped(self):
        self.assertIsNone(d.due_slot(utc(2026, 12, 16, 13, 30), SOFT, [], grace_hours=5))

    def test_uk_summer_time(self):
        # 08:15 UK in July is 07:15 UTC.
        self.assertEqual(d.due_slot(utc(2027, 7, 1, 7, 20), SOFT, [], grace_hours=5), utc(2027, 7, 1, 7, 15))

    def test_late_evening_slot_carries_past_midnight(self):
        self.assertEqual(d.due_slot(utc(2026, 12, 17, 0, 30), SOFT, [], grace_hours=5), utc(2026, 12, 16, 20, 15))

    def test_bad_slot_is_refused(self):
        with self.assertRaises(ValueError):
            d.due_slot(utc(2026, 12, 16, 9, 0), ('25:00',), [], grace_hours=5)


if __name__ == '__main__':
    unittest.main()
