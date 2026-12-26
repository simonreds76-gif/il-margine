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

    def test_out_of_scope_is_excluded_from_totals_report_and_pending_notice(self):
        from football_player_map import open_count
        key = "pitchapi-player/p_one"
        self.review = {key: {"kind": "pitchapi-player", "status": "out-of-scope"},
                       "collision": {"kind": "pitchapi-old-log-collision", "claimants": ["p_one"]}}
        report, _, _ = self.reports()
        self.assertEqual(open_count(self.review), 1)
        self.assertEqual(report["open_items"], 1)
        self.assertEqual(report["open_by_kind"], {"pitchapi-old-log-collision": 1})
        self.assertNotIn(reports.fingerprint(key), report["scheduled"])


    def test_review_schedule_retains_future_fixtures_but_notice_uses_today(self):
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
        self.assertEqual(len(report["scheduled"]), 4)
        self.assertEqual(notice.due(report, NOW), {})
        self.assertEqual(len(notice.due(report, instant("2026-12-11T09:59:00Z"))), 2)
        self.assertEqual(len(notice.due(report, instant("2026-12-12T12:00:01Z"))), 1)
        self.assertEqual(notice.due(report, instant("2026-12-15T12:00:00Z")), {})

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
        self.assertEqual(len(report["scheduled"]),7)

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
        now = instant("2026-12-11T09:59:00Z")
        with self.assertRaises(RuntimeError):
            notice.deliver(report,now,state,send)
        self.assertFalse(state.exists())
        send.return_value=True
        self.assertTrue(notice.deliver(report,now,state,send))
        send.assert_called_with("Name check, not urgent. 2 players on today's boards are not matched yet between our "
                                "sources. Send this to Claude to match them.")
        self.assertFalse(notice.deliver(report,now,state,send))
        self.assertFalse(notice.deliver(report,instant("2026-12-15T12:00:00Z"),state,send))
        self.assertNotIn("private spelling",state.read_text())
        self.assertEqual(send.call_count,2)

    def test_alert_names_the_players_and_keeps_them_out_of_the_receipt(self):
        report={"scheduled":{"a":[SOON],"b":[SOON]},"names":{"a":"Zed Two (South)","b":"Al One (North)"}}
        state, send = self.archive/"receipt.json", Mock(return_value=True)
        self.assertTrue(notice.deliver(report,instant("2026-12-11T09:59:00Z"),state,send))
        self.assertIn("2 players on today's boards are not matched yet between our sources: "
                      "Al One (North), Zed Two (South).",send.call_args.args[0])
        self.assertNotIn("Zed Two",state.read_text())
        self.assertIn("1 player on today's boards is",notice.message({"a":[SOON]},report["names"]))
        many=notice.message({str(i):[SOON] for i in range(12)},{str(i):f"P{i}" for i in range(12)})
        self.assertIn(" and 2 more",many)

    def test_workflow_gates_report_private_draw_and_existing_ops_alert(self):
        workflow=ROOT/".github/workflows"
        build=yaml.safe_load((workflow/"football-identity-map.yml").read_text())
        step=next(s for s in build["jobs"]["map"]["steps"] if "replay_football_players.sh" in s.get("run",""))
        replay=(ROOT/"scripts/replay_football_players.sh").read_text()
        self.assertIn("--review-report",replay)
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",step["if"])
        self.assertIn("/identity/spot-checks/",replay)
        self.assertIn("identity/review-report.json",replay)
        self.assertIn("test_football_identity_review.py",str(build["jobs"]["test"]))
        ops=yaml.safe_load((workflow/"ops-alert-check.yml").read_text())
        job=next(j for j in ops["jobs"].values() if "football_identity_notice.py" in str(j))
        self.assertIn("FOOTBALL_IDENTITY_PLAYERS_ENABLED",job["if"])
        self.assertIn("OPS_ALERT_TELEGRAM_BOT_TOKEN",str(job))

    def test_malformed_bet365_row_with_a_trustworthy_kickoff_can_still_be_urgent(self):
        self.write(self.archive/"prices/oddsdirect-bet365/state/scorers.json",{
            "source":"oddsdirect_bet365", "bookmaker":"Bet365","market":"anytime_goalscorer",
            "fixtures":[{"fixture_id":"bad","kickoff":SOON,"players":None}]})
        self.review={"bad":{"kind":"bet365-fixture","fixture":"bad","reason":"bad-fixture"}}
        self.assertEqual(len(self.reports()[0]["scheduled"]),1)

    def test_held_spelling_on_a_bet365_board_stays_urgent_if_the_source_link_was_withdrawn(self):
        self.games={"1":{"kickoff":SOON,"competition":"England Premier League","home":"North",
                         "away":"Elsewhere","players":{"Alex Jones":{"home":[SOON,SOON]}}}}
        self.clubs["IMC-00001"]["spellings"]=[source("North",rule="club-key-country-league",club=None)]
        _,_,draw=self.reports()
        row=next(i for i,link in enumerate(draw["links"],1) if link["spelling"]=="Alex Jones")
        reports.record_dispute(draw,row,self.review)
        reports.apply_disputes(self.people,self.clubs,self.review)
        self.assertEqual(len(self.reports()[0]["scheduled"]),1)

    def test_writer_saves_report_and_dispute_replay_drops_dependent_club_inferences(self):
        from test_football_bet365_names import Bet365Names
        import football_player_map as writer
        fixture=Bet365Names()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        original=fixture.snapshot()
        args=(fixture.archive,"2026-12-10")
        options=dict(pitchapi_root=fixture.gold,bet365=True,report_at=NOW)
        dry=writer.build(*args,dry_run=True,**options)
        self.assertEqual(fixture.snapshot(),original)
        self.assertEqual(writer.build(*args,**options),dry)
        path=next((fixture.archive/"identity/spot-checks").glob("*.json"))
        draw=json.loads(path.read_bytes())
        one=next(i for i,link in enumerate(draw["links"],1) if link["entity"]=="club" and link["source"]=="bet365"
                 and link["spelling"]=="North FC")
        review=fixture.read("review")
        reports.record_dispute(draw,one,review)
        fixture.put(fixture.archive/"identity/review.json",review)
        writer.build(*args,**options)
        auto=[s for _,s in fixture.aliases() if s["status"] in {"confirmed","probable"}]
        self.assertEqual(auto,[])
        self.assertEqual(fixture.read("review-report")["open_items"],len([x for x in fixture.read("review").values()
                                                                        if x.get("status")!="resolved"]))
        self.assertEqual(json.loads(path.read_bytes()),draw)
        self.assertEqual(fixture.snapshot()[Path("archive/bets/settled-history.json")],
                         original[Path("archive/bets/settled-history.json")])

    def test_doubting_pitchapi_club_id_prevents_using_it_to_link_the_team_sheet(self):
        from test_football_pitchapi_map import PitchMap
        fixture=PitchMap()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.run_map()
        fixture.clubs["C1"]["status"]="confirmed"
        links=reports.sample_population({},fixture.clubs)
        picked=next(link for link in links.values() if link["link_kind"]=="id" and link["id"]=="C1")
        reports.record_dispute({"week":"2026-W23","map_revision":"rev","links":[picked]},1,fixture.review)
        # The unresolved home ID prevents an exact fixture match for either side.
        # An independent dated match-stat observation still identifies the away player.
        fixture.game["players"] = [{"id":"p_b","team":"t_a","name":"Sam West","s":{"minutes_played":90}}]
        fixture.run_map()
        self.assertNotIn("pitchapi",fixture.people["P1"]["ids"])
        self.assertEqual(fixture.people["P2"]["ids"]["pitchapi"],"p_b")


    def test_held_spelling_table_entry_cannot_supply_a_club_link_on_replay(self):
        from test_football_pitchapi_map import PitchMap
        fixture=PitchMap()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.write(fixture.gold/"src/data/club-badges.json",{"leagues":{"epl":{"teams":{
            "North":{"aliases":["Unrelated Town"]}}}}})
        fixture.cross["epl"]["teams"]["t_h"]="Unrelated Town"
        fixture.game["home"]["name"]="Unrelated Town"
        fixture.run_map()
        fixture.clubs["C1"]["status"]="confirmed"
        picked=next(x for x in reports.sample_population({},fixture.clubs).values()
                    if x["source"]=="club-display" and x["spelling"]=="Unrelated Town")
        reports.record_dispute({"week":"2026-W23","map_revision":"rev","links":[picked]},1,fixture.review)
        fixture.run_map()
        self.assertNotIn("pitchapi",fixture.people["P1"]["ids"])

    def test_london_week_rolls_over_at_local_midnight_in_summer(self):
        self.assertEqual(self.reports(instant("2026-07-05T23:05:00Z"))[2]["week"],"2026-W28")

    def test_hourly_job_restores_only_its_own_main_workflow_acknowledgements(self):
        flow=yaml.safe_load((ROOT/".github/workflows/ops-alert-check.yml").read_text())
        job=flow["jobs"]["identity-review"]
        self.assertEqual(job["permissions"], {"contents":"read","actions":"read"})
        steps=job["steps"]
        load=next(s for s in steps if s.get("uses","").startswith("actions/download-artifact"))
        save=next(s for s in steps if s.get("uses","").startswith("actions/upload-artifact"))
        self.assertEqual(load["with"]["name"],save["with"]["name"])
        self.assertTrue(save["with"]["path"].endswith("/receipt.json"))
        self.assertIn("steps.notice.outputs.sent",save["if"])
        lookup=next(s["with"]["script"] for s in steps if s.get("uses","").startswith("actions/github-script"))
        for field in ("workflow_id","head_branch","workflow_dispatch","schedule"):
            self.assertIn(field,lookup)

    def test_receipt_lookup_uses_the_artifacts_api_and_ignores_foreign_workflows(self):
        import subprocess
        flow=yaml.safe_load((ROOT/".github/workflows/ops-alert-check.yml").read_text())
        steps=flow["jobs"]["identity-review"]["steps"]
        lookup=next(s["with"]["script"] for s in steps if s.get("uses","").startswith("actions/github-script"))
        harness="""
const repo = {owner:"owner", repo:"repo"};
const base = {full_name:"owner/repo"};
const actions = {
  getWorkflow: async () => ({data:{id:7}}),
  listArtifactsForRepo: async () => ({data:{artifacts:[{workflow_run:{id:4,head_branch:"main"}},
                                                       {workflow_run:{id:5,head_branch:"main"}}]}}),
  getWorkflowRun: async ({run_id}) => ({data:{id:run_id,workflow_id:run_id===4?8:7,event:"schedule",
                                              head_repository:base,repository:base}})
};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction("github","context","core",process.argv[1])({rest:{actions}},{repo},
    {setOutput:(key,value)=>process.stdout.write(key+"="+value)}).catch(()=>process.exit(1));
"""
        result=subprocess.run(["node","-e",harness,lookup],capture_output=True,text=True)
        self.assertEqual((result.returncode,result.stdout),(0,"run_id=5"))

    def test_receipt_lookup_finds_receipts_saved_by_workflow_run_triggers(self):
        import subprocess
        flow=yaml.safe_load((ROOT/".github/workflows/ops-alert-check.yml").read_text())
        steps=flow["jobs"]["identity-review"]["steps"]
        lookup=next(s["with"]["script"] for s in steps if s.get("uses","").startswith("actions/github-script"))
        harness="""
const repo = {owner:"owner", repo:"repo"};
const base = {full_name:"owner/repo"};
const actions = {
  getWorkflow: async () => ({data:{id:7}}),
  listArtifactsForRepo: async () => ({data:{artifacts:[{workflow_run:{id:6,head_branch:"main"}}]}}),
  getWorkflowRun: async ({run_id}) => ({data:{id:run_id,workflow_id:7,event:"workflow_run",
                                              head_repository:base,repository:base}})
};
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
new AsyncFunction("github","context","core",process.argv[1])({rest:{actions}},{repo},
    {setOutput:(key,value)=>process.stdout.write(key+"="+value)}).catch(()=>process.exit(1));
"""
        result=subprocess.run(["node","-e",harness,lookup],capture_output=True,text=True)
        self.assertEqual((result.returncode,result.stdout),(0,"run_id=6"))

    def test_earlier_source_spelling_shows_dated_club_context_without_backdating_membership(self):
        self.row["spellings"][1].update(last_seen="2026-01-01",first_seen="2025-12-03",club=None)
        draw=self.reports()[2]
        link=next(r for r in draw["links"] if r["link_kind"]=="spelling" and r["source"]=="pitchapi")
        self.assertEqual((link["club"],link["club_context"],link["club_as_of"]),
                         ("North","latest-confirmed-spell","2026-12-08"))
        self.assertEqual(link["last_seen"],"2026-01-01")
class DisplayedNotice(unittest.TestCase):
    def setUp(self):
        self.start = "2026-12-12T20:00:00Z"
        self.now = instant("2026-12-12T19:49:28Z")
        self.clubs = {
            "home-id": {"name": "North FC", "spellings": [{"text": "North", "status": "confirmed"}]},
            "away-id": {"name": "East Albion"},
        }
        self.lab = {"fixtures": [{"kickoffUtc": self.start, "teams": [
            {"name": "North FC", "players": [{"name": "Álex Jones"}], "substitutes": []},
            {"name": "East Albion", "players": [{"name": "Alex Jones"}], "substitutes": []},
        ]}]}
        self.rows = {
            "raw": {"kind": "statshub-player", "text": "Raw Price Name", "club": "home-id"},
            "club": {"kind": "club-spelling", "text": "North FC"},
            "wrong-fixture": {"kind": "bet365-player", "text": "Alex Jones", "home": "North",
                              "away": "West", "side": "home"},
            "duplicate": {"kind": "bet365-player", "text": "Alex Jones", "home": "North",
                          "away": "East Albion", "side": "home"},
            "shown": {"kind": "statshub-player", "text": "Alex Jones", "club": "home-id"},
            "resolved": {"kind": "statshub-player", "text": "Alex Jones", "club": "away-id", "status": "resolved"},
            "pitchapi-player/p_bench": {"kind": "pitchapi-player"},
        }
        self.pitch = {"fixtures": [{"time_utc": self.start, "home_team": "North", "away_team": "East Albion",
                                   "home": {"starters": [], "subs": [{"id": "p_bench", "name": "Bench Only"}]}, "away": {}}]}

    def report(self, extra=()):
        from football_identity_display import displayed_report
        queue = {"scheduled": {reports.fingerprint(key): [self.start] for key in self.rows}}
        return displayed_report(queue, self.rows, self.lab, self.clubs, self.pitch, extra)

    def test_counts_named_players_on_the_actual_board_once(self):
        before = copy.deepcopy(self.rows)
        self.assertEqual(len(notice.due(self.report(), self.now)), 1)
        self.assertEqual(self.rows, before)
        del self.rows["duplicate"], self.rows["shown"]
        self.assertEqual(notice.due(self.report(), self.now), {})
        # Only the fixture directory supplies this unmapped substitute before the Board publishes it.
        self.lab["fixtures"][0]["teams"][0]["substitutes"] = ["Bench Only"]
        self.assertEqual(len(notice.due(self.report(), self.now)), 1)
        self.rows["pitchapi-player/p_bench"]["status"] = "out-of-scope"
        self.assertEqual(notice.due(self.report(), self.now), {})

    def test_a_displayed_signal_can_make_a_name_actionable(self):
        self.rows["shown"]["text"] = "Published Keeper"
        del self.rows["duplicate"]
        signals = [{"kickoff_at": self.start, "home_team": "North", "away_team": "East Albion",
                    "team": "North", "goalkeeper": "Published Keeper"}]
        self.assertEqual(len(notice.due(self.report(signals), self.now)), 1)

    def test_today_boundary_is_london_midnight_and_past_kickoffs_do_not_count(self):
        now = instant("2026-06-12T21:30:00Z")
        report = {"scheduled": {"past": ["2026-06-12T21:20:00Z"],
                                "tonight": ["2026-06-12T22:45:00Z"],
                                "tomorrow": ["2026-06-12T23:05:00Z"]}}
        self.assertEqual(list(notice.due(report, now)), ["tonight"])
