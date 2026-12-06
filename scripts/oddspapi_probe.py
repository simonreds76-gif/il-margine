"""One-off, read-only look at what our OddsPapi account returns for player prop prices.

Asks for the account allowance first and stops if the weekly Atlas job's reserve would be touched. Then reads
one played and one upcoming Premier League fixture and prints counts only: which bookmakers carry player
markets, how many, and the first and last price time. Never prints the key.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://api.oddspapi.io/v4"
PREMIER_LEAGUE = 17
KEEP = 45          # the Atlas job protects 35; leave a margin above it
STAMPS = ("changedAt", "bookmakerChangedAt", "createdAt")


def remaining(account, keep):
    subs = [s for s in account.get("subscriptions", []) if s.get("is_active") and 10 in (s.get("sport_ids") or [])]
    if len(subs) != 1:
        raise ValueError("Football entitlement not found on the account")
    left = int(subs[0]["request_limit"]) - int(subs[0]["request_count"])
    if left <= keep:
        raise ValueError("Too close to the protected request allowance")
    return left


def summarise(raw):
    """Per bookmaker: markets, markets priced per player, their ids with player counts, price points and time span."""
    books = raw.get("bookmakers") or raw.get("bookmakerOdds") or {}
    report = {}
    for slug, book in books.items():
        markets = (book or {}).get("markets") or {}
        player_ids, prices, stamps = {}, 0, []
        for market_id, market in markets.items():
            people = set()
            for outcome in ((market or {}).get("outcomes") or {}).values():
                for player, quotes in ((outcome or {}).get("players") or {}).items():
                    if str(player) != "0":
                        people.add(str(player))
                    for quote in quotes if isinstance(quotes, list) else [quotes]:
                        if isinstance(quote, dict) and "price" in quote:
                            prices += 1
                            stamps += [str(quote[k]) for k in STAMPS if quote.get(k)]
            if people:
                player_ids[str(market_id)] = len(people)
        report[slug] = {"markets": len(markets), "player_markets": len(player_ids), "player_market_ids": player_ids,
                        "prices": prices, "first": min(stamps, default=None), "last": max(stamps, default=None)}
    return report


def player_types(catalogue):
    """How many catalogue markets of each type are flagged as player markets."""
    counts = {}
    for row in catalogue:
        if isinstance(row, dict) and row.get("playerProp"):
            counts[str(row.get("marketType"))] = counts.get(str(row.get("marketType")), 0) + 1
    return counts


def named_markets(raw, catalogue):
    """Per bookmaker: returned markets counted by catalogue type, and the player-market types among them."""
    index = {str(row["marketId"]): row for row in catalogue if isinstance(row, dict) and "marketId" in row}
    report = {}
    for slug, book in (raw.get("bookmakers") or raw.get("bookmakerOdds") or {}).items():
        types, players = {}, {}
        for market_id in ((book or {}).get("markets") or {}):
            row = index.get(str(market_id))
            kind = str(row.get("marketType")) if row else "unknown"
            types[kind] = types.get(kind, 0) + 1
            if row and row.get("playerProp"):
                players[kind] = players.get(kind, 0) + 1
        report[slug] = {"types": types, "player_types": players}
    return report


def skeleton(value, depth=3):
    """The shape of an answer without its content: keys and types down to a few levels."""
    if isinstance(value, dict):
        keys = list(value)[:6]
        return {str(k): skeleton(value[k], depth - 1) if depth else type(value[k]).__name__ for k in keys}
    if isinstance(value, list):
        return [skeleton(value[0], depth - 1)] if value and depth else f"list[{len(value)}]"
    return type(value).__name__


def looks_for(days_back, now):
    """Week-long history looks ending that many days ago (comma separated), else the standard three."""
    named = [int(d) for d in str(days_back or "").split(",") if d.strip()]
    if named:
        return [(f"played {d} days ago", now - timedelta(days=d + 7), now - timedelta(days=d), "history") for d in named]
    return [("played last week", now - timedelta(days=8), now - timedelta(days=2), "history"),
            ("played a year ago", now - timedelta(days=372), now - timedelta(days=365), "history"),
            ("upcoming", now, now + timedelta(days=4), "current")]


def main():
    key = os.environ.get("ODDSPAPI_API_KEY", "").strip()
    if not key:
        sys.exit("No OddsPapi key in the environment")
    last = [0.0]

    def get(path, **params):
        time.sleep(max(0, 5.3 - (time.monotonic() - last[0])))
        last[0] = time.monotonic()
        try:
            reply = requests.get(BASE + path, params={**params, "apiKey": key}, timeout=40, allow_redirects=False)
        except requests.RequestException as problem:
            # The request address carries the key, so only the kind of failure is reported.
            print(f"{path}: {type(problem).__name__}")
            return None
        print(f"{path}: HTTP {reply.status_code}, {len(reply.content)} bytes")
        try:
            return reply.json() if reply.status_code == 200 else None
        except ValueError:
            return None

    account = get("/account")
    print("requests left this period:", remaining(account or {}, KEEP))
    catalogue = get("/markets", sportId=10) or []
    catalogue = catalogue if isinstance(catalogue, list) else catalogue.get("data") or []
    print("catalogue markets:", len(catalogue), "player market types:", json.dumps(player_types(catalogue)))
    now = datetime.now(timezone.utc)
    looks = looks_for(os.environ.get("DAYS_BACK", ""), now)
    for label, start, end, kind in looks:
        fixtures = get("/fixtures", tournamentId=PREMIER_LEAGUE, **{"from": start.strftime("%Y-%m-%dT00:00:00Z"),
                                                                    "to": end.strftime("%Y-%m-%dT23:59:59Z")})
        rows = fixtures if isinstance(fixtures, list) else (fixtures or {}).get("data") or (fixtures or {}).get("fixtures") or []
        print(label, "fixtures listed:", len(rows))
        if not rows:
            continue
        fixture = rows[0]
        if kind == "history":
            raw = get("/historical-odds", fixtureId=fixture["fixtureId"], bookmakers="pinnacle,bet365")
        else:
            raw = get("/odds", fixtureId=fixture["fixtureId"], bookmakers="bet365,pinnacle")
        if raw is None:
            continue
        print(label, "answer shape:", json.dumps(skeleton(raw, 2))[:500])
        names = named_markets(raw, catalogue)
        for slug, row in summarise(raw).items():
            top = dict(sorted(names[slug]["types"].items(), key=lambda item: -item[1])[:30])
            print(label, slug, json.dumps({"markets": row["markets"], "prices": row["prices"], "first": row["first"],
                                           "last": row["last"], "keyed_by_player": row["player_markets"],
                                           "player_types": names[slug]["player_types"], "types": top}))
    after = get("/account")
    print("requests left after the probe:", remaining(after or {}, 0))


if __name__ == "__main__":
    main()
