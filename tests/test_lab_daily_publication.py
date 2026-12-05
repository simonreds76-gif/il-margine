import copy
import json
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from lab_public_offers import available, player_prices
from lab_public_profiles import club_registry, exact_sides, stamp, update_club
from lab_daily_publish import PREFIX, archive_receipt_for, content_artifact, run, verify_manifest


class PublicationChecks(unittest.TestCase):
    def test_prices_captured_during_collection_are_visible_to_the_public_reader(self):
        started = datetime(2026, 12, 4, 10, 47, 24, tzinfo=timezone.utc)
        captured = started + timedelta(seconds=33)
        finished = captured + timedelta(seconds=2)
        seed = dict(asOf=stamp(started), season="2026/2027", clubs=[])
        observation = dict(kickoff="2026-12-04T20:00:00Z", sides=[dict(capturedAt=stamp(captured))])
        files = {"football-research.json": seed, "football-research-clubs.json": [],
                 "football-research-scorer-quotes.json": [], "football-uk-bookmakers.json": {}}
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, value in files.items():
                (folder / name).write_text(json.dumps(value), encoding="utf-8")
            with (patch("lab_daily_publish.PrivateStore") as storage,
                  patch("lab_daily_publish.Store"), patch("lab_daily_publish.Provider"),
                  patch("lab_daily_publish.read_public"), patch("lab_daily_publish.datetime") as clock,
                  patch("lab_daily_publish.run_profiles") as profiles,
                  patch("lab_daily_publish.get_offers", return_value=([observation], 1, 8)) as offers,
                  patch("lab_daily_publish.load_state") as load):
                previous = dict(clubs={"bologna": dict(complete=True)})
                load.return_value = dict(through=stamp(started), manifest=previous)
                storage.return_value.get.return_value = dict(at=stamp(started-timedelta(hours=1)), mode="daily")
                self.assertEqual(run(folder, "123-1", now=started), previous)
                offers.assert_not_called()
                clock.now.return_value = finished
                manifest = run(folder, "123-1", prices=True, now=started)
                profiles.assert_not_called()
                self.assertEqual(manifest["scorerPrices"]["asOf"], stamp(captured))
                self.assertEqual(manifest["asOf"], stamp(finished))
                clock.now.return_value = started
                with self.assertRaisesRegex(ValueError, "after publication time"):
                    run(folder, prices=True, now=started)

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

    def test_a_rerun_of_the_refresh_reads_the_receipt_its_first_attempt_saved(self):
        class Store:
            def __init__(self,saved):self.saved=saved
            def get(self,path):return self.saved.get(path)
        first={"at":"2026-12-05T15:40:00Z","mode":"daily"}
        store=Store({PREFIX+"receipts/100-1.json":first})
        self.assertEqual(archive_receipt_for(store,"100-1"),first)
        self.assertEqual(archive_receipt_for(store,"100-3"),first)
        second={"at":"2026-12-05T16:10:00Z","mode":"daily"}
        store.saved[PREFIX+"receipts/100-2.json"]=second
        self.assertEqual(archive_receipt_for(store,"100-2"),second)
        with self.assertRaisesRegex(ValueError,"Missing archive receipt"):archive_receipt_for(store,"101-2")
        with self.assertRaisesRegex(ValueError,"Invalid archive receipt"):archive_receipt_for(store,"100-1/../x")
