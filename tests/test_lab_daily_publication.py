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


class DailyReceiptTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 12, 22, 48, tzinfo=timezone.utc)
        self.complete = dict(at="2026-12-12T22:24:12Z", mode="daily", listed=95,
                             window=["2026-12-09", "2026-12-14"], invalid=0, stop=None)
        self.incomplete = dict(self.complete, at="2026-12-12T22:43:36Z", listed=None,
                               stop="daily hosted allowance")
        self.docs = {}

        class Store:
            def get(_, path):
                return self.docs.get(path)

            def put(_, path, doc):
                self.docs[path] = doc

        self.store = Store()

    def test_calendar_allowance_uses_the_real_same_day_complete_receipt(self):
        from hosted_match_store import save_receipt
        from lab_daily_publish import daily_archive_receipt

        save_receipt(self.store, "100-1", self.complete)
        save_receipt(self.store, "101-1", self.incomplete)

        self.assertEqual(daily_archive_receipt(self.store, "100-1", self.now), self.complete)
        self.assertEqual(daily_archive_receipt(self.store, "101-1", self.now), self.complete)
        self.assertEqual(self.docs[PREFIX + "receipts/101-1.json"], self.incomplete)

    def test_no_fallback_for_invalid_receipts_or_a_different_window(self):
        from hosted_match_store import save_receipt
        from lab_daily_publish import daily_archive_receipt

        save_receipt(self.store, "100-1", self.complete)
        bad = [
            dict(self.incomplete, mode="replay"),
            dict(self.incomplete, at="2026-12-12T23:01:00Z"),
            dict(self.incomplete, stop="football service returned HTTP 401"),
            dict(self.complete, listed=True),
            dict(self.complete, listed=-1),
            dict(self.incomplete, window=["2026-12-08", "2026-12-14"]),
        ]
        for receipt in bad:
            with self.subTest(receipt=receipt):
                self.docs[PREFIX + "receipts/101-1.json"] = receipt
                with self.assertRaises(ValueError):
                    daily_archive_receipt(self.store, "101-1", self.now)
        self.docs[PREFIX + "receipts/101-1.json"] = dict(self.incomplete, at="2026-12-13T00:10:00Z")
        tomorrow = datetime(2026, 12, 13, 0, 30, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "complete daily receipt"):
            daily_archive_receipt(self.store, "101-1", tomorrow)

    def test_newer_incomplete_or_invalid_collection_does_not_replace_the_pointer(self):
        from hosted_match_store import daily_receipt_path, save_receipt

        save_receipt(self.store, "100-1", self.complete)
        save_receipt(self.store, "101-1", self.incomplete)
        save_receipt(self.store, "102-1", dict(self.complete, at="2026-12-12T22:44:00Z", invalid=1))
        save_receipt(self.store, "99-1", dict(self.complete, at="2026-12-12T20:00:00Z"))
        self.assertEqual(self.docs[daily_receipt_path("2026-12-12")],
                         {"receipt": "100-1", "at": self.complete["at"]})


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
                storage.return_value.get.return_value = dict(at=stamp(started-timedelta(hours=1)), mode="daily", listed=18,
                                                            window=["2026-12-03", "2026-12-06"])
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

    def test_lab_odds_get_what_the_morning_model_capture_left_of_statshubs_300(self):
        day="2026-12-04"
        done=dict(day=day,reads=200,done=True,providerStop=None)
        self.assertEqual(available(done,day),80)
        self.assertEqual(available(dict(done,reads=273),day),7)
        for change in [dict(reads=288),dict(reads=None),dict(done=False),dict(day="2026-12-03"),
                       dict(providerStop="StatsHub refused (429)")]:
            self.assertEqual(available(dict(done,**change),day),0)
        self.assertEqual(available(None,day),0)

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
