import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import book_freshness as f


class Reads(unittest.TestCase):
    def test_48h_discovery_and_boundaries_no_league(self):
        start=f.datetime.fromisoformat("2026-12-12T15:00:00Z")
        def get(path, p):
            self.assertEqual(p, dict(date_from="2026-12-12",date_to="2026-12-14",status="upcoming",limit=200))
            return 200,{"results":[dict(id=n+1,event_date=(start+f.timedelta(hours=h)).isoformat(),status="upcoming")
                                    for n,h in enumerate([0,1,48,49])]}
        self.assertEqual(f.window(get,start),[2,3])

    def test_pages_keep_filters_and_ignore_foreign_urls(self):
        calls = []
        def get(path, params):
            calls.append((path, dict(params)))
            if len(calls) == 1:
                return 200, {"results": [1], "next": "https://invalid/other?page=2&event_id=888"}
            return 200, {"results": [2], "next": None}
        self.assertEqual(f.read(get, "/odds/", {"event_id": 1}), [1, 2])
        self.assertEqual(calls[1], ("/odds/", {"event_id": 1, "page": "2"}))

    def test_repeated_continuation_rejected(self):
        with self.assertRaises(f.Incomplete):
            f.read(lambda *_: (200, {"results": [1], "next": "?offset=100"}), "/odds/", {})

    def test_pick_one_per_league_then_fill_by_time(self):
        games = [(1, 3, 11), (2, 3, 22), (3, 4, 33), (4, 6, 44), (5, 4, 55), (6, 5, 66)]
        self.assertEqual(f.pick(games)[:5], [11, 33, 44, 66, 22])


class Changes(unittest.TestCase):
    def test_exact_price_diff_and_overlap_including_old_updates(self):
        def row(side, price, stamp, line=None):
            return dict(event_id=7, bookmaker_slug="sisal", market="1x2", outcome=side,
                        decimal_odds=price, updated_at="2026-12-12T"+stamp+"Z", line=line)
        one = [row("A",2,"13:15:00"),row("D",3,"14:55:00"),row("H",4,"14:55:00"),row("X",5,"14:55:00")]
        two = [row("A",2.5,"13:15:00"),row("D",3,"15:05:00"),row("H",4.1,"15:11:00"),row("X",5,"15:05:00",1)]
        diff = two[1:]
        end = f.datetime.fromisoformat("2026-12-12T15:15:00Z")
        stats = f.compare(one,two,diff,[],end)["sisal"]
        self.assertEqual([stats[k] for k in ("both","changed","reported","hit","miss","new","gone")],[3,2,3,1,1,1,1])
        self.assertEqual(stats["old_miss"],1)
        self.assertEqual(stats["ages"],[3,0,0,1,0,0])
        self.assertEqual(stats["age_median"],10)
        self.assertEqual(stats["current_hit"],0)

    def test_different_books_and_handicap_lines_are_separate(self):
        base = dict(event_id=3, market="asian_handicap",outcome="H",decimal_odds="2.0",
                    bookmaker_slug="pinnacle",line="0.5",updated_at="2026-12-12T15:00:00Z")
        data = [base,dict(base, line=0.5),dict(base,line=-0.5),dict(base,bookmaker_slug="sisal")]
        self.assertEqual(len(f.index(data)),3)
