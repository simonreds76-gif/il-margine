"""Offline checks for competition, squad and identity denominators."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from football_registry_coverage import audit


def record(n, **extra):
    return dict(ids={"feed": n}, status="confirmed", **extra)


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(
            leagues=[dict(id=1, name="Cup", country="italy"), dict(id=2, name="Serie B", country="italy")],
            teams={"1": dict(clubs=[dict(id=9), dict(id=9)]), "2": dict(clubs=[dict(id=9)])},
            squads={"9": "2026-12-14T04:00:00Z"}, worldcup=dict(ids=[]))
        self.maps = dict(leagues={"L": record(1), "B": record(2)},
                         clubs={"C": record(9, current_league="B")},
                         players={"P": record(4, clubs=[dict(club="C", status="confirmed",
                                                             **{"from": "2026-12-01", "to": None})])})
        self.squads = {9: [dict(id=4), dict(id=4)]}

    def report(self):
        return audit(self.state, self.maps, self.squads, {})

    def test_multileague_membership_not_last_league_and_distinct_slots(self):
        rows = self.report()["competitions"]
        self.assertEqual([r["dated"] for r in rows], [1, 1])
        self.assertEqual(self.report()["all"]["slots"], 1)

    def test_missing_list_empty_file_and_missing_file_are_distinct(self):
        del self.state["teams"]["1"]
        self.squads.clear()
        rows = self.report()["competitions"]
        self.assertFalse(rows[0]["listed"])
        self.assertEqual(rows[1]["missing_squads"], 1)
        self.squads[9] = []
        self.assertEqual(self.report()["all"]["empty_squads"], 1)

    def test_missing_player_id_and_ambiguous_ownership_cannot_count(self):
        self.squads[9] += [dict(id=5), {}, dict(id=7)]
        self.maps["players"]["duplicate"] = record(4)
        self.maps["players"]["held"] = dict(record(7), status="review")
        row = self.report()["all"]
        self.assertEqual((row["slots"], row["linked"], row["invalid_rows"]), (3, 0, 1))
        self.assertEqual(row["ambiguous"], 1)

    def test_dated_requires_confirmed_correct_club_on_squad_date(self):
        for change in [{"from": "2026-12-15"}, {"to": "2026-12-13"}, {"club": "other"}, {"status": "review"}]:
            spell = self.maps["players"]["P"]["clubs"][0]
            original = spell.copy()
            spell.update(change)
            self.assertEqual((self.report()["all"]["linked"], self.report()["all"]["dated"]), (1, 0))
            spell.update(original)
        self.maps["players"]["P"]["clubs"].append({"club": "other", "from": "2026-12-10", "status": "confirmed"})
        self.assertEqual(self.report()["all"]["dated"], 0)

    def test_worldcup_uses_player_id_and_counts_duplicate_sides_separately_from_clubs(self):
        self.state["worldcup"]["ids"] = [11, 11, 12]
        self.maps["clubs"].update(N=record(11, national=True), M=record(12, national=True))
        self.maps["players"]["P"]["national_team"] = "N"
        report = audit(self.state, self.maps, self.squads,
                       {11: [dict(id=800, team_id=11, player_id=4), dict(id=4, team_id=11)],
                        12: [dict(id=801, team_id=12, player_id=4)]})
        wc = report["worldcup"]
        self.assertEqual((wc["listed_rows"], wc["teams"], wc["slots"], wc["linked"]), (3, 2, 2, 2))
        self.assertEqual((wc["invalid_rows"], wc["assigned"], wc["distinct_players"]), (1, 1, 1))
        self.assertEqual(report["all"]["slots"], 1)

    def test_mismatches_account_for_each_observed_pair_once_and_follow_merges(self):
        self.maps["players"]["old"] = dict(record(5), merged_into="P")
        self.maps["players"]["P"]["clubs"][0]["status"] = "review"
        self.squads[9].extend([dict(id=5), dict(id=6)])
        result = self.report()
        self.assertEqual(result["all"]["distinct_linked_ids"], 1)
        self.assertEqual(result["all"]["gaps"], {"disputed_or_overlapping": 2, "no_identity": 1})
        self.assertEqual(len(result["exceptions"]), 3)

    def test_does_not_infer_a_listing_when_the_league_has_no_saved_teams(self):
        self.state["teams"].clear()
        self.assertEqual(self.report()["all"]["slots"], 0)
        self.assertFalse(any(c["listed"] for c in self.report()["competitions"]))
