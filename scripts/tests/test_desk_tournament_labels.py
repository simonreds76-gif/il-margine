"""Archived tournament labels are presentation data, independent of Desk pricing."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_tennis_sharp_feed import event
import tennis_sharp_feed as pilot
import desk_tournament_labels as labels


STAMP = "2026-12-13T15:22:14.518331+00:00"
START = "2026-12-13T18:30:00+00:00"
GENERIC = {"id": "100", "fixture": "fixture", "tour": "Challenger", "league": "ATP Challenger",
           "home": "Mathys Erhard", "away": "João Lucas Reis da Silva", "start": START}


def schedule(name="La Paz", start=START, observed="2026-12-12T23:52:11+00:00"):
    return {"observed": observed, "checked": observed, "day": "2026-12-13", "tours": {"ATP": [
        {"name": name, "matches": [{"home": "Joao Lucas Reis da Silva", "away": "Mathys Erhard", "start": start}]}
    ]}}


class TournamentLabels(unittest.TestCase):
    def project(self, programs=(), hints=None, rows=None):
        latest = {"observed": STAMP, "listings": rows or {"100": GENERIC}}
        return labels.project(latest, programs, hints or {})

    def test_named_raw_league_has_priority_and_record_is_not_changed(self):
        named = dict(GENERIC, league="ATP Challenger Helsinki - R1")
        self.assertEqual(self.project([schedule()], rows={"100": named}),
                         {"observed": STAMP, "current": 1, "missing": 0, "labels": {}})
        self.assertEqual(GENERIC["league"], "ATP Challenger")

    def test_existing_event_metadata_precedes_saved_schedule(self):
        self.assertEqual(self.project([schedule()], {"100": {"name": "Helsinki Open", "city": "Helsinki"}})
                         ["labels"]["100"], {"fixture": "fixture", "start": START,
                                             "league": "ATP Challenger Helsinki Open", "city": "Helsinki"})

    def test_saved_schedule_matches_reversed_pair_accents_and_close_time(self):
        match = self.project([schedule(start="2026-12-13T18:40:00Z")])["labels"]["100"]
        self.assertEqual(match, {"fixture": "fixture", "start": START,
                                 "league": "ATP Challenger La Paz", "city": "La Paz"})

    def test_missing_ambiguous_future_and_wrong_time_stay_unlabelled(self):
        for programmes in ([], [schedule(), schedule("Berlin")],
                           [schedule(observed="2026-12-13T15:23:00Z")],
                           [schedule(start="2026-12-14T18:46:00Z")]):
            with self.subTest(programmes=programmes):
                self.assertEqual(self.project(programmes)["missing"], 1)

    def test_projection_warns_only_above_ten_percent_and_keeps_scan_time(self):
        named = dict(GENERIC, league="ATP Challenger Helsinki - R1")
        for count, warning in ((9, False), (8, True)):
            latest = {"observed": STAMP, "listings": {"100": GENERIC, **{str(i): named for i in range(count)}}}
            store = Mock()
            store.get.side_effect = lambda path: latest if path == "latest.json" else None
            log = io.StringIO()
            with redirect_stdout(log):
                labels.publish(store)
            payload = store.put.call_args.args[1]
            self.assertEqual(payload["observed"], STAMP)
            self.assertEqual(payload["missing"], 1)
            self.assertEqual("::warning::" in log.getvalue(), warning)

    def test_optional_raw_hints_are_kept_apart_from_the_lane(self):
        record = event(100, starts=START, league_name="ATP Challenger", tournament={"name":"Helsinki Open", "city":"Helsinki"})
        without = {k:v for k,v in record.items() if k != "tournament"}
        before = pilot.board_rows({"sport_id":2,"events":[without]}, pilot.utc(START)-timedelta(hours=1))
        after = pilot.board_rows({"sport_id":2,"events":[record]}, pilot.utc(START)-timedelta(hours=1))
        self.assertEqual(after.pop("tournament_hints"), {"100":{"name":"Helsinki Open","city":"Helsinki","tournament_name":"Helsinki Open"}})
        self.assertEqual(after, before)

    def test_programme_already_saved_by_the_same_scan_can_be_used(self):
        packet = dict(schedule(observed=STAMP), checked="2026-12-13T15:22:48Z")
        self.assertEqual(self.project([packet])["missing"], 0)

    def test_saved_schedule_outage_still_emits_missing_city_warning(self):
        store = Mock()
        def read(path):
            if path == "latest.json":
                return {"observed": STAMP, "listings": {"100": GENERIC}}
            raise RuntimeError("read failure")
        store.get.side_effect = read
        log = io.StringIO()
        with redirect_stdout(log):
            labels.publish(store)
        self.assertIn("::warning::", log.getvalue())
        self.assertEqual(store.put.call_args.args[1]["missing"], 1)

    def test_a_short_storage_fault_is_tried_again_and_never_fails_the_job(self):
        fault = pilot.TemporaryStorageError("Private storage HTTP 503")
        for faults, tries, warned in ((1, 2, False), (3, 3, True)):
            work, log = Mock(side_effect=[fault] * faults + [None]), io.StringIO()
            with redirect_stdout(log):
                labels.run(work, sleep=Mock())
            self.assertEqual((work.call_count, "::warning::" in log.getvalue()), (tries, warned))

    def test_any_other_fault_still_fails_the_job(self):
        work = Mock(side_effect=RuntimeError("Private storage HTTP 403"))
        with self.assertRaises(RuntimeError):
            labels.run(work, sleep=Mock())
        self.assertEqual(work.call_count, 1)
