from datetime import datetime, timezone
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.football_count_source_policy import decide_counts, exact_source_record, pitch_team_counts, private_team_counts

NOW = datetime(2026, 12, 12, 2, tzinfo=timezone.utc)
KO = "2026-12-11T19:45:00Z"
FIXTURE = ("2026-12-11", "serie-a", "udinese", "frosinone")


class ApprovedCountSources(unittest.TestCase):
    def test_source_order_and_espn_only_never_grades(self):
        primary = {"corners": (6, 6), "shots": (20, 19)}
        second = {"corners": (6, 6), "tackles": (9, 8)}
        cross_check = {"corners": (6, 6), "shots": (20, 19)}
        values, sources, reasons = decide_counts(primary, second, cross_check)
        self.assertEqual(sources, {"corners": "private-feed", "shots": "private-feed", "tackles": "pitchapi"})
        self.assertEqual(values["corners"], (6, 6))
        values, sources, reasons = decide_counts({}, {}, cross_check)
        self.assertEqual(values, {})
        self.assertEqual(reasons["corners"], "approved sources missing")

    def test_disagreement_holds_only_the_affected_counts(self):
        values, sources, reasons = decide_counts(
            {"corners": (5, 7), "shots": (0, 6), "tackles": (3, 2)},
            {"corners": (6, 6)}, {"shots": (1, 6)})
        self.assertEqual(reasons["corners"], "approved sources disagree")
        self.assertEqual(reasons["shots"], "ESPN cross-check disagrees")
        self.assertEqual(values, {"tackles": (3, 2)})

    def test_requires_both_sides_and_exact_kickoff(self):
        self.assertEqual(decide_counts({"corners": (0, None)}, {}, {})[0], {})
        self.assertEqual(decide_counts({"corners": (0, 0)}, {}, {})[0], {"corners": (0, 0)})
        record = dict(kickoff=KO, observed_at="2026-12-11T22:50:00Z", fixture=list(FIXTURE))
        self.assertTrue(exact_source_record(record, FIXTURE, KO, NOW))
        for changes in [dict(kickoff="2026-12-11T20:00:00Z"), dict(fixture=[*FIXTURE[:2],*reversed(FIXTURE[2:])]),
                        dict(observed_at="2026-12-11T20:00:00Z"),dict(observed_at="2026-12-12T03:00:00Z")]:
            self.assertFalse(exact_source_record({**record, **changes}, FIXTURE, KO, NOW))

    def test_adapters_use_final_whole_match_counts(self):
        verified = {"event_id":77,"stats":{
            "home":{"corner_kicks":6,"total_shots":19},
            "away":{"corner_kicks":6,"total_shots":19}}}
        self.assertEqual(private_team_counts(verified, 77), {"corners":(6,6),"shots":(19,19)})
        self.assertEqual(private_team_counts(verified, 78), {})
        fixture = {"id":"m_1","home_team":{"id":"t_h"},"away_team":{"id":"t_a"}}
        raw = {"match_id":"m_1", "home_team":{"id":"t_h"},"away_team":{"id":"t_a"},"periods":[
            {"period":"1st","groups":[{"items":[{"key":"corners","home":"3","away":"0"}]}]},
            {"period":"All","groups":[{"items":[{"key":"corners","home":"6","away":"6"}]}]},
        ]}
        self.assertEqual(pitch_team_counts(raw, fixture), {"corners":(6,6)})
        self.assertEqual(pitch_team_counts(dict(raw, away_team={"id":"wrong"}), fixture), {})

    def test_espn_is_crosscheck_only_even_with_a_fresh_verified_supplement(self):
        import os
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import football_count_results as idx
        item = dict(fixture=list(FIXTURE), kickoff=KO)
        receipt = dict(item, observed_at="2026-12-11T21:53:32Z", counts={"corners":[6,6]})
        espn = {FIXTURE: dict(fixture_kickoff=KO, home_corners=6, away_corners=6)}
        with TemporaryDirectory() as directory:
            path = Path(directory)/"approved.json"
            with patch.dict(os.environ, FOOTBALL_COUNT_SETTLEMENT_FILE=str(path)), patch.object(idx,"verified_supplement_index",return_value=espn):
                path.write_text(json.dumps(dict(version=1,fixtures=[item])))
                self.assertNotIn("total_corners", idx.count_result_index(Path(directory), NOW)[FIXTURE])
                item["private-feed"] = receipt
                path.write_text(json.dumps(dict(version=1,fixtures=[item])))
                result = idx.count_result_index(Path(directory), NOW)[FIXTURE]
                self.assertEqual((result["total_corners"],result["count_sources"]["corners"]),(12,"private-feed"))
                espn[FIXTURE]["home_corners"] = 7
                result = idx.count_result_index(Path(directory), NOW)[FIXTURE]
                self.assertEqual(result["pending_counts"]["corners"],"ESPN cross-check disagrees")
                self.assertNotIn("total_corners",result)

    def test_conflicting_player_sources_hold_named_keeper(self):
        from scripts.football_count_source_policy import choose_keepers
        keepers, reasons = choose_keepers({"home":["Maduka Okoye",8]}, {"home":["Maduka Okoye",7],"away":["Lorenzo Palmisani",3]})
        self.assertNotIn("home",keepers)
        self.assertEqual(keepers["away"]["source"],"pitchapi")
        self.assertEqual(reasons["home"],"approved keeper evidence disagrees")


class KeeperEvidenceReachesSettlement(unittest.TestCase):
    def test_the_same_shirt_number_is_the_same_keeper_whatever_the_spelling(self):
        """Frankfurt, 19 Dec 2026: "Kauã Santos" in one source and "Kauã" in the other, both number 40 with 3 saves."""
        from scripts.football_count_source_policy import choose_keepers
        keepers, reasons = choose_keepers({"away":["Kauã Santos",3,40]}, {"away":["Kauã",3,"40"]})
        self.assertEqual(keepers["away"], {"name":"Kauã Santos","saves":3,"source":"private-feed"})
        self.assertNotIn("away",reasons)
        for other in (["Kauã",4,"40"], ["Kauã",3,"1"], ["Kauã",3,None], ["Kauã",3]):
            keepers, reasons = choose_keepers({"away":["Kauã Santos",3,40]}, {"away":other})
            self.assertEqual((keepers.get("away"),reasons["away"]), (None,"approved keeper evidence disagrees"), other)
        self.assertIn("away", choose_keepers({"away":["Kauã Santos",3,None]}, {"away":["Kaua Santos",3,None]})[0])

    def test_both_sources_save_the_shirt_number_of_the_starting_keeper(self):
        from scripts.football_count_evidence_capture import pitch_keepers, primary_result
        eleven = [dict(player_id=n, name=str(n), position_id=30, shirt_number=str(n)) for n in range(2,12)]
        squad = dict(confirmed=True, starters=[dict(player_id=1, name="Kauã", position_id=11, shirt_number="40"), *eleven], subs=[])
        players = [dict(player=dict(id=1), team_id=7, stats=[dict(stats=dict(x=dict(key="saves", stat=dict(value=3))))])]
        self.assertEqual(pitch_keepers(dict(away=squad), players, dict(home_team=dict(id=6), away_team=dict(id=7))), {"away":["Kauã",3,"40"]})

        class Reader:
            def find(self, *args): return dict(fixture=dict(id=5))
            def final(self, doc): pass
            def payload(self, doc, kind): return dict(event_id=5, stats={})
            def verified_counts(self, doc):
                return {1: dict(side="away", name="Kauã Santos", started=True, position="G", minutes=90, saves=3),
                        2: dict(side="away", name="Jens Grahl", started=False, position="G", minutes=0, saves=0)}
            def lineups(self, doc):
                return dict(home=dict(players=[]), away=dict(players=[dict(id=1, position="G", jersey_number=40), dict(id=3, position="D", jersey_number=4)]))
        # The reader's own module lives on the main branch.
        with patch.dict(sys.modules, hosted_match_consumers=SimpleNamespace(BAD=(ValueError, KeyError))):
            self.assertEqual(primary_result(Reader(), "bundesliga", None, "a", "b", True)[1], {"away":["Kauã Santos",3,40]})

    def test_named_keeper_saves_saved_beside_counts_are_used(self):
        import os
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import football_count_results as idx
        item = dict(fixture=list(FIXTURE), kickoff=KO)
        # The evidence capture saves each source as {counts: ..., keepers: ...}.
        item["private-feed"] = dict(item, observed_at="2026-12-11T21:53:32Z", counts={"corners": [6, 6]},
                                    keepers={"home": ["Maduka Okoye", 4], "away": ["Lorenzo Palmisani", 2]})
        item["pitchapi"] = dict(item, observed_at="2026-12-11T21:58:00Z", counts={}, keepers={"home": ["Maduka Okoye", 4]})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "approved.json"
            path.write_text(json.dumps(dict(version=1, fixtures=[item])))
            with patch.dict(os.environ, FOOTBALL_COUNT_SETTLEMENT_FILE=str(path)), patch.object(idx, "verified_supplement_index", return_value={}):
                result = idx.count_result_index(Path(directory), NOW)[FIXTURE]
        self.assertEqual(result["keepers"]["home"], {"name": "Maduka Okoye", "saves": 4, "source": "private-feed"})
        self.assertEqual(result["keepers"]["away"]["saves"], 2)
        self.assertEqual(result["keeper_pending"], {})
