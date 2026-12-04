import copy
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from lab_public_offers import available, player_prices
from lab_public_profiles import club_registry, exact_sides, stamp, update_club
from lab_daily_publish import content_artifact, verify_manifest


class PublicationChecks(unittest.TestCase):
    def test_booking_budget_is_reserved_until_final_recovery(self):
        day="2026-12-04"
        done=dict(day=day,preview=False,providerStop=None,lookupRecovery=dict(done=True),
                  foulFollowup=True,foulsChecked=True,reads=273)
        delivered=dict(state="sent")
        self.assertEqual(available(done,delivered,day),7)
        for change in [dict(reads=288),dict(reads=None),dict(lookupRecovery={}),dict(foulFollowup=False),
                       dict(preview=True),dict(day="2026-12-03"),dict(providerStop="provider allowance reached")]:
            self.assertEqual(available(dict(done,**change),delivered,day),0)

    def test_exact_club_player_line_book_and_alias_conflict(self):
        panel=dict(bookmakers={"Bet365":"bet365","Betfred":"betfred"},aliases={"Bet 365":"Bet365"})
        club=dict(players=[dict(name="P",slug="p",aliases=[]),dict(name="Q",slug="q",aliases=[])])
        row=dict(name="P",requestedLineFound=True,line=.5,prices={"Bet365":2.5,"Bet 365":2.0,"Betfred":2.1,"Exchange":5})
        raw=dict(teamName="Bologna",statType="goals",requestedLine=.5,players=[row])
        self.assertEqual(player_prices(raw,club,panel,{"bologna"}),{"p":{"Betfred":2.1}})
        self.assertFalse(player_prices(raw,club,panel,{"roma"}))
        self.assertFalse(player_prices(dict(raw,players=[dict(row,line=1.5)]),club,panel,{"bologna"}))
        self.assertFalse(player_prices(dict(raw,players=[row,row]),club,panel,{"bologna"}))

    def test_revised_fixture_replaces_existing_entries_and_bench(self):
        club=dict(players=[],matches=[])
        side=dict(date="2026-12-03T20:00:00Z",opponent="Fulham",venue="home",team={"gf":1,"ga":0},
                  players=[dict(name="A",position="Forward",fields={"minutes":90})],bench=["B"])
        update_club(club,side)
        update_club(club,dict(side,players=[dict(name="B",position="Forward",fields={"minutes":90})],bench=["A"]))
        self.assertEqual(len(club["matches"]),1)
        a,b=club["players"]
        self.assertEqual(len(a["matches"]),0)
        self.assertEqual(len(a["bench"]),1)
        self.assertEqual(len(b["matches"]),1)
        self.assertEqual(len(b["bench"]),0)
        with self.assertRaises(ValueError):update_club(club,dict(side,opponent="Another club"))

    def test_fixture_lookup_requires_both_clubs_in_its_league(self):
        idx=club_registry([dict(league="Serie A",aliases=["Bologna"],slug="bologna"),dict(league="Serie A",aliases=["AS Roma","Roma"],slug="as-roma")])
        f=dict(league_id=4,home_team="Bologna",away_team="Roma")
        self.assertEqual(exact_sides(f,idx),["bologna","as-roma"])
        with self.assertRaises(ValueError):exact_sides(dict(f,league_id=3),idx)

    def test_manifest_readback_waits_out_cached_previous_version(self):
        expected={"schema":1}
        with patch("lab_daily_publish.public_manifest",side_effect=[{},{"old":True},expected]) as read:
            with patch("lab_daily_publish.time.sleep") as sleep:
                verify_manifest(expected)
        self.assertEqual(read.call_count,3)
        self.assertEqual(sleep.call_count,2)

    def test_immutable_artifact_uploads_only_on_content_change(self):
        with patch("lab_daily_publish.put_public") as put:
            path=content_artifact("scorers/",[1,2],None,True)
            content_artifact("scorers/",[1,2],path,True)
            self.assertRegex(path,r"^research/scorers/[0-9a-f]{64}\.json$")
            put.assert_called_once()
