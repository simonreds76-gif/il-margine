"""No network. The weekly GK Saves v1 message: its sums, its warning and when it goes out."""
import csv
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gk_saves_weekly as weekly

MONDAY = datetime(2026, 12, 28, 11, 31, tzinfo=timezone.utc)
FIELDS = ("signal_id", "kickoff_at", "status", "model_probability", "stake_units", "pnl_units", "integrity_status")


def bet(number, days_ago, status="won", chance=0.5, stake=0.5, pnl=0.5, flag=""):
    at = datetime(2026, 12, 28, tzinfo=timezone.utc) - timedelta(days=days_ago) + timedelta(hours=1)
    return dict(zip(FIELDS, (str(number), at.strftime("%Y-%m-%dT%H:%M:%SZ"), status, str(chance), str(stake), str(pnl), flag)))


class Sums(unittest.TestCase):
    def test_settled_bets_only_inside_the_window(self):
        rows = [bet(1, 2), bet(2, 27, "lost", 0.6, pnl=-0.5), bet(3, 28, pnl=0.25), bet(4, 29),
                bet(5, 3, "void", pnl=0), bet(6, 1, "pending", pnl=""), bet(7, 0)]
        got = weekly.window(rows, MONDAY, 28)
        self.assertEqual((got["bets"], got["won"], got["void"], got["pending"]), (3, 2, 1, 1))
        self.assertAlmostEqual(got["expected"], 1.6)
        self.assertAlmostEqual(got["pnl"], 0.25)
        self.assertAlmostEqual(got["roi"], 0.25 / 1.5)

    def test_repeated_and_quarantined_bets_are_left_out(self):
        rows = [bet(1, 2), bet(1, 2), bet(2, 2, flag="quote_quarantined")]
        self.assertEqual(weekly.window(rows, MONDAY, 28)["bets"], 1)


class Message(unittest.TestCase):
    def test_plain_lines_with_both_windows(self):
        text = weekly.message([bet(i, 5 + i, "won" if i % 2 else "lost", pnl=0.6 if i % 2 else -0.5) for i in range(40)], MONDAY)
        self.assertIn("to Sun 27 Dec", text)
        self.assertIn("4 weeks:", text)
        self.assertIn("12 weeks: 40 bets, 20 won, model expected 20.0, +2.00u, ROI +10.0%", text)
        self.assertIn("Too few bets", text)

    def test_warns_only_when_it_wins_clearly_less_than_it_should(self):
        def rows(won):
            return [bet(i, 3 + i % 70, "won" if i < won else "lost", 0.55, pnl=0.4 if i < won else -0.5) for i in range(100)]
        self.assertIn("WARNING", weekly.message(rows(40), MONDAY))
        self.assertNotIn("WARNING", weekly.message(rows(50), MONDAY))
        self.assertIn("No sign of drift", weekly.message(rows(50), MONDAY))

    def test_says_so_when_no_bets_have_come_in(self):
        self.assertIn("No new bet since 14 Dec", weekly.message([bet(1, 14)], MONDAY))
        self.assertIn("No bets", weekly.message([], MONDAY))


class Run(unittest.TestCase):
    def ledger(self, rows):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "ledger.csv"
        with path.open("w", newline="") as stream:
            out = csv.DictWriter(stream, FIELDS)
            out.writeheader()
            out.writerows(rows)
        return path

    def test_mondays_only_and_a_failed_send_is_an_error(self):
        sent, path = [], self.ledger([bet(1, 2)])
        keep = lambda text: sent.append(text) or True
        self.assertEqual(weekly.run(path, keep, MONDAY + timedelta(days=1)), 0)
        self.assertEqual(sent, [])
        self.assertEqual(weekly.run(path, keep, MONDAY), 0)
        self.assertEqual(len(sent), 1)
        self.assertEqual(weekly.run(path, keep, MONDAY + timedelta(days=1), force=True), 0)
        self.assertEqual(len(sent), 2)
        self.assertEqual(weekly.run(path, lambda text: False, MONDAY), 1)

    def test_a_ledger_with_other_columns_stops_the_job(self):
        path = self.ledger([])
        path.write_text("a,b\n1,2\n")
        with self.assertRaises(ValueError):
            weekly.run(path, lambda text: True, MONDAY)


if __name__ == "__main__":
    unittest.main()
