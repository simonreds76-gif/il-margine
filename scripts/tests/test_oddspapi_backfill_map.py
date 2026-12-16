import unittest
from datetime import datetime, timedelta, timezone

import oddspapi_backfill_map as M
from oddspapi_backfill_map import when

T0 = datetime(2026, 9, 5, 14, 0, tzinfo=timezone.utc)


def season(teams_p, teams_o, rounds=8):
    """Provider fixtures and our matches for the same round-robin, kick-offs one per slot per week."""
    odds, ours = [], []
    n = len(teams_p)
    for r in range(rounds):
        for i in range(n // 2):
            a, b = (i + r) % n, (n - 1 - i + r) % n
            if a == b:
                continue
            ko = T0 + timedelta(days=7 * r, hours=2 * i)
            odds.append({"fixtureId": f"f{r}{i}", "group": "premier-league", "tournamentId": "17", "startTime": ko.isoformat(),
                         "participant1Id": teams_p[a], "participant2Id": teams_p[b]})
            ours.append({"id": f"m{r}{i}", "league": "epl", "kickoff": ko, "home": teams_o[a], "away": teams_o[b]})
    return odds, ours


class Participants(unittest.TestCase):
    def test_teams_are_linked_by_shared_kickoffs_and_sides_only(self):
        odds, ours = season(["1", "2", "3", "4"], ["tA", "tB", "tC", "tD"])
        links = M.link_participants(odds, ours)
        self.assertEqual({p: l["ours"] for p, l in links.items() if l["status"] == "linked"},
                         {"1": "tA", "2": "tB", "3": "tC", "4": "tD"})

    def test_too_few_games_are_held(self):
        odds, ours = season(["1", "2", "3", "4"], ["tA", "tB", "tC", "tD"], rounds=2)
        links = M.link_participants(odds, ours)
        self.assertTrue(all(l["status"] == "held" for l in links.values()))

    def test_simultaneous_kickoffs_do_not_produce_a_guess(self):
        # Two matches every week at the same minute: home sides can never be told apart.
        odds, ours = [], []
        for r in range(8):
            ko = T0 + timedelta(days=7 * r)
            odds += [{"fixtureId": f"a{r}", "group": "premier-league", "tournamentId": "17", "startTime": ko.isoformat(), "participant1Id": "1", "participant2Id": "2"},
                     {"fixtureId": f"b{r}", "group": "premier-league", "tournamentId": "17", "startTime": ko.isoformat(), "participant1Id": "3", "participant2Id": "4"}]
            ours += [{"id": f"x{r}", "league": "epl", "kickoff": ko, "home": "tA", "away": "tB"},
                     {"id": f"y{r}", "league": "epl", "kickoff": ko, "home": "tC", "away": "tD"}]
        links = M.link_participants(odds, ours)
        self.assertTrue(all(l["status"] == "held" for l in links.values()))


class Fixtures(unittest.TestCase):
    def test_fixture_needs_both_teams_and_one_match_in_the_window(self):
        odds, ours = season(["1", "2", "3", "4"], ["tA", "tB", "tC", "tD"])
        links = M.link_participants(odds, ours)
        clubs = {"tA": "IMC-1", "tB": "IMC-2", "tC": "IMC-3", "tD": "IMC-4"}
        rows = M.link_fixtures(odds, ours, links, clubs)
        self.assertTrue(all(r["status"] == "linked" for r in rows))
        self.assertTrue(all(r["home_imc"] and r["away_imc"] for r in rows))
        cup = dict(odds[0], fixtureId="cup", group="champions-league", tournamentId="7",
                   startTime=(when(odds[0]["startTime"]) + timedelta(days=3, hours=6)).isoformat())
        one = M.link_fixtures([cup], ours, links, clubs)[0]
        self.assertEqual(one["status"], "teams linked, no match in our data")
        stranger = dict(odds[0], fixtureId="s", participant2Id="999")
        self.assertEqual(M.link_fixtures([stranger], ours, links, clubs)[0]["status"], "held: team not linked")

    def test_reversed_sides_are_not_accepted(self):
        odds, ours = season(["1", "2", "3", "4"], ["tA", "tB", "tC", "tD"])
        links = M.link_participants(odds, ours)
        flipped = dict(odds[0], participant1Id=odds[0]["participant2Id"], participant2Id=odds[0]["participant1Id"])
        self.assertNotEqual(M.link_fixtures([flipped], ours, links, {})[0]["status"], "linked")


if __name__ == "__main__":
    unittest.main()
