import csv
import gzip
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import tennis_women_prices_copy as copy

ROOT = Path(__file__).resolve().parents[2]


def event(tour="WTA", ident="1", home="Zed B", away="Abe A", prices=(1.5, 2.6), start="2026-12-02T12:00:00+00:00",
          contracts=None, limit=None):
    row = dict(id=ident, fixture="f" + ident, league=tour + " Town", tour=tour, home=home, away=away,
               home_price=prices[0], away_price=prices[1], start=start, event_updated_at="u")
    if contracts is not None:
        row["contracts"] = contracts
    if limit is not None:
        row["reported_market_max"] = limit
    return row


def snap(clock, *events, held=()):
    return {"observed": f"2026-12-01T{clock}:14+00:00", "events": {e["id"]: e for e in events},
            "held_fixtures": list(held)}


class FakeResponse:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeStore:
    def __init__(self, files):
        self.files, self.reads, self.lists = files, [], []

    def request(self, verb, path, json=None, **_):
        self.lists.append(json["prefix"])
        prefix = json["prefix"]
        return FakeResponse([{"name": k[len(prefix):]} for k in self.files if k.startswith(prefix)])

    @staticmethod
    def require(_):
        pass

    def get(self, path, **_):
        self.reads.append(path)
        return self.files[path]


def slot(clock):
    return f"snapshots/2026/12/01/{clock}.json"


NOW = datetime(2026, 12, 2, 0, 50, tzinfo=timezone.utc)


class Rows(unittest.TestCase):
    def test_only_womens_tours_are_kept(self):
        rows = copy.price_rows([snap("10:00", event("ATP", "1"), event("Challenger", "2"), event("WTA", "3"),
                                     event("WTA 125", "4"))])
        self.assertEqual({r["tour"] for r in rows}, {"WTA", "WTA 125"})

    def test_players_are_in_one_fixed_order_and_prices_follow(self):
        row = copy.price_rows([snap("10:00", event())])[0]
        self.assertEqual((row["player_1"], row["player_2"], row["price_1"], row["price_2"]), ("Abe A", "Zed B", 2.6, 1.5))
        self.assertEqual((row["market"], row["line"]), ("match_odds", ""))

    def test_game_lines_are_saved_with_player_one_handicap(self):
        lines = {"spreads:-3.5": {"market": "spreads", "line": -3.5, "labels": ["Abe A -3.5 games", "Zed B +3.5 games"],
                                  "prices": [1.9, 1.95], "reported_market_max": {"amount": 300, "currency": "USD"}},
                 "totals:21.5": {"market": "totals", "line": 21.5, "labels": ["Over", "Under"], "prices": [1.8, 2.05]}}
        rows = {r["market"]: r for r in copy.price_rows([snap("10:00", event(contracts=lines))])}
        spread, total = rows["games_handicap"], rows["total_games"]
        self.assertEqual((spread["line"], spread["price_1"], spread["price_2"]), (-3.5, 1.9, 1.95))
        self.assertEqual((spread["max_stake"], spread["currency"]), (300, "USD"))
        self.assertEqual((total["line"], total["price_1"], total["price_2"], total["max_stake"]), (21.5, 1.8, 2.05, ""))

    def test_an_unchanged_price_is_one_row_with_first_and_last_seen(self):
        rows = copy.price_rows([snap(c, event()) for c in ("10:00", "10:15", "10:30")])
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["first_seen_utc"][11:16], rows[0]["last_seen_utc"][11:16], rows[0]["snapshots"]),
                         ("10:00", "10:30", 3))

    def test_a_change_then_a_return_makes_three_rows(self):
        rows = copy.price_rows([snap("10:00", event()), snap("10:15", event(prices=(1.6, 2.4))), snap("10:30", event())])
        self.assertEqual([r["price_1"] for r in rows], [2.6, 2.4, 2.6])

    def test_a_price_that_disappears_is_not_bridged(self):
        rows = copy.price_rows([snap("10:00", event()), snap("10:15"), snap("10:30", event())])
        self.assertEqual([r["snapshots"] for r in rows], [1, 1])

    def test_missing_captures_are_not_bridged(self):
        rows = copy.price_rows([snap("10:00", event()), snap("11:00", event())])
        self.assertEqual(len(rows), 2)

    def test_a_new_start_time_starts_a_new_row(self):
        rows = copy.price_rows([snap("10:00", event()), snap("10:15", event(start="2026-12-02T14:00:00+00:00"))])
        self.assertEqual([r["start_utc"][11:13] for r in rows], ["12", "14"])

    def test_a_held_match_is_marked(self):
        rows = copy.price_rows([snap("10:00", event()), snap("10:15", event(), held=["f1"])])
        self.assertEqual([r["start_in_doubt"] for r in rows], [0, 1])

    def test_snapshots_are_put_in_time_order(self):
        rows = copy.price_rows([snap("10:15", event(prices=(1.6, 2.4))), snap("10:00", event())])
        self.assertEqual([r["price_1"] for r in rows], [2.6, 2.4])


class RealCapture(unittest.TestCase):
    def test_a_capture_built_by_the_tennis_job_is_read_as_is(self):
        import tennis_sharp_feed as feed
        start, league = datetime(2026, 12, 1, 12, tzinfo=timezone.utc), "WTA 125k Town - SF"
        base = dict(sport_id=2, league_name=league, starts=start.isoformat(), event_type="prematch", is_have_odds=True)
        board = {"sport_id": 2, "events": [
            dict(base, event_id=201, home="Player Z", away="Player A",
                 periods={"num_0": {"number": 0, "status": "open", "money_line": {"home": 2.3, "away": 1.65}}}),
            dict(base, event_id=202, home="Player Z (Games)", away="Player A (Games)", parent_id=201,
                 periods={"num_0": {"status": "open", "spreads": {"-2.5": {"hdp": -2.5, "home": 1.87, "away": 1.99}},
                                    "totals": {"21.5": {"points": 21.5, "over": 1.91, "under": 1.95}}}})]}
        saved = json.loads(json.dumps(feed.board_rows(board, datetime(2026, 12, 1, 11, tzinfo=timezone.utc))))
        got = {(r["tour"], r["player_1"], r["market"], r["line"], r["price_1"], r["price_2"]) for r in copy.price_rows([saved])}
        self.assertEqual(got, {("WTA 125", "Player A", "match_odds", "", 1.65, 2.3),
                               ("WTA 125", "Player A", "games_handicap", 2.5, 1.99, 1.87),
                               ("WTA 125", "Player A", "total_games", 21.5, 1.91, 1.95)})


class Days(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.first, copy.FIRST_DAY = copy.FIRST_DAY, datetime(2026, 12, 1).date()
        self.addCleanup(setattr, copy, "FIRST_DAY", self.first)

    def test_a_finished_day_is_written_once(self):
        store = FakeStore({slot("1000"): snap("10:00", event()), slot("1015"): snap("10:15", event("ATP", "9"))})
        self.assertEqual(copy.run(store, self.folder, NOW), 0)
        with gzip.open(self.folder / "2026-12-01.csv.gz", "rt", encoding="utf-8", newline="") as f:
            self.assertEqual([r["player_1"] for r in csv.DictReader(f)], ["Abe A"])
        receipt = json.loads((self.folder / "2026-12-01.json").read_text())
        self.assertEqual((receipt["snapshots"], receipt["rows"], receipt["matches"]), (2, 1, {"WTA": 1, "WTA 125": 0}))
        self.assertEqual(len(receipt["captured_utc"]), 2)
        store.reads.clear(), store.lists.clear()
        self.assertEqual(copy.run(store, self.folder, NOW), 0)
        self.assertEqual((store.reads, store.lists), ([], []))

    def test_today_is_left_for_tomorrow(self):
        copy.run(FakeStore({"snapshots/2026/12/02/0000.json": snap("10:00", event())}), self.folder, NOW)
        self.assertFalse((self.folder / "2026-12-02.json").exists())

    def test_a_day_without_women_leaves_a_receipt_only(self):
        copy.run(FakeStore({slot("1000"): snap("10:00", event("ATP"))}), self.folder, NOW)
        self.assertTrue((self.folder / "2026-12-01.json").exists())
        self.assertFalse((self.folder / "2026-12-01.csv.gz").exists())

    def test_a_day_with_no_captures_is_tried_again_next_time(self):
        self.assertEqual(copy.run(FakeStore({}), self.folder, NOW), 0)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_failed_read_saves_nothing_for_that_day_and_keeps_the_others(self):
        store = FakeStore({slot("1000"): None, "snapshots/2026/12/02/1000.json": snap("10:00", event())})
        self.assertEqual(copy.run(store, self.folder, datetime(2026, 12, 3, 1, tzinfo=timezone.utc)), 1)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["2026-12-02.csv.gz", "2026-12-02.json"])

    def test_the_same_day_gives_the_same_bytes(self):
        store = FakeStore({slot("1000"): snap("10:00", event())})
        copy.run(store, self.folder, NOW)
        first = (self.folder / "2026-12-01.csv.gz").read_bytes()
        (self.folder / "2026-12-01.json").unlink()
        copy.run(store, self.folder, NOW)
        self.assertEqual(first, (self.folder / "2026-12-01.csv.gz").read_bytes())


class Workflow(unittest.TestCase):
    text = (ROOT / ".github/workflows/tennis-women-prices-copy.yml").read_text(encoding="utf-8")

    def test_it_follows_the_tennis_clock_and_adds_no_timer(self):
        self.assertIn("workflows: ['Private tennis price moves']", self.text)
        self.assertNotIn("cron:", self.text)
        self.assertIn("github.ref == 'refs/heads/main'", self.text)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", self.text)

    def test_it_only_writes_its_own_private_folder(self):
        self.assertIn("repository: simonreds76-gif/il-margine-match-archive", self.text)
        self.assertIn("git add prices/tennis-sharp-women", self.text)
        self.assertNotIn("contents: write", self.text)

    def test_a_failure_wakes_the_triage(self):
        wake = (ROOT / ".github/workflows/wake-claude-on-failure.yml").read_text(encoding="utf-8")
        self.assertIn('- "Tennis women prices copy"', wake)


if __name__ == "__main__":
    unittest.main()
