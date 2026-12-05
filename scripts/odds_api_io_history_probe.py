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
FREE_PAIR = "Paddy Power,Kambi"   # the two books our free plan is set to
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


def main():
    key = (os.environ.get("ODDS_API_KEY") or os.environ.get("ODDS_API_IO_KEY") or "").strip()
    if not key:
        sys.exit("No Odds-API.io key in the environment")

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
    windows = (("last week", now - timedelta(days=8), now - timedelta(days=2)),
               ("spring 2026", datetime(2026, 3, 14, tzinfo=timezone.utc), datetime(2026, 3, 23, tzinfo=timezone.utc)),
               ("December 2025", datetime(2025, 12, 12, tzinfo=timezone.utc), datetime(2025, 12, 22, tzinfo=timezone.utc)))
    stamp = lambda moment: moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    for label, start, end in windows:
        events = get("/historical/events", sport="football", league=LEAGUE, **{"from": stamp(start), "to": stamp(end)})
        rows = events if isinstance(events, list) else (events or {}).get("data") or (events or {}).get("events") or []
        print(label, "events listed:", len(rows))
        if not rows:
            continue
        event = rows[0]
        print(label, "match:", event.get("home"), "v", event.get("away"), str(event.get("date"))[:10])
        odds = get("/historical/odds", eventId=event.get("id"), bookmakers=",".join(books))
        if not odds:
            print(label, "retrying with the plan's own two books")
            odds = get("/historical/odds", eventId=event.get("id"), bookmakers=FREE_PAIR)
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
