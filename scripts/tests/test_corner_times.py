"""When the four daily corners and cards readings happen. No network."""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import corner_times as ct
import private_corner_prices as c

DAY = datetime(2030, 1, 5, tzinfo=timezone.utc)


def at(hour, minute=0, day=0):
    return DAY + timedelta(days=day, hours=hour, minutes=minute)


class Times(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def saved(self, when, kickoffs, sharp=True):
        rows = [dict(parent_id=str(i), market="total_corners", kickoff=c.stamp(k)) for i, k in enumerate(kickoffs)]
        c.store(self.folder, dict(observed_at=c.stamp(when), window=c.stamp(when), lines=rows if sharp else []))

    def day(self, first=(0, 8)):
        """Every 15 minutes through the day, as the job does, saving a receipt at each reading."""
        out, t = [], at(6, first[1])
        while t < at(24):
            if ct.due(self.folder, t):
                out.append(t.strftime("%H:%M"))
                self.saved(t, [], sharp=False)
            t += timedelta(minutes=15)
        return out

    def test_the_readings_come_before_the_kick_offs(self):
        self.saved(at(18, day=-1), [at(12, 30)] * 8 + [at(15)] * 60 + [at(17, 30)] * 5 + [at(20)] * 3)
        self.assertEqual(self.day(), ["12:08", "13:53", "14:38", "17:08"])

    def test_a_full_afternoon_gets_a_line_up_reading_and_a_late_one(self):
        self.saved(at(18, day=-1), [at(15)] * 80 + [at(20)] * 2)
        self.assertEqual(self.day(), ["13:53", "14:38", "18:53", "19:38"])

    def test_never_more_than_four_and_none_after_the_last_kick_off(self):
        self.saved(at(18, day=-1), [at(h) for h in range(9, 22)])
        self.assertEqual(len(self.day()), 4)
        self.assertFalse(ct.due(self.folder, at(21, 10)))

    def test_no_reading_at_ten_past_nine_when_nothing_starts(self):
        self.saved(at(18, day=-1), [at(15)] * 5)
        self.assertFalse(ct.due(self.folder, at(21, 10)))

    def test_a_moved_kick_off_is_followed(self):
        self.saved(at(17, day=-1), [at(15)])
        self.saved(at(18, day=-1), [at(19)])
        self.assertEqual(self.day(), ["17:53", "18:38"])

    def test_an_unknown_day_gets_one_reading_at_midday(self):
        self.assertEqual(self.day(), ["12:08"])

    def test_cards_count_as_a_market_of_their_own(self):
        self.assertGreater(ct.value({at(15): 2}, [at(14, 40)]), ct.value({at(15): 1}, [at(14, 40)]))


if __name__ == "__main__":
    unittest.main()
