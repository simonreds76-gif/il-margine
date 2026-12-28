"""No network. The Understat check: what counts as back, the gap it counts, and each message once."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import understat_back as back

DOWN = "<!DOCTYPE html><title>Understat.com</title><p>We will come back soon</p>"


def feed(*matches):
    return json.dumps({"dates": [{"isResult": done, "datetime": day + " 15:00:00", "xG": {"h": xg, "a": "0.5"}}
                                 for day, done, xg in matches]})


def row(day, xg="", league="epl", home="A", away="B", season="2026-2027"):
    return dict(date=day, league=league, season=season, home_team=home, away_team=away, home_xg=xg, away_xg=xg)


class Latest(unittest.TestCase):
    def test_the_holding_page_is_not_data_even_with_a_200(self):
        self.assertIsNone(back.latest_match(DOWN))

    def test_other_shapes_are_not_data(self):
        for text in ("", "[]", "{}", '{"dates": []}', '{"dates": null}', '{"dates": [null]}'):
            self.assertIsNone(back.latest_match(text), text)

    def test_last_finished_match_with_xg_counts(self):
        text = feed(("2026-12-20", True, "1.2"), ("2026-12-27", True, None), ("2026-12-30", False, "0"))
        self.assertEqual(back.latest_match(text), date(2026, 12, 20))


class Gap(unittest.TestCase):
    def test_only_matches_after_the_stop_are_counted(self):
        rows = [row("2026-10-10"), row("2026-10-30"), row("2026-12-20", "1.1"), row("2025-12-20", season="2025-2026")]
        total, missing = back.gap(rows)
        self.assertEqual((total, [m["date"] for m in missing]), (2, ["2026-10-30"]))


class Decide(unittest.TestCase):
    NEW = date(2026, 12, 28)

    def test_silent_while_down_or_without_new_matches(self):
        rows = [row("2026-12-20")]
        self.assertEqual(back.decide(None, rows, set()), (None, None))
        self.assertEqual(back.decide(date(2026, 10, 29), rows, set()), (None, None))

    def test_back_is_told_once_and_promises_no_switch(self):
        rows = [row("2026-12-20")] * 3
        stage, text = back.decide(self.NEW, rows, set())
        self.assertEqual(stage, "back")
        self.assertIn("28 Dec", text)
        self.assertIn("3 matches", text)
        self.assertIn("Nothing switches by itself", text)
        self.assertEqual(back.decide(self.NEW, rows, {"back"}), (None, None))

    def test_refill_is_told_once_with_what_is_still_missing(self):
        rows = [row("2026-12-20", "1.0")] * 19 + [row("2026-12-21", home="Rennes", away="Paris SG")]
        stage, text = back.decide(self.NEW, rows, {"back"})
        self.assertEqual(stage, "filled")
        self.assertIn("19 of 20", text)
        self.assertIn("Rennes v Paris SG", text)
        self.assertEqual(back.decide(self.NEW, rows, {"back", "filled"}), (None, None))

    def test_a_half_done_refill_is_not_called_done(self):
        rows = [row("2026-12-20", "1.0")] * 8 + [row("2026-12-21")] * 2
        self.assertEqual(back.decide(self.NEW, rows, {"back"}), (None, None))

    def test_no_saved_matches_is_never_a_finished_refill(self):
        self.assertEqual(back.decide(self.NEW, [], {"back"}), (None, None))


class Run(unittest.TestCase):
    def go(self, sent):
        with tempfile.TemporaryDirectory() as temp:
            saved, told = Path(temp) / "all.csv", Path(temp) / "told"
            saved.write_text("date,league,season,home_team,away_team,home_xg,away_xg\n2026-12-20,epl,2026-2027,A,B,,\n")
            with mock.patch("builtins.print"):
                code = back.run(saved, told, lambda: feed(("2026-12-27", True, "1")), lambda text: sent)
            return code, sorted(p.name for p in told.glob("*")) if told.exists() else []

    def test_marked_as_told_only_when_telegram_took_it(self):
        self.assertEqual(self.go(True), (0, ["back"]))
        self.assertEqual(self.go(False), (1, []))

    def test_wrong_columns_stop_it(self):
        with tempfile.TemporaryDirectory() as temp:
            saved = Path(temp) / "all.csv"
            saved.write_text("date,league\n")
            with self.assertRaises(ValueError):
                back.run(saved, Path(temp) / "told", lambda: feed(("2026-12-27", True, "1")), lambda text: True)


class Workflow(unittest.TestCase):
    def setUp(self):
        folder = Path(__file__).resolve().parents[2] / ".github" / "workflows"
        self.text = (folder / "understat-back.yml").read_text(encoding="utf-8")

    def test_reads_only_and_adds_no_schedule(self):
        self.assertIn("contents: read", self.text)
        for word in ("contents: write", "schedule:", "git push"):
            self.assertNotIn(word, self.text)

    def test_retired_feed_is_blocked_first(self):
        steps = self.text.split("    steps:\n", 1)[1]
        self.assertTrue(steps.startswith("      - name: Block retired football feed on this runner"))


if __name__ == "__main__":
    unittest.main()
