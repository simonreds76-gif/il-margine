import copy
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import football_identity_review as reports
import football_identity_notice as notice


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


NOW = instant("2026-12-10T12:00:00Z")
SOON = "2026-12-11T10:00:00Z"
LATER = "2026-12-14T10:00:00Z"


def source(text, **extras):
    return dict({"source":"bet365", "text":text, "automatic":True, "status":"probable",
                 "rule":"name-club-date", "club":"IMC-00001", "first_seen":"2026-12-03",
                 "last_seen":"2026-12-08"}, **extras)


class IdentityReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name)/"archive"
        self.gold = Path(temp.name)/"golden"
        (self.archive/"identity").mkdir(parents=True)
        self.clubs = {"IMC-00001":{"id":"IMC-00001","name":"North","status":"confirmed","ids":{"feed":89},
                                   "spellings":[]}}
        self.people = {"IMP-000001":{"id":"IMP-000001","name":"Álex Jones","status":"confirmed",
                                     "ids":{"feed":7654321, "pitchapi":"p_one"},
                                     "links":{"pitchapi":{"automatic":True,"status":"confirmed","rule":"id-bridge"}},
                                     "spellings":[source("Alex Jones"), source("A Jones",source="pitchapi")],
                                     "clubs":[{"club":"IMC-00001","from":"2026-09-01","to":None,
                                               "last_seen":"2026-12-08","status":"confirmed"}]}}
        self.review = {}
        self.games = {}
        self.row = self.people["IMP-000001"]

    def write(self, path, data):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def reports(self, now=NOW):
        return reports.prepare(self.archive, self.gold, self.people, self.clubs, self.review, self.games, now)

    def test_next_48_hours_checks_all_fixtures_counts_each_open_decision_once(self):
        self.games = {"1":{"kickoff":SOON}, "2":{"kickoff":LATER}, "3":{"kickoff":"2026-12-12T12:00:00Z"},
                      "past":{"kickoff":"2026-12-10T11:59:59Z"}, "4":{"kickoff":"2026-12-12T12:00:01Z"}}
        self.review = {
            "group":{"kind":"bet365-player","fixtures":["1","2","1"],"fixture":"2","kickoff":LATER},
            "boundary":{"kind":"bet365-club","fixture":"3"},
            "fixed":{"kind":"bet365-player","status":"resolved","fixtures":["1"]},
            "late":{"kind":"bet365-player","fixtures":["4"]},
            "raw":{"kind":"bet365-fixture","fixture":"1"},
            "unknown":{"kind":"bet365-fixture","fixture":"unknown"},
            "past":{"kind":"bet365-player","fixture":"past"},
            "else":{"kind":"club-conflict","status":"review"}}
        report, _, _ = self.reports()
        self.assertEqual(report["open_items"],7)
        self.assertEqual(sum(report["open_by_kind"].values()),7)
        self.assertEqual(len(notice.due(report,NOW)),3)
        self.assertEqual(len(notice.due(report,instant("2026-12-12T12:00:01Z"))),2)
        self.assertEqual(len(notice.due(report,instant("2026-12-15T12:00:00Z"))),0)

    def test_native_and_pitchapi_refs_are_namespaced_and_bad_fixture_cannot_break_reporting(self):
        native = self.archive/"match-evidence-v1/fixtures"
        self.write(native/"99/current.json", {"fixture":{"id":99,"event_date":SOON,"home_team_id":89}})
        self.write(native/"98/current.json", {"unsafe":"ignored"})
        self.write(self.gold/"data/goalscorer/pitchapi-upcoming-lineups.json",{"fixtures":[
            {"time_utc":SOON,"home":{"team_id":"t_a","starters":[{"id":"p_one"}]},"away":{}}]})
        self.review={"bad-sheet/99":{"kind":"bad-sheet","fixture":99},
                     "bad-sheet/98":{"kind":"bad-sheet","fixture":98},
                     "bet":{"kind":"bet365-fixture","fixture":"99"},
                     "pitchapi-player/p_one":{"kind":"pitchapi-player"},
                     "pitchapi-log-bridge/p_one":{"kind":"pitchapi-log-bridge"},
                     "collision":{"kind":"pitchapi-old-log-collision","claimants":["p_two","p_one"]},
                     "pitchapi-club/t_a":{"kind":"pitchapi-club"},
                     "club":{"kind":"unknown-club","team_id":89},
                     "conflict":{"kind":"club-conflict","player":"IMP-000001"}}
        report, _, _ = self.reports()
        self.assertEqual(len(notice.due(report,NOW)),7)

    def test_population_is_distinct_per_active_link_and_excludes_ineligible_records(self):
        self.row["spellings"] += [source("Alex Jones"),source("registry name",source="feed"),
                                  source("manual",automatic=False),source("held",status="review")]
        self.people["IMP-000002"] = dict(self.row,id="IMP-000002",status="review")
        self.clubs["IMC-00001"]["spellings"] = [source("North FC",source="form",club=None)]
        _, _, sample = self.reports()
        self.assertEqual(sample["eligible"],4)
        self.assertEqual(len({r["key"] for r in sample["links"]}),4)
        one = next(r for r in sample["links"] if r["spelling"]=="Alex Jones")
        self.assertEqual([one[x] for x in ("name","id","club","last_seen","status","rule")],
                         ["Álex Jones","IMP-000001","North","2026-12-08","probable","name-club-date"])
        self.assertNotIn("7654321", json.dumps(sample))
        self.assertTrue(sample["map_revision"])
        self.row["links"]["pitchapi"]["status"]="review"
        self.assertEqual(self.reports()[2]["eligible"],2)

    def test_weekly_draw_is_frozen_to_actual_revision_and_uses_no_replacement(self):
        self.row["spellings"] += [source(f"variant {i}") for i in range(20)]
        _, path, draw = self.reports()
        self.assertEqual(len(draw["links"]),10)
        self.assertEqual(len({r["key"] for r in draw["links"]}),10)
        self.assertEqual(self.reports()[2],draw)
        self.write(path,draw)
        self.row["spellings"] = []
        self.assertEqual(self.reports(instant("2026-12-13T23:59:59Z"))[2],draw)
        _, new_path, following = self.reports(instant("2026-12-14T00:00:00Z"))
        self.assertNotEqual(new_path,path)
        self.assertNotEqual(following["map_revision"],draw["map_revision"])
        self.assertEqual(following["eligible"],1)
        self.row["links"] = {}
        self.assertEqual(self.reports(instant("2026-12-14T00:00:00Z"))[2]["links"],[])

    def test_dispute_blocks_rebuilt_link_and_leaves_corrected_target_available(self):
        _, path, draw = self.reports()
        self.write(path,draw)
        pos=next(i for i,x in enumerate(draw["links"],1) if x["spelling"]=="Alex Jones")
        reports.record_dispute(draw,pos,self.review)
        reports.apply_disputes(self.people,self.clubs,self.review)
        self.assertEqual(self.row["spellings"][0]["status"],"review")
        self.assertEqual(self.row["spellings"][1]["status"],"probable")
        self.row["spellings"][0]=source("Alex Jones")
        reports.apply_disputes(self.people,self.clubs,self.review)
        self.assertEqual(self.row["spellings"][0]["status"],"review")
        self.people["IMP-000002"]=dict(self.row,id="IMP-000002",spellings=[source("Alex Jones")])
        reports.apply_disputes(self.people,self.clubs,self.review)
        self.assertEqual(self.people["IMP-000002"]["spellings"][0]["status"],"probable")
        self.assertEqual(json.loads(path.read_bytes()),draw)
        self.assertEqual(len(self.review),1)

    def test_alert_only_sends_one_aggregate_line_and_retries_after_failure(self):
        self.games={"1":{"kickoff":SOON}}
        self.review={f"private spelling {i}":{"kind":"bet365-player","fixture":"1"} for i in (1,2)}
        report,_,_=self.reports()
        state=self.archive/"receipt.json"
        send=Mock(return_value=False)
        with self.assertRaises(RuntimeError):
            notice.deliver(report,NOW,state,send)
        self.assertFalse(state.exists())
        send.return_value=True
        self.assertTrue(notice.deliver(report,NOW,state,send))
        send.assert_called_with("2 names on today's boards need a decision.")
        self.assertFalse(notice.deliver(report,NOW,state,send))
        self.assertFalse(notice.deliver(report,instant("2026-12-15T12:00:00Z"),state,send))
        self.assertNotIn("private spelling",state.read_text())
        self.assertEqual(send.call_count,2)

    def test_workflow_gates_report_private_draw_and_existing_ops_alert(self):
        workflow=ROOT/".github/workflows"
        build=yaml.safe_load((workflow/"football-identity-map.yml").read_text())
        step=next(s for s in build["jobs"]["map"]["steps"] if "--review-report" in s.get("run",""))
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",step["if"])
        self.assertIn("/identity/spot-checks/",step["run"])
        self.assertIn("identity/review-report.json",step["run"])
        self.assertIn("test_football_identity_review.py",str(build["jobs"]["test"]))
        ops=yaml.safe_load((workflow/"ops-alert-check.yml").read_text())
        job=next(j for j in ops["jobs"].values() if "football_identity_notice.py" in str(j))
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",job["if"])
        self.assertIn("OPS_ALERT_TELEGRAM_BOT_TOKEN",str(job))
