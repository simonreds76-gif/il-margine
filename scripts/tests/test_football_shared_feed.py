import os
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from soccer_data_feed import Feed, Pending
from football_feed_consumers import scheduled, verified_penalties
from football_feed_fixtures import reconcile_results


class Store:
    def __init__(self):
        self.lock=threading.Lock()
        self.items={}
    def get(self,key):
        return self.items.get(key)
    def put(self,key,value,replace=True):
        with self.lock:
            if not replace and key in self.items:
                return False
            self.items[key]=value
            return True


def fixture():
    return dict(id="match_abc",utc_date="2026-12-02T19:30:00Z",home_team={"id":"h","name":"Home"},
                away_team={"id":"a","name":"Away"},score={"home":1,"away":0,"regulation":{"home":1,"away":0}},
                status="finished",shotmap_available=True)


class Static:
    def __init__(self,rows,shots=None,events=None):
        self.rows=rows
        self.shots=shots
        self.events=events
    def calendar(self,league):
        return (self.rows if league=="epl" else []),"2026-12-02T10:00:00Z"
    def read(self,path):
        if path.endswith("/timeline"):
            return {"body":{"data":{"events":self.events}}}
        return {"body":{"data":self.shots,"meta":{"is_final":True}}}


class Coverage(unittest.TestCase):
    def setUp(self):
        # These cases cover the shared feed on its own. The job that runs them switches the hosted
        # archive on for its real work, and the stand-in feeds here have no archive to read.
        from unittest.mock import patch
        env=patch.dict(os.environ,FOOTBALL_HOSTED_MATCH_EVIDENCE="0")
        env.start()
        self.addCleanup(env.stop)

    def test_midnight_lease_never_spends_tomorrows_call_against_yesterday(self):
        from unittest.mock import Mock
        before=datetime(2026,12,3,23,59,59,tzinfo=timezone.utc)
        after=datetime(2026,12,4,tzinfo=timezone.utc)
        feed=Feed(Store(),lambda:before,http=Mock())
        def reserve(path):
            feed.clock=lambda:after
            return "2026-12-03"
        feed.reserve=reserve
        with self.assertRaisesRegex(Pending,"rollover"):
            feed.read("matches")
        feed.http.get.assert_not_called()

    def test_calendar_keeps_the_saved_fixture_list_when_its_refresh_is_held(self):
        # A game that should have finished asks for a newer calendar. When that refresh cannot be had
        # (another attempt holds this minute's lease), the saved list is still valid and must be used:
        # one held refresh used to stop every line-up for the league.
        from unittest.mock import Mock, patch
        from urllib.parse import urlencode
        from datetime import timedelta
        from soccer_data_feed import LEAGUES, opaque
        now=datetime(2026,12,5,21,24,50,tzinfo=timezone.utc)
        day=now.date()
        params=dict(competition_id=LEAGUES["epl"][0],date_from=str(day-timedelta(days=8)),
                    date_to=str(day+timedelta(days=21)),per_page=100)
        digest=opaque("matches?"+urlencode(sorted(params.items())))
        row=dict(id="match_late",competition_id=LEAGUES["epl"][0],utc_date="2026-12-05T17:30:00Z",status="live",
                 home_team={"id":"h","name":"Home"},away_team={"id":"a","name":"Away"})
        saved_at="2026-12-05T19:24:40+00:00"
        store=Store()
        store.put("cache/"+digest+".json",{"at":saved_at,"body":{"data":[row],"meta":{"total_pages":1,"total":1}}})
        store.put(f"locks/{now:%Y%m%d%H%M}/{digest}.json",{"at":now.isoformat()})
        feed=Feed(store,lambda:now,http=Mock())
        with patch("soccer_data_feed.time.sleep"):
            rows,at=feed.calendar("epl")
        self.assertEqual([f["id"] for f in rows],["match_late"])
        self.assertEqual(at,saved_at)
        feed.http.get.assert_not_called()
        # The planner's stdout is parsed as JSON, so the note must go to stderr (6 Dec, 19:53 and 20:08 UTC).
        import io, contextlib
        out=io.StringIO()
        with patch("soccer_data_feed.time.sleep"), contextlib.redirect_stdout(out):
            Feed(store,lambda:now,http=Mock()).calendar("epl")
        self.assertEqual(out.getvalue(),"")

    def test_parallel_clients_share_exact_cap_even_on_restarts(self):
        for day,limit in ((2,7),(3,50)):
            store=Store()
            def run(i):
                try:
                    Feed(store,lambda:datetime(2026,12,day,tzinfo=timezone.utc)).reserve("matches" if i%3 else "matches/match_a/shotmap")
                    return 1
                except Pending:
                    return 0
            with ThreadPoolExecutor(12) as pool:
                self.assertEqual(sum(pool.map(run,range(200))),limit)
            self.assertEqual(len(store.items),limit)

    def test_lineups_cannot_exhaust_detail_and_calendar_slots(self):
        store=Store()
        feed=Feed(store,lambda:datetime(2026,12,5,tzinfo=timezone.utc))
        for _ in range(6):feed.reserve("matches/match_a/lineups")
        with self.assertRaises(Pending):feed.reserve("matches/match_b/lineups")
        feed.reserve("matches/match_b/shotmap")
        feed.reserve("matches")

    def test_stoppage_time_and_shootout(self):
        f=fixture()
        shot=dict(id="s",team_id="h",minute=45,result="goal",situation="penalty",is_penalty=True,player_id="p",player_name="Player")
        evt=dict(type="penalty_scored",minute=45,period="first_half",extra_time=3,player={"id":"p"},team={"id":"h"})
        self.assertEqual(verified_penalties(f,Static([f],[shot,dict(shot,situation="shootout")],[evt]))[0]["label"],"45+3")
        with self.assertRaises(Pending):verified_penalties(f,Static([f],[shot],[dict(evt,player={"id":"x"})]))
        with self.assertRaises(Pending):verified_penalties(f,Static([f],[]))
        with self.assertRaises(Pending):verified_penalties(f,Static([f],[shot,dict(shot,id="s2",minute=46)],[evt]))

    def test_a_penalty_the_timeline_does_not_list_is_held_with_what_the_shot_map_knows(self):
        # Leverkusen v Moenchengladbach, 5 Dec 2026: the shot map had the 90th-minute penalty, the timeline
        # stopped before it. That is a missing figure, not two readings that disagree.
        from soccer_data_feed import StoppageUnread
        from football_feed_consumers import _primary_penalties
        f=fixture()
        early=dict(id="s1",team_id="h",minute=80,result="goal",situation="penalty",is_penalty=True,player_id="p",player_name="Player")
        late=dict(early,id="s2",minute=90)
        listed=dict(type="penalty_scored",minute=80,period="second_half",extra_time=0,player={"id":"p"},team={"id":"h"})
        with self.assertRaises(StoppageUnread) as held:
            _primary_penalties(f,Static([f],[early,late],[listed]))
        self.assertEqual([(p["minute"],p["outcome"],p["label"]) for p in held.exception.partial],
                         [(80,"scored","80"),(90,"scored",None)])
        twice=dict(listed,minute=90,extra_time=6)
        with self.assertRaisesRegex(Pending,"Ambiguous"):
            _primary_penalties(f,Static([f],[early,late],[listed,twice,twice]))

    def test_fixture_identity_and_reschedule(self):
        f=dict(fixture(),status="scheduled")
        now=datetime(2026,12,2,tzinfo=timezone.utc)
        rows=scheduled("epl",now.date(),now.date(),[],Static([f]))
        self.assertNotIn("fotmob_match_id",rows[0])
        old=dict(rows[0],lineup_type="standard",home_players=["Verified"],away_players=["Known"])
        self.assertEqual(scheduled("epl",now.date(),now.date(),[old],Static([f]))[0]["home_players"],["Verified"])
        moved=dict(f,utc_date="2026-12-02T21:30:00Z")
        self.assertEqual(scheduled("epl",now.date(),now.date(),[old],Static([moved]))[0]["lineup_type"],"pending")
        self.assertEqual(scheduled("epl",now.date(),now.date(),[old],Static([dict(f,status="cancelled")])),[])

    def test_archive_crosscheck_holds_score_conflict(self):
        f=fixture()
        now=datetime(2026,12,3,tzinfo=timezone.utc)
        rows=reconcile_results([],{},["Home","Away"],now,Static([f]))
        self.assertEqual(rows[0]["score"],[1,0])
        self.assertNotIn("odds",rows[0])
        rows=reconcile_results([dict(rows[0],score=[2,0])],{},["Home","Away"],now,Static([f]))
        self.assertIsNone(rows[0]["score"])
