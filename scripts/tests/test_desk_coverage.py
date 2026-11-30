from datetime import date
import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup
from desk_coverage import coverage, move_index
from desk_schedule import atp_page, wta_page, atp_dates


class CoverageTests(unittest.TestCase):
    def test_singles_dates_and_tournament_identity(self):
        soup=BeautifulSoup("""<div class="atp_scores-schedule"><h3 class="title"><a href="/en/tournaments/a/123/overview"></a></h3>
            <div class="schedule" data-matchdate="2026-12-01"><div class="schedule-players">
            <span class="name"><a href="/en/players/player-one/p123/overview">P. One</a></span>
            <span class="name"><a href="/en/players/player-two/p456/overview">P. Two</a></span></div></div>
            <div class="schedule" data-matchdate="2026-12-01"><div class="schedule-players">
            <i class="name"></i><i class="name"></i><i class="name"></i><i class="name"></i></div></div></div>""","html.parser")
        self.assertEqual(atp_page(soup,"123"),{"2026-12-01":[["player one","player two"]]})
        with self.assertRaises(ValueError):atp_page(soup,"124")
        self.assertEqual(atp_dates("30 November - 6 December, 2026"),(date(2026,11,30),date(2026,12,6)))

    def test_wta_published_template_deduplicates_and_excludes_doubles(self):
        soup=BeautifulSoup("""<section class="tournament-oop" data-tournament-id="17">
          <section class="js-oop-day" data-date="2026-12-01"><!-- <div data-match-id="LS014"></div>
          <div data-match-id="QS001"></div><div data-match-id="LD002"></div> -->
          <div data-match-id="LS014"></div></section></section>""","html.parser")
        self.assertEqual(len(wta_page(soup,"17")["2026-12-01"]),2)

    def test_independent_calendar_open_odds_and_unique_matches_by_tour(self):
        date1="2026-12-01"
        def event(tour,name,days):
            return dict(tour=tour,city=name,start="2026-11-30",end="2026-12-05",days=days)
        events={"a":event("ATP","City",{date1:[["player a","player b"],["player c","player d"]]}),
                "b":event("WTA","City",{date1:[["w a","w b"]]}),"c":event("WTA","Other",{})}
        events["a"]["offsets"]={date1:-180}
        row=dict(fixture="1",league="ATP Challenger Other Label - R1",tour="Challenger",home="Player A",
                 away="Player B",start="2026-12-02T00:20:00+00:00")
        latest=dict(observed="2026-11-30T22:07:00+00:00",events={"a":row,"duplicate":row})
        r=coverage(events,set(),latest,{"1":row})
        self.assertEqual(r["ATP"]["days"][date1],[dict(name="City",scheduled=2,odds=1,drops=1,retained=False)])
        self.assertEqual([(x["scheduled"],x["odds"],x["drops"]) for x in r["WTA"]["days"][date1]],[(1,0,0),(None,0,0)])

    def test_reference_backfill_multiple_lines_one_match_and_reschedule(self):
        stamp="2026-12-01T00:07:00+00:00"
        old=dict(start="2026-12-01T09:00:00+00:00",league="WTA 125k City",tour="WTA 125",home="A",away="B")
        previous={"observed":"2026-11-30T23:52:00+00:00","moved":{"old":old}}
        latest={"observed":stamp,"listings":{"old":{"fixture":"old","start":"2026-12-02T09:00:00+00:00"}}}
        m=dict(fixture="new",start=old["start"],league=old["league"],tour=old["tour"],player="A",opponent="B")
        class Store:
            def get(self,path):return {"observed":stamp,"moves":[m,m]}
        from pinnradar_tennis import utc
        with patch("desk_coverage.batch_names",side_effect=[[],[(utc(stamp),"batch")]]):
            self.assertEqual(set(move_index(Store(),previous,latest)),{"new"})
