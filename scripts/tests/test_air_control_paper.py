"""Air Control paper record: right player, right odds, written before kick-off, never rewritten. No network."""
import copy
import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import air_control as ac
import air_control_paper as paper

KO = datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)
NOW = KO - timedelta(hours=20)
NAMES = [f"First{chr(97 + i)} Last{chr(97 + i)}" for i in range(22)]


def exact(status="expected", now=NOW, **player):
    man = dict(id=1, n=NAMES[1], club="Home", p=0.15, minutes=85.0, **{})
    man.update(player)
    return dict(at=ac.stamp(now), matches=[dict(id=9, league="premier-league", kickoff=ac.stamp(KO), status=status, home="Home", away="Away", names=NAMES, players=[man])])


def read(at, odds=9.0, kickoff=KO, names=NAMES):
    return dict(kickoff=kickoff, read=at, odds={paper.words(n): odds for n in names})


def finished(on, start=1):
    row = [1, 0, 90, start, 0, 2, on, 3, 1, None]
    return [dict(id=9, d="2026-12-26", p=[row])]


class Names(unittest.TestCase):
    def test_accents_short_names_and_initials_find_the_player(self):
        odds = {paper.words("Rúben Dias"): 8.0, paper.words("E. Haaland"): 5.0, paper.words("Martin Ødegaard"): 30.0}
        self.assertEqual(paper.price("Ruben Dias", odds), 8.0)
        self.assertEqual(paper.price("Rúben Santos Gato Alves Dias", odds), 8.0)
        self.assertEqual(paper.price("Erling Haaland", odds), 5.0)
        self.assertEqual(paper.price("Martin Odegaard", odds), 30.0)

    def test_two_candidates_mean_no_odds(self):
        self.assertIsNone(paper.price("J. Silva", {paper.words("Joao Silva"): 8.0, paper.words("Jose Silva"): 12.0}))
        self.assertIsNone(paper.price("Nobody Here", {paper.words("Joao Silva"): 8.0}))


class Quotes(unittest.TestCase):
    def save(self, folder, **change):
        doc = dict(kickoff_utc=KO.isoformat(), read_at=NOW.isoformat(), groups={"177727": dict(name=paper.MARKET, stale=False), "45": dict(name="Goalscorers", stale=False)},
                   fields=["group_id", "side", "line", "team", "handicap", "label", "odds", "price_ts", "sel_id", "suspended"],
                   quotes=[["177727", "1+", "A One", "", None, None, 9.0, "", "1", False], ["177727", "2+", "A One", "", None, None, 60.0, "", "2", False],
                           ["45", "1+", "B Two", "", None, None, 3.0, "", "3", False], ["177727", "1+", "C Three", "", None, None, 11.0, "", "4", True],
                           ["177727", "1+", "D Four", "", None, None, 7.0, "", "5", False], ["177727", "1+", "D Four", "", None, None, 9.0, "", "6", False]])
        doc.update(change)
        (folder / "2026-12-25").mkdir(exist_ok=True)
        (folder / "2026-12-25" / "a.json.gz").write_bytes(gzip.compress(json.dumps(doc).encode()))

    def test_only_open_one_plus_odds_of_this_market_and_no_doubled_name(self):
        with tempfile.TemporaryDirectory() as name:
            self.save(Path(name))
            self.assertEqual(paper.read_quotes(name)[0]["odds"], {("a", "one"): 9.0})

    def test_stale_markets_in_play_reads_and_broken_files_are_left_out(self):
        for change in (dict(groups={"177727": dict(name=paper.MARKET, stale=True)}), dict(read_at=(KO + timedelta(minutes=1)).isoformat()), dict(quotes="broken")):
            with tempfile.TemporaryDirectory() as name:
                self.save(Path(name), **change)
                self.assertEqual(paper.read_quotes(name), [])

    def test_a_match_needs_the_kick_off_and_eight_names(self):
        match = exact()["matches"][0]
        self.assertEqual(len(paper.match_quotes(match, [read(NOW)])), 1)
        self.assertEqual(paper.match_quotes(match, [read(NOW, names=NAMES[:7])]), [])
        self.assertEqual(paper.match_quotes(match, [read(NOW, kickoff=KO + timedelta(hours=3))]), [])


class Record(unittest.TestCase):
    def take(self, records, status="expected", now=NOW, quotes=None, **player):
        return paper.capture(records, exact(status, now, **player), quotes if quotes is not None else [read(now - timedelta(hours=1))], now)

    def test_the_first_forecast_is_never_rewritten(self):
        records = {}
        self.take(records)
        kept = copy.deepcopy(records)
        self.take(records, now=NOW + timedelta(hours=2), quotes=[read(NOW + timedelta(hours=1), odds=15.0)], p=0.3)
        self.assertEqual(records, kept)
        self.assertEqual([(r["odds"], r["bet"]) for r in records.values()], [(9.0, True)])

    def test_the_late_record_needs_the_confirmed_eleven_and_new_odds(self):
        records, late = {}, KO - timedelta(minutes=50)
        self.take(records, "expected", late, [read(late)])
        self.assertEqual({r["arm"] for r in records.values()}, {"first"})
        self.take(records, "confirmed", late, [read(late - timedelta(hours=4))])
        self.assertEqual({r["arm"] for r in records.values()}, {"first"})
        self.take(records, "confirmed", late, [read(late - timedelta(minutes=5))])
        self.assertEqual({r["arm"] for r in records.values()}, {"first", "late"})

    def test_no_record_from_a_last_eleven_old_odds_or_too_close_to_kick_off(self):
        records = {}
        self.take(records, "last")
        self.take(records, quotes=[read(NOW - timedelta(hours=14))])
        self.take(records, now=KO - timedelta(minutes=4))
        self.take(records, quotes=[read(NOW + timedelta(minutes=1))])
        self.assertEqual(records, {})

    def test_old_chances_are_refused(self):
        with self.assertRaises(ValueError):
            paper.capture({}, exact(now=NOW - timedelta(hours=1)), [read(NOW)], NOW)

    def test_the_bet_rule(self):
        self.assertTrue(paper.is_bet(0.11, 10.0, 60))
        for p, odds, minutes in ((0.07, 20.0, 90), (0.10, 10.9, 90), (0.11, 10.0, 59), (0.10, 21.0, 90), (0.9, 1.4, 90)):
            self.assertFalse(paper.is_bet(p, odds, minutes))

    def test_every_priced_starter_is_kept_even_without_a_bet(self):
        records = {}
        self.take(records, p=0.02)
        self.assertEqual([r["bet"] for r in records.values()], [False])


class Results(unittest.TestCase):
    def one(self):
        records = {}
        paper.capture(records, exact(), [read(NOW)], NOW)
        return records

    def test_win_loss_and_void(self):
        after = KO + timedelta(hours=3)
        for matches, result, roi in ((finished(1), "win", 800.0), (finished(0), "loss", -100.0), (finished(1, start=0), "void", None), ([dict(finished(1)[0], p=[])], "void", None)):
            records = self.one()
            paper.settle(records, matches, after)
            self.assertEqual(next(iter(records.values()))["result"], result)
            self.assertEqual(paper.summary(records, "first", after)["roi"], roi)

    def test_nothing_is_settled_early_or_on_missing_counts(self):
        for matches, now in ((finished(1), KO + timedelta(hours=1)), (finished(None), KO + timedelta(hours=3)), ([], KO + timedelta(days=5))):
            records = self.one()
            paper.settle(records, matches, now)
            self.assertNotIn("result", next(iter(records.values())))
        self.assertEqual(paper.summary(records, "first", KO + timedelta(days=5))["overdue"], 1)

    def test_a_result_that_changes_is_held_for_review(self):
        records = self.one()
        paper.settle(records, finished(1), KO + timedelta(hours=3))
        paper.settle(records, finished(0), KO + timedelta(days=1))
        row = next(iter(records.values()))
        self.assertEqual((row["result"], row["was"]), ("review", "win"))
        self.assertEqual(paper.summary(records, "first", KO + timedelta(days=1))["settled"], 0)

    def test_the_report_lists_bets_only_and_counts_all_forecasts(self):
        records = self.one()
        paper.capture(records, exact(id=2, n=NAMES[2], p=0.02), [read(NOW)], NOW)
        out = paper.report(records, NOW, ac.stamp(NOW))
        self.assertEqual((out["bets_total"], out["arms"]["first"]["forecasts"], out["arms"]["late"]["forecasts"]), (1, 2, 0))
        json.dumps(out, allow_nan=False)

    def test_another_versions_record_is_refused(self):
        held = type("Held", (), {"get": lambda self, _: ac.pack(dict(version="old", records={}))})()
        with self.assertRaises(ValueError):
            paper.load(held)


if __name__ == "__main__":
    unittest.main()
