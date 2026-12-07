import gzip, json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import goalscorer_v3_price_test as T


def row(pid, name, p, y, fixture="m1", league="epl", date="2026-03-07"):
    return dict(league=league, fixture=fixture, date=date, pid=pid, name=name, p=p, y=y)


def event(labels, date="2026-03-07T15:00:00Z", updated="2026-03-07T14:50:00Z", name="Anytime Goalscorer"):
    return {"id": 1, "date": date, "home": "A", "away": "B", "asked": ["Paddy Power"],
            "books": {"Paddy Power": [{"name": name, "updatedAt": updated, "odds": [{"label": l, "hdp": 0.5, "over": str(o)} for l, o in labels]},
                                      {"name": "Player Shots", "updatedAt": updated, "odds": [{"label": "Nikola Milenkovic", "hdp": 1.5, "over": "2.0"}]}]}}


ROWS = [row("p1", "Nikola Milenković", 0.10, 0), row("p2", "Bruno Fernandes", 0.35, 1), row("p3", "Morgan Rogers", 0.25, 0),
        row("p4", "Chris Wood", 0.30, 1), row("p5", "Elliot Anderson", 0.12, 0), row("p6", "Callum Hudson-Odoi", 0.2, 0)]


class Join(unittest.TestCase):
    def labels(self):
        return [("Nikola Milenkovic", 9.5), ("Bruno Fernandes", 2.88), ("Morgan Rogers", 3.8), ("Chris Wood", 2.6), ("Elliot Anderson", 8.0),
                ("Hudson-Odoi", 5.5), ("Someone On The Bench", 6.0)]

    def test_prices_meet_the_right_players_whatever_the_accents(self):
        joined, counts = T.join({"epl": [event(self.labels())]}, ROWS)
        self.assertEqual({r["pid"]: price for r, price in joined}, {"p1": 9.5, "p2": 2.88, "p3": 3.8, "p4": 2.6, "p5": 8.0, "p6": 5.5})
        self.assertEqual(counts["epl"]["labels_unmatched"], 1)
        self.assertEqual(counts["epl"]["fixtures_joined"], 1)

    def test_a_price_updated_after_kick_off_is_left_out(self):
        joined, counts = T.join({"epl": [event(self.labels(), updated="2026-03-07T15:20:00Z")]}, ROWS)
        self.assertEqual(joined, [])
        self.assertEqual(counts["epl"]["markets_after_kick_off"], 1)

    def test_a_fixture_is_not_guessed_from_one_shared_name(self):
        other = [row("q1", "Bruno Fernandes", 0.3, 0, fixture="m2")]
        joined, counts = T.join({"epl": [event([("Bruno Fernandes", 2.9)])]}, other)
        self.assertEqual(joined, [])
        self.assertEqual(counts["epl"]["events_unmatched"], 1)

    def test_only_the_anytime_scorer_market_is_read(self):
        joined, _ = T.join({"epl": [event(self.labels(), name="First Goalscorer")]}, ROWS)
        self.assertEqual(joined, [])

    def test_saved_month_files_are_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "epl" / "2026-03.json.gz"; path.parent.mkdir()
            with gzip.open(path, "wt") as h:
                json.dump({"events": {"1": event(self.labels())}, "listed": True}, h)
            self.assertEqual(len(T.read_events(Path(folder))["epl"]), 1)


class Money(unittest.TestCase):
    def test_live_public_rule(self):
        # As the live function is written, 0.08 is enough anywhere from 1.60 to 5.00.
        self.assertTrue(T.would_bet(3.0, 0.37)); self.assertFalse(T.would_bet(3.0, 0.355))
        self.assertTrue(T.would_bet(4.5, 0.24)); self.assertFalse(T.would_bet(1.5, 0.9))        # 0.08 up to 5.00; floor 1.60
        self.assertTrue(T.would_bet(6.0, 0.19)); self.assertFalse(T.would_bet(6.0, 0.18)); self.assertFalse(T.would_bet(8.0, 0.5))

    def test_profit_is_flat_one_unit(self):
        book = T.book([(row("a", "", 0.4, 1), 3.0), (row("b", "", 0.4, 0), 3.0), (row("c", "", 0.4, 1, fixture="m2"), 2.5)])
        self.assertEqual((book["bets"], book["wins"], book["profit"], book["fixtures"]), (3, 2, 2.5, 2))
        self.assertAlmostEqual(book["roi"], 2.5 / 3, places=4)
        self.assertLessEqual(book["roi_low"], book["roi"]); self.assertGreaterEqual(book["roi_high"], book["roi"])

    def test_margin_is_removed_to_the_models_total(self):
        pairs = [(row("a", "", 0.30, 0), 2.5), (row("b", "", 0.10, 0), 6.0), (row("c", "", 0.05, 0), 11.0)]
        power, probs = T.implied(pairs)
        self.assertGreater(power, 1.0)
        self.assertAlmostEqual(sum(probs), 0.45, places=4)

    def test_buckets_cover_every_row_once(self):
        pairs = [(row(str(i), "", p, i % 2), o) for i, (p, o) in enumerate([(0.1, 5.0), (0.3, 3.0), (0.3, 4.0), (0.3, 5.0), (0.02, 9.0)])]
        self.assertEqual(sum(b["rows"] for b in T.buckets(pairs).values()), 5)


if __name__ == "__main__":
    unittest.main()
