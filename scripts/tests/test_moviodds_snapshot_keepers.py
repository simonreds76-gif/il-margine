"""Bet365 keeper ladders from the scorer collector's saved per-match reads (11 Dec 2026).

The GK job reads them at the same time as Grosvenor, with no extra MoviOdds request,
so the first GK alert can show Bet365. Shown only, never counted.
"""
import gzip
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import moviodds_snapshot_keepers as S
import goalkeeper_quote_integrity as integrity

NOW = datetime(2026, 12, 11, 17, 54, tzinfo=timezone.utc)
FIELDS = ["group_id", "side", "line", "team", "handicap", "label", "odds", "price_ts", "sel_id", "suspended"]


def ladder(player, prices, start=1):
    return [["177703", f"{start+i}+", player, None, str(start+i-.5), None, p, "2026-12-11T10:00:00Z", f"{player[:3]}{i}", False]
            for i, p in enumerate(prices)]


def snapshot(quotes, read_at="2026-12-11T15:25:47Z", polled="2026-12-11T15:23:44Z", league="serie-a",
             home="Lecce", away="Sassuolo", kickoff="2026-12-12T17:00:00+00:00", fixture="204738699"):
    return dict(schemaVersion=1, bookmaker="Bet365", source="moviodds", read_at=read_at, fixture_id=fixture, league=league,
                match_date=kickoff[:10], kickoff_utc=kickoff, home_team=home, away_team=away,
                groups={"177703": {"name": "Goalkeeper Saves", "polled_at": polled, "stale": False}}, fields=FIELDS, quotes=quotes)


def target(**extra):
    return {"id": "72036999", "home": "US Lecce", "away": "Sassuolo Calcio", "date": "2026-12-12T17:00:00Z",
            "league": {"slug": "italy-serie-a"}, **extra}


class Snapshots(unittest.TestCase):
    def folder(self, *snaps):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for i, snap in enumerate(snaps):
            path = Path(tmp.name) / snap["read_at"][:10] / f"{snap['league']}-{snap['fixture_id']}-{i:06d}.json.gz"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(gzip.compress(json.dumps(snap).encode()))
        return Path(tmp.name)

    def test_saved_ladder_reaches_the_gk_payload_as_display_only(self):
        quotes = ladder("Wladimiro Falcone", [1.08, 1.30, 1.73, 2.63, 4.50]) + ladder("Arijanet Muric", [1.05, 1.25, 1.62])
        payload, health = S.add_to_payload([{"id": "72036999", "bookmakers": {"Grosvenor": []}}], [target()],
                                           self.folder(snapshot(quotes)), NOW)
        market = payload[0]["bookmakers"]["Bet365"][0]
        self.assertEqual((market["name"], market["source"], market["captured_at"]), ("Player Saves", S.SOURCE, "2026-12-11T15:23:44Z"))
        falcone = {p["hdp"]: p for p in market["odds"] if p["label"] == "Wladimiro Falcone"}
        self.assertEqual(falcone[2.5]["over"], 1.73)
        row = {"bookmaker": "Bet365", "event_id": "72036999", "player": "Wladimiro Falcone", "side": "over", "line": "2.5",
               "odds_decimal": "1.7300", "captured_at": market["captured_at"], "quote_verification": falcone[2.5]["quote_verification"]}
        self.assertTrue(integrity.display_quote(row))
        self.assertFalse(integrity.verified_quote(row))
        self.assertEqual(integrity.current_quote_issue(row), integrity.REASON)
        self.assertEqual(health["events_with_saved_ladder"], 1)

    def test_latest_read_wins_and_old_or_started_reads_are_ignored(self):
        old = snapshot(ladder("Wladimiro Falcone", [1.1, 1.4]), read_at="2026-12-11T03:26:00Z", polled="2026-12-11T03:25:00Z")
        new = snapshot(ladder("Wladimiro Falcone", [1.1, 1.5]), read_at="2026-12-11T15:25:47Z")
        payload, _ = S.add_to_payload([{"id": "72036999", "bookmakers": {}}], [target()], self.folder(old, new), NOW)
        prices = {p["hdp"]: p["over"] for p in payload[0]["bookmakers"]["Bet365"][0]["odds"]}
        self.assertEqual(prices[1.5], 1.5)
        stale = snapshot(ladder("Wladimiro Falcone", [1.1, 1.5]), read_at="2026-12-11T04:00:00Z", polled="2026-12-11T03:59:00Z")
        payload, health = S.add_to_payload([{"id": "72036999", "bookmakers": {}}], [target()], self.folder(stale), NOW)
        self.assertNotIn("Bet365", payload[0]["bookmakers"])
        self.assertEqual(health["events_with_saved_ladder"], 0)

    def test_fixture_must_match_teams_kickoff_and_league(self):
        snap = snapshot(ladder("Wladimiro Falcone", [1.1, 1.5]))
        for t in (target(home="Sassuolo Calcio", away="US Lecce"), target(date="2026-12-12T17:30:00Z"),
                  target(league={"slug": "spain-la-liga"})):
            with self.subTest(target=t):
                payload, _ = S.add_to_payload([{"id": "72036999", "bookmakers": {}}], [t], self.folder(snap), NOW)
                self.assertNotIn("Bet365", payload[0]["bookmakers"])

    def test_shifted_or_broken_ladders_are_dropped(self):
        shifted = ladder("Wladimiro Falcone", [1.1, 1.73, 1.73])
        broken = ladder("Arijanet Muric", [1.05, 1.25])
        broken[1][4] = "3.5"
        payload, health = S.add_to_payload([{"id": "72036999", "bookmakers": {}}], [target()],
                                           self.folder(snapshot(shifted + broken)), NOW)
        self.assertNotIn("Bet365", payload[0]["bookmakers"])
        self.assertEqual(health["ladders_dropped"], 2)

    def test_a_live_read_this_run_is_kept(self):
        live = {"name": "Player Saves", "source": "moviodds_bet365", "odds": [{"label": "X", "hdp": 2.5, "over": 2.0}]}
        payload, _ = S.add_to_payload([{"id": "72036999", "bookmakers": {"Bet365": [live]}}], [target()],
                                      self.folder(snapshot(ladder("Wladimiro Falcone", [1.1, 1.5]))), NOW)
        self.assertEqual(payload[0]["bookmakers"]["Bet365"], [live])


if __name__ == "__main__":
    unittest.main()
