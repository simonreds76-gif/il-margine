import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pitchapi_upcoming_lineups as F

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
FIXTURE = dict(match_date="2026-12-12", kickoff_utc="2026-12-12T15:00:00+00:00", home_team="Harbour Town FC", away_team="Avon Town")
LISTING = [dict(id="m_1", time_utc="2026-12-12T15:00:00Z", home_team=dict(id="H", name="Harbour Town"), away_team=dict(id="A", name="Avon Town")),
           dict(id="m_2", time_utc="2026-12-12T17:30:00Z", home_team=dict(id="X", name="Other City"), away_team=dict(id="Y", name="Far United"))]
SHEET = dict(home=dict(confirmed=False, lineup_type="predicted", formation="4-3-3",
                       starters=[dict(id=f"H{i}", name=f"H Player{i}", no=str(i), pos=11 if i == 0 else 104) for i in range(11)], subs=[dict(id="Hs", name="H Bench", pos=3)]),
             away=dict(confirmed=True, lineup_type="confirmed", formation="4-4-2",
                       starters=[dict(id=f"A{i}", name=f"A Player{i}", pos=35) for i in range(11)], subs=[]))


def get(listing=LISTING, sheet=SHEET, calls=None):
    def call(path, **params):
        if calls is not None:
            calls.append(path)
        if path.endswith("/matches"):
            return listing
        return sheet if path == "/matches/m_1/lineups" else None
    return call


class Sheets(unittest.TestCase):
    def test_the_fixture_is_found_by_kick_off_and_club_and_its_sheet_saved(self):
        out = F.collect([("epl", FIXTURE)], get(), NOW)
        self.assertEqual(len(out), 1)
        entry = out[0]
        self.assertEqual((entry["league"], entry["match_id"], entry["home_team"], entry["away_team"]), ("epl", "m_1", "Harbour Town FC", "Avon Town"))
        self.assertEqual((entry["home"]["confirmed"], entry["home"]["type"], entry["away"]["confirmed"]), (False, "predicted", True))
        self.assertEqual(entry["home"]["starters"][10], dict(id="H10", name="H Player10", pos=104))
        self.assertEqual(entry["home"]["subs"], [dict(id="Hs", name="H Bench")])
        self.assertEqual((entry["home"]["team_id"], entry["away"]["team_id"]), ("H", "A"))

    def test_the_live_feeds_own_field_names_are_read(self):
        """Before kick-off the feed names a starter's id and position player_id and position_id (seen 7 Dec 2026)."""
        live = {side: dict(SHEET[side], starters=[dict(player_id=p["id"], name=p["name"], position_id=p["pos"], shirt_number="9", is_captain=False, pitch_x=1, pitch_y=2)
                                                  for p in SHEET[side]["starters"]],
                           subs=[dict(player_id=p["id"], name=p["name"]) for p in SHEET[side]["subs"]]) for side in ("home", "away")}
        entry = F.collect([("epl", FIXTURE)], get(sheet=live), NOW)[0]
        self.assertEqual(entry["home"]["starters"][10], dict(id="H10", name="H Player10", pos=104))
        self.assertEqual(entry["home"]["subs"], [dict(id="Hs", name="H Bench")])
        self.assertEqual(entry["away"]["starters"][3]["pos"], 35)

    def test_a_league_is_listed_once_however_many_fixtures_it_has(self):
        calls = []
        F.collect([("epl", FIXTURE), ("epl", FIXTURE)], get(calls=calls), NOW)
        self.assertEqual(calls.count("/leagues/l_4WFCIZ/matches"), 1)

    def test_no_fixture_at_that_kick_off_means_no_entry(self):
        late = dict(FIXTURE, kickoff_utc="2026-12-12T20:00:00+00:00")
        self.assertEqual(F.collect([("epl", late)], get(), NOW), [])

    def test_a_sheet_without_eleven_on_each_side_is_left_out(self):
        short = dict(SHEET, away=dict(SHEET["away"], starters=SHEET["away"]["starters"][:9]))
        self.assertEqual(F.collect([("epl", FIXTURE)], get(sheet=short), NOW), [])

    def test_a_feed_that_fails_gives_nothing_and_does_not_stop_the_run(self):
        def broken(path, **params):
            raise OSError("down")
        self.assertEqual(F.collect([("epl", FIXTURE)], broken, NOW), [])

    def test_saved_sheets_are_read_back_by_league_and_clubs(self):
        saved = dict(fixtures=F.collect([("epl", FIXTURE)], get(), NOW))
        sheets = F.by_clubs(saved)
        self.assertEqual(list(sheets), [("epl", "H", "A")])
        self.assertEqual(sheets[("epl", "H", "A")]["home"]["starters"][0]["pos"], 11)


class Budget(unittest.TestCase):
    """Requests are spent only where a sheet can have changed."""

    def saved(self, minutes_ago, confirmed=False):
        entry = F.collect([("epl", FIXTURE)], get(), NOW)[0]
        entry["fetched_at"] = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for side in ("home", "away"):
            entry[side]["confirmed"] = confirmed
        return [entry]

    def asked(self, fixture, saved, now=NOW):
        calls = []
        out = F.collect([("epl", fixture)], get(calls=calls), now, saved)
        return calls, out

    def test_a_fixture_more_than_thirty_hours_away_is_not_asked_for(self):
        far = dict(FIXTURE, kickoff_utc="2026-12-14T15:00:00+00:00")
        self.assertEqual(self.asked(far, None), ([], []))

    def test_a_sheet_confirmed_on_both_sides_is_kept_and_not_asked_for_again(self):
        calls, out = self.asked(FIXTURE, self.saved(200, confirmed=True))
        self.assertEqual((calls, len(out), out[0]["home"]["confirmed"]), ([], 1, True))

    def test_a_recent_predicted_sheet_is_kept_while_kick_off_is_hours_away(self):
        calls, out = self.asked(FIXTURE, self.saved(60))
        self.assertEqual((calls, len(out)), ([], 1))

    def test_a_predicted_sheet_older_than_three_hours_is_asked_for_again(self):
        calls, out = self.asked(FIXTURE, self.saved(200))
        self.assertIn("/matches/m_1/lineups", calls)
        self.assertEqual(out[0]["fetched_at"], "2026-12-12T10:00:00Z")

    def test_inside_the_last_hundred_minutes_a_predicted_sheet_is_asked_for_every_run(self):
        soon = NOW.replace(hour=13, minute=45)                       # 75 minutes before kick-off
        saved = self.saved(0)
        saved[0]["fetched_at"] = "2026-12-12T13:15:00Z"
        calls, out = self.asked(FIXTURE, saved, soon)
        self.assertIn("/matches/m_1/lineups", calls)

    def test_a_sheet_that_cannot_be_refreshed_keeps_the_saved_one(self):
        def broken(path, **params):
            raise OSError("down")
        saved = self.saved(200)
        self.assertEqual(F.collect([("epl", FIXTURE)], broken, NOW, saved), saved)


class Reasons(unittest.TestCase):
    """A fixture left without a sheet says why, in shapes and counts only."""

    def why(self, fixture=FIXTURE, **feed):
        notes = []
        F.collect([("epl", fixture)], feed.pop("call", None) or get(**feed), NOW, None, notes)
        return notes

    def test_no_fixture_at_that_kick_off_is_reported_with_what_the_listing_held(self):
        late = dict(FIXTURE, kickoff_utc="2026-12-12T20:00:00+00:00")
        self.assertEqual(self.why(late), ["epl: Harbour Town FC v Avon Town: 2 listed, 0 at this kick-off, 0 with this club"])

    def test_a_short_sheet_is_reported_with_its_counts_and_field_names(self):
        short = dict(SHEET, away=dict(SHEET["away"], starters=[dict(name=f"A Player{i}", position=35) for i in range(11)]))
        self.assertEqual(self.why(sheet=short), ["epl: Harbour Town FC v Avon Town: sheet not usable: home 11 starters, 11 with id and name; "
                                                 "away 11 starters, 0 with id and name, fields name,position"])

    def test_a_failed_request_is_reported_by_its_kind_only(self):
        def broken(path, **params):
            raise OSError("secret detail")
        self.assertEqual(self.why(call=broken), ["epl: Harbour Town FC v Avon Town: request failed (OSError)"])

    def test_a_saved_sheet_gives_no_note(self):
        self.assertEqual(self.why(), [])


class Reply:
    def __init__(self, status, body=None):
        self.status_code, self.body = status, body

    def json(self):
        return self.body


class Session:
    def __init__(self, status, body=None):
        self.headers, self.status, self.body = {}, status, body

    def get(self, url, params=None, timeout=None):
        return Reply(self.status, self.body)


class RefusedKey(unittest.TestCase):
    """A dead key must be said out loud, not read as 'no team sheet yet' (5 to 9 Dec 2026 went unnoticed)."""

    def test_a_refused_key_is_reported_as_a_warning(self):
        for status in (401, 403):
            call = F.default_get({"PITCHAPI_API_KEY": "k"}, session=Session(status, {"error": "UNAUTHORIZED"}))
            self.assertIsNone(call("/leagues/x/matches"))
            self.assertEqual(F.refusal_note(call), f"::warning::PitchAPI refused the key (HTTP {status}); team sheets not refreshed. Replace the key.")

    def test_a_working_key_gives_no_warning(self):
        call = F.default_get({"PITCHAPI_API_KEY": "k"}, session=Session(200, {"data": []}))
        self.assertEqual(call("/leagues/x/matches"), [])
        self.assertIsNone(F.refusal_note(call))

    def test_a_missing_sheet_is_not_a_refused_key(self):
        call = F.default_get({"PITCHAPI_API_KEY": "k"}, session=Session(404))
        self.assertIsNone(call("/matches/m_1/lineups"))
        self.assertIsNone(F.refusal_note(call))


if __name__ == "__main__":
    unittest.main()
