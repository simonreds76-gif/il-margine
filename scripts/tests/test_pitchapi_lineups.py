import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pitchapi_lineups as second

UTC = timezone.utc
KICK = datetime(2026, 12, 6, 14, 0, tzinfo=UTC)
HOME = ["David Raya", "Ben White", "William Saliba", "Gabriel Magalhães", "Jurriën Timber", "Declan Rice",
        "Martin Ødegaard", "Mikel Merino", "Bukayo Saka", "Kai Havertz", "Leandro Trossard"]
AWAY = ["Jordan Pickford", "Séamus Coleman", "James Tarkowski", "Jarrad Branthwaite", "Vitaliy Mykolenko",
        "Idrissa Gueye", "James Garner", "Iliman Ndiaye", "Dwight McNeil", "Jack Grealish", "Beto"]


def squad(names, confirmed=True):
    return dict(confirmed=confirmed, lineup_type="confirmed" if confirmed else "predicted", formation="4-3-3",
                starters=[dict(player_id=f"p_{i}", name=n, shirt_number=str(i)) for i, n in enumerate(names, 1)], subs=[])


class Api:
    def __init__(self, lineups, matches=None):
        self.calls = []
        self.lineups = lineups
        self.matches = matches if matches is not None else [
            dict(id="m_other", time_utc="2026-12-06T14:00:00Z", home_team={"name": "Chelsea"}, away_team={"name": "Fulham"}),
            dict(id="m_ours", time_utc="2026-12-06T14:00:00Z", home_team={"name": "Arsenal"}, away_team={"name": "Everton"}),
            dict(id="m_later", time_utc="2026-12-06T16:30:00Z", home_team={"name": "Arsenal"}, away_team={"name": "Everton"})]

    def __call__(self, path, **params):
        self.calls.append((path, params))
        if path.startswith("/leagues/"):
            return {"matches": self.matches}
        return self.lineups if path == "/matches/m_ours/lineups" else None


class SameEleven(unittest.TestCase):
    def test_two_spellings_of_the_same_team_sheet_agree(self):
        other = ["D. Raya", "Benjamin White", "William Saliba", "Gabriel Magalhaes", "Jurrien Timber", "Declan Rice",
                 "Martin Odegaard", "Mikel Merino Zazon", "Bukayo Saka", "Kai Havertz", "Leandro Trossard"]
        self.assertTrue(second.same_eleven(HOME, other))

    def test_one_different_starter_is_a_disagreement(self):
        self.assertFalse(second.same_eleven(HOME, HOME[:10] + ["Gabriel Martinelli"]))

    def test_a_name_that_could_be_two_players_is_not_agreement(self):
        ours = HOME[:9] + ["Gabriel Jesus", "Gabriel Martinelli"]
        theirs = HOME[:9] + ["Gabriel", "Gabriel"]
        self.assertFalse(second.same_eleven(ours, theirs))

    def test_fewer_than_eleven_never_agrees(self):
        self.assertFalse(second.same_eleven(HOME[:10], HOME[:10]))


class ConfirmedElevens(unittest.TestCase):
    def test_returns_both_elevens_when_the_second_feed_flags_them_confirmed(self):
        api = Api(dict(home=squad(HOME), away=squad(AWAY)))
        found = second.confirmed_elevens("epl", KICK, "Arsenal FC", "Everton FC", get=api, listing={})
        self.assertEqual(found, dict(home=HOME, away=AWAY))
        self.assertEqual(api.calls[0], ("/leagues/l_4WFCIZ/matches", {"status": "upcoming"}))

    def test_a_predicted_side_or_a_short_eleven_gives_nothing(self):
        for lineups in (dict(home=squad(HOME), away=squad(AWAY, confirmed=False)),
                        dict(home=squad(HOME[:10]), away=squad(AWAY)), None):
            self.assertIsNone(second.confirmed_elevens("epl", KICK, "Arsenal FC", "Everton FC", get=Api(lineups), listing={}))

    def test_the_fixture_is_the_one_at_this_kickoff_with_this_club(self):
        api = Api(dict(home=squad(HOME), away=squad(AWAY)))
        self.assertIsNone(second.confirmed_elevens("epl", KICK + timedelta(hours=5), "Arsenal FC", "Everton FC", get=api, listing={}))
        self.assertIsNone(second.confirmed_elevens("epl", KICK, "Brentford FC", "Leeds United", get=api, listing={}))
        self.assertEqual([c for c in api.calls if "lineups" in c[0]], [])

    def test_the_fixture_list_is_asked_for_once_per_league(self):
        api, listing = Api(dict(home=squad(HOME), away=squad(AWAY))), {}
        for _ in range(3):
            second.confirmed_elevens("epl", KICK, "Arsenal FC", "Everton FC", get=api, listing=listing)
        self.assertEqual(sum(c[0].startswith("/leagues/") for c in api.calls), 1)

    def test_without_a_key_nothing_is_asked(self):
        from unittest.mock import patch
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(second.confirmed_elevens("epl", KICK, "Arsenal FC", "Everton FC", listing={}))


if __name__ == "__main__":
    unittest.main()
