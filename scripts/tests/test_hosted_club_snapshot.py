import unittest

from football_public_export import hosted_club_snapshot


class TestHostedSnapshot(unittest.TestCase):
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
