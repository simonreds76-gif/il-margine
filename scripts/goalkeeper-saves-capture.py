#!/usr/bin/env python3
"""Capture selected bookmaker save markets with a hard four-request budget."""

from __future__ import annotations

from odds_api_allocation import selected_bookmakers
from football_grosvenor import capture_and_merge

import argparse
import csv
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from aerial_market_capture import retain_headed_markets
from paddy_keeper_prices import capture_comparison_prices
from goalkeeper_signal_quotes import COMPARISON_HISTORY, comparison_quote

from football_count_markets import (
    append_market_inventory,
    build_market_inventory_rows,
    classify_market,
    normalize_market_name,
)
from goalkeeper_saves_live import ROOT, league_key, parse_float


BASE_URL = "https://api.odds-api.io/v3"
DEFAULT_HISTORY = ROOT / "data" / "goalkeeper-saves" / "gk-saves-odds-history.csv"
DEFAULT_STATUS = ROOT / "data" / "goalkeeper-saves" / "gk-saves-capture-status.json"
DEFAULT_MARKET_INVENTORY = ROOT / "data" / "goalkeeper-saves" / "gk-saves-market-inventory.csv"
FIELDS = [
    "captured_at", "match_date", "event_id", "kickoff_at", "capture_mode",
    "bookmaker", "competition", "league", "home_team", "away_team", "player",
    "line", "side", "odds_decimal", "under_odds_decimal", "home_price",
    "draw_price", "away_price", "source", "quote_verification",
]


def load_env() -> None:
    for path in (ROOT / ".env.local", ROOT / "env.local"):
        if not path.exists():
            continue
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def request_json(path: str, params: dict[str, Any]) -> Any:
    response = requests.get(f"{BASE_URL}{path}", params=params, timeout=45)
    response.raise_for_status()
    return response.json()


class DiscoveryFailure(RuntimeError):
    def __init__(self, attempts: int, error: Exception):
        self.attempts = attempts
        self.error_kind = type(error).__name__
        response = getattr(error, "response", None)
        self.status_code = getattr(response, "status_code", None) if response is not None else None
        code = f" {self.status_code}" if isinstance(self.status_code, int) else ""
        # Provider exceptions can contain the API key in their request URL: name the class and status only.
        super().__init__(f"Fixture discovery failed after {attempts} attempt(s): {self.error_kind}{code}")


def fallback_events(previous: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    """Fixtures saved by the last good discovery that have not started, in the discovery shape.

    Used only when discovery fails (e.g. the daily provider allowance is spent), so Grosvenor and Bet365 keeper
    prices are still read for known fixtures. New fixtures appear again with the next good discovery.
    """
    events = []
    for item in (previous or {}).get("selected_events") or []:
        kickoff = str(item.get("kickoff_at") or "")
        try:
            start = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
        except ValueError:
            continue
        if not item.get("id") or start.tzinfo is None or start <= now:
            continue
        events.append({"id": str(item["id"]), "home": item.get("home"), "away": item.get("away"),
                       "date": kickoff, "league": item.get("competition") or ""})
    return events


def discover_events(params: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Retry one transient discovery failure; both attempts count toward four calls."""
    for attempt in (1, 2):
        try:
            result = request_json("/events", params)
            if not isinstance(result, list):
                raise ValueError("Unexpected fixture payload")
            return result, attempt
        except (requests.RequestException, ValueError) as error:
            transient = isinstance(error, (requests.Timeout, requests.ConnectionError)) or (
                isinstance(error, requests.HTTPError)
                and error.response is not None
                and error.response.status_code in (502, 503, 504)
            )
            if attempt == 2 or not transient:
                raise DiscoveryFailure(attempt, error) from None
            time.sleep(2)
    raise AssertionError("unreachable")


def event_league(event: dict[str, Any]) -> str:
    value = event.get("league") or ""
    if isinstance(value, dict):
        return str(value.get("name") or value.get("slug") or "").strip()
    return str(value).strip()


def supported_events(
    events: list[dict[str, Any]],
    *,
    max_events: int,
    kickoff_within_minutes: int,
    now: datetime,
    last_seen: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for event in events:
        # Substring matching admitted U21 Premier League 2 and 2. Bundesliga,
        # exhausting the batch before the five modelled senior leagues.
        competition = re.sub(r"[^a-z0-9]+", "-", event_league(event).casefold()).strip("-")
        if not event.get("id") or competition not in {
            "england-premier-league", "italy-serie-a", "germany-bundesliga",
            "spain-la-liga", "spain-laliga", "spain-la-liga-ea-sports", "france-ligue-1",
        }:
            continue
        kickoff_text = str(event.get("date") or event.get("startTime") or "")
        try:
            kickoff = datetime.fromisoformat(kickoff_text.replace("Z", "+00:00"))
        except ValueError:
            continue
        if kickoff.tzinfo is None or kickoff <= now:
            continue
        if kickoff_within_minutes > 0:
            delta = (kickoff - now).total_seconds() / 60.0
            if delta < -15 or delta > kickoff_within_minutes:
                continue
        candidates.append(event)
    seen = last_seen or {}
    # Near-kickoff fixtures first for CLV; rotate the rest by oldest observation.
    candidates.sort(key=lambda item: (
        0 if datetime.fromisoformat(str(item.get("date") or item.get("startTime")).replace("Z", "+00:00")) <= now + timedelta(minutes=120) else 1,
        seen.get(str(item["id"]), ""), str(item.get("date") or item.get("startTime") or ""),
    ))
    return candidates[: min(30, max(1, max_events))]


def capture_window(mode: str, minutes: int, previous: dict[str, Any], now: datetime) -> tuple[str, int, bool]:
    last_publication = str(previous.get("last_publication_at") or "")
    if not last_publication and previous.get("capture_mode") == "publication":
        last_publication = str(previous.get("generated_at") or "")
    recovery = mode == "close" and last_publication[:10] != now.date().isoformat()
    # Reuse the hourly request allowance if the morning publication was missed.
    return ("publication", 0, True) if recovery else (mode, minutes, False)


def decimal_price(prop: dict[str, Any]) -> float | None:
    for key in ("odds", "value", "price", "decimal"):
        value = parse_float(prop.get(key))
        if value and value > 1.0:
            return value
    return None


THREE_WAY_MARKET_TOKENS = (
    "fulltime result", "full time result", "match result", "match odds", "match winner",
    "1x2", "3way", "three way", "moneyline", "money line", "to win match",
    "90 minutes", "win draw win",
)


def _direct_three_way_prices(container: dict[str, Any]) -> dict[str, float]:
    aliases = {
        "home": ("home", "1"),
        "draw": ("draw", "tie", "x"),
        "away": ("away", "2"),
    }
    prices: dict[str, float] = {}
    for side, keys in aliases.items():
        for key in keys:
            value = container.get(key)
            if isinstance(value, dict):
                price = decimal_price(value)
            else:
                price = parse_float(value)
            if price and price > 1.0:
                prices[side] = price
                break
    return prices


def three_way_prices(event: dict[str, Any], bookmaker_name: str) -> tuple[float | None, float | None, float | None]:
    home = str(event.get("home") or "").casefold()
    away = str(event.get("away") or "").casefold()
    for bookmaker, markets in (event.get("bookmakers") or {}).items():
        if str(bookmaker).casefold() != bookmaker_name.casefold():
            continue
        for market in markets or []:
            name = normalize_market_name(market.get("name"))
            if name != "ml" and not any(token in name for token in THREE_WAY_MARKET_TOKENS):
                continue
            prices = _direct_three_way_prices(market)
            for prop in market.get("odds") or []:
                prices.update(_direct_three_way_prices(prop))
                label = str(prop.get("label") or prop.get("name") or "").strip().casefold()
                price = decimal_price(prop)
                if not price:
                    continue
                if label in {"1", "home", home} or (home and home in label):
                    prices["home"] = price
                elif label in {"x", "draw", "tie"}:
                    prices["draw"] = price
                elif label in {"2", "away", away} or (away and away in label):
                    prices["away"] = price
            if {"home", "draw", "away"}.issubset(prices):
                return prices["home"], prices["draw"], prices["away"]
    return None, None, None


def event_three_way_prices(
    event: dict[str, Any],
    meta: dict[str, Any],
    bookmaker_name: str,
) -> tuple[float | None, float | None, float | None, str]:
    prices = three_way_prices(event, bookmaker_name)
    if all(prices):
        return *prices, "odds_payload"
    prices = three_way_prices(meta, bookmaker_name)
    if all(prices):
        return *prices, "event_metadata"
    # New public source supplies GK ladders only. Reuse the exact fixture's
    # already-captured reference market, without labelling its 1X2 as Bet365.
    markets = (event.get("bookmakers") or {}).get(bookmaker_name, [])
    if markets and all(m.get("source") in {"moviodds_bet365","bet365_display"} for m in markets):
        prices = three_way_prices(event, "Grosvenor")
        if all(prices):
            return *prices, "reference_1x2_grosvenor"
    return None, None, None, "missing"


def extract_rows(
    payload: list[dict[str, Any]],
    event_meta: dict[str, dict[str, Any]],
    *,
    bookmaker_name: str,
    captured_at: str,
    capture_mode: str,
    held: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Price rows the trackers may use. When `held` is given, Bet365 keeper prices
    from MoviOdds' per-match route that are shown but not yet counted go there."""
    from goalkeeper_quote_integrity import display_quote
    rows: list[dict[str, Any]] = []
    for event in payload:
        event_id = str(event.get("id") or "")
        meta = event_meta.get(event_id, {})
        home_team = str(event.get("home") or meta.get("home") or "")
        away_team = str(event.get("away") or meta.get("away") or "")
        kickoff = str(event.get("date") or meta.get("date") or meta.get("startTime") or "")
        competition = event_league(meta) or event_league(event)
        requested = {name.strip().casefold() for name in bookmaker_name.split(",") if name.strip()}
        for bookmaker, markets in (event.get("bookmakers") or {}).items():
            from goalkeeper_quote_integrity import current_quote_issue
            if str(bookmaker).casefold() not in requested:
                continue
            home_price, draw_price, away_price, three_way_source = event_three_way_prices(event, meta, str(bookmaker))
            for market in markets or []:
                if classify_market(market.get("name")) != "player_saves":
                    continue
                team_side = {"goalkeeper saves home": "home", "goalkeeper saves away": "away"}.get(normalize_market_name(market.get("name"))) if str(bookmaker).casefold() in {"kambi", "grosvenor", "sisal it"} else None
                for prop in market.get("odds") or []:
                    line = parse_float(prop.get("hdp"))
                    over = parse_float(prop.get("over"))
                    under = parse_float(prop.get("under"))
                    player = f"{team_side.title()} goalkeeper" if team_side else str(prop.get("label") or prop.get("name") or "").strip()
                    has_over = over is not None and over > 1.0
                    has_under = under is not None and under > 1.0
                    if not player or line is None or not (has_over or has_under):
                        continue
                    base_row = {
                            "captured_at": market.get("captured_at") or captured_at,
                            "match_date": kickoff[:10],
                            "event_id": event_id,
                            "kickoff_at": kickoff,
                            "capture_mode": capture_mode,
                            "bookmaker": str(bookmaker),
                            "competition": competition,
                            "league": league_key(competition),
                            "home_team": home_team,
                            "away_team": away_team,
                            "player": player,
                            "line": f"{line:g}",
                            "under_odds_decimal": f"{under:.4f}" if under and under > 1.0 else "",
                            "home_price": f"{home_price:.4f}" if home_price else "",
                            "draw_price": f"{draw_price:.4f}" if draw_price else "",
                            "away_price": f"{away_price:.4f}" if away_price else "",
                            "source": f"{market.get('source', 'odds_api_io')}:team_goalkeeper_{team_side}:{three_way_source}:offer={market.get('source_offer_id', '')}" if team_side else f"{market.get('source', 'odds_api_io')}:{three_way_source}",
                            "quote_verification": prop.get("quote_verification", ""),
                        }
                    if has_over:
                        row={**base_row, "side": "over", "odds_decimal": f"{over:.4f}"}
                        if not current_quote_issue(row): rows.append(row)
                        elif held is not None and display_quote(row): held.append(row)
                    if has_under:
                        row={**base_row, "side": "under", "odds_decimal": f"{under:.4f}"}
                        if not current_quote_issue(row): rows.append(row)
    return rows


def save_market_coverage(payload: list[dict[str, Any]], bookmakers: str, bet365_health=None) -> dict[str, Any]:
    """Distinguish a missing feed from prices we cannot identify as player bets."""
    coverage = {}
    for name in dict.fromkeys(x.strip() for x in bookmakers.split(",") if x.strip()):
        fixtures, named, unnamed = set(), 0, 0
        book_fixtures, market_names = set(), set()
        for event in payload:
            for book, markets in (event.get("bookmakers") or {}).items():
                if book.casefold() != name.casefold():
                    continue
                if markets:
                    book_fixtures.add(str(event.get("id")))
                    market_names.update(str(m.get("name") or "") for m in markets)
                for market in markets or []:
                    if classify_market(market.get("name")) != "player_saves":
                        continue
                    for prop in market.get("odds") or []:
                        if not any((parse_float(prop.get(side)) or 0) > 1 for side in ("over", "under")):
                            continue
                        fixtures.add(str(event.get("id") or ""))
                        if (prop.get("label") or prop.get("name")) and normalize_market_name(market.get("name")) not in {"goalkeeper saves home", "goalkeeper saves away"}:
                            named += 1
                        else:
                            unnamed += 1
        coverage[name] = {"events_with_save_markets": len(fixtures), "named_player_lines": named,
                          "unnamed_or_team_lines": unnamed,
                          "status": "NAMED_PLAYER_LINES" if named else "UNNAMED_OR_TEAM_CONTRACTS_ONLY" if unnamed else "NO_SAVE_MARKETS"}
        if name.casefold() == "paddy power":
            coverage[name].update(events_with_any_market=len(book_fixtures),
                                  returned_market_names=sorted(market_names))
    book = coverage.get("Bet365")
    health = bet365_health or {}
    if book:
        observed = sum(bool(row.get("market_polled_at")) for row in health.get("goalkeeper_fixture_coverage", []))
        book["events_with_observed_save_markets"] = observed
        if observed and book["status"] == "NO_SAVE_MARKETS":
            book.update(status="SAVE_MARKETS_SEEN_NO_VERIFIED_PRICES", events_with_observed_save_markets=observed)
        elif book["status"] == "NO_SAVE_MARKETS" and health.get("status") in {"SOURCE_FAILED", "PARTIAL_SOURCE_FAILURE"}:
            book["status"] = "SOURCE_CHECK_INCOMPLETE"
    return coverage


def append_rows(path: Path, rows: list[dict[str, Any]], *, extra_fields=()) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: set[tuple[str, ...]] = set()
    fields=[*FIELDS, *extra_fields]
    if path.exists() and path.stat().st_size:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader=csv.DictReader(handle)
            old_fields=list(reader.fieldnames or [])
            old_rows=list(reader)
            for row in old_rows:
                existing.add(tuple(str(row.get(key) or "") for key in ("captured_at", "event_id", "bookmaker", "player", "line", "side")))
        fields=old_fields+[f for f in fields if f not in old_fields]
        if fields != old_fields:
            # Append the new evidence column atomically. Keep every existing
            # value and unknown column; never shift an old CSV row's fields.
            temporary=path.with_suffix(path.suffix+'.schema.tmp')
            with temporary.open('w',newline='',encoding='utf-8') as handle:
                writer=csv.DictWriter(handle,fieldnames=fields,lineterminator='\n')
                writer.writeheader();writer.writerows(old_rows)
            temporary.replace(path)
    mode = "a" if path.exists() and path.stat().st_size else "w"
    added = 0
    with path.open(mode, newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        if mode == "w":
            writer.writeheader()
        for row in rows:
            key = tuple(str(row.get(field) or "") for field in ("captured_at", "event_id", "bookmaker", "player", "line", "side"))
            if key in existing:
                continue
            writer.writerow(row)
            existing.add(key)
            added += 1
    return added


UNCONFIRMED_LATEST = ROOT / "data" / "goalkeeper-saves" / "bet365-unconfirmed-latest.json"
UNCONFIRMED_HISTORY = ROOT / "data" / "goalkeeper-saves" / "bet365-unconfirmed-history.csv"


def parse_dt(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return moment if moment.tzinfo else None
    except (TypeError, ValueError):
        return None


def failing_since(source: dict[str, Any], previous: dict[str, Any], now_text: str) -> str | None:
    """When the MoviOdds feed started failing; kept across runs until it works again."""
    if (source or {}).get("status") != "SOURCE_FAILED":
        return None
    earlier = (previous.get("moviodds_source") or {})
    return earlier.get("failing_since") if earlier.get("status") == "SOURCE_FAILED" and earlier.get("failing_since") else now_text


def save_unconfirmed(held: list[dict[str, Any]], now: datetime, latest: Path = UNCONFIRMED_LATEST,
                     history: Path = UNCONFIRMED_HISTORY) -> int:
    """Latest unconfirmed Bet365 keeper price per keeper and line for matches not yet started,
    plus an append-only copy for spot checks and pre-signal price comparisons."""
    try:
        saved = json.loads(latest.read_text(encoding="utf-8")).get("rows", [])
    except (OSError, ValueError, AttributeError):
        saved = []
    key = lambda r: (r.get("event_id"), r.get("player"), r.get("line"))
    merged = {}
    for row in [*saved, *held]:
        kickoff = parse_dt(row.get("kickoff_at"))
        if not kickoff or kickoff <= now:
            continue
        if key(row) not in merged or str(row.get("captured_at")) >= str(merged[key(row)].get("captured_at")):
            merged[key(row)] = row
    latest.parent.mkdir(parents=True, exist_ok=True)
    latest.write_text(json.dumps({"generated_at": now.isoformat(), "note": "Bet365 via MoviOdds per-match route; not confirmed, not counted",
                                  "rows": sorted(merged.values(), key=key)}, indent=1) + "\n", encoding="utf-8")
    return append_rows(history, held) if held else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture goalkeeper saves prices and identify market coverage gaps")
    parser.add_argument("--bookmaker", "--bookmakers", default="Paddy Power,Kambi", help="Comma-separated selected bookmakers")
    parser.add_argument("--days-ahead", type=int, default=7)
    parser.add_argument("--max-events", type=int, default=30)
    parser.add_argument("--kickoff-within-minutes", type=int, default=0)
    parser.add_argument("--capture-mode", choices=("publication", "close"), default="publication")
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--status", type=Path, default=DEFAULT_STATUS)
    parser.add_argument("--market-inventory", type=Path, default=DEFAULT_MARKET_INVENTORY)
    args = parser.parse_args()
    # Sisal IT prices home and away keeper saves; it rides in the same request as Paddy Power.
    args.bookmaker = selected_bookmakers(args.bookmaker, scope="goalkeeper_saves")

    load_env()
    api_key = (os.environ.get("ODDS_API_KEY") or os.environ.get("ODDS_API_IO_KEY") or "").strip()
    if not api_key:
        raise SystemExit("Set ODDS_API_KEY or ODDS_API_IO_KEY")
    now = datetime.now(UTC).replace(microsecond=0)
    try:
        previous = json.loads(args.status.read_text(encoding="utf-8"))
        if not isinstance(previous, dict):
            previous = {}
    except (OSError, ValueError):
        previous = {}
    capture_mode, cutoff_minutes, publication_recovery = capture_window(
        args.capture_mode, args.kickoff_within_minutes, previous, now,
    )
    try:
        discovered, discovery_requests = discover_events({
            "apiKey": api_key,
            "sport": "football",
            "status": "pending",
            "from": now.isoformat().replace("+00:00", "Z"),
            "to": (now + timedelta(days=max(1, args.days_ahead))).isoformat().replace("+00:00", "Z"),
            "limit": 5000,
        })
    except DiscoveryFailure as error:
        discovered = fallback_events(previous, now)
        discovery_requests = error.attempts
        discovery_fallback = str(error)
        if discovered:
            print(f"::warning::{error}; using {len(discovered)} fixtures from the last good discovery "
                  "(no Odds-API.io odds this run; Grosvenor and Bet365 keeper prices still read).")
    else:
        discovery_fallback = None
    if discovery_fallback and not discovered:
        error_text = discovery_fallback
        # Preserve the last successful quote files, checkpoint and capture time.
        # Fail explicitly so no downstream step treats an outage as zero markets.
        args.status.parent.mkdir(parents=True, exist_ok=True)
        args.status.write_text(json.dumps({**previous,
            "status": "FIXTURE_DISCOVERY_FAILED",
            "last_attempt_at": datetime.now(UTC).isoformat(),
            "capture_errors": [error_text], "requests_used": discovery_requests,
            "request_budget": 4, "rows_observed": 0, "rows_added": 0,
        }, indent=2) + "\n", encoding="utf-8")
        raise SystemExit(error_text)
    # Discovery may have taken 90 seconds: exclude fixtures that have since begun.
    now = datetime.now(UTC).replace(microsecond=0)
    previous_seen = previous.get("event_last_checked", {})
    # Obtain the uncapped count separately for honest coverage telemetry.
    supported_ids = {str(e["id"]) for e in (discovered if isinstance(discovered, list) else [])
                     if supported_events([e], max_events=1, kickoff_within_minutes=cutoff_minutes, now=now)}
    events = supported_events(
        discovered if isinstance(discovered, list) else [],
        max_events=min((4 - discovery_requests) * 10, max(1, args.max_events)),
        kickoff_within_minutes=cutoff_minutes,
        now=now, last_seen=previous_seen,
    )
    event_ids = [str(event["id"]) for event in events]
    payload: list[dict[str, Any]] = []
    capture_errors: list[str] = []
    checked_ids: set[str] = set()
    if discovery_fallback:
        capture_errors.append(f"discovery_fallback: {discovery_fallback}")
    # On a fallback the provider allowance is likely spent: skip its odds calls, keep the direct sources.
    odds_ids = [] if discovery_fallback else event_ids
    for offset in range(0, len(odds_ids), 10):
        batch = odds_ids[offset:offset + 10]
        try:
            result = request_json(
                "/odds/multi",
                {"apiKey": api_key, "eventIds": ",".join(batch), "bookmakers": args.bookmaker},
            )
            if not isinstance(result, list):
                raise ValueError("Unexpected odds payload")
            payload.extend(result)
            checked_ids.update(batch)
        except (requests.RequestException, ValueError) as error:
            # Keep successful batches; no unbounded retry or credential-bearing URL.
            capture_errors.append(f"batch_{offset // 10 + 1}: {type(error).__name__}")
    payload, direct_health = capture_and_merge(payload, events, now=now, cache_seconds=0)
    args.bookmaker += ",Grosvenor"
    capture_errors.extend(direct_health["errors"])
    from moviodds_prices import merge_football
    payload, moviodds_health = merge_football(payload, events, days_ahead=args.days_ahead,
        raw_path=args.status.parent / "moviodds-direct-latest.json.gz")
    from keeper_display import add_display_markets
    # An explicitly supplied, time-stamped UK card can recover a fixture when
    # the runner cannot see it. An empty/expired capture cannot verify an offer.
    supplied = os.environ.get('GK_VERIFIED_DISPLAY_CARDS')
    bridged = json.loads(supplied) if supplied else None
    visible_health = add_display_markets(payload, events, moviodds_health.get('goalkeeper_fixture_coverage', []), bridged)
    # Bet365 keeper ladders saved by the scorer collector: shown with the first alert, never counted.
    from moviodds_snapshot_keepers import add_to_payload as add_saved_ladders
    payload, saved_ladder_health = add_saved_ladders(payload, events, os.environ.get('GK_MOVIODDS_SNAPSHOTS'), now)
    args.bookmaker += ",Bet365"
    capture_errors.extend(moviodds_health["errors"])
    captured_at = now.isoformat().replace("+00:00", "Z")
    # Preserve non-player contracts for review without fabricating keeper names.
    # This is a bounded latest capture, not a growing duplicate of the odds archive.
    unmapped = [
        {"event_id": str(event.get("id") or ""), "home": event.get("home"), "away": event.get("away"),
         "bookmaker": book, "market": market}
        for event in payload for book, markets in (event.get("bookmakers") or {}).items()
        if book.casefold() in {b.strip().casefold() for b in args.bookmaker.split(",")}
        for market in markets or [] if classify_market(market.get("name")) == "player_saves"
        and (normalize_market_name(market.get("name")) in {"goalkeeper saves home", "goalkeeper saves away"}
             or any(not (prop.get("label") or prop.get("name")) for prop in market.get("odds") or []))
    ]
    if payload:
        args.status.parent.mkdir(parents=True, exist_ok=True)
        (args.status.parent / "gk-saves-unmapped-markets.json").write_text(
            json.dumps({"captured_at": captured_at, "contracts": unmapped,
                        "reason": "Home/away contracts are mapped to the unique expected/confirmed goalkeeper on the same fixture and side by the shadow scorer. Combined contracts remain excluded."}, indent=2) + "\n",
            encoding="utf-8")
    rows = extract_rows(
        payload,
        {str(event["id"]): event for event in events},
        bookmaker_name=args.bookmaker,
        captured_at=captured_at,
        capture_mode=capture_mode,
        held=(held := []),
    )
    unconfirmed_added = save_unconfirmed(held, now)
    moviodds_health["failing_since"] = failing_since(moviodds_health, previous, captured_at)
    for row in rows:
        kickoff = datetime.fromisoformat(row["kickoff_at"].replace("Z", "+00:00"))
        row["capture_mode"] = "close" if timedelta(0) < kickoff - now <= timedelta(minutes=90) else "publication"
    inventory_rows: list[dict[str, Any]] = []
    event_index = {str(event["id"]): event for event in events}
    for event in payload:
        event_id = str(event.get("id") or "")
        meta = event_index.get(event_id, {})
        merged_event = {**meta, **event}
        inventory_rows.extend(
            build_market_inventory_rows(
                [merged_event],
                event_league(meta) or event_league(event),
                captured_at,
            )
        )
    # Reuse the full response: no extra API request, subscription or schedule.
    retain_headed_markets(args.status.parent / "aerial-headed-market-prices.json",
                         payload, event_index, captured_at)
    inventory_added = append_market_inventory(args.market_inventory, inventory_rows)
    added = append_rows(args.history, rows)
    checked_at = datetime.now(UTC)
    paddy = capture_comparison_prices(payload, checked_at, "Paddy Power")
    ladbrokes = capture_comparison_prices(payload, checked_at, "Ladbrokes")
    comparison_rows = [comparison_quote(row, book)
                       for book, offers in (("Paddy Power", paddy), ("Ladbrokes", ladbrokes))
                       for row in offers]
    if comparison_rows:
        append_rows(args.history.parent / COMPARISON_HISTORY, comparison_rows, extra_fields=("checked_at",))
    market_names = sorted(
        {
            str(row.get("market_name") or "")
            for row in inventory_rows
            if str(row.get("bookmaker") or "").casefold() in {b.strip().casefold() for b in args.bookmaker.split(",")}
        }
    )
    status = {
        "generated_at": captured_at,
        "status": "PARTIAL_CAPTURE_FAILURE" if capture_errors else "CAPTURED" if rows else "NO_GOALKEEPER_SAVE_LINES",
        "capture_errors": capture_errors,
        "requests_used": discovery_requests + (len(odds_ids) + 9) // 10,
        "discovery_fallback": discovery_fallback,
        "discovery_retries": discovery_requests - 1,
        "request_budget": 4,
        "direct_source": direct_health,
        "moviodds_source": moviodds_health,
        "keeper_display_coverage": visible_health,
        "bet365_unconfirmed": {"shown_not_counted": len(held), "history_rows_added": unconfirmed_added,
                               "saved_ladders": saved_ladder_health},
        "events_supported": len(supported_ids),
        "events_deferred_by_budget": len(supported_ids - set(event_ids)),
        "event_last_checked": {k: (captured_at if k in checked_ids else previous_seen.get(k, "")) for k in supported_ids},
        "events_selected": len(event_ids),
        "league_coverage": {league: {
            "selected": sum(league_key(event_league(e)) == league for e in events),
            "with_prices": len({r["event_id"] for r in rows if r.get("league") == league}),
        } for league in ["epl", "serie-a", "la-liga", "bundesliga", "ligue-1"]},
        "events_with_lines": len({row["event_id"] for row in rows}),
        "three_way_events": len(
            {row["event_id"] for row in rows if parse_float(row.get("home_price")) is not None}
        ),
        "rows_observed": len(rows),
        "rows_added": added,
        "market_inventory_rows_added": inventory_added,
        "market_names_observed": market_names,
        "bookmaker_coverage": save_market_coverage(payload, args.bookmaker, moviodds_health),
        "paddy_keeper_comparison": paddy,
        "capture_mode": capture_mode,
        "publication_recovery": publication_recovery,
        "last_publication_at": captured_at if capture_mode == "publication" else previous.get("last_publication_at"),
        "selected_events": [
            {"id": event["id"], "competition": event_league(event),
             "home": event.get("home"), "away": event.get("away"),
             "kickoff_at": event.get("date") or event.get("startTime")}
            for event in events
        ],
    }
    args.status.parent.mkdir(parents=True, exist_ok=True)
    if previous.get('first_paddy_keeper_observation'):
        status['first_paddy_keeper_observation'] = previous['first_paddy_keeper_observation']
    elif status['paddy_keeper_comparison']:
        status['first_paddy_keeper_observation'] = status['paddy_keeper_comparison'][0]
    args.status.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(status, sort_keys=True))


if __name__ == "__main__":
    main()
