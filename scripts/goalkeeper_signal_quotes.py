"""Save comparison prices as of GK signal registration, separately from bets."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from football_grosvenor import team_key
from goalkeeper_alert_prices import GENERIC_KEEPERS, keeper_name
from goalkeeper_price_selection import number, stamp
from goalkeeper_quote_integrity import display_quote, recorded_quote_issue, verified_quote
from goalkeeper_saves_live import person_match_score

BOOKS = {book.casefold(): book for book in ("Grosvenor", "Bet365", "Ladbrokes", "Paddy Power", "Kambi")}
SAVES = Path(__file__).resolve().parent.parent / "data" / "goalkeeper-saves"
MODELS = {
    "v1": ("gk-saves-v1-shadow-signals.csv", "signal_id", "created_at", "kickoff_at"),
    "fable": ("gk-saves-fable-shadow.csv", "pick_id", "published_at_utc", "kickoff_utc"),
}
TEAM_SCOPES = {"team_goalkeeper_home": "home", "team_goalkeeper_away": "away"}
COMPARISON_HISTORY = "gk-saves-comparison-history.csv"


def comparison_quote(row, bookmaker="Paddy Power"):
    venue = row.get("venue")
    scope = f"team_goalkeeper_{venue}" if venue in {"home", "away"} else "named_player"
    return {
        **row, "bookmaker": bookmaker, "odds_decimal": row.get("odds"),
        "player": row.get("goalkeeper") or f"{venue} goalkeeper",
        "source": f"odds_api_io:{scope}:keeper_comparison",
    }


def _read_csv(path):
    if path.exists():
        with path.open(newline="", encoding="utf-8-sig") as handle:
            yield from csv.DictReader(handle)


def _paddy_status_rows(status):
    first = status.get("first_paddy_keeper_observation")
    for row in [*(status.get("paddy_keeper_comparison") or []), *([first] if first else [])]:
        yield comparison_quote(row)


def price_history(directory, primary=None, historical_statuses=()):
    yield from _read_csv(primary or directory / "gk-saves-odds-history.csv")
    yield from _read_csv(directory / "bet365-unconfirmed-history.csv")
    yield from _read_csv(directory / COMPARISON_HISTORY)
    for path in [directory / "gk-saves-capture-status.json", *historical_statuses]:
        if path.exists():
            yield from _paddy_status_rows(json.loads(path.read_text(encoding="utf-8")))


def _same_keeper(signal, row):
    name = str(signal.get("goalkeeper") or "").strip()
    if name.casefold() in GENERIC_KEEPERS:
        return False
    scope = next((scope for scope in TEAM_SCOPES if f":{scope}:" in str(row.get("source") or "")), None)
    if scope:
        return (signal.get("venue") == TEAM_SCOPES[scope]
                and signal.get("lineup_status") in {"confirmed_starter", "predicted_starter"})
    player = row.get("player")
    return bool(keeper_name(name) == keeper_name(player) or person_match_score(name, player))


def _verification(book, row, cutoff):
    if book != "Bet365":
        return "verified"
    raw = row.get("quote_verification")
    try:
        proof = json.loads(raw) if isinstance(raw, str) and raw else raw
    except ValueError:
        return None
    if isinstance(proof, dict):
        for field in ("read_at", "verified_at", "board_polled_at", "live_polled_at"):
            if field in proof and (not (observed := stamp(proof[field])) or observed >= cutoff):
                return None
    if verified_quote(row):
        return "verified"
    if display_quote(row) or not recorded_quote_issue(row):
        return "unconfirmed"
    return None


def _quotes_for(signal, cutoff, kickoff, rows):
    line = number(signal.get("line"))
    side = str(signal.get("side") or "").casefold()
    if not cutoff or not kickoff or line is None or line < 0 or side not in {"over", "under"}:
        return []
    selected = defaultdict(list)
    for row in rows:
        captured = stamp(row.get("captured_at"))
        book = BOOKS.get(str(row.get("bookmaker") or "").strip().casefold())
        odds = number(row.get("odds_decimal"))
        checked = stamp(row.get("checked_at")) if row.get("checked_at") else captured
        if (not book or odds is None or odds <= 1 or not captured or not checked
                or not captured <= checked < min(cutoff, kickoff)
                or stamp(row.get("kickoff_at")) != kickoff
                or number(row.get("line")) != line
                or str(row.get("side") or "").casefold() != side
                or any(signal.get(k) and row.get(k) and team_key(signal[k]) != team_key(row[k])
                       for k in ("home_team", "away_team"))
                or not _same_keeper(signal, row)):
            continue
        if verification := _verification(book, row, min(cutoff, kickoff)):
            selected[book].append((captured, odds, verification))
    quotes = []
    for book in BOOKS.values():
        if book not in selected:
            continue
        captured, odds, verification = max(selected[book])
        latest = [(price, label) for at, price, label in selected[book] if at == captured]
        if any(price != odds for price, _ in latest):
            continue
        quotes.append({
            "bookmaker": book, "odds_decimal": odds,
            "captured_at": captured.isoformat().replace("+00:00", "Z"),
            "verification": verification,
        })
    return quotes


def quote_path(directory, model):
    return directory / f"gk-saves-{model}-pre-signal-quotes.json"


def record_quotes(path, model, signals, rows, *, backfilled=False):
    _, id_field, timestamp_field, kickoff_field = MODELS[model]
    payload = (json.loads(path.read_text(encoding="utf-8")) if path.exists()
               else {"version": 1, "model": model, "signals": {}})
    if payload["version"] != 1 or payload["model"] != model:
        raise ValueError("Unexpected GK comparison quote file")
    entries = payload["signals"]
    missing = {row[id_field]: row for row in signals if row.get(id_field) and row[id_field] not in entries}
    if not missing:
        return entries
    events = {str(row.get("event_id") or "") for row in missing.values()} - {""}
    by_event = defaultdict(list)
    for row in rows:
        event = str(row.get("event_id") or "")
        if event in events:
            by_event[event].append(row)
    for signal_id, signal in missing.items():
        event = str(signal.get("event_id") or "")
        entries[signal_id] = {
            "signal_at": signal.get(timestamp_field) or "",
            "backfilled": backfilled,
            "quotes": _quotes_for(signal, stamp(signal.get(timestamp_field)),
                                  stamp(signal.get(kickoff_field)), by_event[event]),
        }
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            json.dump(payload, temp, ensure_ascii=False, indent=2, sort_keys=True)
            temp.write("\n")
            temp.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)
    return entries


def track_quotes(directory, model, ledger, fresh, history=None):
    path = quote_path(directory, model)
    if fresh:
        record_quotes(path, model, fresh, price_history(directory, history))
    return record_quotes(path, model, ledger, price_history(directory, history), backfilled=True)


def main():
    parser = argparse.ArgumentParser(description="Backfill GK signals from saved pre-signal prices")
    parser.add_argument("--directory", type=Path, default=SAVES)
    parser.add_argument("--historical-status", action="append", type=Path, default=[])
    args = parser.parse_args()
    for model, (filename, *_fields) in MODELS.items():
        directory = args.directory
        entries = record_quotes(quote_path(directory, model), model, _read_csv(directory / filename),
                                price_history(directory, historical_statuses=args.historical_status),
                                backfilled=True)
        print(f"{model}: {len(entries)} signals, {sum(bool(row['quotes']) for row in entries.values())} with quotes")


if __name__ == "__main__":
    main()
