import copy
import unittest
from datetime import timedelta

from test_tennis_sharp_feed import START, event, snap
import tennis_sharp_feed as pilot
import desk_reschedules as schedules
import desk_games


class RevisedStartTests(unittest.TestCase):
    def setUp(self):
        first = snap([event()], 20)
        self.last, _ = pilot.advance({}, first)
        self.start = (START + timedelta(days=1)).isoformat()
        self.market = event(starts=self.start)
        self.revised = snap([self.market], -5)
        self.uid = self.revised["events"]["100"]["fixture"]

    def proof(self, board):
        return {self.uid:dict(status="unplayed",event="100",start=self.start,until=self.start,checked=board["observed"])}

    def test_listing_survives_hold_then_restores_and_resets_comparisons(self):
        state,_ = pilot.advance(self.last,self.revised)
        self.assertFalse(state["events"])
        self.assertEqual(state["listings"]["100"]["previous_start"], START.isoformat())
        self.assertEqual(state["listings"]["100"]["play_state"], "unknown")
        for ix, minutes in enumerate((20,35,50,65)):
            next_board = snap([self.market], -minutes)
            next_board["events"]["100"]["home_price"] = 2.3 - ix*.2
            evidence = self.proof(next_board) if ix != 2 else {}
            next_state,_ = pilot.advance(state,next_board,checks=evidence)
            held = {k for k,v in next_state["guards"].items() if v["blocked"]}
            batch = desk_games.compare(state,next_board,next_state,held,opening_book={})
            self.assertEqual(bool(batch["moves"]), ix == 1)
            self.assertFalse(batch["alert_ids"])  # Next day; visible on the board, outside Telegram.
            state=next_state

    def test_started_fixture_never_reopens_on_other_schedule_or_scoreboard(self):
        live = snap([event(event_type="live"),self.market], -4)
        state,_ = pilot.advance(self.last,live)
        state,_ = pilot.advance(state,self.revised,checks=self.proof(self.revised))
        self.assertFalse(state["events"])
        self.assertEqual(state["listings"]["100"]["play_state"], "started")

    def test_unpriced_and_wrong_or_old_evidence(self):
        board = snap([event(starts=self.start,is_have_odds=False)],-5)
        self.assertFalse(board["events"])
        state,_ = pilot.advance(self.last,board)
        self.assertIn("100",state["listings"])
        for field,value in (("start",START.isoformat()),("event","139"),("checked",START.isoformat())):
            proof=self.proof(self.revised)
            proof[self.uid][field]=value
            state,_=pilot.advance(self.last,self.revised,checks=proof)
            self.assertFalse(state["events"])

    def test_legacy_block_needs_audited_schedule_as_well_as_fresh_status(self):
        self.last["guards"][self.uid] = dict(start=self.start,blocked=True,issued=True)
        state,_=pilot.advance(self.last,self.revised,checks=self.proof(self.revised))
        self.assertFalse(state["events"])
        review={self.uid:dict(event="100",start=self.start,previous_start=START.isoformat())}
        recovered,_=pilot.advance(self.last,self.revised,checks=self.proof(self.revised),legacy=review)
        self.assertIn("100",recovered["events"])
        self.assertTrue(recovered["guards"][self.uid]["issued"])

    def test_explicit_unplayed_only_if_match_identity_and_all_score_fields_agree(self):
        row=self.revised["events"]["100"]
        day=dict(id=3,sportId=3,competitionId=7,startTime=self.start,statusText="Scheduled",statusGroup=2,
                 gameTime=-1,hasPointByPoint=False,homeCompetitor=dict(id=1,name="Test Home",score=-1),
                 awayCompetitor=dict(id=2,name="Test Away",score=-1))
        detail={**copy.deepcopy(day),"stages":[dict(homeCompetitorScore=-1,awayCompetitorScore=-1)]}
        board=dict(games=[day],countries=[dict(id=4,name="Challenger")],
                   competitions=[dict(id=7,name="Helsinki",countryId=4)])
        def load(path,**kwargs):
            return board if path=="games" else {"game":detail}
        def check():
            return schedules.check([row],load=load,clock=lambda:START)
        self.assertEqual(check()[self.uid]["status"],"unplayed")
        detail["homeCompetitor"]["id"]=55
        self.assertFalse(check())
        detail["homeCompetitor"]["id"]=1
        detail["stages"][0]["homeCompetitorScore"]=1
        self.assertEqual(check()[self.uid]["status"],"started")
        detail["stages"][0]["homeCompetitorScore"]=0
        self.assertFalse(check())
        board["games"].append(day)
        self.assertFalse(check())
        self.assertTrue(schedules.same_player("Juan Cruz Martin Manzano",{"longName":"Juan C.M Manzano"}))
        self.assertFalse(schedules.same_player("Juan Carlos Martin Manzano",{"name":"J Manzano"}))
        board["countries"][0]["name"]="Challenger-D"
        self.assertFalse(schedules.candidates(row,board))

    def test_calendar_alias_is_scoped_to_verified_competitor_and_name(self):
        for pid, listing, calendar in [(69417,"Melios Efstathiou","Menelaos Efstathiou"),
                                       (52090,"Yshai Oliel","Yishai Oliel"),
                                       (76212,"Jacopo Bilardo","Bilardo J.")]:
            self.assertTrue(schedules.same_player(listing, {"id":pid,"name":calendar}))
            self.assertFalse(schedules.same_player(listing, {"id":999,"name":calendar}))
            self.assertFalse(schedules.same_player(listing, {"id":pid,"name":"Other Player"}))

    def test_evening_market_placeholder_uses_earlier_verified_start(self):
        from datetime import datetime
        revised = datetime.fromisoformat(self.start)
        earlier = revised - timedelta(hours=8)
        row = self.revised["events"]["100"]
        game = dict(id=23, sportId=3, competitionId=7, startTime=earlier.isoformat(),
                    statusText="Scheduled", statusGroup=2, gameTime=-1, hasPointByPoint=False,
                    homeCompetitor=dict(id=1,score=-1), awayCompetitor=dict(id=2,score=-1))
        detail = {**game, "stages":[dict(homeCompetitorScore=-1,awayCompetitorScore=-1)]}
        # Keep the two league times on the same UTC day, independent of the test clock.
        row = {**row, "start":revised.replace(hour=18).isoformat()}
        early = revised.replace(hour=8)
        game["startTime"] = detail["startTime"] = early.isoformat()
        before = early - timedelta(minutes=30)
        proof = schedules.verdict(row, game, detail, before)
        self.assertEqual(proof["until"],early.isoformat())
        self.assertIsNone(schedules.verdict(row,game,detail,early))
        self.assertIsNone(schedules.verdict({**row,"start":(early+timedelta(days=1)).isoformat()},game,detail,before))
        board = {**self.revised,"observed":before.isoformat(), "events":{"100":row},"listings":{"100":row}}
        state,_ = pilot.advance(self.last,board,checks={self.uid:proof})
        self.assertEqual(state["events"]["100"]["start"],early.isoformat())
        self.assertEqual(state["listings"]["100"]["start"],early.isoformat())
        self.assertEqual(state["guards"][self.uid]["start"],row["start"])

    def test_wta_revision_checks_each_scan_and_preserves_existing_alert_reservation(self):
        old=event(league_name="WTA 125K Angers - R1")
        base,_=pilot.advance({},snap([old],120))
        changed=snap([{**old,"starts":(START+timedelta(hours=1)).isoformat()}],105)
        row=changed["events"]["100"]
        uid=row["fixture"]
        self.assertEqual(pilot.pending_checks(base,changed,{}),[changed["listings"]["100"]])
        base["desk_match_issued"]={uid:old["starts"]}
        check={uid:dict(start=row["start"],event="100",checked=changed["observed"],status="unplayed",until=row["start"])}
        changed["schedule_checks"]=check
        verified,_=pilot.advance(base,changed)
        desk_games.compare(base,changed,verified,set(),opening_book={})
        self.assertIn(uid,verified["desk_match_issued"])
        later=snap([{**old,"starts":row["start"]}],90)
        later["events"]["100"]["home_price"]=1.5
        later["events"]["100"]["reported_market_max"]={"amount":1000,"currency":"USD"}
        later["schedule_checks"]={uid:{**check[uid],"checked":later["observed"]}}
        current,_=pilot.advance(verified,later)
        batch=desk_games.compare(verified,later,current,set(),opening_book={})
        self.assertTrue(batch["moves"])
        self.assertFalse(batch["alert_ids"])
        self.assertEqual(batch["compared_by_circuit"]["WTA"],1)
