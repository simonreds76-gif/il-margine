"""15 Dec 2026: no covered match on Tuesday 15 or Wednesday 16 December, so their calendar files were never
written (an empty day equals the empty default). The Lab daily research job requires a calendar for every day it
checks and failed at 02:47 UK with "Insufficient verified match evidence"; it would keep failing on those days."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hosted_match_collect import fetch_calendars
from hosted_match_store import PREFIX
from test_hosted_match_collection import Store


class Reader:
    def get(self, route, params=None):
        return {"results": [], "next": None}


class EmptyDays(unittest.TestCase):
    def test_a_day_with_no_fixtures_is_still_written(self):
        store = Store()
        fetch_calendars(store, Reader(), [1], date(2026, 12, 15), date(2026, 12, 16))
        for day in ("2026-12-15", "2026-12-16"):
            self.assertEqual(store.get(PREFIX + "calendar/" + day + ".json"), {"fixtures": []})

    def test_an_unchanged_day_is_not_written_again(self):
        store = Store()
        fetch_calendars(store, Reader(), [1], date(2026, 12, 15), date(2026, 12, 15))
        writes = []
        store.put = lambda path, obj, replace=True: writes.append(path)
        fetch_calendars(store, Reader(), [1], date(2026, 12, 15), date(2026, 12, 15))
        self.assertEqual(writes, [])


if __name__ == "__main__":
    unittest.main()
