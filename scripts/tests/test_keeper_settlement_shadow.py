import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import keeper_settlement_shadow as shadow


NOW = datetime(2026, 12, 13, 2, tzinfo=timezone.utc)
KICKOFF = "2026-12-12T19:45:00Z"
ROW = dict(signal_id="private-field-in-signal-id", status="pending", kickoff_at=KICKOFF,
           league="serie-a", home_team="Udinese", away_team="Frosinone", team="Udinese",
           venue="home", contract_scope="named_player", goalkeeper="Maduka Okoye",
           bookmaker="Bet365", line="7.5", side="over", odds_decimal="2.1", stake_units="1")
FINISHED = dict(ROW, status="won", result="won", actual_saves="8", settlement_source="official-source",
                pnl_units="1.1", settled_at=NOW.isoformat())
FACT = dict(home_saves=8, keepers={"home":{"name":"Madúka Okoye","saves":8,"source":"private-feed"}},
            count_sources={"saves":"private-feed"})


def compare(before, after, fact, quote_issue=lambda _: None):
    return shadow.compare(before, after, {}, NOW, lambda *args:fact, quote_issue)


class KeeperShadowTests(unittest.TestCase):
    def test_returns_both_grades_without_editing_either_ledger(self):
        before, after = [dict(ROW)], [dict(FINISHED)]
        snapshots = json.dumps([before, after], sort_keys=True)
        row, = compare(before, after, FACT)
        self.assertEqual((row["official_status"], row["shadow_status"], row["official_saves"], row["shadow_saves"]),
                         ("won", "won", 8, 8))
        self.assertEqual(row["shadow_source"], "private-feed")
        self.assertEqual(row["comparison"], "agree")
        self.assertNotIn(ROW["signal_id"], json.dumps(row))
        self.assertEqual(snapshots, json.dumps([before, after], sort_keys=True))

    def test_missing_sources_espn_only_conflict_and_future_are_separate(self):
        for fact, reason in ((None,"approved keeper evidence missing"),
                             ({"keepers":{"home":{"name":"Maduka Okoye","saves":8,"source":"espn"}}},
                              "approved keeper evidence missing"),
                             ({"keeper_pending":{"home":"approved keeper evidence disagrees"}},
                              "approved keeper evidence disagrees")):
            with self.subTest(reason=reason):
                r, = compare([ROW], [FINISHED], fact)
                self.assertEqual((r["shadow_status"],r["shadow_reason"],r["comparison"]), ("pending",reason,"official_only"))
        fixture = dict(ROW, kickoff_at="2026-12-13T15:00:00Z")
        row, = compare([fixture], [fixture], FACT)
        self.assertEqual((row["shadow_status"],row["comparison"]),("pending","not_due"))

    def test_team_market_requires_approved_team_count_and_counts_push(self):
        team = dict(ROW, contract_scope="team_goalkeeper_home", bookmaker="Paddy Power", line="8")
        settled = dict(team, status="push",result="push",actual_saves="8")
        r, = compare([team], [settled], {"home_saves":8,"count_sources":{"saves":"pitchapi"}})
        self.assertEqual((r["comparison"],r["shadow_source"]), ("agree","pitchapi"))
        r, = compare([team], [settled], {"home_saves":8,"count_sources":{"saves":"espn"}})
        self.assertEqual(r["shadow_status"],"pending")
        held, = compare([team], [settled], FACT, lambda r: "quarantined price")
        self.assertEqual(held["shadow_reason"],"official quote integrity check failed")

    def test_disagreements_and_missing_official_comparison_are_explicit(self):
        r, = compare([ROW], [FINISHED], {"keepers":{"home":{"name":"Maduka Okoye","saves":7,"source":"pitchapi"}}})
        self.assertEqual((r["comparison"],r["official_status"],r["shadow_status"]), ("different","won","lost"))
        r, = compare([ROW], [], FACT)
        self.assertEqual(r["comparison"],"official_missing")
        r, = compare([ROW], [dict(FINISHED,line="9")], FACT)
        self.assertEqual(r["comparison"],"official_terms_changed")
        r, = compare([ROW], [FINISHED], {"keepers":{"home":{"name":"Another Player","saves":7,"source":"pitchapi"}}})
        self.assertEqual(r["shadow_status"],"pending")

    def test_prior_settlements_are_excluded_and_picks_deduplicated_over_study(self):
        self.assertEqual(compare([FINISHED], [FINISHED], FACT),[])
        rows = compare([ROW], [FINISHED], FACT)
        second = [dict(rows[0],comparison="different")]
        report = shadow.summarize([{"rows":rows},{"rows":rows},{"rows":second}])
        self.assertEqual(report["picks_observed"],1)
        self.assertEqual(report["comparable"],1)
        self.assertEqual(report["agreement"],1.0)
        self.assertEqual(report["picks_with_later_differences"],1)

    def test_workflow_captures_before_and_logs_after_the_official_step(self):
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/football-counts-vnext-shadow.yml").read_text(encoding="utf8")
        before = workflow.index("- name: Snapshot open keeper picks for the shadow")
        official = workflow.index("- name: Settle verified keeper tickets and flag overdue cases")
        after = workflow.index("- name: Compare GK Saves v1 shadow grades")
        self.assertLess(before, official)
        self.assertLess(official, after)
        self.assertIn("keeper_settlement_shadow.py compare", workflow[after:])
        self.assertIn("upload-artifact", workflow[after:])
        self.assertIn("keeper-settlement-shadow.json", workflow[after:])

    def test_archived_espn_can_veto_an_approved_count_without_grading_anything(self):
        def run(fact, espn_saves):
            row, = shadow.compare([ROW], [FINISHED], {}, NOW, lambda *args: fact, lambda row: None,
                                 espn_check=lambda row: espn_saves)
            return row
        self.assertEqual(run(FACT,8)["comparison"],"agree")
        self.assertEqual(run(FACT,7)["shadow_reason"],"ESPN cross-check disagrees")
        self.assertEqual(run(FACT,7)["comparison"],"official_only")
        self.assertEqual(run(None,8)["shadow_status"],"pending")
