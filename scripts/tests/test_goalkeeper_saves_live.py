from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import goalkeeper_saves_live as live  # noqa: E402


def load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


capture = load_script("goalkeeper_saves_capture", "goalkeeper-saves-capture.py")
shadow = load_script("goalkeeper_saves_shadow", "goalkeeper-saves-shadow.py")
settle = load_script("goalkeeper_saves_settle", "goalkeeper-saves-settle.py")


class GoalkeeperSavesLiveTests(unittest.TestCase):
    def setUp(self):
        # Synthetic legacy fixtures exercise forecasting, not provider proof.
        # Real source integrity and proof propagation have dedicated tests.
        hold=patch('goalkeeper_quote_integrity.MOVIODDS_GK_HOLD',False)
        hold.start();self.addCleanup(hold.stop)

    def test_radu_verified_alias_matches_without_surname_only_matching(self):
        fixture = {"lineup_type": "predicted", "home_starters": [{"name": "Ionuț Radu", "role_group": "GK"}]}
        self.assertEqual(live.resolve_goalkeeper(fixture, "Andrei Radu"), ("home", "predicted_starter", "Ionuț Radu"))
        self.assertEqual(live.person_match_score("Mihai Radu", "Ionuț Radu"), 0)
        self.assertEqual(live.resolve_goalkeeper(fixture, "Mihai Radu")[1], "goalkeeper_not_matched_to_lineup")

    def test_coventry_joins_existing_form_and_explains_short_history(self):
        self.assertEqual(live.football_form_team_key("Coventry City"), live.football_form_team_key("Coventry"))
        diagnostics = {}
        _, blockers = live.build_features(histories={"coventry": self.history("Coventry", "home")[:3], "brighton": self.history("Brighton", "away")}, team="Coventry City", opponent="Brighton", venue="home", kickoff_day=date(2026, 8, 1), home_price=2, draw_price=3.5, away_price=4, diagnostics=diagnostics)
        self.assertIn("history_lt_6", blockers)
        self.assertNotIn("missing_registered_feature", blockers)
        self.assertEqual(diagnostics["team_history_matches"], 3)

    def test_french_provider_clubs_join_lineup_and_history_names(self):
        for provider, stored in [("Lille OSC", "Lille"), ("ESTAC Troyes", "Troyes"), ("Racing Club De Lens", "Lens"), ("SV 07 Elversberg", "Elversberg")]:
            with self.subTest(provider=provider):
                self.assertEqual(live.football_form_team_key(provider), live.football_form_team_key(stored))

    def test_polish_keeper_name_preserves_l_when_matching_market(self):
        self.assertEqual(live.person_match_score("Lukasz Skorupski", "Łukasz Skorupski"), 100)

    def test_capture_excludes_youth_and_lower_divisions_before_budget(self):
        now = datetime(2026, 9, 13, 10, tzinfo=UTC)
        names = ["England Amateur - U21 Premier League 2", "Germany - 2. Bundesliga",
                 "England - Premier League", "Italy - Serie A", "Germany - Bundesliga",
                 "Spain - La Liga", "France - Ligue 1"]
        events = [{"id": i + 1, "league": {"name": name}, "date": "2026-09-13T13:00:00Z"}
                  for i, name in enumerate(names)]
        selected = capture.supported_events(events, max_events=5, kickoff_within_minutes=0, now=now)
        self.assertEqual([event["id"] for event in selected], [3, 4, 5, 6, 7])

    def test_capture_recovers_missing_publication_without_extra_batch(self):
        now = datetime(2026, 9, 13, 10, tzinfo=UTC)
        self.assertEqual(capture.capture_window("close", 90, {}, now), ("publication", 0, True))
        previous = {"last_publication_at": "2026-09-13T08:16:00Z", "capture_mode": "close"}
        self.assertEqual(capture.capture_window("close", 90, previous, now), ("close", 90, False))
        previous = {"capture_mode": "publication", "generated_at": "2026-09-13T08:16:00Z"}
        self.assertEqual(capture.capture_window("close", 90, previous, now), ("close", 90, False))

    def test_monitor_snapshot_contains_gk_evidence(self):
        snapshot = load_script("gk_monitor_snapshot", "team-shots-live-snapshot.py")
        self.assertIn("data/goalkeeper-saves/gk-saves-v1-shadow-signals.csv", snapshot.SNAPSHOT_FILES)
        self.assertIn("data/goalkeeper-saves/gk-saves-capture-status.json", snapshot.SNAPSHOT_FILES)

    @staticmethod
    def history(team: str, venue: str) -> list[dict[str, str]]:
        rows = []
        for index in range(8):
            rows.append(
                {
                    "date": f"2026-07-{index + 1:02d}",
                    "team": team,
                    "venue": venue if index % 2 == 0 else ("away" if venue == "home" else "home"),
                    "sot_for": "5",
                    "sot_against": "4",
                    "shots_for": "13",
                    "shots_against": "11",
                    "xg_for": "1.5",
                    "xg_against": "1.2",
                    "goals_against": "1",
                }
            )
        return rows

    def test_registered_features_are_causal_and_complete(self) -> None:
        features, blockers = live.build_features(
            histories={"home": self.history("Home", "home"), "away": self.history("Away", "away")},
            team="Home",
            opponent="Away",
            venue="home",
            kickoff_day=date(2026, 8, 1),
            home_price=2.0,
            draw_price=3.5,
            away_price=4.0,
        )
        self.assertEqual(blockers, [])
        self.assertIsNotNone(features)
        self.assertEqual(len(features or ()), 9)

    def test_missing_market_is_not_mislabeled_as_missing_registered_feature(self) -> None:
        features, blockers = live.build_features(
            histories={"home": self.history("Home", "home"), "away": self.history("Away", "away")},
            team="Home",
            opponent="Away",
            venue="home",
            kickoff_day=date(2026, 8, 1),
            home_price=0.0,
            draw_price=0.0,
            away_price=0.0,
        )
        self.assertIsNone(features)
        self.assertEqual(blockers, ["missing_three_way_market"])

    def test_confirmed_goalkeeper_gate(self) -> None:
        fixture = {
            "lineup_type": "standard",
            "home_starters": [{"name": "David Raya", "role_group": "GK"}],
            "away_starters": [{"name": "Nick Pope", "role_group": "GK"}],
        }
        self.assertEqual(live.resolve_goalkeeper(fixture, "D. Raya")[:2], ("home", "confirmed_starter"))
        fixture["lineup_type"] = "predicted"
        self.assertEqual(live.resolve_goalkeeper(fixture, "David Raya")[:2], ("home", "predicted_starter"))

    def test_capture_extracts_over_lines_and_match_prices(self) -> None:
        event = {
            "id": "1",
            "date": "2026-08-22T15:00:00Z",
            "home": "Home",
            "away": "Away",
            "bookmakers": {
                "Bet365": [
                    {
                        "name": "Fulltime Result",
                        "odds": [
                            {"label": "Home", "odds": "2.00"},
                            {"label": "Draw", "odds": "3.50"},
                            {"label": "Away", "odds": "4.00"},
                        ],
                    },
                    {
                        "name": "Goalkeeper Saves",
                        "odds": [{"label": "Keeper One", "hdp": 3.5, "over": "1.90", "under": "1.90"}],
                    },
                ]
            },
        }
        rows = capture.extract_rows(
            [event],
            {"1": {**event, "league": {"name": "England Premier League"}}},
            bookmaker_name="Bet365",
            captured_at="2026-08-20T10:00:00Z",
            capture_mode="publication",
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["league"], "epl")
        self.assertEqual(rows[0]["home_price"], "2.0000")
        self.assertEqual([row["side"] for row in rows], ["over", "under"])

    def test_sisal_home_and_away_ladders_are_read_as_team_keeper_contracts(self):
        # Shape seen in the provider's history for Forest v Chelsea, 27 Nov 2026: no label, over prices only.
        event = {'id':'9', 'date':'2026-12-06T14:00:00Z', 'home':'Home', 'away':'Away', 'bookmakers': {
            'Sisal IT':[{'name':'Goalkeeper Saves Home','odds':[{'hdp':0.5,'over':'1.02'},{'hdp':2.5,'over':'1.80'}]},
                        {'name':'Goalkeeper Saves Away','odds':[{'hdp':1.5,'over':'1.20'}]},
                        {'name':'Anytime Goalscorer incl. Substitute','odds':[{'label':'Someone','hdp':0.5,'over':'16.00'}]}]}}
        rows = capture.extract_rows([event], {}, bookmaker_name='Paddy Power,Sisal IT',
                                    captured_at='2026-12-06T12:00:00Z', capture_mode='publication')
        self.assertEqual([(r['bookmaker'], r['player'], r['line'], r['side'], r['odds_decimal']) for r in rows],
                         [('Sisal IT','Home goalkeeper','0.5','over','1.0200'), ('Sisal IT','Home goalkeeper','2.5','over','1.8000'),
                          ('Sisal IT','Away goalkeeper','1.5','over','1.2000')])
        self.assertTrue(all('team_goalkeeper_' in r['source'] for r in rows))

    def test_anonymous_kambi_contracts_are_not_assigned_to_named_players(self):
        event = {'id':'1', 'date':'2026-08-22T15:00:00Z', 'home':'Home', 'away':'Away', 'bookmakers': {
            'Bet365':[{'name':'Goalkeeper Saves','odds':[{'label':'Keeper One','hdp':3.5,'over':2}]}],
            'Kambi':[
                {'name':'Goalkeeper Saves Home','odds':[{'hdp':3.5,'over':2.1}]},
                {'name':'Goalkeeper Saves Away','odds':[{'hdp':2.5,'over':1.9}]},
                {'name':'Goalkeeper Saves','odds':[{'hdp':6.5,'over':2.2}]},
            ]}}
        rows = capture.extract_rows([event], {}, bookmaker_name='Bet365,Kambi',
                                    captured_at='2026-08-20T10:00:00Z', capture_mode='publication')
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]['bookmaker'], 'Bet365')
        self.assertEqual([r['player'] for r in rows[1:]], ['Home goalkeeper', 'Away goalkeeper'])
        self.assertTrue(all('team_goalkeeper_' in r['source'] for r in rows[1:]))
        coverage = capture.save_market_coverage([event], 'Bet365,Kambi')
        self.assertEqual(coverage['Kambi']['status'], 'UNNAMED_OR_TEAM_CONTRACTS_ONLY')
        self.assertEqual(coverage['Kambi']['unnamed_or_team_lines'], 3)
        self.assertEqual(coverage['Bet365']['named_player_lines'], 1)

    def test_bookmaker_quotes_do_not_overwrite_each_other(self):
        import csv
        base = {'captured_at':'2026-08-20T10:00:00Z','event_id':'1','player':'Keeper One',
                'line':'3.5','side':'over','kickoff_at':'2026-08-22T15:00:00Z','odds_decimal':'2.0'}
        rows = [{**base,'bookmaker':book} for book in ['Bet365','Kambi']]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'quotes.csv'
            self.assertEqual(capture.append_rows(path, rows), 2)
            self.assertEqual(capture.append_rows(path, rows), 0)
            with path.open() as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 2)
        self.assertEqual(len(shadow.latest_price_rows(rows, datetime(2026,8,20,tzinfo=UTC))), 2)

    def test_capture_accepts_alternate_three_way_shape_and_event_fallback(self) -> None:
        event = {
            "id": "1",
            "date": "2026-08-22T15:00:00Z",
            "home": "Home",
            "away": "Away",
            "bookmakers": {
                "Bet365": [
                    {
                        "name": "Goalkeeper Saves",
                        "odds": [{"label": "Keeper One", "hdp": 3.5, "over": "1.90"}],
                    }
                ]
            },
        }
        meta = {
            **event,
            "league": {"name": "England Premier League"},
            "bookmakers": {
                "Bet365": [{"name": "ML", "home": 2.0, "draw": 3.5, "away": 4.0}]
            },
        }
        rows = capture.extract_rows(
            [event],
            {"1": meta},
            bookmaker_name="Bet365",
            captured_at="2026-08-20T10:00:00Z",
            capture_mode="publication",
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["home_price"], "2.0000")
        self.assertEqual(rows[0]["source"], "odds_api_io:event_metadata")

    def test_capture_does_not_treat_half_time_ml_as_full_time_result(self) -> None:
        event = {
            "home": "Home",
            "away": "Away",
            "bookmakers": {
                "Bet365": [{"name": "ML HT", "home": 2.0, "draw": 3.5, "away": 4.0}]
            },
        }
        self.assertEqual(capture.three_way_prices(event, "Bet365"), (None, None, None))

    def test_integer_line_prices_include_push_return(self) -> None:
        priced = live.price_side("over", 3.0, 2.20, 3.2, 0.25)
        expected_fair = (1.0 - priced["push_probability"]) / priced["model_probability"]
        self.assertAlmostEqual(priced["fair_odds"], expected_fair)

    def test_signal_ledger_is_append_only_and_deduplicated(self) -> None:
        candidate = {field: "" for field in shadow.CANDIDATE_FIELDS}
        candidate.update(
            {
                "event_id": "fixture",
                "goalkeeper": "Keeper",
                "line": "3.5",
                "side": "over",
                "candidate_status": "eligible_shadow",
                "strongest_for_fixture": "yes",
            }
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "signals.csv"
            added, rows = shadow.append_signals(path, [candidate], "2026-08-20T10:00:00Z")
            added_again, rows_again = shadow.append_signals(path, [candidate], "2026-08-20T11:00:00Z")
        self.assertEqual((added, added_again), (1, 0))
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows_again), 1)

    def test_predicted_starting_goalkeeper_enters_shadow_ledger(self) -> None:
        candidate = {field: "" for field in shadow.CANDIDATE_FIELDS}
        candidate.update(
            {
                "event_id": "fixture",
                "goalkeeper": "Keeper",
                "line": "3.5",
                "side": "over",
                "edge": "0.12",
                "lineup_status": "predicted_starter",
                "candidate_status": "eligible_shadow",
                "blockers": "",
                "strongest_for_fixture": "yes",
            }
        )
        with tempfile.TemporaryDirectory() as directory:
            added, rows = shadow.append_signals(
                Path(directory) / "signals.csv", [candidate], "2026-08-20T10:00:00Z"
            )
        self.assertEqual(added, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["lineup_status"], "predicted_starter")

    def test_infrastructure_failure_preserves_existing_candidate_board(self) -> None:
        existing = [{
            "kickoff_at": "2026-08-20T19:00:00Z",
            "model_mean": "3.2",
            "candidate_status": "blocked",
            "blockers": "predicted_starter",
        }]
        scanned = [{"model_mean": "", "candidate_status": "blocked", "blockers": "history_lt_6"}]
        now = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)
        self.assertTrue(shadow.should_preserve_candidate_board(existing, scanned, now))

    def test_empty_local_scan_preserves_current_hosted_board(self) -> None:
        existing = [{"kickoff_at": "2026-08-20T19:00:00Z", "model_mean": "3.2"}]
        now = datetime(2026, 8, 20, 18, 0, tzinfo=UTC)
        self.assertTrue(shadow.should_preserve_candidate_board(existing, [], now))

    def test_synced_predicted_starter_is_reclassified_for_tracking(self) -> None:
        rows = shadow.apply_starter_tracking_policy([{
            "lineup_status": "predicted_starter",
            "odds_decimal": "2.20",
            "edge": "0.22",
            "candidate_status": "blocked",
            "blockers": "predicted_starter",
        }])
        self.assertEqual(rows[0]["candidate_status"], "eligible_shadow")
        self.assertEqual(rows[0]["blockers"], "")

    def test_primary_selection_prefers_near_even_value_over_tail_edge(self) -> None:
        rows = [
            {
                "event_id": "fixture",
                "candidate_status": "eligible_shadow",
                "odds_decimal": "2.20",
                "model_probability": "0.486445",
                "edge": "0.070178",
                "strongest_for_fixture": "no",
            },
            {
                "event_id": "fixture",
                "candidate_status": "value_ladder",
                "odds_decimal": "11.00",
                "model_probability": "0.130475",
                "edge": "0.435224",
                "strongest_for_fixture": "no",
            },
        ]
        for i, row in enumerate(rows):
            row.update(goalkeeper='Keeper', bookmaker='Bet365', line=str(3.5+i), side='over',
                       captured_at='2026-10-24T12:00:00Z', generated_at='2026-10-24T12:01:00Z',
                       kickoff_at='2026-10-25T14:00:00Z')
        shadow.mark_primary_selections(rows)
        self.assertEqual(rows[0]["strongest_for_fixture"], "yes")
        self.assertEqual(rows[1]["strongest_for_fixture"], "no")

    def test_small_positive_edge_remains_on_value_ladder(self) -> None:
        rows = shadow.apply_starter_tracking_policy([{
            "lineup_status": "predicted_starter",
            "odds_decimal": "1.90",
            "edge": "0.012",
            "candidate_status": "no_edge",
            "blockers": "edge_below_8pct",
        }])
        self.assertEqual(rows[0]["candidate_status"], "value_ladder")
        self.assertEqual(rows[0]["selection_policy"], "value_ladder")
        self.assertEqual(rows[0]["blockers"], "")

    def test_existing_fixture_cannot_add_second_correlated_signal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "signals.csv"
            existing = [{field: "" for field in shadow.SIGNAL_FIELDS}]
            existing[0].update({
                "signal_id": "fixture|keeper|7.5|over",
                "event_id": "fixture",
                "goalkeeper": "Keeper",
                "line": "7.5",
                "side": "over",
                "status": "pending",
            })
            shadow.write_csv(path, existing, shadow.SIGNAL_FIELDS)
            candidate = {
                "event_id": "fixture",
                "goalkeeper": "Keeper",
                "line": "4.5",
                "side": "over",
                "candidate_status": "eligible_shadow",
                "strongest_for_fixture": "yes",
            }
            added, signals = shadow.append_signals(path, [candidate], "2026-08-26T12:00:00Z")
        self.assertEqual(added, 0)
        self.assertEqual(len(signals), 1)

    def test_named_goalkeeper_saves_are_extracted(self) -> None:
        payload = {
            "response": [
                {
                    "players": [
                        {
                            "player": {"id": 1, "name": "David Raya"},
                            "statistics": [
                                {
                                    "games": {"minutes": 90, "position": "G", "substitute": False},
                                    "goals": {"saves": 4},
                                }
                            ],
                        }
                    ]
                }
            ]
        }
        actual, metadata = settle.player_saves(payload, "D. Raya")
        self.assertEqual(actual, 4)
        self.assertEqual(metadata["position"], "G")

    def test_fotmob_named_goalkeeper_saves_exclude_blocks_and_other_keeper(self) -> None:
        payload = {
            "props": {
                "pageProps": {
                    "content": {
                        "lineup": {
                            "homeTeam": {
                                "starters": [{"id": 10, "name": "David Raya", "positionId": 11}]
                            },
                            "awayTeam": {
                                "starters": [{"id": 20, "name": "Nick Pope", "positionId": 11}]
                            },
                        },
                        "shotmap": {
                            "shots": [
                                {"id": 1, "eventType": "AttemptSaved", "keeperId": 10, "isBlocked": False},
                                {"id": 2, "eventType": "AttemptSaved", "keeperId": 10, "isBlocked": False},
                                {"id": 3, "eventType": "AttemptSaved", "keeperId": None, "isBlocked": True},
                                {"id": 4, "eventType": "AttemptSaved", "keeperId": 20, "isBlocked": False},
                                {"id": 5, "eventType": "Goal", "keeperId": 10, "isBlocked": False},
                            ]
                        },
                    }
                }
            }
        }
        actual, metadata = settle.fotmob_player_saves(payload, "D. Raya")
        self.assertEqual(actual, 2)
        self.assertEqual(metadata["player_id"], 10)
        self.assertEqual(metadata["source"], "fotmob_named_keeper_shotmap")

    def test_fotmob_fixture_match_uses_canonical_team_aliases(self) -> None:
        fixture = {
            "home": {"longName": "Real Betis"},
            "away": {"longName": "Real Sociedad"},
        }
        self.assertTrue(
            settle.fotmob_fixture_match(
                fixture,
                "Real Betis Seville",
                "Real Sociedad San Sebastian",
            )
        )

    def test_settlement_waits_until_match_has_had_time_to_finish(self) -> None:
        now = settle.datetime(2026, 8, 26, 18, 0, tzinfo=settle.UTC)
        self.assertFalse(settle.signal_is_due({"kickoff_at": "2026-08-26T16:00:00Z"}, now))
        self.assertTrue(settle.signal_is_due({"kickoff_at": "2026-08-26T14:00:00Z"}, now))

    def test_api_errors_are_exposed_for_settlement_diagnostics(self) -> None:
        payload = {"errors": {"plan": "Free plans do not have access to this date."}}
        self.assertEqual(
            settle.api_error_messages(payload),
            ["plan: Free plans do not have access to this date."],
        )

    def test_settlement_uses_player_total_and_close_clv(self) -> None:
        signal = {"line": "3.5", "side": "over", "odds_decimal": "2.00", "stake_units": "0.5"}
        settle.settle_row(signal, 4, 1.80, "2026-08-20T12:00:00Z")
        self.assertEqual(signal["status"], "won")
        self.assertEqual(signal["pnl_units"], "0.5000")
        self.assertAlmostEqual(float(signal["clv"]), (2.0 / 1.8) - 1.0, places=6)

        under_signal = {"line": "3.5", "side": "under", "odds_decimal": "1.90", "stake_units": "0.5"}
        settle.settle_row(under_signal, 3, None, "2026-08-20T12:00:00Z")
        self.assertEqual(under_signal["status"], "won")

    def test_close_requires_post_signal_close_capture_near_kickoff(self) -> None:
        signal = {
            "event_id": "fixture",
            "goalkeeper": "Keeper One",
            "line": "3.5",
            "side": "over",
            "created_at": "2026-08-20T12:00:00Z",
            "kickoff_at": "2026-08-20T15:00:00Z",
        }
        base = {
            "event_id": "fixture",
            "player": "Keeper One",
            "line": "3.5",
            "side": "over",
            "odds_decimal": "1.80",
        }
        rows = [
            {**base, "capture_mode": "publication", "captured_at": "2026-08-20T14:30:00Z"},
            {**base, "capture_mode": "close", "captured_at": "2026-08-20T11:00:00Z"},
        ]
        self.assertIsNone(settle.latest_close(rows, signal))
        rows.append({**base, "capture_mode": "close", "captured_at": "2026-08-20T14:00:00Z"})
        self.assertEqual(settle.latest_close(rows, signal), 1.8)
        rows.append({**base, 'bookmaker':'Kambi', 'odds_decimal':'2.10',
                     'capture_mode':'close','captured_at':'2026-08-20T14:45:00Z'})
        self.assertEqual(settle.latest_close(rows, signal), 1.8)
        self.assertEqual(settle.latest_close(rows, {**signal,'bookmaker':'Kambi'}), 2.1)

    def test_shadow_report_calculates_true_close_evidence(self) -> None:
        signals = [
            {
                "status": "won",
                "stake_units": "0.5",
                "pnl_units": "0.5",
                "clv": "0.10",
                "settlement_source": "fotmob_named_keeper_shotmap",
            },
            {
                "status": "lost",
                "stake_units": "0.5",
                "pnl_units": "-0.5",
                "clv": "",
                "settlement_source": "fotmob_named_keeper_shotmap",
            },
        ]
        report = shadow.report_payload([], signals, "2026-08-20T12:00:00Z", 0)
        self.assertEqual(report["evidence"]["clv_matched"], 1)
        self.assertEqual(report["evidence"]["true_close_coverage"], 0.5)
        self.assertEqual(report["evidence"]["clv"], 0.1)
        self.assertEqual(
            report["evidence"]["settlement_sources"],
            {"fotmob_named_keeper_shotmap": 2},
        )


if __name__ == "__main__":
    unittest.main()
