"""The model must price penalties from the same orders the site publishes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import penalty_orders as ORDERS

ROOT = Path(__file__).resolve().parents[2]


def order(*names):
    return dict(zip(("primary", "secondary", "tertiary"), names))


def state(clubs, revision=7):
    return dict(revision=revision, tickets={}, audit=[], clubs=clubs)


def saved(season, *names):
    return dict(order=order(*names), season=season, at="2026-11-09T10:00:00Z", reason="private wording", source="")


class PenaltyOrderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / "data/goalscorer").mkdir(parents=True)
        for league in ORDERS.LEAGUES:
            clubs = {"Newcastle United": order("Yoane Wissa", "Matias Fernandez-Pardo", "William Osula"),
                     "Leeds": order("Dominic Calvert-Lewin", "Lukas Nmecha", "Harry Wilson")} if league == "epl" else {}
            self.file(league).write_text(json.dumps({"_meta": {"season": {"label": "2026/27"}}, **clubs}), "utf-8")
        ORDERS.forget()

    def tearDown(self):
        ORDERS.forget()
        self.folder.cleanup()

    def file(self, league):
        return self.root / "data/goalscorer" / f"{league}-penalty-takers.json"

    def load(self, reply):
        ORDERS.forget()
        with patch.object(ORDERS.ADMIN, "load_reviews", side_effect=reply if isinstance(reply, Exception) else [reply]):
            return ORDERS.load_orders(self.root)

    def test_an_order_saved_in_the_admin_replaces_the_old_file(self):
        found = self.load(state({"epl|newcastleunited": saved("2026/27", "Harvey Barnes", "Yoane Wissa", "Matias Fernandez-Pardo")}))
        self.assertEqual(ORDERS.club_order(found["epl"], "Newcastle United")["primary"], "Harvey Barnes")
        self.assertEqual(ORDERS.club_order(found["epl"], "Leeds United")["primary"], "Dominic Calvert-Lewin")

    def test_an_order_from_another_season_is_ignored(self):
        found = self.load(state({"epl|newcastleunited": saved("2025/26", "Alexander Isak", "", "")}))
        self.assertEqual(ORDERS.club_order(found["epl"], "Newcastle United")["primary"], "Yoane Wissa")

    def test_the_last_read_orders_are_used_when_the_admin_cannot_be_reached(self):
        self.load(state({"epl|newcastleunited": saved("2026/27", "Harvey Barnes", "Yoane Wissa", "")}))
        found = self.load(RuntimeError("away"))
        self.assertEqual(ORDERS.club_order(found["epl"], "Newcastle United")["primary"], "Harvey Barnes")

    def test_with_no_admin_and_nothing_saved_the_file_still_works(self):
        found = self.load(RuntimeError("away"))
        self.assertEqual(ORDERS.club_order(found["epl"], "Newcastle United")["primary"], "Yoane Wissa")
        self.assertFalse((self.root / ORDERS.SAVED_FILE).exists())

    def test_the_saved_copy_holds_only_what_the_site_shows_and_the_old_files_are_untouched(self):
        before = self.file("epl").read_bytes()
        self.load(state({"epl|newcastleunited": saved("2026/27", "Harvey Barnes", "Yoane Wissa", "")}))
        text = (self.root / ORDERS.SAVED_FILE).read_text("utf-8")
        self.assertNotIn("private wording", text)
        self.assertIn("Harvey Barnes", text)
        self.assertEqual(self.file("epl").read_bytes(), before)

    def test_every_club_is_found_under_the_names_the_line_ups_and_prices_use(self):
        found = {league: ORDERS.file_orders(ROOT, league) for league in ORDERS.LEAGUES}
        for league, names in {
            "epl": ["Leeds United", "Brighton & Hove Albion", "Tottenham Hotspur", "AFC Bournemouth", "Sunderland AFC"],
            "serie-a": ["Inter Milano", "Lazio Rome", "Juventus Turin", "SSC Napoli", "Parma Calcio"],
            "la-liga": ["Athletic Bilbao", "RC Celta de Vigo", "Real Betis Seville", "Deportivo Alaves"],
            "bundesliga": ["1. FC Cologne", "RB Leipzig", "Borussia Monchengladbach", "FSV Mainz", "SV 07 Elversberg"],
            "ligue-1": ["Paris Saint-Germain", "Olympique Lyon", "Stade Rennais FC", "Strasbourg Alsace", "OGC Nice"],
        }.items():
            for name in names:
                self.assertTrue(ORDERS.club_order(found[league], name), f"{league}: {name}")

    def test_the_model_and_the_board_both_read_these_orders(self):
        for script in ("goalscorer_v3_board.py", "fair_odds_board.py"):
            text = (ROOT / "scripts" / script).read_text("utf-8")
            self.assertIn("load_orders(", text, script)
            self.assertNotIn("-penalty-takers.json", text, script)


if __name__ == "__main__":
    unittest.main()
