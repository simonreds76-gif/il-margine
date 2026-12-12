import csv
import json
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("count_pending_fetch", ROOT / "scripts/fetch-results-snapshot.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)


class CountPendingQueueTests(unittest.TestCase):
    def write(self, root, name, rows):
        path = root / "data/football-form" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = ["pick_id", "result", "league", "home_team", "away_team", "kickoff_utc"]
        with path.open("w", newline="", encoding="utf8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_hourly_and_opponent_only_picks_enter_daily_queue(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F, "ROOT", Path(tmp)):
            root = Path(tmp)
            self.write(root, F.COUNT_LEDGER_NAMES[0], [dict(pick_id="old", result="lost")])
            self.write(root, F.COUNT_SIGNAL_NAMES[0], [dict(pick_id="old", result=""), dict(pick_id="hourly", result="")])
            self.write(root, F.COUNT_LEDGER_NAMES[2], [dict(pick_id="opponent", result="pending")])
            rows = F.load_pending_rows(["data/football-form/" + F.COUNT_LEDGER_NAMES[0]])
            self.assertEqual({r["pick_id"] for r in rows}, {"hourly", "opponent"})

    def test_duplicate_ledger_paths_and_same_fixture_do_not_duplicate_requests(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F, "ROOT", Path(tmp)):
            root = Path(tmp)
            fixture = dict(result="pending", league="epl", home_team="Arsenal", away_team="Chelsea", kickoff_utc="2026-09-12T14:00:00Z")
            self.write(root, F.COUNT_LEDGER_NAMES[0], [dict(fixture, pick_id="v4")])
            self.write(root, F.COUNT_LEDGER_NAMES[2], [dict(fixture, pick_id="opponent")])
            path = "data/football-form/" + F.COUNT_LEDGER_NAMES[0]
            rows = F.load_pending_rows([path, path])
            self.assertEqual(len(rows), 2)
            self.assertEqual(len(F.collect_target_fixtures(rows)["epl"]), 1)
            self.assertEqual(F.DEFAULT_API_FOOTBALL_MAX_REQUESTS, 10)

    def test_candidate_blank_rows_and_settled_picks_stay_out(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F, "ROOT", Path(tmp)):
            root = Path(tmp)
            self.write(root, "football-counts-vnext-candidates.csv", [dict(pick_id="candidate", result="")])
            self.assertEqual(F.load_pending_rows(["data/football-form/football-counts-vnext-candidates.csv"]), [])
            self.write(root, F.COUNT_LEDGER_NAMES[1], [dict(pick_id="voided", result="void")])
            self.write(root, F.COUNT_SIGNAL_NAMES[1], [dict(pick_id="voided", result="")])
            self.assertEqual(F.load_pending_rows(["data/football-form/" + F.COUNT_LEDGER_NAMES[1]]), [])

    def test_paired_forecasts_without_bets_still_request_exact_fixture_results(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(F, "ROOT", Path(tmp)):
            root=Path(tmp)
            self.write(root,F.COUNT_LEDGER_NAMES[0],[])
            row=dict(contract_id='paired-no-bet',match_date='2026-09-12',kickoff_utc='2026-09-12T14:00:00Z',league='epl',home_team='Arsenal',away_team='Chelsea',models={})
            (root/'data/football-form/team-shots-paired-reference.jsonl').write_text(json.dumps(row)+'\n')
            path='data/football-form/'+F.COUNT_LEDGER_NAMES[0]
            with patch.object(F,'snapshot_index',return_value={}):
                rows=F.load_pending_rows([path])
                self.assertEqual([r['pick_id'] for r in rows],['paired|paired-no-bet'])
                self.assertEqual(len(F.collect_target_fixtures(rows)['epl']),1)
            snapshot={F.identity(row):dict(home_shots=11,away_shots=9,observed_at='2026-09-13T12:00:00Z')}
            with patch.object(F,'snapshot_index',return_value=snapshot):
                self.assertEqual(F.load_pending_rows([path]),[])


from datetime import datetime, timezone
from unittest.mock import patch

# Keep the clock in sync with the archived daily-run incident.
DAILY = datetime(2026, 12, 12, 1, 37, tzinfo=timezone.utc)


class DueResultsTests(unittest.TestCase):
    def row(self, kickoff="2026-12-11T19:45:00Z", market="corners", **kwargs):
        return dict({"league": "serie-a", "home_team": "Udinese Calcio",
                     "away_team": "Frosinone Calcio", "kickoff_utc": kickoff,
                     "_settlement_count": market}, **kwargs)

    def test_due_only_and_aggregate_required_stats(self):
        fixtures = F.collect_target_fixtures([
            self.row(), self.row(market="shots"),
            self.row("2026-12-12T13:00:00Z"),
            self.row("2026-12-12T00:10:00Z", home_team="Lazio"),
        ], now=DAILY)
        self.assertEqual(len(fixtures["serie-a"]), 1)
        target = fixtures["serie-a"][0]
        self.assertEqual(target["date"], "2026-12-11")
        self.assertEqual(target["required_counts"], ["corners", "shots"])
        self.assertEqual(target["kickoff_utc"], "2026-12-11T19:45:00+00:00")

    def test_due_count_not_suppressed_by_adjacent_date_or_incomplete_stats(self):
        target, = F.collect_target_fixtures([self.row()], now=DAILY)["serie-a"]
        ident = F.build_fixture_key(target["date"], target["home_team"], target["away_team"])
        adjacent = "2026-12-12" + ident[10:]
        self.assertFalse(F.fixture_present({adjacent: {"total_corners": 9}}, target))
        self.assertFalse(F.fixture_present({ident: {"home_shots": 8, "away_shots": 7}}, target))
        self.assertTrue(F.fixture_present({ident: {"total_corners": 0}}, target))

    def test_fallback_fills_missing_fields_and_keeps_original_result(self):
        existing = {"source": "football-data", "home_goals": 2, "away_goals": 0, "home_shots": 10, "total_corners": None}
        supplement = {"source": "api-football", "home_shots": 12, "total_corners": 0}
        self.assertEqual(F.merge_fallback_result(existing, supplement),
                         {**existing, "total_corners": 0, "supplement_source": "api-football"})

    def test_prioritize_due_tickets_across_leagues_before_research_queue(self):
        rows = [self.row(market="shots", league="epl", pick_id="paired|x"), self.row()]
        targets = F.collect_target_fixtures(rows, now=DAILY)
        self.assertEqual(F.fallback_priority(targets), ["serie-a", "epl"])

    def test_notice_counts_only_overdue_waiting_reasons(self):
        from football_count_results import waiting_count_results
        row = self.row()
        other = self.row("2026-10-31T19:45:00Z", league="ligue-1", home_team="Lyon", away_team="Angers")
        young = self.row("2026-12-12T17:00:00Z", home_team="Napoli")
        evidence = {("2026-11-01", "ligue-1", "lyon", "angers"): {"total_corners": 8}}
        self.assertEqual(waiting_count_results([row, other, young], evidence, DAILY, "corners"),
                         {"approved sources missing": 1, "result on a different date": 1})
        self.assertEqual(waiting_count_results([young], evidence, DAILY, "corners"), {})


    def test_watched_fixture_requires_exact_kickoff_and_full_time(self):
        from unittest.mock import patch
        import api_football_match_stats as api
        target, = F.collect_target_fixtures([self.row()], now=DAILY)["serie-a"]
        fixture = {
            "league": {"id": 135},
            "fixture": {"id": 81, "date": "2026-12-11T19:45:00Z", "status": {"short": "FT"}},
            "teams": {"home": {"id": 71, "name": "Udinese"}, "away": {"id": 72, "name": "Frosinone"}},
        }
        stats = [{"team": {"id": tid}, "statistics": [{"type": "Corner Kicks", "value": value}]}
                 for tid, value in [(71, 6), (72, 3)]]
        with patch.dict("os.environ", API_FOOTBALL_KEY="test"):
            with patch.object(api, "_request", side_effect=[{"response": [fixture]}, {"response": stats}]):
                results, meta = api.fetch_api_football_results("serie-a", [target], max_requests=2)
                self.assertEqual(next(iter(results.values()))["total_corners"], 9)
                self.assertEqual(meta["requests_used"], 2)
            with patch.object(api, "_request", return_value={"response": [fixture]}) as fetch:
                results, _ = api.fetch_api_football_results(
                    "serie-a", [dict(target, kickoff_utc="2026-12-11T19:55:00Z")])
                self.assertEqual(results, {})
                self.assertEqual(fetch.call_count, 1)


    def test_verified_supplement_is_usable_only_with_matching_full_time_receipt(self):
        from football_count_results import verified_supplement_index, exact_result, identity
        candidate = self.row(match_date="2026-12-11")
        fixture = {"date":"2026-12-11", "league":"serie-a", "event_id":"81", "kickoff":candidate["kickoff_utc"],
                   "home_team":"Udinese", "away_team":"Frosinone", "home_goals":2, "away_goals":3}
        base = {key:fixture[key] for key in ("date","league","home_team","away_team")}
        rows = [
            dict(base, venue=side, team=fixture[side+"_team"], opponent=fixture[against+"_team"],
                 match_source="espn_verified_fulltime", goals_for=own, goals_against=other,
                 corners_for=6, corners_against=6)
            for side, against, own, other in [("home","away",2,3),("away","home",3,2)]
        ]
        record = dict(rows=rows, observed_at="2026-12-12T01:35:23Z", espn_event_id="81")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            form = root / "data/football-form"
            form.mkdir(parents=True)
            receipt = {"leagues":{"serie-a":{"status":"VERIFIED","completed":[fixture]}}}
            (form/"count-input-completed-check.json").write_text(json.dumps(receipt))
            path = form/"count-input-supplement.json"
            path.write_text(json.dumps({"record":record}))
            evidence = verified_supplement_index(root, DAILY)
            self.assertEqual(evidence[identity(candidate)]["total_corners"], 12)
            self.assertEqual(exact_result(candidate, evidence, DAILY)["total_corners"], 12)
            shifted = dict(candidate, kickoff_utc="2026-12-11T20:00:00Z")
            self.assertIsNone(exact_result(shifted, evidence, DAILY))
            rows[0]["corners_against"] = 7
            path.write_text(json.dumps({"record":record}))
            self.assertEqual(verified_supplement_index(root, DAILY), {})


    def test_documented_bookmaker_hold_is_reported_without_retrying_a_result_fetch(self):
        from football_count_reconciliation import bookmaker_review_pick_ids
        from football_count_results import waiting_count_results
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"config").mkdir()
            (root/"config/football-count-reconciliations.json").write_text(json.dumps({"cases": [
                {"retained_pick_id":"original", "first_selection_settlement":"REVIEW_REQUIRED"},
                {"retained_pick_id":"resolved", "first_selection_settlement":"RESOLVED"},
            ]}))
            held = bookmaker_review_pick_ids(root)
            old_pick = self.row(pick_id="original")
            self.assertEqual(held, {"original"})
            self.assertEqual(F.collect_target_fixtures([old_pick], now=DAILY, review_ids=held), {})
            self.assertEqual(waiting_count_results([old_pick], {}, DAILY, "corners", review_ids=held),
                             {"bookmaker treatment under review": 1})

if __name__ == "__main__":
    unittest.main()
