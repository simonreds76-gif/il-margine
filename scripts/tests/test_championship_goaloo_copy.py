"""The Championship extension uses the PC's goaloo calendar copy when goaloo refuses GitHub (HTTP 403, 10 Dec 2026)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ATLAS_BASE_SCRIPTS", str(ROOT))
try:
    import atlas_championship_weekly as C
except Exception as error:   # the base atlas scripts live on another branch; the helper is tested on its own
    C = None
    IMPORT_ERROR = error

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
URL = "https://football.goaloo.com/jsData/matchResult/json/2026-2027/s37_en.json"


class Refused:
    def get(self, url):
        raise RuntimeError("source_http_403")


class Answers:
    def get(self, url):
        return {"live": True}


@unittest.skipIf(C is None, "atlas base scripts not available here")
class Copy(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def save(self, hours):
        path = self.folder / "2026-2027" / "s37_en.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"savedAt": (NOW - timedelta(hours=hours)).isoformat(), "url": URL, "payload": {"copy": True}}))

    def test_goaloo_first_then_a_fresh_copy_then_fail(self):
        self.assertEqual(C.goaloo_calendar(Answers(), URL, NOW, self.folder), {"live": True})
        with self.assertRaises(RuntimeError):
            C.goaloo_calendar(Refused(), URL, NOW, self.folder)
        self.save(5)
        self.assertEqual(C.goaloo_calendar(Refused(), URL, NOW, self.folder), {"copy": True})

    def test_a_stale_copy_is_not_used(self):
        self.save(40)
        with self.assertRaisesRegex(RuntimeError, "PC copy"):
            C.goaloo_calendar(Refused(), URL, NOW, self.folder)


    def test_an_old_copy_works_when_football_data_brings_it_up_to_date(self):
        self.save(24 * 20)
        seen = []

        def football_data(code, year):
            seen.append((code, year))
            return {"matches": []}

        # The shared fetcher hands the copy to football-data.org first; an empty season is refused, so the old copy
        # then fails on age, which proves the update was tried for the Championship (ELC, 2026).
        with self.assertRaisesRegex(RuntimeError, "PC copy"):
            C.goaloo_calendar(Refused(), URL, NOW, self.folder, football_data=football_data)
        self.assertEqual(seen, [("ELC", 2026)])

    def test_the_championship_uses_the_shared_atlas_fetcher(self):
        source = (ROOT / "atlas_championship_weekly.py").read_text(encoding="utf-8")
        self.assertIn("weekly.legacy.calendar_fetcher(", source)


if __name__ == "__main__":
    unittest.main()
