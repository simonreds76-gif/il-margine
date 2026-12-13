"""Bet365 anytime-scorer prices from MoviOdds for the Fair Odds Lab board."""
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import moviodds_scorer_prices as M

NOW = datetime(2026, 12, 9, 14, 41, tzinfo=timezone.utc)
KICKOFF = "2026-12-11T19:30:00Z"


def quote(line, team, odds, side="Anytime", **extra):
    row = dict(fixture_id="204738380", group_id="45", group_name="Goalscorers", market_id="64" if side == "Anytime" else "45",
               sel_id="1", side=side, line=line, odds_dec=odds, ts="2026-12-09T05:04:51Z")
    if team:
        row["n2"] = team
    row.update(extra)
    return row


def response(fixture="204738380", site="com", polled="2026-12-09T14:38:45.734387093Z"):
    return dict(site=site, fixture=fixture, source="cache", server_time="2026-12-09T14:40:56Z",
                group_status={"45": {"polled_at": polled}},
                quotes=[quote("Bakery Jatta", "Hamburg", 5.5), quote("Moussa Sylla", "Schalke", 3.25),
                        quote("Patson Daka", "Hamburg", 7.5, side="First"),
                        quote("No Goalscorer", None, 0, suspended=True),
                        quote("Suspended Man", "Hamburg", 4.0, suspended=True)])


LISTING = dict(site="com", matches=[
    dict(id="204738380", sport="soccer", league="Germany Bundesliga I", home="Hamburg", away="Schalke",
         kickoff_utc=KICKOFF, in_play=False),
    dict(id="999", sport="soccer", league="Germany Bundesliga I", home="Mainz", away="Stuttgart",
         kickoff_utc="2026-12-13T14:30:00Z", in_play=False)])


class Fake:
    """Stands in for the two MoviOdds calls; counts every request."""
    def __init__(self, quotes=None, listing=LISTING, fail=None):
        self.calls, self.quotes, self.listing, self.fail = [], quotes or response(), listing, fail

    def __call__(self, path, params):
        self.calls.append((path, dict(params)))
        if self.fail:
            raise self.fail
        return self.listing if path == "/odds" else self.quotes


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "data/goalscorer").mkdir(parents=True)
        self.fixture = dict(match_date="2026-12-11", kickoff_utc="2026-12-11T19:30:00+00:00",
                            home_team="Hamburger SV", away_team="FC Schalke 04")
        (self.root / "data/goalscorer/bundesliga-confirmed-lineups.json").write_text(json.dumps({"fixtures": [self.fixture]}))

    def tearDown(self):
        self.tmp.cleanup()

    def saved(self):
        return json.loads((self.root / M.BOARD_QUOTES).read_text())["quotes"]



class LiveWindowTests(Base):
    def test_live_uses_shared_reserve_after_110_and_overrides_cooldown(self):
        now = M.instant(KICKOFF) - timedelta(minutes=50)
        match = M.board_matches(self.root,now)[0][2]
        state = {"day":{"date":now.date().isoformat(),"requests":110},
                 "matches":{match:{"id":"204738380","last_request":M.stamp(now-timedelta(minutes=20))}}}
        (self.root / M.STATE_FILE).write_text(json.dumps(state))
        calls = []
        def shared(when, fetch, *args):
            calls.append(when)
            return fetch(*args)
        fake = Fake()
        for offset in (50,47,10,8):
            receipt=M.collect(self.root,M.instant(KICKOFF)-timedelta(minutes=offset),fetch=fake,
                              key_present=True, shared=shared, windows_only=True)
        self.assertEqual(calls,[M.instant(KICKOFF)]*2)
        self.assertEqual([x[0] for x in fake.calls],["/quotes","/quotes"])

    def test_windows_only_never_takes_an_early_listing(self):
        fake=Fake()
        receipt=M.collect(self.root,NOW,fetch=fake,key_present=True,
                          shared=lambda when,fn,*args:fn(*args),windows_only=True)
        self.assertEqual(receipt["requests"],0)
        self.assertFalse(fake.calls)

    def test_shared_denial_does_not_spend_or_mark_capture(self):
        class Deferred(Exception):
            deferred_by_budget=True
        def hold(*args):
            raise Deferred()
        receipt=M.collect(self.root,M.instant(KICKOFF)-timedelta(minutes=49),fetch=Fake(),
                          key_present=True,shared=hold,windows_only=True)
        self.assertEqual(receipt["requests"],0)
        self.assertEqual(receipt["status"],"DEFERRED")
        self.assertIsNone(M.warning_for(receipt))


    def test_shared_skip_keeps_next_window_available(self):
        class Already(Exception):
            already_attempted=True
            deferred_by_budget=True
        fake=Fake()
        def shared(when,fetch,path,params):
            if path=="/quotes":
                raise Already()
            return fetch(path,params)
        receipt=M.collect(self.root,M.instant(KICKOFF)-timedelta(minutes=50),fetch=fake,
                          key_present=True,shared=shared,windows_only=True)
        self.assertEqual(receipt["requests"],1)
        self.assertEqual(receipt["left_out"]["already_attempted"],1)
        self.assertEqual(receipt["status"],"OK")

    def test_window_boundaries(self):
        k=M.instant(KICKOFF)
        self.assertEqual([M.window(k,k-timedelta(minutes=n)) for n in [61,60,40,39,21,20,1,0]],
                         [None,"T-50","T-50",None,None,"T-10","T-10",None])


class ParseTests(Base):
    def test_only_live_anytime_prices_with_the_market_poll_time(self):
        rows = M.anytime_rows(response(), dict(home="Hamburg", away="Schalke", kickoff=KICKOFF), self.fixture, NOW)
        self.assertEqual([(r["player_name"], r["player_team"], r["odds_decimal"]) for r in rows],
                         [("Bakery Jatta", "Hamburger SV", 5.5), ("Moussa Sylla", "FC Schalke 04", 3.25)])
        self.assertEqual({r["captured_at"] for r in rows}, {"2026-12-09T14:38:45Z"})
        self.assertEqual({(r["bookmaker"], r["source"], r["market"]) for r in rows},
                         {("Bet365", "moviodds_bet365", "anytime_goalscorer")})

    def test_wrong_fixture_wrong_board_or_impossible_poll_is_refused(self):
        match = dict(home="Hamburg", away="Schalke", kickoff=KICKOFF)
        for bad in (response(fixture="1"), response(site="com.au"), response(polled="2026-12-11T20:00:00Z"),
                    response(polled="2026-12-09T15:30:00Z"), response(polled=None)):
            with self.subTest(bad=bad["fixture"] + bad["site"] + str(bad["group_status"]["45"]["polled_at"])):
                self.assertEqual(M.anytime_rows(bad, match, self.fixture, NOW, expected_fixture="204738380"), [])


class ScheduleTests(unittest.TestCase):
    def test_twice_a_day_until_match_day_then_every_two_hours(self):
        k = NOW + timedelta(days=2)
        self.assertTrue(M.due(k, None, NOW))
        self.assertFalse(M.due(k, NOW - timedelta(hours=11), NOW))
        self.assertTrue(M.due(k, NOW - timedelta(hours=12), NOW))
        near = NOW + timedelta(hours=10)
        self.assertFalse(M.due(near, NOW - timedelta(minutes=100), NOW))
        self.assertTrue(M.due(near, NOW - timedelta(hours=2), NOW))

    def test_never_after_kickoff_or_more_than_three_days_out(self):
        self.assertFalse(M.due(NOW - timedelta(minutes=1), None, NOW))
        self.assertFalse(M.due(NOW + timedelta(days=3, minutes=1), None, NOW))


class CollectTests(Base):
    def test_one_listing_then_one_request_per_due_match_and_the_board_file_gets_the_prices(self):
        fake = Fake()
        receipt = M.collect(self.root, NOW, fetch=fake, key_present=True)
        self.assertEqual([c[0] for c in fake.calls], ["/odds", "/quotes"])
        self.assertEqual(fake.calls[1][1], {"fi": "204738380", "site": "com"})
        self.assertEqual(receipt["status"], "OK")
        self.assertEqual(receipt["prices"], 2)
        self.assertEqual(sorted(q["player_name"] for q in self.saved()), ["Bakery Jatta", "Moussa Sylla"])

    def test_a_second_run_soon_after_spends_nothing(self):
        M.collect(self.root, NOW, fetch=Fake(), key_present=True)
        fake = Fake()
        receipt = M.collect(self.root, NOW + timedelta(minutes=30), fetch=fake, key_present=True)
        self.assertEqual(fake.calls, [])
        self.assertEqual(receipt["status"], "NOTHING_DUE")

    def test_the_known_match_id_is_reused_so_the_listing_is_not_repeated(self):
        M.collect(self.root, NOW, fetch=Fake(), key_present=True)
        fake = Fake()
        M.collect(self.root, NOW + timedelta(hours=12), fetch=fake, key_present=True)
        self.assertEqual([c[0] for c in fake.calls], ["/quotes"])

    def test_daily_cap_stops_requests(self):
        state = {"day": {"date": NOW.date().isoformat(), "requests": M.DAILY_CAP}}
        (self.root / M.STATE_FILE).write_text(json.dumps(state))
        fake = Fake()
        receipt = M.collect(self.root, NOW, fetch=fake, key_present=True)
        self.assertEqual(fake.calls, [])
        self.assertEqual(receipt["status"], "DAILY_CAP_REACHED")

    def test_without_a_key_nothing_is_requested_and_nothing_breaks(self):
        fake = Fake()
        self.assertEqual(M.collect(self.root, NOW, fetch=fake, key_present=False)["status"], "NO_KEY")
        self.assertEqual(fake.calls, [])

    def test_a_failed_request_keeps_the_saved_prices(self):
        old = dict(match_date="2026-12-11", home_team="Hamburger SV", away_team="FC Schalke 04", player_team="Hamburger SV",
                   player_name="Bakery Jatta", bookmaker="Bet365", odds_decimal=5.0, captured_at="2026-12-09T06:08:00Z",
                   source="oddsdirect_bet365", market="anytime_goalscorer")
        (self.root / M.BOARD_QUOTES).write_text(json.dumps({"quotes": [old]}))
        receipt = M.collect(self.root, NOW, fetch=Fake(fail=RuntimeError("down")), key_present=True)
        self.assertEqual(receipt["status"], "ERROR")
        self.assertEqual(self.saved(), [old])

    def test_a_failed_request_names_what_went_wrong(self):
        receipt = M.collect(self.root, NOW, fetch=Fake(fail=ValueError("Requested Bet365.com board was not confirmed")),
                            key_present=True)
        self.assertEqual(receipt["error"], "ValueError: Requested Bet365.com board was not confirmed")

    def test_newer_moviodds_price_replaces_the_overnight_one_but_never_the_reverse(self):
        old = dict(match_date="2026-12-11", home_team="Hamburger SV", away_team="FC Schalke 04", player_team="Hamburger SV",
                   player_name="Bakery Jatta", bookmaker="Bet365", odds_decimal=5.0, captured_at="2026-12-09T06:08:00Z",
                   source="oddsdirect_bet365", market="anytime_goalscorer")
        (self.root / M.BOARD_QUOTES).write_text(json.dumps({"quotes": [old]}))
        M.collect(self.root, NOW, fetch=Fake(), key_present=True)
        jatta = [q for q in self.saved() if q["player_name"] == "Bakery Jatta"]
        self.assertEqual([(q["odds_decimal"], q["source"]) for q in jatta], [(5.5, "moviodds_bet365")])
        newer = dict(old, odds_decimal=6.0, captured_at="2026-12-09T15:00:00Z")
        (self.root / M.BOARD_QUOTES).write_text(json.dumps({"quotes": [newer]}))
        M.collect(self.root, NOW + timedelta(hours=12), fetch=Fake(), key_present=True)
        jatta = [q for q in self.saved() if q["player_name"] == "Bakery Jatta"]
        self.assertEqual([q["odds_decimal"] for q in jatta], [6.0])


def prop(group, name, side, line, odds, team="Hamburg", **extra):
    row = dict(fixture_id="204738380", group_id=group, group_name=name, market_id=group, sel_id=group + line[:3],
               side=side, line=line, odds_dec=odds, ts="2026-12-09T12:23:42.455885185Z")
    if team:
        row["n2"] = team
    row.update(extra)
    return row


def with_props(**kw):
    data = response(**kw)
    data["group_status"].update({"50921": {"polled_at": "2026-12-09T14:38:45.734387093Z"},
                                 "177868": {"polled_at": "2026-12-09T13:47:48.696202697Z", "stale": True},
                                 "10111": {"polled_at": "2026-12-09T14:00:00Z"}})
    data["quotes"] += [prop("50921", "Shots", "3+", "Edin Dzeko", 1.727, team="Schalke"),
                       prop("177868", "To Be Fouled", "2+", "Albert Gronbaek", 2.25, suspended=True),
                       prop("177703", "Goalkeeper Saves", "3+", "Loris Karius", 1.83, team=None, handicap="2.5"),
                       prop("10111", "Goals Odd/Even", None, "", 1.825, team=None, label="Even")]
    return data


class PropSnapshotTests(Base):
    """Bet365 player prop prices kept from the same MoviOdds reads, for our own models: no extra requests."""

    def read(self, path):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return json.load(handle)

    def test_only_player_prop_groups_are_kept_with_each_market_poll_time(self):
        snap = M.prop_snapshot(with_props(), "bundesliga", self.fixture, NOW, expected_fixture="204738380")
        self.assertEqual(snap["read_at"], "2026-12-09T14:41:00Z")
        self.assertEqual((snap["bookmaker"], snap["fixture_id"], snap["home_team"], snap["kickoff_utc"]),
                         ("Bet365", "204738380", "Hamburger SV", "2026-12-11T19:30:00+00:00"))
        rows = [dict(zip(snap["fields"], q)) for q in snap["quotes"]]
        self.assertEqual(sorted({r["group_id"] for r in rows}), ["177703", "177868", "45", "50921"])
        dzeko = next(r for r in rows if r["line"] == "Edin Dzeko")
        self.assertEqual((dzeko["side"], dzeko["team"], dzeko["odds"], dzeko["suspended"]), ("3+", "Schalke", 1.727, False))
        self.assertTrue(next(r for r in rows if r["line"] == "Albert Gronbaek")["suspended"])
        self.assertEqual(next(r for r in rows if r["line"] == "Loris Karius")["handicap"], "2.5")
        self.assertEqual(snap["groups"]["177868"], {"name": "To Be Fouled", "polled_at": "2026-12-09T13:47:48Z", "stale": True})
        self.assertNotIn("10111", snap["groups"])

    def test_wrong_fixture_or_board_gives_no_snapshot(self):
        for bad in (with_props(fixture="1"), with_props(site="com.au"), None, []):
            self.assertIsNone(M.prop_snapshot(bad, "bundesliga", self.fixture, NOW, expected_fixture="204738380"))

    def test_each_read_is_saved_once_privately_at_no_extra_cost(self):
        fake = Fake(quotes=with_props())
        out = self.root / "private/props"
        receipt = M.collect(self.root, NOW, fetch=fake, key_present=True, props_dir=out)
        self.assertEqual([c[0] for c in fake.calls], ["/odds", "/quotes"])
        files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*.json.gz"))
        self.assertEqual(files, ["2026-12-09/bundesliga-204738380-144100.json.gz"])
        self.assertEqual(len(self.read(out / files[0])["quotes"]), 7)
        self.assertEqual((receipt["prop_snapshots"], receipt["prop_quotes"], receipt["prices"]), (1, 7, 2))

    def test_without_a_private_folder_nothing_is_written(self):
        receipt = M.collect(self.root, NOW, fetch=Fake(quotes=with_props()), key_present=True)
        self.assertEqual(receipt["prop_snapshots"], 0)
        self.assertEqual(list(self.root.rglob("*.json.gz")), [])

    def test_a_snapshot_that_cannot_be_written_never_touches_the_scorer_prices(self):
        blocked = self.root / "blocked"
        blocked.write_text("not a folder")
        receipt = M.collect(self.root, NOW, fetch=Fake(quotes=with_props()), key_present=True, props_dir=blocked)
        self.assertEqual((receipt["status"], receipt["prices"], receipt["prop_snapshots"]), ("OK", 2, 0))
        self.assertIn("prop_snapshot_error", receipt)
        self.assertEqual(sorted(q["player_name"] for q in self.saved()), ["Bakery Jatta", "Moussa Sylla"])


class MatchMarketTests(Base):
    """Bet365's match markets ride in the same reads: kept for the prop models' match context, at no extra cost."""

    def test_match_result_goals_shots_and_cards_markets_are_kept_too(self):
        data = with_props()
        data["group_status"].update({g: {"polled_at": "2026-12-09T14:35:48Z"} for g in ("40", "981", "50527", "99001", "10519")})
        data["quotes"] += [prop("40", "Full Time Result", "Hamburg", "", 2.1, team=None, label="Hamburg"),
                           prop("981", "Goals Over/Under", "Over", "2.5", 1.8, team=None, handicap="2.5"),
                           prop("50527", "Match Shots on Target", "Over", "8.5", 1.9, team=None, handicap="8.5"),
                           prop("99001", "Match Bookings", "Over", "40", 1.83, team=None),
                           prop("10519", "First Match Corner", "Hamburg", "", 1.9, team=None)]
        snap = M.prop_snapshot(data, "bundesliga", self.fixture, NOW, expected_fixture="204738380")
        kept = {q[0] for q in snap["quotes"]}
        self.assertTrue({"40", "981", "50527", "99001"} <= kept)
        self.assertNotIn("10519", kept)
        self.assertEqual(snap["groups"]["99001"]["name"], "Match Bookings")


if __name__ == "__main__":
    unittest.main()
