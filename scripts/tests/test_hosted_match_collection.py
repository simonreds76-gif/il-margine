import copy
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hosted_match_collect import FINAL, Reader, StopBudget, collect, tasks_for, validate, verify_replay
from hosted_match_store import PREFIX, current_path, load_payload, save_observation


class Store:
    def __init__(self):
        self.objects = {}

    def get(self, path):
        return copy.deepcopy(self.objects.get(path))

    def put(self, path, obj, replace=True):
        if not replace and path in self.objects:
            return False
        self.objects[path] = copy.deepcopy(obj)
        return True


class TestHosted(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.now = datetime.now(timezone.utc)
        self.f = dict(id=100,league_id=1,season_id=3,event_date=self.now.isoformat(),home_team_id=5,
                      away_team_id=8,home_team="H",away_team="A",status="finished",replaced_by=None,
                      home_score=1,away_score=0)
        self.state = dict(fixture=self.f,resources={},lineup_stages={})
        self.lineup = {"event_id":100,"lineup_status":"predicted","lineups":{
            s:{"team_id":t,"players":[{"id":t*100+i} for i in range(11)]}
            for s,t in (("home",5),("away",8))}}

    def test_first_observation_survives_phase_changes(self):
        pre = (self.now-timedelta(hours=1)).isoformat()
        early = save_observation(self.store,self.state,"lineups",self.lineup,pre,"prematch","predicted")
        self.lineup["lineup_status"]="confirmed"
        self.assertEqual(validate("lineups",self.lineup,self.f),"confirmed")
        recent = save_observation(self.store,self.state,"lineups",self.lineup,self.now.isoformat(),"final","confirmed")
        repeated = save_observation(self.store,self.state,"lineups",self.lineup,(self.now+timedelta(days=1)).isoformat(),"final","confirmed")
        self.assertEqual(recent["revision"],repeated["revision"])
        state = self.store.get(current_path(100))
        self.assertEqual(load_payload(self.store,early)["lineup_status"],"predicted")
        self.assertEqual(state["lineup_stages"]["predicted"]["stage_first_seen"],pre)
        self.assertEqual(state["lineup_stages"]["confirmed"]["stage_first_seen"],self.now.isoformat())
        self.assertEqual(self.store.get(recent["revision"])["previous"],early["revision"])

    def test_missing_recheck_keeps_verified_body_and_zero_saves(self):
        doc={"event_id":100,"count":2,"player_stats":[{"event_id":100,"player_id":i,
            "team_id":t,"minutes_played":90,"saves":0} for i,t in [(81,8),(51,5)]]}
        self.assertEqual(validate("player-stats",doc,self.f),"available")
        ref=save_observation(self.store,self.state,"player-stats",doc,self.now.isoformat(),"final","available")
        save_observation(self.store,self.state,"player-stats",{"event_id":100,"player_stats":[]},
                         (self.now+timedelta(days=1)).isoformat(),"final","incomplete")
        self.assertEqual(self.state["resources"]["player-stats"],ref)
        self.assertEqual(load_payload(self.store,ref)["player_stats"][0]["saves"],0)
        self.assertIn("player-stats",self.state["unverified_rechecks"])
        attempt=self.state["unverified_rechecks"]["player-stats"]["revision"]
        save_observation(self.store,self.state,"player-stats",{"event_id":100,"player_stats":[]},
                         (self.now+timedelta(days=2)).isoformat(),"final","incomplete")
        self.assertEqual(attempt,self.state["unverified_rechecks"]["player-stats"]["revision"])
        self.store.objects[ref["path"]]["sha256"]="bad"
        with self.assertRaises(ValueError):load_payload(self.store,ref)

    def test_wrong_identity_and_short_xi_held(self):
        self.lineup["lineups"]["away"]["players"].pop()
        self.assertEqual(validate("lineups",self.lineup,self.f),"incomplete")
        with self.assertRaises(ValueError):validate("incidents",{"event_id":200,"incidents":[]},self.f)
        self.assertEqual(validate("incidents",{"event_id":100,"incidents":[]},self.f),"incomplete")

    def test_final_replay_resumes_and_skips_completed_families(self):
        f=self.f
        line=copy.deepcopy(self.lineup)
        line["lineup_status"]="confirmed"
        class Fake:
            used=0
            cap=3
            def get(self, route, params=None):
                if self.used==self.cap:raise StopBudget("test cap")
                self.used+=1
                if params:return {"results":[f],"next":None}
                return {"incidents":{"event_id":100,"incidents":[{"type":"period"}]},"lineups":line,
                    "player-stats":{"event_id":100,"player_stats":[{"event_id":100,"team_id":t,
                    "player_id":t,"minutes_played":90} for t in (5,8)]},
                    "stats":{"event_id":100,"stats":{"home":{"x":1},"away":{"x":2}}}}[route.split("/")[-2]]
        fake=Fake()
        day=self.now.date()
        result=collect(self.store,fake,day,day,[1],True)
        self.assertEqual(result["deferred"],2)
        fake.used,fake.cap=0,50
        self.assertEqual(collect(self.store,fake,day,day,[1],True)["provider_reads"],3)
        fake.used=0
        replay=collect(self.store,fake,day,day,[1],True)
        self.assertEqual(replay["provider_reads"],1)
        self.assertEqual(replay["readback"]["complete"],1)
        self.assertEqual(replay["readback"]["player_rows"],2)
        self.assertEqual(set(self.store.get(current_path(100))["resources"]),set(FINAL))
        state=self.store.get(current_path(100))
        state["unverified_rechecks"]={"lineups":{"status":"unavailable"}}
        self.store.put(current_path(100),state)
        self.assertEqual(verify_replay(self.store,{100:f},self.now)["incomplete"],1)

    def test_predicted_xi_rechecked_before_kickoff(self):
        self.f.update(status="notstarted",event_date=(self.now+timedelta(minutes=40)).isoformat())
        checks={"lineups":{"status":"predicted","phase":"prematch","last_checked":
                           (self.now-timedelta(minutes=30)).isoformat()}}
        self.assertEqual(tasks_for(self.f,checks,self.now)[0][-1],"lineups")
        checks["lineups"]["status"]="confirmed"
        self.assertEqual(tasks_for(self.f,checks,self.now)[0][-1],"lineups")
        checks["lineups"]["last_checked"]=self.now.isoformat()
        self.assertFalse(tasks_for(self.f,checks,self.now))
        self.f.update(status="live")
        self.assertEqual([t[-1] for t in tasks_for(self.f,checks,self.now)],["incidents"])

    def test_matchday_lineups_get_rechecked_before_historical_backfill(self):
        def fixture(key, hours, status):
            return dict(self.f, id=key, status=status,
                        event_date=(self.now + timedelta(hours=hours)).isoformat())

        def checks(age):
            return {"lineups": {"status": "predicted", "phase": "prematch",
                                "last_checked": (self.now - timedelta(hours=age)).isoformat()}}

        due = [fixture(key, 19, "scheduled") for key in range(1, 5)]
        backlog = [fixture(key, -36, "finished") for key in range(10, 30)]
        distant = [fixture(key, 40, "scheduled") for key in range(30, 40)]
        queue = [(match, {}) for match in backlog + distant]
        queue.extend((match, checks(7)) for match in due)
        queue.extend([(fixture(41, 0.5, "scheduled"), checks(1)),
                      (fixture(42, -0.5, "live"), {}),
                      (fixture(43, 19, "scheduled"), checks(1))])
        ordered = sorted(task for match, history in queue
                         for task in tasks_for(match, history, self.now))
        first = [task[3] for task in ordered[:7]]
        self.assertEqual(first[:3], [41, 42, 42])
        self.assertCountEqual(first[3:], [1, 2, 3, 4])
        self.assertCountEqual([task[3] for task in ordered[7:17]], range(30, 40))
        self.assertNotIn(43, [task[3] for task in ordered])
        self.assertIn(10, [task[3] for task in ordered[7:56]])

    def test_two_readers_cannot_share_quota_slots(self):
        from unittest.mock import Mock
        def reader():
            obj=Reader.__new__(Reader)
            obj.store=self.store
            obj.day=self.now.date().isoformat()
            obj.ledger=PREFIX+"test"
            obj.limit=100
            obj.available=None
            obj.credit=obj.used=0
            obj.slot=159
            obj.origin="https://example.invalid"
            obj.session=Mock()
            obj.session.get.return_value.status_code=200
            obj.session.get.return_value.headers={}
            return obj
        a,b=reader(),reader()
        a.get("/test")
        with self.assertRaises(StopBudget):b.get("/test")
        a.available=250
        with self.assertRaises(StopBudget):a.get("/test")
        self.assertEqual(a.session.get.call_count,1)

    def one_reader(self):
        from unittest.mock import Mock
        obj=Reader.__new__(Reader)
        obj.store=self.store
        obj.day=self.now.date().isoformat()
        obj.ledger=PREFIX+"retry"
        obj.limit=100
        obj.available=None
        obj.credit=obj.used=0
        obj.slot=159
        obj.origin="https://example.invalid"
        obj.session=Mock()
        return obj

    def test_a_dropped_request_is_tried_once_more_and_both_reads_are_counted(self):
        # Seen 7 Dec 2026: one request in a run got no answer and the whole collection stopped.
        import requests
        from unittest.mock import Mock, patch
        reader=self.one_reader()
        good=Mock(status_code=200,headers={})
        good.json.return_value={"ok":True}
        reader.session.get.side_effect=[requests.ConnectionError("dropped"),good]
        with patch("hosted_match_collect.time.sleep") as pause:
            self.assertEqual(reader.get("/test"),{"ok":True})
        self.assertEqual((reader.session.get.call_count,reader.used,pause.call_count),(2,2,1))

    def test_a_request_dropped_twice_still_stops_the_collection(self):
        import requests
        from unittest.mock import patch
        from hosted_match_collect import SourceFailure
        reader=self.one_reader()
        reader.session.get.side_effect=requests.Timeout("no answer")
        with patch("hosted_match_collect.time.sleep"), self.assertRaisesRegex(SourceFailure,"football service connection failed"):
            reader.get("/test")
        self.assertEqual(reader.session.get.call_count,2)

    def test_a_refused_request_is_not_tried_again(self):
        from unittest.mock import Mock, patch
        from hosted_match_collect import SourceFailure
        reader=self.one_reader()
        reader.session.get.return_value=Mock(status_code=500,headers={})
        with patch("hosted_match_collect.time.sleep"), self.assertRaisesRegex(SourceFailure,"HTTP 500"):
            reader.get("/test")
        self.assertEqual(reader.session.get.call_count,1)
