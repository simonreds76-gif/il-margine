"""What do the two free Bet365 price sources return for one upcoming top-league match?

Read-only and small: a handful of requests per source. Prints market names, counts and one example price
each, never a key. Sources: OddsDirect (free beta key) and the pay-per-request Bet365 feed on Apify.
"""
import json
import os
import re
import sys
import time

import requests

PROP_WORDS = ("shot", "corner", "save", "foul", "tackle", "card", "booked", "pass", "scorer", "offside")
ODDSDIRECT = "https://oddsdirect.dev/api"
APIFY = "https://zen-studio--bet365-real-time-odds.apify.actor"
TOP = ("premier league", "serie a", "la liga", "laliga", "bundesliga", "ligue 1")


def safe(text):
    return re.sub(r"(token=)[^&\s]+", r"\1***", str(text))


def _label(parts):
    return " | ".join(str(part) for part in parts if part not in (None, ""))


def flat_oddsdirect(grouped):
    out = []
    for category, markets in (grouped or {}).items():
        for market in markets or []:
            rows = [{"label": _label([sel.get("player"), sel.get("name"), sel.get("line")]), "odds": sel.get("odds")} for sel in market.get("selections") or []]
            out.append({"name": _label([market.get("name"), market.get("team"), market.get("period") if market.get("period") not in (None, "ft") else None]),
                        "category": category, "selections": rows})
    return out


def flat_odds_rows(rows):
    """OddsDirect's flat price list grouped back into markets."""
    markets = {}
    for row in rows or []:
        name = _label([row.get("market"), row.get("team"), row.get("period") if row.get("period") not in (None, "ft") else None])
        markets.setdefault(name, {"name": name, "category": row.get("market_key") or "", "selections": []})["selections"].append(
            {"label": _label([row.get("player"), row.get("name"), row.get("line")]), "odds": row.get("odds")})
    return list(markets.values())


def next_fixture(fixtures, now):
    """The earliest fixture that is still to be played."""
    ahead = [f for f in fixtures or [] if f.get("status") in ("scheduled", "unknown") and str(f.get("kickoff") or "") > now]
    return min(ahead, key=lambda f: f["kickoff"]) if ahead else None


def wanted_competitions(listed, named):
    """Competitions whose name contains the asked text, or the default leagues when nothing is asked."""
    names = (str(named).lower().strip(),) if str(named or "").strip() else TOP
    return [c for c in listed or [] if any(name in str(c.get("name") or "").lower() for name in names)]


def flat_apify(markets):
    return [{"name": market.get("name"), "category": market.get("tab") or "",
             "selections": [{"label": _label([sel.get("row"), sel.get("column"), sel.get("name")]), "odds": sel.get("odds")} for sel in market.get("selections") or []]}
            for market in markets or []]


def prop_lines(flat):
    lines = []
    for market in sorted(flat, key=lambda m: str(m["name"])):
        if not any(word in str(market["name"]).lower() or word in str(market.get("category") or "").lower() for word in PROP_WORDS):
            continue
        first = market["selections"][0] if market["selections"] else None
        example = f"{first['label']} @ {first['odds']}" if first else "none"
        lines.append(f"{market['name']} [{market.get('category') or '-'}]: {len(market['selections'])} prices; e.g. {example}")
    return lines or ["none of the markets is a shots, corners, saves, fouls, tackles, cards, passes or scorer market"]


def _get(http, url, **kwargs):
    time.sleep(1)
    try:
        reply = http.get(url, timeout=40, **kwargs)
    except requests.RequestException as problem:
        print(f"{safe(url)}: {type(problem).__name__}")
        return None, {}
    limits = {k: v for k, v in reply.headers.items() if k.lower().startswith("x-ratelimit")}
    print(f"{safe(reply.url)}: HTTP {reply.status_code}, {len(reply.content)} bytes {json.dumps(limits) if limits else ''}")
    if reply.status_code != 200:
        print(f"  answer says {safe(' '.join(reply.text.split())[:300])}")
        return None, limits
    try:
        return reply.json(), limits
    except ValueError:
        return None, limits


def oddsdirect(key):
    http = requests.Session()
    http.headers.update({"X-API-Key": key, "User-Agent": "IlMargineResearch/1.0"})
    listed, _ = _get(http, f"{ODDSDIRECT}/football/competitions")
    competitions = (listed or {}).get("data") or []
    print(f"OddsDirect: {len(competitions)} competitions listed")
    wanted = wanted_competitions(competitions, os.environ.get("COMPETITION"))
    print("OddsDirect top-league competitions: " + "; ".join(f"{c.get('name')} ({c.get('fixtures')} fixtures)" for c in wanted[:12]))
    for competition in wanted[:12]:
        if not competition.get("fixtures"):
            continue
        fixtures, _ = _get(http, f"{ODDSDIRECT}/football/fixtures", params={"competition_id": competition["id"], "limit": 100, **({} if os.environ.get("COMPETITION") else {"status": "scheduled"})})
        statuses = {}
        for row in (fixtures or {}).get("data") or []:
            statuses[row.get("status")] = statuses.get(row.get("status"), 0) + 1
        print(f"OddsDirect fixtures listed for {competition.get('name')}: {statuses}; more pages: {bool(((fixtures or {}).get('meta') or {}).get('next_cursor'))}")
        fixture = next_fixture((fixtures or {}).get("data"), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        if not fixture:
            continue
        print(f"OddsDirect match: {competition.get('name')} | {fixture.get('name')} | kick-off {fixture.get('kickoff')}")
        rows, cursor, pages = [], None, 0
        while pages < 6:
            page, _ = _get(http, f"{ODDSDIRECT}/football/fixtures/{fixture['fixture_id']}/odds", params={"cursor": cursor} if cursor else None)
            rows += (page or {}).get("data") or []
            cursor = ((page or {}).get("meta") or {}).get("next_cursor")
            pages += 1
            if not cursor:
                break
        flat = flat_odds_rows(rows)
        print(f"OddsDirect prices: {len(rows)} prices in {len(flat)} markets over {pages} page(s); more pages left: {bool(cursor)}")
        kinds = {}
        for market in flat:
            kinds[market["category"]] = kinds.get(market["category"], 0) + len(market["selections"])
        print("OddsDirect prices by market type: " + ", ".join(f"{kind} {count}" for kind, count in sorted(kinds.items())))
        for line in prop_lines(flat):
            print(f"OddsDirect PROPS {line}")
        return
    print("OddsDirect: no upcoming top-league match found")


def apify(token):
    http = requests.Session()
    http.headers.update({"Accept-Encoding": "gzip", "User-Agent": "IlMargineResearch/1.0"})
    listing, _ = _get(http, f"{APIFY}/competition/england-premier-league", params={"sport": "soccer", "token": token})
    matches = (listing or {}).get("matches") or (listing or {}).get("events") or []
    print(f"Apify: {len(matches)} Premier League matches listed; answer keys {sorted(listing or {})[:12]}")
    if not matches:
        return
    match = matches[0]
    match_id = match.get("match_id") or match.get("id")
    print(f"Apify match: {match.get('home')} v {match.get('away')} | kick-off {match.get('kickoff')}")
    full, _ = _get(http, f"{APIFY}/match/{match_id}", params={"token": token})
    print(f"Apify full match: {len((full or {}).get('markets') or [])} markets; tabs {(full or {}).get('tabs')}")
    for line in prop_lines(flat_apify((full or {}).get("markets"))):
        print(f"Apify PROPS {line}")
    for tab in ("Player", "Shots"):
        part, _ = _get(http, f"{APIFY}/match/{match_id}", params={"tab": tab, "token": token})
        print(f"Apify tab {tab}: {len((part or {}).get('markets') or [])} markets")
        for line in prop_lines(flat_apify((part or {}).get("markets"))):
            print(f"Apify {tab} PROPS {line}")
    builder, _ = _get(http, f"{APIFY}/match/{match_id}", params={"tab": "Bet Builder", "markets": "Total Shots,Total Shots on Target", "token": token})
    print(f"Apify Bet Builder shots: {len((builder or {}).get('markets') or [])} markets; missing {(builder or {}).get('missing_markets')}")
    for market in flat_apify((builder or {}).get("markets")):
        print(f"Apify BUILDER {market['name']}: {len(market['selections'])} prices; " + "; ".join(f"{s['label']} @ {s['odds']}" for s in market["selections"][:8]))


def main():
    keys = {"OddsDirect": (os.environ.get("ODDSDIRECT_API_KEY") or "").strip(), "Apify": (os.environ.get("APIFY_TOKEN") or "").strip()}
    for name, key in keys.items():
        print(f"{name} key: {'present' if key else 'NOT SET'}")
    wanted = (os.environ.get("SOURCES") or "oddsdirect,apify").lower()
    if keys["OddsDirect"] and "oddsdirect" in wanted:
        oddsdirect(keys["OddsDirect"])
    if keys["Apify"] and "apify" in wanted:
        apify(keys["Apify"])
    if not any(keys.values()):
        sys.exit("Neither key is set")


if __name__ == "__main__":
    main()
