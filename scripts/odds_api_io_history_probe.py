"""One-off, read-only look at what our Odds-API.io key returns for PAST matches, player markets above all.

Lists the provider's bookmakers, then reads one played Premier League match from last week, one from spring
2026 and one from December 2025, asking for every market from the UK books. Prints market names and counts,
and one sample row per player market. Never prints the key.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://api.odds-api.io/v3"
LEAGUE = "england-premier-league"
UK = ("paddy power", "william hill", "sky bet", "skybet", "betfair sportsbook", "betfair exchange", "ladbrokes", "coral",
      "unibet", "unibet uk", "betvictor", "betway", "888sport", "boylesports", "betfred", "betmgm uk", "kambi", "pinnacle",
      "bet365")
FREE_PAIR = "Paddy Power,Sisal IT"   # the two books our free plan is set to (named by the provider's own refusal)
PLAYER_WORDS = ("player", "goalscorer", "scorer", "props", "to be booked", "carded", "assist", "saves")


def uk_books(names, paid=True):
    """Exact UK-facing names from the provider's list; Bet365 is left out for a free key."""
    wanted = [name for name in names if str(name).lower() in UK]
    return wanted if paid else [name for name in wanted if str(name).lower() != "bet365"]


def summarise(event):
    report = {}
    for book, markets in (event.get("bookmakers") or {}).items():
        players = {}
        for market in markets or []:
            name = str(market.get("name"))
            if any(word in name.lower() for word in PLAYER_WORDS):
                players[name] = len(market.get("odds") or [])
        report[book] = {"markets": len(markets or []), "player_markets": players}
    return report


def reselect(put, selected, books):
    """Replace the plan's chosen bookmakers: clear first, then choose, then confirm what the account now holds."""
    status, body = put("/bookmakers/selected/clear")
    if status != 200:
        raise ValueError(f"Clearing was refused (HTTP {status}); seconds until allowed: {(body or {}).get('timeRemaining')}")
    status, body = put("/bookmakers/selected/select", bookmakers=books)
    if status != 200:
        raise ValueError(f"Choosing {books} was refused (HTTP {status})")
    now = selected()
    wanted = sorted(name.strip().lower() for name in books.split(","))
    if sorted(str(name).lower() for name in now) != wanted:
        raise ValueError(f"The new choice did not take; the account holds: {', '.join(map(str, now))}")
    return now


def allowance(headers):
    """The provider's rate-limit headers as plain values, plus any other header whose name mentions a limit."""
    found = {}
    for name, value in headers.items():
        low = name.lower()
        if "ratelimit" in low or "rate-limit" in low or "quota" in low or low == "retry-after":
            found[low] = value
    return found


def limits(key, pair):
    """What each kind of request does to the allowance: the headers after each of a few calls, in order."""
    now = datetime.now(timezone.utc)
    stamp = lambda moment: moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    steps = [("selected books", "/bookmakers/selected", {}),
             ("bookmaker list", "/bookmakers", {}),
             ("past matches list", "/historical/events", {"sport": "football", "league": LEAGUE,
                                                          "from": stamp(now - timedelta(days=8)), "to": stamp(now - timedelta(days=2))})]
    event = None
    print("clock now:", stamp(now))
    for label, path, params in steps + [("past prices 1", "/historical/odds", None), ("past prices 2", "/historical/odds", None)]:
        if params is None:
            if not event:
                continue
            params = {"eventId": event, "bookmakers": pair}
        time.sleep(1.5)
        reply = requests.get(BASE + path, params={**params, "apiKey": key}, timeout=40, allow_redirects=False)
        print(f"{label}: HTTP {reply.status_code}", json.dumps(allowance(reply.headers)))
        if path == "/historical/events" and reply.status_code == 200:
            rows = reply.json()
            rows = rows if isinstance(rows, list) else rows.get("data") or rows.get("events") or []
            event = rows[0]["id"] if rows else None


def windows_for(dates, now):
    """Nine-day windows starting at each named date (YYYY-MM-DD, comma separated), else the standard four."""
    named = [d.strip() for d in str(dates or "").split(",") if d.strip()]
    if named:
        starts = [datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc) for d in named]
        return [(d, start, start + timedelta(days=9)) for d, start in zip(named, starts)]
    return [("last week", now - timedelta(days=8), now - timedelta(days=2)),
            ("spring 2026", datetime(2026, 3, 14, tzinfo=timezone.utc), datetime(2026, 3, 23, tzinfo=timezone.utc)),
            ("February 2026", datetime(2026, 2, 6, tzinfo=timezone.utc), datetime(2026, 2, 16, tzinfo=timezone.utc)),
            ("January 2026", datetime(2026, 1, 9, tzinfo=timezone.utc), datetime(2026, 1, 19, tzinfo=timezone.utc))]


def main():
    key = (os.environ.get("ODDS_API_KEY") or os.environ.get("ODDS_API_IO_KEY") or "").strip()
    if not key:
        sys.exit("No Odds-API.io key in the environment")
    pair = (os.environ.get("BOOKS") or FREE_PAIR).strip()
    if os.environ.get("MODE", "").strip().lower() == "limits":
        try:
            limits(key, pair)
        except requests.RequestException as problem:
            sys.exit(f"The check failed: {type(problem).__name__}")
        return

    def put(path, **params):
        reply = requests.put(BASE + path, params={**params, "apiKey": key}, timeout=40, allow_redirects=False)
        print(f"PUT {path}: HTTP {reply.status_code}")
        try:
            return reply.status_code, reply.json()
        except ValueError:
            return reply.status_code, {}

    def selected():
        reply = requests.get(BASE + "/bookmakers/selected", params={"apiKey": key}, timeout=40, allow_redirects=False)
        body = reply.json() if reply.status_code == 200 else []
        rows = body if isinstance(body, list) else body.get("bookmakers") or body.get("data") or []
        return [row.get("name") if isinstance(row, dict) else row for row in rows]

    print("bookmakers the plan holds now:", ", ".join(map(str, selected())) or "none")
    if os.environ.get("RESELECT", "").strip().lower() == "yes":
        try:
            print("bookmakers the plan holds after the change:", ", ".join(map(str, reselect(put, selected, pair))))
        except requests.RequestException as problem:
            sys.exit(f"The change failed: {type(problem).__name__}")
        except ValueError as problem:
            sys.exit(str(problem))

    def get(path, **params):
        time.sleep(1.5)
        try:
            reply = requests.get(BASE + path, params={**params, "apiKey": key}, timeout=40, allow_redirects=False)
        except requests.RequestException as problem:
            print(f"{path}: {type(problem).__name__}")
            return None
        print(f"{path}: HTTP {reply.status_code}, {len(reply.content)} bytes")
        try:
            body = reply.json()
        except ValueError:
            return None
        if reply.status_code != 200:
            print("   answer:", json.dumps(body)[:300])
            return None
        return body

    listed = get("/bookmakers") or []
    names = [row.get("name") if isinstance(row, dict) else row for row in listed]
    books = uk_books(names, paid=False)[:30]
    print("bookmakers listed:", len(names), "| UK-facing ones asked for:", ", ".join(map(str, books)))
    now = datetime.now(timezone.utc)
    windows = windows_for(os.environ.get("DATES", ""), now)
    stamp = lambda moment: moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    for label, start, end in windows:
        events = get("/historical/events", sport="football", league=LEAGUE, **{"from": stamp(start), "to": stamp(end)})
        rows = events if isinstance(events, list) else (events or {}).get("data") or (events or {}).get("events") or []
        print(label, "events listed:", len(rows))
        if not rows:
            continue
        event = rows[0]
        print(label, "match:", event.get("home"), "v", event.get("away"), str(event.get("date"))[:10])
        odds = get("/historical/odds", eventId=event.get("id"), bookmakers=pair)
        if not odds:
            continue
        print(label, "books with prices:", ", ".join(sorted(odds.get("bookmakers") or {})) or "none")
        for book, row in summarise(odds).items():
            print(label, book, json.dumps(row))
        shown = set()
        for book, markets in (odds.get("bookmakers") or {}).items():
            for market in markets or []:
                name = str(market.get("name"))
                if name not in shown and any(word in name.lower() for word in PLAYER_WORDS) and market.get("odds"):
                    shown.add(name)
                    print(label, "sample", book, name, json.dumps(market["odds"][0])[:260], "| market keys:", sorted(market))


if __name__ == "__main__":
    main()
