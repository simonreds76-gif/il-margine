import importlib.util
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from settlement_club_matches import (SettlementClubMatches, load_settlement_clubs, name_key,
                                     resolve_pending_fixture, scoped_snapshot_fixtures, team_side)
from settlement_utils import resolve_fixture_result, build_fixture_key, load_results_snapshot

DAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
RESULT = {"home_team": "North", "away_team": "South", "home_shots": 4, "away_shots": 14,
          "total_corners": 9, "source": "football-data"}
KEY = build_fixture_key(DAY, "North", "South")
NAMES = {"epl": {"north": "IMC-00001", "northernwanderers": "IMC-00001",
                 "south": "IMC-00002", "coastalathletic": "IMC-00002",
                 "distinctcity": "IMC-00003"}}


def load_script(filename):
    spec = importlib.util.spec_from_file_location(filename, SCRIPTS / (filename + ".py"))
    program = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(program)
    return program


class SettlementClubMatchesTest(TestCase):
    def setUp(self):
        self.results = {KEY: RESULT}
        self.matches = SettlementClubMatches({"epl": self.results}, lambda league, name: NAMES.get(league, {}).get(name_key(name)))

    def test_fills_unique_same_league_same_day_fixture_and_legacy_fallback_per_name(self):
        self.assertIsNone(resolve_fixture_result(self.results, DAY, "Northern Wanderers", "Coastal Athletic"))
        found = resolve_pending_fixture(self.results, DAY, "Northern Wanderers", "Coastal Athletic",
                                       league="epl", club_matches=self.matches)
        self.assertIs(found, RESULT)
        result = dict(RESULT, away_team="Unmapped Visitors")
        candidate = SettlementClubMatches({"epl": {KEY: result}},
                                          lambda league, name: NAMES.get(league, {}).get(name_key(name)))
        with patch("builtins.print") as log:
            self.assertIs(candidate.fixture("epl", DAY, "Northern Wanderers", "Unmapped Visitors"), result)
            self.assertIs(candidate.fixture("epl", DAY, "Northern Wanderers", "Unmapped Visitors"), result)
        log.assert_called_once_with("legacy-fallback: Unmapped Visitors")
        self.assertIsNone(candidate.fixture("epl", DAY, "Northern Wanderers", "Unknown Visitors"))
        self.assertIsNone(candidate.fixture("serie-a", DAY, "Northern Wanderers", "Unmapped Visitors"))
        self.assertIsNone(candidate.fixture("epl", date(2026, 12, 9), "Northern Wanderers", "Unmapped Visitors"))
        self.assertIsNone(self.matches.fixture("epl", DAY, "Coastal Athletic", "Northern Wanderers"))

    def test_never_replaces_legacy_or_picks_between_two_confirmed_rows(self):
        old_key = build_fixture_key(DAY, "Northern Wanderers", "Coastal Athletic")
        prior = dict(RESULT, source="manual-override", home_shots=99)
        self.assertIs(resolve_pending_fixture({old_key: prior, **self.results}, DAY, "Northern Wanderers",
                                             "Coastal Athletic", league="epl", club_matches=self.matches), prior)
        duplicate = SettlementClubMatches({"epl": {KEY: RESULT, old_key: dict(RESULT, away_shots=99)}},
                                          lambda league, name: NAMES.get(league, {}).get(name_key(name)))
        self.assertIsNone(duplicate.fixture("epl", DAY, "Northern Wanderers", "Coastal Athletic"))
        self.assertEqual(team_side("Coastal Athletic", "North", "South", league="epl", club_matches=self.matches),
                         "away")
        disputed = SettlementClubMatches({"epl": self.results}, lambda league, name: {
            "north": "IMC-00001", "south": "IMC-00002", "northfc": "IMC-00002",
        }.get(name_key(name)))
        self.assertEqual(team_side("North FC", "North", "South", league="epl", club_matches=disputed), "home")
        self.assertIsNone(team_side("Northern Wanderers", "North", "Example Town",
                                    league="epl", club_matches=SettlementClubMatches(
            {"epl": self.results}, lambda league, name: "IMC-00001")))

    def test_private_snapshot_is_current_and_malformed_snapshot_falls_back(self):
        from unittest.mock import Mock
        response = Mock(status_code=200)
        response.json.return_value = {"version": 1, "as_of": DAY.isoformat(), "clubs": NAMES}
        env = {"NEXT_PUBLIC_SUPABASE_URL": "https://nuqcgzbagxtbxlqrhtvc.supabase.co",
               "SUPABASE_SERVICE_ROLE_KEY": "fake-key"}
        with patch.dict("os.environ", env, clear=True), \
             patch("settlement_club_matches.scoped_snapshot_fixtures", return_value={"epl": self.results}), \
             patch("settlement_club_matches.requests.get", return_value=response) as request:
            matches = load_settlement_clubs({"snapshot_paths": ["test.json"]}, now=NOW)
            self.assertIs(matches.fixture("epl", DAY, "Northern Wanderers", "Coastal Athletic"), RESULT)
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            response.json.return_value["as_of"] = "2026-11-01"
            with patch("builtins.print") as log:
                self.assertIsNone(load_settlement_clubs({"snapshot_paths": ["test.json"]}, now=NOW))
                self.assertIn("legacy", log.call_args.args[0])

    def test_prefers_the_existing_prepared_private_map(self):
        from unittest.mock import Mock
        pack = Mock()

        def lookup(query):
            if query["kind"] == "leagues":
                return {"id": "IML-0001"} if query["name"] == "Premier League" else None
            value = NAMES["epl"].get(query["name"].replace(" ", "").lower())
            return {"id": value} if value else None

        pack.lookup_public.side_effect = lookup
        with patch.dict("os.environ", {"FOOTBALL_CLUB_MAP_FILE": "private-map.json.gz"}, clear=True), \
             patch("shots_fable_identity_shadow.load_run_map", return_value=(pack, None)), \
             patch("settlement_club_matches.scoped_snapshot_fixtures", return_value={"epl": self.results}), \
             patch("settlement_club_matches.requests.get") as request:
            matches = load_settlement_clubs({"snapshot_paths": ["test.json"]}, now=NOW)
        request.assert_not_called()
        self.assertIs(matches.fixture("epl", DAY, "Northern Wanderers", "Coastal Athletic"), RESULT)

    def test_snapshot_provenance_keeps_duplicate_fixture_keys_in_separate_leagues(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "2026-12-10.json"
            other = dict(RESULT, home_shots=55)
            snapshot.write_text(json.dumps({"leagues": {"epl": {"fixtures": {KEY: RESULT}},
                                "serie-a": {"fixtures": {KEY: other}}}}), encoding="utf-8")
            with patch("settlement_utils.resolve_snapshot_paths", return_value=[snapshot]):
                results, _, _, payload = load_results_snapshot(DAY.isoformat())
            self.assertEqual(results[KEY], RESULT)
            scoped = scoped_snapshot_fixtures(payload["snapshot_paths"], Path(tmp))
            self.assertEqual(scoped["epl"][KEY], RESULT)
            self.assertEqual(scoped["serie-a"][KEY], other)

    def test_pending_research_and_shadow_shots_settle_on_verified_away_side(self):
        research = load_script("settle-football-research-lanes")
        shadow = load_script("team-shots-settle")
        signal = {"result": "pending", "league": "epl", "fixture_date": DAY.isoformat(),
                  "home_team": "Northern Wanderers", "away_team": "South", "team": "Coastal Athletic",
                  "line": "10.5", "side": "over", "book_odds": "2.00", "book_price_at_publication": "2.00"}
        archived = dict(signal, result="lost", actual_team_shots=4, actual_shots=4,
                        pnl_units=-1, pnl=-1, settled_at="2026-12-10T23:00:00Z")
        rows = [dict(signal), dict(archived)]
        self.assertEqual(research.settle_team_shots(rows, self.results, club_matches=self.matches), 1)
        self.assertEqual((rows[0]["result"], rows[0]["actual_team_shots"]), ("won", 14))
        self.assertEqual(rows[1], archived)
        rows = [dict(signal), dict(archived)]
        self.assertEqual(shadow.settle_signals(rows, self.results, club_matches=self.matches), (1, 0))
        self.assertEqual((rows[0]["result"], rows[0]["actual_shots"]), ("won", 14))
        self.assertEqual(rows[1], archived)

    def test_candidate_needs_a_saved_uncontested_result(self):
        for item in (dict(RESULT, source=""), dict(RESULT, conflicting_counts=["home_shots"])):
            matches = SettlementClubMatches({"epl": {KEY: item}},
                                            lambda league, name: NAMES.get(league, {}).get(name_key(name)))
            self.assertIsNone(matches.fixture("epl", DAY, "Northern Wanderers", "Coastal Athletic"))

    def test_shortlist_only_uses_map_for_pending_bets_including_cached_duplicates(self):
        import csv
        from tempfile import TemporaryDirectory

        shortlist = load_script("shortlist-settle")
        base = {"file_date": DAY.isoformat(), "kick_off": DAY.isoformat() + "T15:00:00Z",
                "match": "Northern Wanderers vs Coastal Athletic", "league": "epl", "market": "Total Corners",
                "line": "10.5", "side": "over", "bookmaker": "pinnacle", "bookie_odds": "2", "stake": "1"}
        archived = dict(base, settled="yes", settled_at="2026-12-10T20:00:00Z",
                        actual_total_corners="15", won="yes", pnl_units="1", pnl_staked="1")

        def save(path, rows):
            with path.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)

        with TemporaryDirectory() as directory:
            path = Path(directory)
            ledger = path / "settled-pnl.csv"
            save(path / ("value-bets-" + DAY.isoformat() + ".csv"), [base, dict(base, line="8.5")])
            save(ledger, [archived])
            before = ledger.read_bytes()
            with patch.multiple(shortlist, SHORTLIST_DIR=path, SETTLED_PATH=ledger), \
                 patch.object(shortlist, "load_results_snapshot", return_value=(self.results, {}, path, {})), \
                 patch.object(shortlist, "load_historical_corner_results", return_value={}), \
                 patch.object(shortlist, "load_manual_settlement_results", return_value={}), \
                 patch.object(shortlist, "load_pinnacle_odds_index", return_value={}), \
                 patch.object(shortlist, "load_settlement_clubs", return_value=self.matches):
                settled, audit = shortlist.settle_all()
            self.assertEqual(ledger.read_bytes(), before)
        by_line = {row["line"]: row for row in settled}
        self.assertEqual(audit["settled_this_run"], 1)
        self.assertEqual(by_line["10.5"]["actual_total_corners"], "15")
        self.assertEqual(by_line["10.5"]["won"], "yes")
        self.assertEqual(by_line["8.5"]["actual_total_corners"], 9)
