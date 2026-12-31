import unittest

from football_public_export import hosted_club_snapshot


class TestHostedSnapshot(unittest.TestCase):
    def test_a_confirmed_name_stays_when_the_same_club_also_has_an_older_unconfirmed_copy(self):
        """31 Dec 2026: "Elche CF" was confirmed and also on an old probable list, so it was dropped and bets stayed open."""
        league = {"name": "La Liga", "country": "spain", "status": "confirmed"}
        club = {"current_league": "IML-0001", "country": "spain", "status": "confirmed"}
        copy = lambda text, status: {"text": text, "status": status}
        doc = {"as_of": "2026-12-31", "leagues": {"IML-0001": league}, "clubs": {
            "IMC-00055": dict(club, name="Elche", spellings=[copy("Elche CF", "confirmed"), copy("elche cf", "probable"),
                                                             copy("Elche old", "probable"), copy("Elche odd", "confirmed"), copy("Elche odd", "review")]),
            "IMC-00052": dict(club, name="Sevilla", spellings=[copy("Shared", "confirmed")]),
            "IMC-00053": dict(club, name="Betis", spellings=[copy("Shared", "probable")])}}
        self.assertEqual(hosted_club_snapshot(doc)["clubs"], {"la-liga": {
            "elche": "IMC-00055", "elchecf": "IMC-00055", "sevilla": "IMC-00052", "betis": "IMC-00053"}})

    def test_limits_names_to_unique_confirmed_membership_and_canonical_ids(self):
        league = {"name": "Premier League", "country": "england", "status": "confirmed"}
        club = {"current_league": "IML-0001", "country": "england", "status": "confirmed"}
        spellings = [{"text": "Only confirmed", "status": "confirmed"},
                     {"text": "Only probable", "status": "probable"},
                     {"text": "Blocked alias", "status": "confirmed"}]
        doc = {"as_of": "2026-12-10", "leagues": {"IML-0001": league}, "clubs": {
            "IMC-00001": dict(club, name="Club One", spellings=spellings),
            "IMC-00002": dict(club, name="Club Two", spellings=[
                {"text": "Blocked alias", "status": "review"}]),
            "IMC-00003": dict(club, name="Ambiguous", status="probable"),
            "IMC-00004": dict(club, name="Outside scope", current_league=None),
            "IMC-00005": dict(club, name="Club One", current_league=None, country="france"),
        }}
        self.assertEqual(hosted_club_snapshot(doc), {"version": 1, "as_of": "2026-12-10",
            "clubs": {"epl": {"clubone": "IMC-00001", "onlyconfirmed": "IMC-00001", "clubtwo": "IMC-00002"}}})
