import sys, unittest
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import drop_desk_expiry as expiry
from tennis_sharp_feed import utc


class ExpiryTests(unittest.TestCase):
    def setUp(self):
        self.now=utc("2026-11-19T17:00:00Z")
        self.moves=[{"event_id":str(i),"fixture":"f"+str(i),"move_id":str(i),"start":t,"league":"ATP Test","player":"Player "+str(i),"opponent":"Other "+str(i),
            "before":"2026-11-19T15:06:23Z","after":"2026-11-19T15:22:22Z","old":2.13,"new":1.98,"both_shortened":False}
            for i,t in enumerate(("2026-11-19T17:00:00Z","2026-11-19T18:00:00Z"))]
        self.latest={"observed":(self.now-timedelta(minutes=5)).isoformat(),"events":{m["event_id"]:{"fixture":m["fixture"],"start":m["start"],"home":m["player"],"away":m["opponent"]} for m in self.moves}}
        self.state={"messages":{"882":{"observed":self.moves[0]["after"],"moves":self.moves,"closed":[],"kind":"text"}}}
        self.edits=[]
        self.store=type("Storage",(),{"put":lambda s,k,v,replace:True})()
    def check(self):
        def edit(chat,mid,text,kind):
            self.edits.append((chat,mid,text))
            return "edited",kind
        return expiry.reconcile(self.store,self.state,self.latest,self.now,get_chat=lambda:"private",
            edit=edit,pause=lambda _:None)
    def test_every_tip_stays_with_its_odds_and_is_marked_when_its_match_starts(self):
        sent=expiry.roundup_text(self.moves,self.moves[0]["after"])
        self.check()
        self.check()
        self.assertEqual(len(self.edits),1)
        self.assertEqual(self.edits[0][2].replace("Match started\n","",1),sent)
        self.assertIn("Player 0 vs Other 0\nMatch started\n",self.edits[0][2])
        self.assertNotIn("Player 1 vs Other 1\nMatch started",self.edits[0][2])
        self.now+=timedelta(hours=1)
        self.check()
        self.check()
        self.assertEqual([row[:2] for row in self.edits],[("private",882)]*2)
        self.assertEqual(self.edits[1][2].count("Match started"),2)
        self.assertEqual(self.edits[1][2].replace("Match started\n",""),sent)
        self.assertEqual(self.state["messages"],{})
    def test_nothing_can_delete_a_tip(self):
        source=Path(expiry.__file__).read_text()
        self.assertNotIn("deleteMessage",source)
    def test_odds_off_the_board_leave_the_message_alone(self):
        self.now-=timedelta(seconds=1)
        self.latest["events"].pop("0")
        self.check()
        self.latest["observed"]=(self.now-timedelta(hours=1)).isoformat()
        self.check()
        self.assertFalse(self.edits)
        self.assertEqual(self.state["messages"]["882"]["closed"],[])
    def test_a_moved_start_is_not_called_started(self):
        self.now-=timedelta(seconds=1)
        self.latest["events"]["1"]["start"]="2026-11-20T18:00:00Z"
        self.check()
        self.assertIn("Player 1 vs Other 1\nStart time changed or match already under way\n",self.edits[0][2])
        self.assertNotIn("Match started",self.edits[0][2])
    def test_a_message_from_before_this_change_is_still_marked(self):
        self.state["messages"]["882"]["visible"]=["0","1"]
        self.now+=timedelta(hours=1)
        self.check()
        self.assertEqual(self.edits[0][2].count("Match started"),2)
    def test_marks_never_turn_a_text_message_into_a_file(self):
        from unittest.mock import Mock, patch
        answer=Mock(status_code=200)
        answer.json.return_value={"ok":True,"result":{"message_id":882,"chat":{"id":"private"}}}
        with patch.dict("os.environ",{"TELEGRAM_BOT_TOKEN":"x"}), patch.object(expiry.requests,"post",return_value=answer) as post:
            self.assertEqual(expiry.edit_message("private",882,"a"*4090,"text"),("edited","text"))
        self.assertIn("editMessageText",post.call_args.args[0])
    def test_explicit_in_play_evidence_overrides_stale_prematch_row(self):
        import tennis_sharp_feed as p
        from test_tennis_sharp_feed import event,START
        a=event()
        for live in ({**a,"event_type":"live"},{**a,"event_id":222,"event_type":"live","home":a["away"],"away":a["home"]}):
            for seq in ([a,live],[live,a]):
                board=p.board_rows({"sport_id":2,"events":seq},START-timedelta(minutes=40))
                self.assertEqual(board["events"],{})
                self.assertEqual(board["excluded"]["confirmed_in_play"],1)
                started,_=p.advance({},board)
                later=p.board_rows({"sport_id":2,"events":[a]},START-timedelta(minutes=35))
                still_closed,_=p.advance(started,later)
                self.assertFalse(still_closed["events"])

    def test_edit_failure_does_not_block_other_roundups_or_commit_failed_edit(self):
        self.state["messages"]["883"]=deepcopy(self.state["messages"]["882"])
        def edit(chat,mid,text,kind):
            if mid==882:raise RuntimeError("temporary failure")
            return "edited",kind
        _, n, failed=expiry.reconcile(self.store,self.state,self.latest,self.now,
            get_chat=lambda:"private",edit=edit,pause=lambda _:None)
        self.assertEqual((n,failed),(1,["882"]))
        self.assertEqual(self.state["messages"]["882"]["closed"],[])
        self.assertEqual(self.state["messages"]["883"]["closed"],["0"])

    def test_no_send_when_start_passes_during_destination_check(self):
        from price_drop_watch import deliver
        seen=self.now-timedelta(seconds=35)
        move={**self.moves[0],"start":(self.now+timedelta(seconds=1)).isoformat()}
        mem=type("Read",(),{"get":lambda self,k:None})()
        self.assertEqual(deliver({"observed":seen.isoformat(),"moves":[move]},mem,now=seen,
            get_chat=lambda:"private",dispatch_clock=lambda:self.now),"quiet")

    def test_games_slice(self):
        import os
        from unittest.mock import patch
        from test_tennis_sharp_feed import event,START
        import tennis_sharp_feed as p
        match=event()
        when=START-timedelta(minutes=45)
        period={"number":0,"status":"open","spreads":{"-2.5":{"hdp":-2.5,"home":1.9,"away":2.0}},
            "totals":{"22.5":{"points":22.5,"over":1.91,"under":1.97},"2.5":{"points":2.5,"over":2.2,"under":1.71}}}
        games=event(200,home=match["home"]+" (Games)",away=match["away"]+" (Games)",parent_id=100,periods={"num_0":period})
        def captured(events, t=when):
            return p.board_rows({"sport_id":2,"events":events},t)["events"]["100"].get("contracts",{})
        lines=captured([match,games])
        self.assertEqual(set(lines),{"totals:22.5","spreads:2.5"})
        self.assertEqual(lines["totals:22.5"]["prices"],[1.91,1.97])
        self.assertEqual(lines["spreads:2.5"]["prices"],[2.0,1.9])
        self.assertFalse(captured([match,{**games,"parent_id":999}]))
        self.assertFalse(captured([match,games,games]))
        self.assertEqual(lines,captured([match,games],when+timedelta(minutes=30)))

    def test_implied_change_and_actual_interval(self):
        from price_drop_watch import roundup_text
        text=roundup_text([self.moves[0]],self.moves[0]["after"])
        self.assertIn("Price-implied probability +3.56pp over 15m 59s",text)
        self.assertIn("1h 37m to scheduled start at detection",text)
        self.assertNotIn("sharp",text.lower())
