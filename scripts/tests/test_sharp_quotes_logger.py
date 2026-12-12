"""Saturday sharp-book logger: Crown and SBO quotes from the free sharp feed, changes only (11 Dec 2026)."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sharp_quotes_logger as sq

NOW = datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc)


def event(i, hours, status="scheduled"):
    return {"id": f"evt_{i}", "league": {"id": "lg_T9268DXK", "name": "ENPL"}, "home_team": {"name": f"H{i}"},
            "away_team": {"name": f"A{i}"}, "scheduled_at": (NOW + timedelta(hours=hours)).isoformat().replace("+00:00", "Z"),
            "status": status}


def quote(book="crown", price=2.0, as_of="2026-12-12T10:59:00Z", line=None, market="1x2"):
    return {"bookmaker": book, "market_type": market, "period": "full_time", "line": line,
            "prices": {"home": price, "away": 3.0}, "status": "open", "as_of": as_of}


class Selection(unittest.TestCase):
    def test_only_upcoming_matches_within_the_window_in_batches_of_20(self):
        events = [event(i, 1 + i % 5) for i in range(45)] + [event(99, -1), event(98, 2, "live"), event(97, 30)]
        chosen = sq.upcoming(events, NOW, hours=8)
        self.assertEqual(len(chosen), 45)
        self.assertEqual([len(b) for b in sq.batches([e["id"] for e in chosen])], [20, 20, 5])


class Changes(unittest.TestCase):
    def test_a_quote_is_written_the_first_time_and_again_only_when_it_changes(self):
        seen = {}
        first = sq.changes({"evt_1": [quote(), quote("sbobet")]}, seen, NOW)
        self.assertEqual(len(first), 2)
        self.assertEqual(sq.changes({"evt_1": [quote(), quote("sbobet")]}, seen, NOW), [])
        moved = sq.changes({"evt_1": [quote(price=1.95, as_of="2026-12-12T11:00:30Z"), quote("sbobet")]}, seen, NOW)
        self.assertEqual([(r["bookmaker"], r["prices"]["home"]) for r in moved], [("crown", 1.95)])
        self.assertEqual(moved[0]["seen_at"], "2026-12-12T11:00:00Z")
        self.assertEqual(moved[0]["event_id"], "evt_1")

    def test_batch_answers_in_either_shape_are_read(self):
        body = {"data": [{"event_id": "evt_1", "odds": {"as_of": "x", "odds": [quote()]}},
                         {"event_id": "evt_2", "odds": [quote("sbobet")]}, {"event_id": "evt_3", "error": {"code": "x"}}]}
        got = sq.quotes_by_event(body)
        self.assertEqual(sorted(got), ["evt_1", "evt_2"])


class Budget(unittest.TestCase):
    def test_the_run_stops_before_the_daily_allowance(self):
        self.assertTrue(sq.within_budget(4400, 2))
        self.assertFalse(sq.within_budget(4499, 2))


class Saving(unittest.TestCase):
    def test_rows_are_saved_as_compressed_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = sq.save_chunk(Path(tmp), NOW, [{"a": 1}, {"a": 2}])
            self.assertEqual(len(gzip.decompress(path.read_bytes()).decode().splitlines()), 2)
            self.assertIsNone(sq.save_chunk(Path(tmp), NOW, []))


if __name__ == "__main__":
    unittest.main()


class AllLeagues(unittest.TestCase):
    def test_discovery_reads_every_league_across_pages(self):
        pages = {"": {"data": [event(1, 2)], "page": {"next_cursor": "c2"}},
                 "c2": {"data": [event(2, 3)], "page": {"next_cursor": None}}}
        calls = []

        def get(path, params):
            calls.append(dict(params))
            return 200, pages[params.get("cursor", "")]

        found = sq.discover_all(get, ["2026-12-12"])
        self.assertEqual(sorted(found), ["evt_1", "evt_2"])
        self.assertTrue(all("league" not in c for c in calls))

    def test_poll_gap_stretches_so_the_day_fits_the_allowance(self):
        # 20 batches a poll, 4,000 calls left, 4 hours left: 200 polls fit, so one every 72 seconds
        self.assertEqual(sq.poll_gap(batches=20, calls_left=4000, seconds_left=4 * 3600, floor=30), 72)
        self.assertEqual(sq.poll_gap(batches=2, calls_left=4000, seconds_left=4 * 3600, floor=30), 30)


class NetworkErrors(unittest.TestCase):
    def test_a_timeout_is_counted_not_fatal(self):
        def send():
            raise TimeoutError("timed out")
        self.assertEqual(sq.answer(send), (0, {}))

    def test_a_good_answer_passes_through(self):
        class R:
            status_code = 200
            def json(self):
                return {"data": []}
        self.assertEqual(sq.answer(lambda: R()), (200, {"data": []}))


class AutoResume(unittest.TestCase):
    def test_the_workflow_restarts_the_logger_until_its_end_time(self):
        wf = (Path(__file__).resolve().parents[2] / ".github/workflows/sharp-quotes-test.yml").read_text("utf-8")
        self.assertIn("SHARP_DEADLINE", wf)
        self.assertIn("Logger stopped early; restarting", wf)
