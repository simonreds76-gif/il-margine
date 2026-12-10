"""goaloo refuses cloud servers (HTTP 403 from GitHub on 10 Dec 2026) but answers from the PC. The atlas job falls back
to the calendar copy the PC saves, if it is fresh; otherwise it fails as before."""
import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import football_atlas_update as A

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
URL = "https://football.goaloo.com/jsData/matchResult/json/2026-2027/s36_en.json"


def refused(url):
    raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)


class PcCopy(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def save(self, hours_old):
        path = self.folder / "2026-2027" / "s36_en.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"savedAt": (NOW - timedelta(hours=hours_old)).isoformat(), "url": URL,
                                    "payload": {"TeamInfo": [], "ScheduleList": []}}))

    def test_goaloo_answering_is_used_first(self):
        fetch = A.calendar_fetcher(primary=lambda url: {"live": True}, folder=self.folder, now=NOW)
        self.assertEqual(fetch(URL), {"live": True})

    def test_a_refusal_uses_a_fresh_pc_copy(self):
        self.save(hours_old=5)
        fetch = A.calendar_fetcher(primary=refused, folder=self.folder, now=NOW)
        self.assertEqual(fetch(URL), {"TeamInfo": [], "ScheduleList": []})

    def test_a_stale_or_missing_copy_still_fails(self):
        with self.assertRaises(Exception):
            A.calendar_fetcher(primary=refused, folder=self.folder, now=NOW)(URL)
        self.save(hours_old=40)
        with self.assertRaisesRegex(RuntimeError, "PC copy"):
            A.calendar_fetcher(primary=refused, folder=self.folder, now=NOW)(URL)

    def test_without_a_folder_nothing_changes(self):
        with self.assertRaises(urllib.error.HTTPError):
            A.calendar_fetcher(primary=refused, folder=None, now=NOW)(URL)


    def test_the_weekly_job_goes_through_the_same_fallback(self):
        source = (Path(__file__).resolve().parents[1] / "football_atlas_weekly.py").read_text(encoding="utf-8")
        self.assertIn("fetcher=legacy.calendar_fetcher(primary=calendar_fetch)", source)


if __name__ == "__main__":
    unittest.main()
