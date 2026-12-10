import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import hosted_match_consumers as bridge
from soccer_data_feed import Pending, LEAGUES

UTC = timezone.utc
KICK = datetime(2026,11,29,14,5,tzinfo=UTC)


class Match:
    def __init__(self):
        self.now = KICK + timedelta(days=1)
        self.native = dict(id=99, league_id=1, season_id=121, event_date=KICK.isoformat(),
            home_team="Fulham",away_team="Bournemouth",home_team_id=6,away_team_id=2,
            status="finished",home_score=1,away_score=0)
        self.external = dict(id="old",competition_id=LEAGUES["epl"][0],utc_date=KICK.isoformat(),status="finished",
            home_team={"id":"h","name":"Fulham FC"},away_team={"id":"a","name":"AFC Bournemouth"},
            score=dict(home=1,away=0,regulation={"home":1,"away":0},went_to_extra_time=False,went_to_penalties=False))
        sides,people = {},[]
        for side,offset in (("home",0),("away",20)):
            players = [dict(id=offset+i,name=f"Player {offset+i}",position="G" if i==1 else "D") for i in range(1,12)]
            sides[side]=dict(team_id=self.native[side+"_team_id"],team_name=self.native[side+"_team"],
                             players=players,substitutes=[])
            people.extend(dict(player_id=p["id"],event_id=99,team_id=sides[side]["team_id"],
                          goals=int(p["id"]==2),minutes_played=90,saves=0) for p in players)
        self.payloads={
            "lineups":dict(event_id=99,lineup_status="confirmed",lineups=sides),
            "incidents":dict(event_id=99,incidents=[
                dict(type="period",text="FT",minute=90,is_live=False,home_score=1,away_score=0),
                dict(type="goal",goal_type="penalty",is_home=True,minute=28,player_id=2)]),
            "player-stats":dict(event_id=99,count=22,player_stats=people),
            "stats":dict(event_id=99,stats={s:dict(total_shots=int(s=="home"),goalkeeper_saves=0) for s in bridge.SIDES},
                         shotmap=[dict(min=28,sit="penalty",gtype="penalty",type="goal",home=True,player_id=2)])}
        self.refs={k:dict(first_seen=self.now.isoformat(),last_checked=self.now.isoformat(),path=k,
                          status="confirmed" if k=="lineups" else "available") for k in self.payloads}
        self.doc=dict(fixture=self.native,resources=self.refs,lineup_stages={"confirmed":self.refs["lineups"]})
        self.store={"p/calendar/2026-11-29.json":{"fixtures":[self.native]}, "p/fixtures/99/current.json":self.doc}
        self.reader=bridge.Reader(self.store,lambda:self.now,"p/",lambda store,ref:self.payloads[ref["path"]])
        self.feed=SimpleNamespace(clock=lambda:self.now, _hosted_match_reader=self.reader)


class TestConsumer(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,FOOTBALL_HOSTED_MATCH_EVIDENCE="1")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.m=Match()

    @staticmethod
    def missing(*_):
        raise Pending("Final shot coverage unavailable")

    def test_verified_fallback_matches_existing_incident_shape(self):
        b=bridge.checked_penalties(self.m.external,self.m.feed,self.missing)
        self.assertEqual([(p["team_id"],p["player_name"],p["label"],p["outcome"]) for p in b],
                         [("h","Player 2","28","scored")])
        self.assertIs(bridge.checked_penalties(self.m.external,self.m.feed,lambda *_: b),b)
        with self.assertRaisesRegex(Pending,"disagree"):
            bridge.checked_penalties(self.m.external,self.m.feed,lambda *_:[])

    def test_the_archive_gives_the_added_time_the_timeline_lacks_only_when_it_tells_the_shot_maps_story(self):
        from soccer_data_feed import StoppageUnread
        m=self.m
        m.payloads["stats"]["shotmap"][0].update(min=90,added=6)
        m.payloads["incidents"]["incidents"][1].update(minute=90,added_time=6)
        partial=[dict(team_id="h",player_name="Player 2",minute=90,outcome="scored",label=None)]
        def unread(*_):
            raise StoppageUnread(partial)
        found=bridge.checked_penalties(m.external,m.feed,unread)
        self.assertEqual([(p["player_name"],p["label"],p["outcome"]) for p in found],[("Player 2","90+6","scored")])
        partial[0]["player_name"]="Someone Else"
        with self.assertRaisesRegex(Pending,"disagree"):
            bridge.checked_penalties(m.external,m.feed,unread)
        partial[0].update(player_name="Player 2")
        with patch.dict(os.environ,FOOTBALL_HOSTED_MATCH_EVIDENCE="0"):
            del m.feed._hosted_match_reader
            with self.assertRaisesRegex(Pending,"missing from the timeline"):
                bridge.checked_penalties(m.external,m.feed,unread)

    def test_other_fixture_or_score_or_duplicate_is_not_used(self):
        m=self.m
        m.external["score"].update(home=2,regulation={"home":2,"away":0})
        self.assertFalse(bridge.atlas_agrees(m.feed,"epl",m.external))
        with self.assertRaisesRegex(Pending,"disagree"):
            bridge.checked_penalties(m.external,m.feed,self.missing)
        m.external["utc_date"]=(KICK+timedelta(minutes=1)).isoformat()
        self.assertTrue(bridge.atlas_agrees(m.feed,"epl",m.external))
        with self.assertRaisesRegex(Pending,"unavailable"):
            bridge.checked_penalties(m.external,m.feed,self.missing)

    def test_incomplete_or_stoppage_or_extra_time_penalties_held(self):
        for mutate in (lambda m:m.payloads["stats"]["stats"]["home"].update(total_shots=2),
                       lambda m:m.payloads["stats"]["shotmap"][0].update(min=90,added=None),
                       lambda m:m.native.update(extra_time_score=[1,0]),
                       lambda m:m.payloads["stats"].update(event_id=23)):
            m=Match()
            mutate(m)
            with self.assertRaisesRegex(Pending,"unavailable"):
                bridge.checked_penalties(m.external,m.feed,self.missing)

    def test_lineup_chronology_and_identity(self):
        m=self.m
        m.native["status"]="notstarted"
        m.now=KICK-timedelta(minutes=15)
        m.external["status"]="scheduled"
        self.assertIsNone(bridge.archived_lineup(m.feed,"epl",m.external))
        m.refs["lineups"].update(first_seen=m.now.isoformat(),last_checked=m.now.isoformat())
        self.assertEqual(bridge.archived_lineup(m.feed,"epl",m.external)["home"]["id"],"h")
        m.payloads["lineups"]["lineup_status"]="predicted"
        self.assertIsNone(bridge.archived_lineup(m.feed,"epl",m.external))
        m.payloads["lineups"]["lineup_status"]="confirmed"
        m.now=KICK
        self.assertIsNone(bridge.archived_lineup(m.feed,"epl",m.external))

    def test_a_confirmed_flag_is_trusted_only_once_it_has_stood_across_two_collections(self):
        m=self.m
        m.native["status"]="notstarted"
        m.external["status"]="scheduled"
        flagged=KICK-timedelta(minutes=64)
        m.now=flagged+timedelta(minutes=2)
        m.refs["lineups"].update(first_seen=flagged.isoformat(),last_checked=m.now.isoformat(),
                                 stage_first_seen=flagged.isoformat())
        held=bridge.archived_lineup(m.feed,"epl",m.external)
        self.assertFalse(held["confirmed"])
        self.assertEqual(held["type"],"predicted")
        self.assertEqual(len(held["home"]["starting_xi"]),11)
        # Half an hour on the provider has replaced the XI. The flag has stood, so the newest XI is confirmed.
        m.now=flagged+timedelta(minutes=32)
        m.refs["lineups"].update(first_seen=m.now.isoformat(),last_checked=m.now.isoformat())
        settled=bridge.archived_lineup(m.feed,"epl",m.external)
        self.assertTrue(settled["confirmed"])
        self.assertEqual(settled["type"],"confirmed")

    def fresh_flag(self, minutes_before=64):
        m=self.m
        m.native["status"]="notstarted"
        m.external["status"]="scheduled"
        flagged=KICK-timedelta(minutes=minutes_before)
        m.now=flagged+timedelta(minutes=2)
        m.refs["lineups"].update(first_seen=flagged.isoformat(),last_checked=m.now.isoformat(),
                                 stage_first_seen=flagged.isoformat())
        sheet={side:[p["name"] for p in m.payloads["lineups"]["lineups"][side]["players"]] for side in bridge.SIDES}
        return m,sheet

    def test_a_fresh_confirmed_flag_counts_at_once_when_a_second_feed_confirms_the_same_elevens(self):
        m,sheet=self.fresh_flag()
        asked=[]
        m.feed.second_lineup=lambda *args:asked.append(args) or sheet
        packet=bridge.archived_lineup(m.feed,"epl",m.external)
        self.assertTrue(packet["confirmed"])
        self.assertEqual(packet["type"],"confirmed")
        self.assertEqual(asked,[("epl",KICK,"Fulham FC","AFC Bournemouth")])

    def test_a_second_feed_with_a_different_starter_leaves_the_wait_in_place(self):
        m,sheet=self.fresh_flag()
        sheet["away"]=sheet["away"][:10]+["Someone Else"]
        m.feed.second_lineup=lambda *_:sheet
        self.assertFalse(bridge.archived_lineup(m.feed,"epl",m.external)["confirmed"])

    def test_a_second_feed_with_nothing_or_a_fault_leaves_the_wait_in_place(self):
        m,_=self.fresh_flag()
        def broken(*_):
            raise RuntimeError("feed down")
        for look in (lambda *_:None,broken):
            m.feed.second_lineup=look
            held=bridge.archived_lineup(m.feed,"epl",m.external)
            self.assertFalse(held["confirmed"])
            self.assertEqual(held["type"],"predicted")

    def test_a_second_feed_is_not_asked_long_before_team_sheets_are_due(self):
        m,sheet=self.fresh_flag(minutes_before=200)
        asked=[]
        m.feed.second_lineup=lambda *args:asked.append(args) or sheet
        self.assertFalse(bridge.archived_lineup(m.feed,"epl",m.external)["confirmed"])
        self.assertEqual(asked,[])

    def test_a_fresh_confirmed_flag_does_not_displace_the_primary_expected_lineup(self):
        m=self.m
        m.native["status"]="notstarted"
        m.external["status"]="scheduled"
        m.now=KICK-timedelta(minutes=62)
        m.refs["lineups"].update(first_seen=m.now.isoformat(),last_checked=m.now.isoformat(),
                                 stage_first_seen=m.now.isoformat())
        primary=dict(match_id="old",confirmed=False,type="expected")
        m.feed.read=lambda *_,**__:{"body":{"data":primary}}
        self.assertIs(bridge.fixture_lineup(m.feed,"epl",m.external),primary)

    def test_feed_and_archive_spellings_of_a_club_meet(self):
        # Fixtures whose two spellings did not meet had no line-up at all on 5 Dec 2026.
        for feed_name,archive_name in (("Napoli","SSC Napoli"),("Lille","LOSC Lille"),("Auxerre","AJ Auxerre"),
                ("Nice","OGC Nice"),("Málaga","Málaga CF"),("Racing de Santander","Real Racing Club"),
                ("Deportivo La Coruña","Deportivo de A Coruña"),("Roma","AS Roma"),("Hull City","Hull")):
            with self.subTest(feed_name=feed_name):
                self.assertEqual(bridge.clubs(feed_name),bridge.clubs(archive_name))
        self.assertNotEqual(bridge.clubs("Nice"),bridge.clubs("Lille"))

    def test_fixture_and_sheet_use_confirmed_pairs_with_per_name_fallback(self):
        m = self.m
        known = {"epl": {"fulham": "IMC-00001", "cottagers": "IMC-00001",
                         "bournemouth": "IMC-00002", "manchesterunited": "IMC-00003"}}
        m.reader.club_names = known
        m.payloads["lineups"]["lineups"]["home"]["team_name"] = "Cottagers"
        self.assertIs(m.reader.find("epl", KICK, "Cottagers", "AFC Bournemouth"), m.doc)
        self.assertTrue(m.reader.lineups(m.doc)["home"])
        self.assertEqual(m.reader.club_counts["confirmed"], 4)
        self.assertEqual(m.reader.club_counts["legacy_fallback"], 2)
        self.assertEqual(m.reader.fallback_names, {"AFC Bournemouth"})
        with self.assertRaises(ValueError):
            m.reader.find("epl", KICK, "Manchester United", "AFC Bournemouth")
        with self.assertRaises(ValueError):
            m.reader.find("epl", KICK + timedelta(minutes=1), "Cottagers", "Bournemouth")

    def test_loads_one_current_snapshot_and_warns_without_storage_details_on_bad_reads(self):
        from unittest.mock import Mock
        import requests
        current = {"version": 1, "as_of": self.m.now.date().isoformat(),
                   "clubs": {"epl": {"fulham": "IMC-00001"}}}
        store = Mock()
        store.get.return_value = current
        self.assertEqual(bridge.load_club_names(store, self.m.now), current["clubs"])
        store.get.assert_called_once_with(bridge.CLUB_SNAPSHOT)
        for value in (None, dict(current, as_of="2026-11-01"), dict(current, as_of="2026-12-15"),
                      dict(current, clubs={"epl": {"fulham": "arbitrary value"}})):
            store.get.return_value = value
            with patch("builtins.print") as log:
                self.assertEqual(bridge.load_club_names(store, self.m.now), {})
                self.assertIn("legacy", log.call_args.args[0])
        store.get.side_effect = requests.RequestException("private detail")
        with patch("builtins.print") as log:
            self.assertEqual(bridge.load_club_names(store, self.m.now), {})
            self.assertNotIn("private detail", log.call_args.args[0])

    def test_named_saves_and_goals_veto_only_proven_disagreement(self):
        m=self.m
        row=dict(team="Fulham",goalkeeper="Player 1",contract_scope="named_player")
        bridge.verify_selected(m.feed,"epl",m.external,"keeper",row,0)
        with self.assertRaisesRegex(Pending,"disagree"):
            bridge.verify_selected(m.feed,"epl",m.external,"keeper",row,1)
        bridge.verify_selected(m.feed,"epl",m.external,"goalscorer",row,("won",1,""),["Player 2"])
        with self.assertRaisesRegex(Pending,"disagree"):
            bridge.verify_selected(m.feed,"epl",m.external,"goalscorer",row,("lost",0,""),["Player 2"])
        m.payloads["player-stats"]["player_stats"][0]["saves"]=None
        bridge.verify_selected(m.feed,"epl",m.external,"keeper",row,1)

    def test_roma_alias_requires_the_exact_opponent_league_and_kickoff(self):
        m = self.m
        m.native.update(league_id=4, home_team="Bologna", away_team="AS Roma")
        self.assertIs(m.reader.find("serie-a", KICK, "Bologna", "Roma"), m.doc)
        for league, kickoff, away in [("epl", KICK, "Roma"), ("serie-a", KICK+timedelta(minutes=1), "Roma"),
                                     ("serie-a", KICK, "Roma Primavera")]:
            with self.assertRaises(ValueError):
                m.reader.find(league, kickoff, "Bologna", away)

    def test_projected_lineup_available_before_the_existing_paid_window(self):
        m=self.m
        m.native["status"]="scheduled"
        m.now=KICK-timedelta(days=1)
        m.doc["lineup_stages"]={"predicted":m.refs["lineups"]}
        m.refs["lineups"].update(first_seen=m.now.isoformat(),last_checked=m.now.isoformat(),status="predicted")
        m.payloads["lineups"]["lineup_status"]="predicted"
        packet=bridge.fixture_lineup(m.feed,"epl",m.external)
        self.assertFalse(packet["confirmed"])
        self.assertEqual(packet["type"],"predicted")
        m.now+=timedelta(hours=7)
        with self.assertRaisesRegex(Pending,"Awaiting"):
            bridge.fixture_lineup(m.feed,"epl",m.external)

    def test_disputed_keeper_is_held_for_archive_and_normal_paths(self):
        m=self.m
        m.payloads["player-stats"]["player_stats"][0]["saves"]=1
        m.payloads["stats"]["stats"]["home"]["goalkeeper_saves"]=2
        row=dict(team="Fulham",home_team="Fulham",away_team="Bournemouth",
                 goalkeeper="Player 1",contract_scope="named_player")
        for primary in (m.external,None):
            for alleged_count in (1,2):
                with self.assertRaisesRegex(Pending,"disagree"):
                    bridge.verify_selected(m.feed,"epl",primary,"keeper",row,alleged_count,kickoff=KICK)

    def test_invalid_primary_is_never_overridden(self):
        def bad(*_):raise Pending("Inconsistent penalty classification")
        with self.assertRaisesRegex(Pending,"classification"):
            bridge.checked_penalties(self.m.external,self.m.feed,bad)

if __name__ == "__main__":
    unittest.main()
