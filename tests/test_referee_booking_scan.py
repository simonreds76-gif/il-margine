from datetime import date, datetime, timedelta
from pathlib import Path
import sys
import tempfile
import json
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import referee_booking_scan as watch


class Memory:
    def __init__(self):
        self.rows = {}

    def get(self, key, default=None):
        return self.rows.get(key, default)

    def put(self, key, value, replace=True):
        if key in self.rows and not replace:
            return False
        self.rows[key] = value
        return True


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(watch.UTC)
        ko = (self.now + timedelta(hours=3)).replace(second=0, microsecond=0)
        self.game = dict(home="Home", away="Away", id="fixture.abc", league="Serie A", core=True, ko=ko.isoformat())
        self.player = dict(id="p.123", player="Test Player", team="Home", side="home", lineup="predicted",
                           fouls=20,apps=10,minutes=800,perGame=2,per90=2.25)
    def report(self):
        fixture = dict(self.game, status="reviewed", referee="Example", players=[self.player],
                       refSample=dict(games=20,yellows=80,mean=4,first="2026-01-01",last="2026-11-20",capped=False))
        return dict(day=str(self.now.astimezone(watch.UK).date()),preview=False,fixtures=[fixture],calendarGaps=[],reads=1)

    def odds_row(self,game,player="P",odds=3):
        return dict(matchId=game,playerId=player,teamName="Home",statType="yellowCards",oddsType="over",
                    line=0.5,bestOdds=odds,bestBookmakerName="Book" if odds else None)

    def test_delivery_uses_this_runner_edition_even_when_storage_reads_are_stale(self):
        today=self.now.astimezone(watch.UK).date()
        report=dict(self.report(),day=str(today),screenVersion=2,foulsChecked=True,completed="current")
        store=Mock()
        store.get.side_effect=AssertionError("Remote edition was reread")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(watch.os.environ,
                GITHUB_ACTIONS="true",GITHUB_RUN_ID="123",GITHUB_RUN_ATTEMPT="2",RUNNER_TEMP=tmp), \
                patch.object(watch,"Store",return_value=store),patch.object(watch,"deliver") as send, \
                patch.object(sys,"argv",["referee_booking_scan.py","deliver"]):
            path=watch.runner_edition_path()
            path.write_text(json.dumps(report),encoding="utf-8")
            watch.main()
            self.assertEqual(send.call_args.args[1],report)
            for stale in (dict(report,day="2020-01-01"),dict(report,preview=True),dict(report,foulsChecked=False)):
                path.write_text(json.dumps(stale),encoding="utf-8")
                with self.assertRaises(ValueError):
                    watch.main()
            self.assertEqual(send.call_count,1)

    def foul_page(self, rows):
        return {"data":rows, "pagination":{"currentPage":1,"hasNextPage":False,"totalCount":len(rows)},
                "filtersApplied":{"matchId":"match.abc","market":["fouls"],"prices":"prices older than 6 hours are left out"}}

    def test_foul_prices_match_exact_player_market_side_half_line_and_book(self):
        row=dict(playerId="alias.123",marketKey="fouls",marketType="Under",line=1.5,homeTeam="Home",awayTeam="Away",
                 bestBookmaker="A",bestOdds=2.3,bookmakers=[{"bookmaker":"A","odd":2.3}])
        doc=self.foul_page([row,dict(row,bestOdds=9),dict(row,marketKey="foulsWon"),dict(row,playerId="x.456"),
                            dict(row,line=1.0),dict(row,marketType="anything"),dict(row)])
        prices=watch.foul_prices(Mock(),self.game,[self.player],doc)
        self.assertEqual([(p["book"],p["odds"],p["direction"],p["line"]) for p in prices],[("A",2.3,"under",1.5)])
        with self.assertRaises(watch.Missing):
            watch.foul_prices(Mock(),self.game,[self.player],self.foul_page([dict(row,homeTeam="Other")]))
        with self.assertRaises(watch.Missing):
            watch.foul_market_page(Mock(read=Mock(return_value=dict(doc,filtersApplied={}))),self.game,1)

    def test_foul_history_is_player_specific_and_pre_match(self):
        day=date(2026,11,30)
        rows=[[str(i+1),str(day-timedelta(days=i+1)),90,2] for i in range(12)]
        doc=dict(context="Test Player (Home) · last 12 starts · League",games=12,span={"teams":["Home"]},
                 requestedStat={"statType":"fouls","column":"fouls"},matchRows=rows,matchColumns=["matchId","date","minutes","fouls"])
        self.assertEqual(watch.foul_counts(doc,self.player,day),[2]*12)
        for bad in (dict(doc,context="Other Player · last 12 starts · League"),dict(doc,matchRows=rows[:-1]+rows[:1]),
                    dict(doc,matchRows=rows[:-1]+[["future","2026-12-01",90,2]]),dict(doc,span={"teams":["Other"]})):
            with self.assertRaises(watch.Missing):
                watch.foul_counts(bad,self.player,day)

    def test_foul_over_can_pass_without_a_booking_market(self):
        f=dict(self.game,bookingMarket="unpriced",appointment={"id":"r","name":"Ref"},
               refSample={"games":20,"mean":4.1})
        rosters={"homeTeam":{"id":"home"},"awayTeam":{"id":"away"},"competition":{"competitionId":"league"}}
        board=self.foul_page([dict(playerId="alias.123",marketKey="fouls",marketType="Over",line=1.5,
            homeTeam="Home",awayTeam="Away",bestBookmaker="Book",bestOdds=2.3,bookmakers=[dict(bookmaker="Book",odd=2.3)])])
        history=dict(context="Test Player (Home) · last 20 starts · League",games=20,span={"teams":["Home"]},
                     requestedStat={"statType":"fouls","column":"fouls"},matchColumns=["matchId","date","minutes","fouls"],
                     matchRows=[[str(i+1),str(self.now.date()-timedelta(days=i+1)),90,2 if i<16 else 0] for i in range(20)])
        check={"picks":[]}
        with patch.object(watch,"match_context",return_value=(rosters,f["appointment"])),patch.object(watch,"rank_players",return_value=([self.player],22)):
            result=watch.assess_fouls(Mock(read=Mock(side_effect=[board,history])),f,None,self.now.date(),check)
        self.assertEqual(result,"checked")
        self.assertEqual(len(check["picks"]),1)
        self.assertAlmostEqual(check["picks"][0]["ev"],.84)

    def test_fouls_show_without_booking_and_edit_original_only_once(self):
        report=dict(self.report(),screenVersion=2,foulsChecked=True,lookupRecovery={"done":True},completed="later")
        f=report["fixtures"][0]
        f.update(status=watch.UNPRICED)
        p=dict(id="abc|123|fouls|over|1.5",playerName="Qualifier",direction="over",line=1.5,odds=2.3,book="Book",
               starts=20,hits=12,ev=.38,ko=f["ko"],fixture="Home v Away",lineup="predicted",observed=self.now.isoformat())
        f["foulCheck"]={"status":"checked","picks":[p]}
        caption,body,n=watch.digest(report,self.now)
        self.assertEqual(n,1)
        self.assertIn("Fouls 1 · Bookings 0",caption)
        self.assertIn("est. EV +38.0%",caption)
        self.assertNotIn("Test Player",body)
        self.assertFalse(watch.selected_fouls(report,self.now+timedelta(minutes=16)))
        store=Memory()
        store.put(f"{watch.PREFIX}/{report['day']}/delivery.json",{"state":"sent","message_id":123,
                  "digestVersion":watch.DIGEST_VERSION,"reportCompleted":"before","selection":[]})
        with patch.object(watch,"telegram_private",return_value=("https://example.invalid","1")),patch.object(watch.http,"post") as post:
            post.return_value.json.return_value={"ok":True,"result":{"message_id":123,"chat":{"id":1}}}
            watch.deliver(store,report,self.now)
            watch.deliver(store,report,self.now)
            self.assertEqual(post.call_count,1)
            self.assertTrue(post.call_args.args[0].endswith("/editMessageMedia"))

    def market_page(self,rows,page=1,more=False,count=None):
        return {"data":rows,"pagination":{"currentPage":page,"hasNextPage":more,
                                          "totalCount":len(rows) if count is None else count}}

    def test_full_referee_pass_precedes_players_and_below_cutoff_is_skipped(self):
        data = {"matches":{"id":self.game["id"],"status":"scheduled",
                           "kickoffTimestamp":int(datetime.fromisoformat(self.game["ko"]).timestamp())},
                "homeTeam":{"id":"home","name":"Home"},"awayTeam":{"id":"away","name":"Away"},
                "referees":{"id":"ref","name":"Example"}}
        events=[]
        test=self
        class Api:
            def read(_, name, args):
                events.append(name)
                if name=="getPropScreener":
                    return test.market_page([test.odds_row("fixture.abc"),test.odds_row("fixture.b")])
                if name=="getMatchDetails":
                    return {"data":data}
                if name=="getReferee":
                    rid=args["refereeId"]
                    return {"profile":{"data":{"id":rid}},"record":{"recentGames":{
                        "context":f"{self.now.date()} to {self.now.date()}",
                        "totals":{"games":20,"yellowCards":80 if rid=="ref" else 79}}}}
                raise AssertionError(name)
        rows=[dict(self.game,appointment={"id":"ref","name":"Example"}),
              dict(self.game,id="fixture.b",appointment={"id":"below","name":"Other"})]
        with patch.object(watch,"discover",return_value=(rows,[])), patch.object(watch,"check_cards"), patch.object(watch,"rank_players",return_value=([self.player],20)) as rank:
            result=watch.screen(watch.Reads(Api()),self.now.date())
        self.assertEqual(events,["getPropScreener","getReferee","getReferee","getMatchDetails"])
        self.assertEqual([f["status"] for f in result["fixtures"]],["reviewed","below referee threshold"])
        rank.assert_called_once()

    def test_dated_referee_history(self):
        reader = Mock()
        def fake(name, refereeId, recentGames):
            n=recentGames
            first="2025-09-01" if n>33 else "2026-01-01"
            return {"profile":{"data":{"id":"ref.abc"}},"record":{"recentGames":{
                "context":f"{first} to 2026-11-10", "totals":{"games":n,"yellowCards":n*4}}}}
        reader.read.side_effect=fake
        result=watch.referee_sample(reader,{"id":"ref.abc"},date(2026,11,27))
        self.assertEqual((result["games"],result["yellows"]),(33,132))
        self.assertLessEqual(reader.read.call_count,8)

    def test_recent_future_result_rejected(self):
        reader=Mock()
        reader.read.return_value={"profile":{"data":{"id":"ref"}},"record":{"recentGames":{
            "context":"2026-01-01 to 2026-11-30","totals":{"games":50,"yellowCards":200}}}}
        with self.assertRaises(watch.Missing):
            watch.referee_sample(reader,{"id":"ref"},date(2026,11,27))

    def test_exact_year_boundary_and_resumable_referee_probes(self):
        cutoff=self.now.date()-timedelta(days=365)
        dates=[self.now.date()-timedelta(days=10*i+1) for i in range(10)]+[
               cutoff-timedelta(days=i+1) for i in range(40)]
        class Api:
            def read(_,name,args):
                n=args["recentGames"]
                rows=[dict(kickoff=str(d),yellowCards=4,matchId=str(i)) for i,d in enumerate(dates[:min(n,10)])]
                return {"profile":{"data":{"id":"ref"}},"record":{"recentGames":{"totals":{"games":n,"yellowCards":4*n},
                    "context":f"{dates[n-1]} to {dates[0]} · newest 10 listed","games":rows}}}
        reader=watch.Reads(Api())
        cache=watch.RefereeReads(reader)
        result=watch.referee_sample(cache,{"id":"ref"},self.now.date())
        self.assertEqual((result["games"],result["yellows"]),(10,40))
        second=watch.Reads(Mock())
        self.assertEqual(watch.referee_sample(watch.RefereeReads(second,cache.responses),{"id":"ref"},self.now.date()),result)
        self.assertEqual(second.calls,0)

    def test_batch_predicted_elevens_require_exact_identity_and_both_teams(self):
        rows=[dict(matchId=self.game["id"],matchTime=int(datetime.fromisoformat(self.game["ko"]).timestamp()),
                   homeTeamName="Home",awayTeamName="Away",teamId=s,teamName=s,playerId=f"{s}{i}",predictionType="predicted")
              for s in ("Home","Away") for i in range(11)]
        api=Mock()
        api.read.return_value={"players":{"pagination":{"hasNextPage":False},"data":rows}}
        result=watch.expected_elevens(watch.Reads(api),[self.game])
        self.assertEqual(result["abc"]["away"]["status"],"predicted")
        rows[-1]["matchTime"]+=1
        self.assertEqual(watch.expected_elevens(watch.Reads(api),[self.game]),{})

    def test_retry_only_transient_referee_failure_and_charge_each_read(self):
        api=Mock()
        api.read.side_effect=[watch.ToolUnavailable("getReferee",[{"text":"Try again in a moment"}]),
                              {"profile":{"data":{"id":"ref"}},"record":{"recentGames":{}}}]
        reader=watch.Reads(api)
        watch.RefereeReads(reader).read("getReferee",refereeId="ref",recentGames=50)
        self.assertEqual(reader.calls,2)
        limited=watch.Reads(Mock())
        limited.api.read.side_effect=watch.ToolUnavailable("getReferee",[{"text":"daily limit reached"}])
        with self.assertRaises(watch.Missing):
            watch.RefereeReads(limited).read("getReferee",refereeId="ref",recentGames=50)
        self.assertEqual((limited.calls,limited.stopped),(1,"provider allowance reached"))

    def test_recovery_skips_started_verified_and_below_minimum(self):
        report=self.report()
        report.update(reads=216,readsByTool={},started=self.now.isoformat())
        other=dict(self.game,appointment={"id":"ref","name":"Ref"})
        report["fixtures"].extend([dict(other,status="insufficient dated referee history"),
                                   dict(other,status="referee dates need verification",ko=(self.now-timedelta(hours=1)).isoformat()),
                                   dict(other,id="new",status="getReferee unavailable (RuntimeError)")])
        api=Mock()
        api.read.side_effect=[self.market_page([self.odds_row("new")]),{"players":{"data":[],"pagination":{"hasNextPage":False}}},
                              {"profile":{"data":{"id":"ref"}},"record":{"recentGames":{"totals":{"games":20,"yellowCards":60},
                               "context":f"{self.now.date()} to {self.now.date()}"}}}]
        watch.recover_lookups(watch.Reads(api,max_reads=300),report,Mock())
        self.assertEqual(report["reads"],219)
        self.assertEqual(report["lookupRecovery"]["handled"],["new"])
        self.assertEqual(report["fixtures"][-1]["status"],"below referee threshold")

    def test_no_delivery_for_improved_coverage_without_new_selection(self):
        report=dict(self.report(),screenVersion=2,completed="later",lookupRecovery={"done":True})
        folder=f"{watch.PREFIX}/{report['day']}"
        store=Memory()
        store.put(folder+"/delivery.json",{"state":"sent","message_id":123,"digestVersion":watch.DIGEST_VERSION,
                                        "reportCompleted":"earlier","selection":[]})
        with patch.object(watch,"telegram_private",side_effect=AssertionError):
            watch.deliver(store,report,self.now)

    def test_market_gate_checks_every_page_and_never_calls_ref_for_unpriced(self):
        fixtures=[dict(self.game,id=k) for k in ("a","b","c")]
        api=Mock()
        api.read.side_effect=[
            self.market_page([self.odds_row("a")],more=True,count=4),
            self.market_page([self.odds_row("b",odds=None),dict(self.odds_row("c"),line=1.5)],more=True,count=3),
            self.market_page([self.odds_row("c","other")],page=2,count=3),
        ]
        watch.screen_markets(watch.Reads(api),fixtures)
        self.assertEqual([f["bookingMarket"] for f in fixtures],["priced","unpriced","priced"])
        self.assertEqual(api.read.call_args_list[1].args[1]["games"],["b","c"])
        for call in api.read.call_args_list:
            self.assertFalse(call.args[1]["includeStale"])
            self.assertEqual(call.args[1]["lineupFilterType"],"all")
        api.read.side_effect=None
        api.read.return_value=self.market_page([])
        with patch.object(watch,"discover",return_value=([dict(self.game)],[])):
            result=watch.screen(watch.Reads(api),self.now.date())
        self.assertEqual(result["fixtures"][0]["status"],watch.UNPRICED)
        self.assertEqual(result["readsByTool"],{"getPropScreener":1})

    def test_truncated_market_pages_and_errors_are_unknown(self):
        for last in [watch.RemoteError(502),self.market_page([self.odds_row("a",odds=None)],2,count=2)]:
            games=[dict(self.game,id="a")]
            api=Mock()
            api.read.side_effect=[self.market_page([self.odds_row("a",odds=None)],more=True,count=2),last]
            watch.screen_markets(watch.Reads(api),games)
            self.assertEqual(games[0]["status"],watch.MARKET_UNKNOWN)

    def test_player_history_only_for_priced_foul_leaders(self):
        report=self.report()
        ps=report["fixtures"][0]["players"]
        ps.append(dict(self.player,id="unpriced",player="No Price"))
        record=dict(games=20,booked=10,starts=16,bookedStarts=8)
        with patch.object(watch,"booking_odds",return_value={("abc","123"):dict(book="Book",odds=4)}), \
             patch.object(watch,"card_record",return_value=record) as fetch:
            watch.check_cards(Mock(),report["fixtures"])
            self.assertEqual(fetch.call_count,1)
        self.assertEqual([p["cardAssessment"] for p in ps],["possible value","incomplete"])

    def test_backup_reopens_newly_priced_match_without_saved_appointment(self):
        f=dict(self.game,status=watch.UNPRICED,bookingMarket="unpriced")
        report=dict(day=str(self.now.date()),started=self.now.isoformat(),reads=10,readsByTool={},fixtures=[f])
        api=Mock()
        api.read.side_effect=[self.market_page([self.odds_row(f["id"])]),{"players":{"data":[],"pagination":{"hasNextPage":False}}},
                              {"profile":{"data":{"id":"ref"}},"record":{"recentGames":{"totals":{"games":15,"yellowCards":40},
                               "context":f"{self.now.date()} to {self.now.date()}"}}}]
        with patch.object(watch,"match_context",return_value=({},{"id":"ref","name":"Ref"})):
            watch.recover_lookups(watch.Reads(api),report,Mock())
        self.assertEqual((f["bookingMarket"],f["status"]),("priced","below referee threshold"))

    def test_core_duplicate_and_reserves(self):
        reader=Mock()
        def fake(name, **args):
            if name=="getFixturesByDate":
                if args["date"]=="2026-11-28" and args["competitionId"]==watch.LEAGUES["Serie A"][0]:
                    return {"fixturesSummary":"- 14:00 Home v Away (id fixture.abc)", "fixtureCount":1}
                return {"fixturesSummary":"","fixtureCount":0}
            return {"pagination":{"page":1,"hasNextPage":False},"data":[
                {"nextMatchId":f"alt.{i}","nextGame":f"{game} (Cup), Sat 28 Nov 2026, 14:00 UTC"}
                for i,game in [("abc","Home v Away"),("xyz","Club v Town"),("bad","Club U20 v Town U20")]]}
        reader.read.side_effect=fake
        rows,gaps=watch.discover(reader,*watch.edition_window(date(2026,11,28)))
        self.assertFalse(gaps)
        self.assertEqual([r["core"] for r in rows],[True,False])
        self.assertEqual([r["away"] for r in rows],["Away","Town"])

    def test_rank_both_elevens_before_accessing_any_prices(self):
        reader=Mock()
        teams={s: {"id":s,"name":s.title()} for s in ("home","away")}
        xi={s:{"teamId":s,"status":"predicted","players":[{"id":f"{s}{i}"} for i in range(11)]} for s in teams}
        def fake(name, **args):
            if name=="getLineups":
                return {"lineups":{"available":True,"matchId":self.game["id"],**xi}}
            self.assertEqual(name,"getTopStatLeaders")
            self.assertEqual(args["stat"],"fouls")
            side=args["teamId"]
            return {"filtersApplied":args,"data":[{"playerId":f"{side}{i}","teamId":side,"playerName":f"P{i}",
                    "minutesPlayed":360,"appearances":4,"statValue":i+(1 if side=="away" else 0)} for i in (1,2,3,15)]}
        reader.read.side_effect=fake
        players,count=watch.rank_players(reader,self.game,{"competition":{"stageId":"stage"},"matches":{"seasonId":"s"}},teams)
        self.assertEqual(count,6)
        self.assertEqual([p["id"] for p in players],["away3","away2","home3"])
        self.assertEqual(reader.read.call_count,3)

    def test_short_caption_full_attachment_expiry_and_unfinished(self):
        report=self.report()
        ps=report["fixtures"][0]["players"]
        for i in range(1,5):
            ps.append(dict(ps[0],id=str(i),player=f"Runner {i}",perGame=10-i))
        report["fixtures"].append(dict(self.game,status="no assigned referee"))
        caption,body,n=watch.digest(report,self.now)
        self.assertEqual(n,5)
        self.assertEqual(caption.count(" fouls in "),3)
        self.assertIn("Runner 1",caption)
        self.assertNotIn("Runner 4",caption)
        self.assertNotIn("odds",body.lower())
        self.assertIn("Runner 4",body)
        self.assertIn("1 incomplete",caption)
        self.assertLess(len(caption.encode("utf-16-le"))//2,1024)
        self.assertEqual(watch.digest(report,self.now+timedelta(hours=4))[2],0)

    def test_save_then_deliver_once(self):
        report=self.report()
        store=Memory()
        with patch.object(watch,"telegram_private",return_value=("https://example.invalid","1")), patch.object(watch.http,"post") as post:
            post.return_value.json.return_value={"ok":True,"result":{"message_id":123}}
            watch.deliver(store,report,self.now)
            watch.deliver(store,report,self.now)
            post.assert_called_once()
            self.assertIn("document",post.call_args.kwargs["files"])

    def test_no_resend_on_uncertain_delivery(self):
        report=self.report()
        store=Memory()
        with patch.object(watch,"telegram_private",return_value=("https://example.invalid","1")), patch.object(watch.http,"post",side_effect=TimeoutError) as post:
            with self.assertRaises(TimeoutError):
                watch.deliver(store,report,self.now)
            with self.assertRaises(RuntimeError):
                watch.deliver(store,report,self.now)
            post.assert_called_once()

    def test_isolated_missing_fixture_and_budget(self):
        reader=Mock()
        reader.read.side_effect=[watch.Missing("temporary failure"),{"fixtureCount":1,"fixturesSummary":"- 15:00 Home v Away (id fixture.ok)"}]
        rows=watch.league_calendar(reader,"Premier League","league.E0",self.now.date())
        self.assertEqual(rows[0]["id"],"fixture.ok")
        self.assertIn("startOfDay",reader.read.call_args.kwargs)
        with self.assertRaises(watch.Missing):
            watch.Reads(Mock(),max_reads=0).read("unused")

    def test_local_09_tracks_summer_clock(self):
        self.assertEqual(watch.edition_window(date(2026,7,1))[0].hour,8)
        self.assertEqual(watch.edition_window(date(2026,11,28))[0].hour,9)

    def test_value_distinguishes_booking_frequency_from_yellow_total(self):
        rec=dict(games=20,booked=1,cards=2,starts=14,bookedStarts=1)
        self.assertEqual(watch.assess_card(rec,{"odds":5}),"record below or level with odds")
        self.assertEqual(watch.assess_card(dict(rec,booked=10,bookedStarts=7),{"odds":4}),"possible value")
        self.assertEqual(watch.assess_card(rec,None),"incomplete")

    def test_card_markets_match_player_fixture_side_and_line(self):
        raw=dict(matchId=self.game["id"],playerId=self.player["id"],teamName="Home",playerName="Test Player",
                 statType="yellowCards",oddsType="over",line=0.5,bestOdds=4,bestBookmakerName="Book")
        reader=Mock()
        reader.read.return_value={"data":[dict(raw,line=1.5,bestOdds=9),dict(raw,matchId="wrong",bestOdds=14),
                dict(raw,teamName="Away",bestOdds=10),dict(raw,oddsType="under",bestOdds=11),raw],
                "pagination":{"currentPage":1,"hasNextPage":False}}
        values=watch.booking_odds(reader,[(self.game,self.player)])
        self.assertEqual(values[("abc","123")]["odds"],4)
        self.assertFalse(reader.read.call_args.kwargs["includeStale"])

    def test_uncertain_save_uses_readback_before_retry(self):
        store=Mock()
        store.put.side_effect=watch.requests.ReadTimeout()
        store.get.return_value={"saved":"here"}
        self.assertTrue(watch.save_report(store,"test",{"saved":"here"}))
        self.assertEqual(store.put.call_count,1)

    def test_reclaim_only_unspent_reads_on_unresolved_matches(self):
        report=self.report()
        report.update(reads=210,readsByTool={"getReferee":210},started=self.now.isoformat())
        report["fixtures"].append(dict(self.game,id="new",status="referee dates need verification",
                                       appointment={"id":"ref","name":"Ref"}))
        api=Mock()
        api.read.return_value={"profile":{"data":{"id":"ref"}},"record":{"recentGames":{
            "context":f"{self.now.date()} to {self.now.date()}","totals":{"games":20,"yellowCards":50}}}}
        result=watch.use_remaining(watch.Reads(api),report)
        self.assertEqual(result["reads"],211)
        self.assertEqual(result["fixtures"][1]["status"],"below referee threshold")
        api.read.assert_called_once()

    def test_full_ev_order_and_unpriced_players_in_busy_digest(self):
        report = dict(self.report(), screenVersion=2)
        players = report["fixtures"][0]["players"]
        cards = dict(games=20, booked=10, cards=10, perAppearance=.5, starts=15, bookedStarts=8)
        players[0].update(cards=cards, cardPrice=dict(book="Book A", odds=3), cardAssessment="possible value")
        for i in range(12):
            players.append(dict(players[0], id=str(i), player=f"Player {i} 🎾", cardPrice=dict(book="Book B", odds=6),
                                cards=dict(cards, booked=6), cardAssessment="possible value"))
        players.append(dict(players[0], id="gap", player="Missing Odds", cardPrice=None,
                            priceStatus="no fresh booking odds listed", cardAssessment="incomplete"))
        report["fixtures"].append(dict(self.game, status="getLineups unavailable (HTTP 502)"))
        caption, body, count = watch.digest(report, self.now)
        self.assertEqual(count, 13)
        self.assertIn("est. EV +80.0%", caption)
        self.assertIn("13. Test Player to be booked · 3.00 Book A", body)
        self.assertIn("Booked 10/20 (50%) · break-even 33.3% · est. EV +50.0%", body)
        self.assertIn("13/14 foul leaders", caption)
        self.assertIn("1 without verified odds", caption)
        self.assertIn("1 lineups", caption)
        self.assertIn("All 13 ranked selections", caption)
        self.assertLessEqual(len(caption.encode("utf-16-le"))//2, 1024)
        self.assertIn("no fresh booking odds listed", body)
        self.assertNotIn("getLineups", body)

    def test_format_upgrade_edits_same_original_once(self):
        old=self.report()
        store=Memory()
        new=dict(old,screenVersion=2)
        p=new["fixtures"][0]["players"][0]
        p.update(cards=dict(games=20,booked=1,cards=1,perAppearance=.05,starts=17,bookedStarts=1),
                 cardPrice=dict(odds=4,book="Book"),cardAssessment="record below or level with odds")
        folder=f"{watch.PREFIX}/{old['day']}"
        store.put(folder+"/original.json",old)
        store.put(folder+"/delivery.json",dict(state="sent",at=self.now.isoformat(),message_id=123))
        store.put(folder+"/booking-amendment.json",dict(state="edited",selection=[],message_id=123,
                                                      reportCompleted=new.get("completed")))
        with patch.object(watch,"telegram_private",return_value=("https://example.invalid","1")), patch.object(watch.http,"post") as post:
            post.return_value.json.return_value={"ok":True,"result":{"message_id":123,"chat":{"id":1}}}
            watch.deliver(store,new,self.now)
            watch.deliver(store,new,self.now)
            self.assertEqual(post.call_count,1)
            self.assertTrue(post.call_args.args[0].endswith("/editMessageMedia"))


    def test_referee_proofs_never_cross_threshold(self):
        for low in (10,18,25):
            for high in (low+1,low+4):
                for low_yellow in range(3*low,5*low):
                    for high_yellow in (low_yellow,low_yellow+9):
                        proof=watch.referee_bounds(low,low_yellow,high,high_yellow)
                        if proof:
                            for n in range(low,high):
                                for cards in range(low_yellow,high_yellow+1):
                                    self.assertEqual(cards/n>=4,proof["decision"]=="qualified referee")
        self.assertIsNone(watch.referee_bounds(7,50,12,60))

    def test_no_deep_referee_reads_without_passing_player(self):
        fixture=dict(self.game,bookingMarket="priced",appointment={"id":"ref","name":"R"})
        reader=Mock()
        fixture_data={"homeTeam":{"id":"h"},"awayTeam":{"id":"a"}}
        player=dict(self.player,cards={"games":20,"booked":0,"starts":18,"bookedStarts":0},
                    cardPrice={"odds":4,"book":"Book"},cardAssessment="record below or level with odds")
        with patch.object(watch,"saved_referee_gate",return_value=(False,None)), \
             patch.object(watch,"match_context",return_value=(fixture_data,fixture["appointment"])), \
             patch.object(watch,"rank_players",return_value=([player],19)),patch.object(watch,"check_cards"), \
             patch.object(watch,"read_referee_gate",side_effect=AssertionError):
            watch.assess_priced_fixture(reader,fixture,self.now.date(),Mock(),{})
        self.assertEqual(fixture["status"],watch.NO_PLAYER)
        self.assertEqual(len(watch.reviewed_players({"fixtures":[fixture]})),1)
        player["cardAssessment"]="possible value"
        self.assertEqual(watch.shortlist({"fixtures":[fixture],"screenVersion":2},self.now),[])

    def test_saved_exact_price_and_missing_history_can_recover(self):
        f=dict(self.game,status="reviewed",players=[dict(self.player)])
        f["bookingRows"]={"123":dict(player="Test Player",team="Home",book="Book",odds=4,observed=self.now.isoformat())}
        p=f["players"][0]
        p["cardPrice"]={"book":"Book","odds":3}
        cards=dict(games=20,booked=10,starts=16,bookedStarts=8)
        with patch.object(watch,"card_record",return_value=cards),patch.object(watch,"booking_odds",side_effect=AssertionError):
            watch.check_cards(Mock(),[f],missing_only=True)
        self.assertEqual(p["cardPrice"]["odds"],4)
        self.assertEqual(p["cardAssessment"],"possible value")
        p.pop("cards")
        f["bookingRows"]["123"]["team"]="Away"
        with patch.object(watch,"booking_odds",return_value={}) as lookup:
            watch.check_cards(Mock(),[f],missing_only=True)
        lookup.assert_called_once()
        self.assertIsNone(p["cardPrice"])

    def test_priced_backlog_has_priority_and_exhausted_edition_uses_no_provider(self):
        priced=dict(self.game,status="referee dates need verification",bookingMarket="priced")
        unknown=dict(self.game,id="other",status=watch.MARKET_UNKNOWN,bookingMarket="unknown")
        r=dict(self.report(),reads=299,readsByTool={},fixtures=[unknown,priced],started=self.now.isoformat())
        api=Mock()
        reader=watch.Reads(api,max_reads=300)
        def spend(reader, fixture, *args):
            reader.calls+=1
            fixture["status"]=watch.NO_PLAYER
        with patch.object(watch,"expected_elevens",return_value={}),patch.object(watch,"assess_priced_fixture",side_effect=spend), \
             patch.object(watch,"screen_markets",side_effect=AssertionError):
            watch.recover_lookups(reader,r,Mock())
        self.assertEqual(priced["status"],watch.NO_PLAYER)
        self.assertEqual(unknown["bookingMarket"],"unknown")
        watch.recover_lookups(watch.Reads(api,max_reads=300),r,Mock())
        api.read.assert_not_called()

if __name__=="__main__":
    unittest.main()
