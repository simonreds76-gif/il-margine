import csv
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from goalkeeper_signal_quotes import comparison_quote, record_quotes, track_quotes
from paddy_keeper_prices import capture_comparison_prices
from goalkeeper_price_selection import stamp


KICKOFF = "2026-12-13T11:30:00Z"
SIGNAL_AT = "2026-12-12T11:54:15Z"
BASE = dict(event_id="71945478", kickoff_at=KICKOFF, home_team="Lazio",
            away_team="Roma", line="3.5", side="over")
V1 = dict(BASE, signal_id="svilar", created_at=SIGNAL_AT, goalkeeper="Mile Švilar",
          venue="away", lineup_status="predicted_starter", odds_decimal="2.35")
FABLE = dict(BASE, pick_id="fable", published_at_utc=SIGNAL_AT,
             price_captured_at_utc="2026-12-12T11:24:00Z", kickoff_utc=KICKOFF,
             goalkeeper="Mile Svilar", venue="away", lineup_status="predicted_starter",
             contract_scope="team_goalkeeper_away", book_price_at_publication="2.35")


def quote(bookmaker, captured, odds, **kwargs):
    return dict(BASE, bookmaker=bookmaker, captured_at=captured, odds_decimal=odds,
                player="Mile Svilar", **kwargs)


def with_changes(row, **kwargs):
    return {**row, **kwargs}


class SignalQuoteTest(unittest.TestCase):
    def test_same_contract_strict_cutoff_both_models_and_retry(self):
        good = quote("Grosvenor", "2026-12-12T11:53:59Z", 2.35)
        held = quote("Bet365", "2026-12-12T11:24:26Z", 2.625, quote_verification={
            "version": "moviodds_snapshot_v1", "site": "com", "fixture_id": "204738695",
            "event_id": BASE["event_id"], "player": "Mile Svilar", "line": 3.5,
            "odds_decimal": 2.625, "polled_at": "2026-12-12T11:24:26Z",
            "read_at": "2026-12-12T11:26:18Z",
        })
        rows = [
            good, held, with_changes(good, captured_at="2026-12-12T11:45:00Z", odds_decimal=3),
            with_changes(good, captured_at=SIGNAL_AT, odds_decimal=4),
            with_changes(good, captured_at="2026-12-12T11:54:16Z", odds_decimal=5),
            with_changes(good, bookmaker="Ladbrokes", player="Ivan Provedel"),
            with_changes(good, bookmaker="Ladbrokes", line="2.5"),
            with_changes(good, bookmaker="Ladbrokes", side="under"),
            with_changes(good, bookmaker="Ladbrokes", event_id="other"),
            with_changes(good, bookmaker="Ladbrokes", kickoff_at="2026-12-14T11:30:00Z"),
            with_changes(held, captured_at="2026-12-12T11:48:00Z", odds_decimal=9),
            with_changes(held, quote_verification=dict(held["quote_verification"], read_at=SIGNAL_AT)),
            with_changes(good, bookmaker="Kambi", player="Home goalkeeper",
                         source="odds_api_io:team_goalkeeper_home:held"),
            with_changes(good, bookmaker="Kambi", player="Away goalkeeper",
                         source="odds_api_io:team_goalkeeper_away:held"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quotes.json"
            v1 = record_quotes(path, "v1", [V1], rows, backfilled=True)["svilar"]
            fable = record_quotes(path.with_name("fable.json"), "fable", [FABLE], rows)["fable"]
            self.assertEqual(v1["quotes"], fable["quotes"])
            self.assertTrue(v1["backfilled"])
            self.assertFalse(fable["backfilled"])
            self.assertEqual(v1["signal_at"], SIGNAL_AT)
            self.assertEqual(
                {q["bookmaker"]: (q["odds_decimal"], q["verification"]) for q in v1["quotes"]},
                {"Bet365": (2.625, "unconfirmed"), "Grosvenor": (2.35, "verified"),
                 "Kambi": (2.35, "verified")},
            )
            unchanged = path.read_bytes()
            self.assertEqual(record_quotes(path, "v1", [V1], [])[V1["signal_id"]], v1)
            self.assertEqual(path.read_bytes(), unchanged)
            self.assertEqual(V1["odds_decimal"], "2.35")
            self.assertEqual(FABLE["book_price_at_publication"], "2.35")

    def test_unbound_team_offer_and_post_signal_observation(self):
        raw = dict(BASE, goalkeeper="", venue="away", odds=2.6,
                   captured_at="2026-12-12T11:50:00Z", checked_at=SIGNAL_AT)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "quotes.json"
            late = comparison_quote(raw)
            early = comparison_quote(with_changes(raw, checked_at="2026-12-12T11:53:00Z"))
            unbound = with_changes(V1, signal_id="unbound", lineup_status="team_contract_name_unconfirmed")
            entry = record_quotes(path, "v1", [V1, unbound], [early, late], backfilled=True)
            self.assertEqual([q["bookmaker"] for q in entry["svilar"]["quotes"]], ["Paddy Power"])
            self.assertEqual(entry["unbound"]["quotes"], [])
            self.assertEqual(record_quotes(path.with_name("fable.json"), "fable", [FABLE], [late])["fable"]["quotes"], [])

    def test_prospective_collection_preserves_both_books_and_labels_recovered_signals(self):
        checked = "2026-12-12T11:53:00Z"
        market = dict(name="Goalkeeper To Make 4 Or More Saves",
                      updatedAt=checked, odds=[dict(away="2.64")])
        event = dict(id=BASE["event_id"], date=KICKOFF, home="Lazio", away="Roma",
                     bookmakers={"Paddy Power": [market], "Ladbrokes": [market]})
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            quotes = [comparison_quote(q, book) for book in ("Paddy Power", "Ladbrokes")
                      for q in capture_comparison_prices([event], stamp(checked), book)]
            history = folder / "comparison.csv"
            with history.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(quotes[0]))
                writer.writeheader()
                writer.writerows(quotes)
            old = with_changes(V1, signal_id="old")
            entries = track_quotes(folder, "v1", [old, V1], [V1], history)
            self.assertFalse(entries["svilar"]["backfilled"])
            self.assertTrue(entries["old"]["backfilled"])
            self.assertEqual([q["bookmaker"] for q in entries["svilar"]["quotes"]], ["Ladbrokes", "Paddy Power"])

    def test_conflicting_same_time_prices_are_omitted(self):
        a = quote("Ladbrokes", "2026-12-12T11:53:59Z", 2.35)
        with tempfile.TemporaryDirectory() as directory:
            row = record_quotes(Path(directory) / "quotes.json", "v1", [V1],
                                [a, with_changes(a, odds_decimal=3.2)])["svilar"]
            self.assertEqual(row["quotes"], [])
