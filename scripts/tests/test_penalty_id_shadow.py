"""Shadow of the weekly penalty review on club and player IDs: compares the saved review with the saved PitchAPI
matches by identity-map IDs instead of names, and only reports. Cases from 14 Dec 2026."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from penalty_id_shadow import compare, review_items

LEAGUE_IDS = {"epl": "IML-0001", "la-liga": "IML-0003", "bundesliga": "IML-0005"}


class FakeMap:
    """lookup(query) like identity_map.IdentityMap.lookup, mode live."""
    clubs = {"Hull City": "IMC-1", "Hull": "IMC-1", "Tottenham Hotspur": "IMC-2", "Tottenham": "IMC-2",
             "Espanyol": "IMC-3", "Celta Vigo": "IMC-4", "1. FC Union Berlin": "IMC-5", "Hamburg SV": "IMC-6",
             "Hamburger SV": "IMC-6"}
    club_ids = {"t_hull": "IMC-1", "t_spurs": "IMC-2", "t_esp": "IMC-3", "t_celta": "IMC-4", "t_union": "IMC-5",
                "t_hsv": "IMC-6"}
    people = {("Oliver McBurnie", "IMC-1"): "IMP-5465", ("Oli McBurnie", "IMC-1"): "IMP-5465",
              ("Javier Puado", "IMC-3"): "IMP-77", ("Javi Puado", "IMC-3"): "IMP-77",
              ("Fábio Vieira", "IMC-6"): "IMP-88", ("Fabio Vieira", "IMC-6"): "IMP-88",
              ("Roberto Fernández", "IMC-3"): "IMP-1200", ("Marcos Fernández", "IMC-3"): "IMP-18989"}
    player_ids = {"p_mcb": "IMP-5465", "p_puado": "IMP-77", "p_vieira": "IMP-88", "p_rob": "IMP-1200"}

    def lookup(self, q):
        if q["kind"] == "clubs":
            key = self.clubs.get(q.get("name")) if q.get("name") else self.club_ids.get(q.get("source_id"))
        elif q.get("source_id"):
            key = self.player_ids.get(q["source_id"])
        else:
            key = self.people.get((q["name"], q["club"]))
        return {"id": key, "status": "confirmed", "mode": "live"} if key else None


def review_row(league, home, away, team, taker, minute, added, result, day="2026-12-14"):
    item = dict(match=f"{home} vs {away}", team=team, taker=taker, event_date=day, minute=minute,
                on_pitch_proof={"added_time": added}, finished=True, penalty_kind="in_match", event_result=result)
    return league, dict(date=day, actual_taker=taker, penalties_attempted=1, event_evidence=[item])


def match(home, away, hid, aid, players, shots, kickoff="2026-12-14T20:00:00Z"):
    return dict(id="m", status="finished", time_utc=kickoff, home=dict(id=hid, name=home, score=1),
                away=dict(id=aid, name=away, score=1), players=[dict(id=i, name=n, team=t) for i, n, t in players],
                shots=[dict(p=p, team=t, sit="Penalty", ev=ev, min=m, add=a, own=False) for p, t, ev, m, a in shots])


class Shadow(unittest.TestCase):
    def run_shadow(self, rows, matches):
        items = [i for league, row in rows for i in review_items(league, row)]
        return compare(items, {"epl": [], "la-liga": [], "bundesliga": [], **matches}, FakeMap().lookup, LEAGUE_IDS)

    def test_short_first_names_agree_on_ids(self):
        rows = [review_row("epl", "Hull City", "Tottenham Hotspur", "Hull City", "Oliver McBurnie", 21, 0, "scored"),
                review_row("la-liga", "Espanyol", "Celta Vigo", "Espanyol", "Javier Puado", 90, 7, "missed")]
        matches = {"epl": [match("Hull", "Tottenham", "t_hull", "t_spurs", [("p_mcb", "Oli McBurnie", "t_hull")],
                                 [("p_mcb", "t_hull", "Goal", 21, None)])],
                   "la-liga": [match("Espanyol", "Celta Vigo", "t_esp", "t_celta", [("p_puado", "Javi Puado", "t_esp")],
                                     [("p_puado", "t_esp", "Miss", 90, 7)])]}
        report = self.run_shadow(rows, matches)
        self.assertEqual(report["counts"], {"ids_agree_names_differ": 2})
        self.assertEqual({r["taker_id"] for r in report["rows"]}, {"IMP-5465", "IMP-77"})

    def test_club_spelling_resolves_to_one_club(self):
        rows = [review_row("bundesliga", "1. FC Union Berlin", "Hamburg SV", "Hamburg SV", "Fabio Vieira", 17, 0,
                           "scored", day="2026-12-05")]
        matches = {"bundesliga": [match("1. FC Union Berlin", "Hamburger SV", "t_union", "t_hsv",
                                        [("p_vieira", "Fábio Vieira", "t_hsv")], [("p_vieira", "t_hsv", "Goal", 17, None)],
                                        kickoff="2026-12-05T14:30:00Z")]}
        self.assertEqual(self.run_shadow(rows, matches)["counts"], {"ids_agree": 1})   # Hamburg SV = Hamburger SV

    def test_a_different_player_is_a_changed_taker(self):
        rows = [review_row("la-liga", "Espanyol", "Celta Vigo", "Espanyol", "Marcos Fernández", 90, 7, "missed")]
        matches = {"la-liga": [match("Espanyol", "Celta Vigo", "t_esp", "t_celta", [("p_rob", "Roberto Fernández", "t_esp")],
                                     [("p_rob", "t_esp", "Miss", 90, 7)])]}
        report = self.run_shadow(rows, matches)
        self.assertEqual(report["counts"], {"changed_taker": 1})
        self.assertEqual((report["rows"][0]["review_id"], report["rows"][0]["pitchapi_id"]), ("IMP-18989", "IMP-1200"))

    def test_review_on_the_wrong_side_is_a_wrong_club(self):
        rows = [review_row("epl", "Hull City", "Tottenham Hotspur", "Tottenham Hotspur", "Oliver McBurnie", 21, 0, "scored")]
        matches = {"epl": [match("Hull", "Tottenham", "t_hull", "t_spurs", [("p_mcb", "Oli McBurnie", "t_hull")],
                                 [("p_mcb", "t_hull", "Goal", 21, None)])]}
        self.assertEqual(self.run_shadow(rows, matches)["counts"], {"wrong_club": 1})

    def test_unknown_names_and_missing_matches_are_reported_not_raised(self):
        rows = [review_row("epl", "Hull City", "Tottenham Hotspur", "Hull City", "Nobody Known", 21, 0, "scored"),
                review_row("epl", "Nowhere FC", "Tottenham Hotspur", "Nowhere FC", "Someone", 30, 0, "scored")]
        matches = {"epl": [match("Hull", "Tottenham", "t_hull", "t_spurs", [("p_x", "Nobody Known", "t_hull")],
                                 [("p_x", "t_hull", "Goal", 21, None)])]}
        report = self.run_shadow(rows, matches)
        self.assertEqual(report["counts"], {"unresolved": 1, "unresolved_fixture": 1})
        reasons = sorted(r["reason"] for r in report["rows"])
        self.assertEqual(reasons, ["club not in map: Nowhere FC", "review taker not in map; PitchAPI player not in map"])

    def test_a_penalty_only_pitchapi_has_is_reported(self):
        matches = {"epl": [match("Hull", "Tottenham", "t_hull", "t_spurs", [("p_mcb", "Oli McBurnie", "t_hull")],
                                 [("p_mcb", "t_hull", "Goal", 21, None)])]}
        report = self.run_shadow([], matches)
        self.assertEqual(report["counts"], {"only_in_pitchapi": 1})


if __name__ == "__main__":
    unittest.main()


class Ledger(unittest.TestCase):
    def test_capture_ledger_penalties_become_review_items(self):
        from penalty_id_shadow import ledger_items
        fixture = {"league": "la-liga", "date": "2026-12-14", "state": "verified",
                   "match": {"home": {"name": "Espanyol"}, "away": {"name": "Celta Vigo"}},
                   "observed_penalties": [["home", "javier puado", 90, 7, "missed"]]}
        item, = ledger_items({"1": fixture, "2": dict(fixture, state="excluded")})
        self.assertEqual((item["team"], item["taker"], item["minute"], item["added"], item["result"]),
                         ("Espanyol", "javier puado", 90, 7, "missed"))


class OlderFixtures(unittest.TestCase):
    """Fixtures verified before 13 Dec keep only a penalty count, not the penalties themselves."""

    def run_counts(self, count):
        matches = {"epl": [match("Hull", "Tottenham", "t_hull", "t_spurs", [("p_mcb", "Oli McBurnie", "t_hull")],
                                 [("p_mcb", "t_hull", "Goal", 21, None)])]}
        counts = [dict(league="epl", date="2026-12-14", home="Hull City", away="Tottenham Hotspur", count=count)]
        return compare([], {"la-liga": [], "bundesliga": [], **matches}, FakeMap().lookup, LEAGUE_IDS, counts)

    def test_same_count_is_reported_as_count_only_agreement(self):
        self.assertEqual(self.run_counts(1)["counts"], {"count_only_agree": 1})

    def test_a_different_count_is_flagged(self):
        report = self.run_counts(0)
        self.assertEqual(report["counts"], {"count_only_differs": 1})
        self.assertIn("ledger counted 0, PitchAPI has 1", report["rows"][0]["reason"])
