"""Desk tournament evidence is bound to feed IDs or one unique UK-day match."""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desk_tournament_labels as labels
import pinnradar_tennis as scanner

OBSERVED = "2026-06-13T19:00:00Z"
START = "2026-06-13T23:30:00Z"
ROW = {"id":"10","fixture":"stable","tour":"Challenger","league":"ATP Challenger",
       "home":"João Lucas Reis da Silva","away":"Mathys Erhard","start":START}


def evidence(name, start, provider="desk", match_id="1"):
    return dict(name=name, start=start, circuit="ATP", home=ROW["away"], away=ROW["home"],
                source=provider, match_id=match_id)


def result(entries=(), hints=None, catalog=None, rows=None):
    return labels.project(dict(observed=OBSERVED, listings=rows or {"10": ROW}),
                          [dict(observed=OBSERVED, calendarEvidence=list(entries))],
                          hints or {}, catalog=catalog or {})


class EditionEvidence(unittest.TestCase):
    def test_capture_saves_league_id_and_qualified_event_fields(self):
        packet = dict(league_id=931, tournament_id="edition-1", tournament_name="Test Challenger",
                      category={"id": 7, "name":"Challenger"}, competition={"name":"Test Open"})
        self.assertEqual(scanner.event_tournament(packet), {
            "league_id":"931","tournament_id":"edition-1","tournament_name":"Test Challenger",
            "category_id":"7","category_name":"Challenger","competition_name":"Test Open",
            "name":"Test Challenger",
        })
        self.assertEqual(scanner.event_tournament({"league_id":47}), {"league_id":"47"})

    def test_exact_time_beats_a_different_same_day_listing(self):
        e = [evidence("London", START), evidence("Manchester", "2026-06-14T09:00:00Z", match_id="2")]
        self.assertEqual(result(e)["labels"]["10"]["league"], "ATP Challenger London")

    def test_uk_day_spans_utc_midnight_and_shifted_match_is_accepted(self):
        hit = result([evidence("London", "2026-06-14T08:00:00Z")])["labels"]["10"]
        self.assertEqual(hit["start"], START)
        self.assertEqual(hit["league"], "ATP Challenger London")
        self.assertEqual(result([evidence("London", "2026-06-13T22:50:00Z")])["labels"], {})

    def test_two_real_same_day_matches_stay_unresolved_even_at_same_venue(self):
        e = [evidence("London", "2026-06-14T08:00:00Z"),
             evidence("London", "2026-06-14T13:00:00Z", match_id="2")]
        self.assertEqual(result(e)["labels"], {})

    def test_known_league_id_resolves_before_the_calendar(self):
        named = dict(ROW, id="11", fixture="other", league="ATP Challenger London",
                     home="Other player",away="Different player")
        hints = {"10":{"league_id":"96"},"11":{"league_id":"96"}}
        data = result([evidence("Manchester",START)], hints, rows={"10":ROW,"11":named})
        self.assertEqual(data["labels"]["10"]["league"], "ATP Challenger London")
        again = result([evidence("Manchester",START)], {"10":{"league_id":"96"}}, data["league_catalog"])
        self.assertEqual(again["labels"]["10"]["league"], "ATP Challenger London")

    def test_shared_league_id_never_picks_a_winner_from_conflicting_evidence(self):
        named = dict(ROW,id="11",fixture="second",league="ATP Challenger London")
        other = dict(ROW,id="12",fixture="third",league="ATP Challenger Manchester")
        hints={k:{"league_id":"96"} for k in ("10","11","12")}
        data = result([], hints, rows={"10":ROW,"11":named,"12":other})
        self.assertEqual(data["labels"], {})
        self.assertEqual(result([], {"10":{"league_id":"96"}}, data["league_catalog"])["labels"], {})

    def test_sources_agree_on_one_edition_even_if_published_starts_move(self):
        e = [evidence("London", "2026-06-14T08:00:00Z"),
             evidence("London", "2026-06-14T13:00:00Z", provider="public")]
        self.assertEqual(result(e)["labels"]["10"]["city"], "London")

    def test_sources_that_disagree_on_the_edition_do_not_fill_same_day_label(self):
        e = [evidence("La Paz", "2026-06-14T08:00:00Z"),
             evidence("La Paz 2", "2026-06-14T13:00:00Z", provider="public")]
        self.assertEqual(result(e)["labels"], {})


    def test_city_only_entry_is_held_when_public_calendar_lists_two_editions(self):
        e = [evidence("La Paz", "2026-06-14T08:00:00Z"),
             dict(evidence("La Paz", "2026-06-14T13:00:00Z", provider="public"), home="Other A", away="Other B"),
             dict(evidence("La Paz 2", "2026-06-14T15:00:00Z", provider="public"), home="Other C", away="Other D")]
        self.assertEqual(result(e)["labels"], {})

    def test_public_calendar_keeps_full_edition_name_and_turns_away_unrelated_groups(self):
        from datetime import date
        from desk_public_order import parse

        html = """
        <h3 class="matches-table__subtitle"><span class="surface">Hard</span>Nonthaburi 4</h3>
        <table><tr id="matchtoday"><td>07:00</td>
        <td><a href="/confronto/11/12/">Player One<br>Player Two</a></td></tr></table>
        <h3 class="matches-table__subtitle">Unrelated Doha</h3>
        <table><tr id="matchtoday"><td>08:00</td>
        <td><a href="/confronto/23/24/">Player Three<br>Player Four</a></td></tr></table>
        """
        [row] = parse(html, date(2026, 12, 14), {"nonthaburi": "ATP"})
        self.assertEqual(row["name"], "Nonthaburi 4")
        self.assertEqual(row["start"], "2026-12-14T07:00:00+01:00")

    def test_calendar_capture_ignores_a_finished_row_without_a_clock(self):
        from datetime import date
        from desk_schedule import next_singles

        future = dict(id=8, sportId=3, competitionId=71, statusGroup=2,
                      startTime="2026-12-13T18:30:00Z",
                      homeCompetitor=dict(id=29, type=4, name="Player One"),
                      awayCompetitor=dict(id=30, type=4, name="Player Two"))
        malformed = dict(future, id=9, statusGroup=4, startTime=None)
        board = dict(countries=[dict(id=22,name="Challenger")],
                     competitions=[dict(id=71,sportId=3,countryId=22,name="Blumenau")],
                     games=[malformed, future])
        archive = []
        self.assertEqual(len(next_singles(date(2026,12,13), lambda *_args, **_kw: board,
                                          calendar_evidence=archive)), 1)
        self.assertEqual([row["match_id"] for row in archive], ["8"])
