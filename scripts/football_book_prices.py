"""Private 15-minute snapshot of per-bookmaker football prices (paid plan, 11 Dec 2026).

Each run asks only for lines whose price changed since the previous run started (updated_after), for our
leagues, main markets and chosen bookmakers, and saves them as one compressed file per run in the private
archive: prices/football-books/<day>/<HHMMSS>.jsonl.gz. The provider re-reads its books every 15 minutes, so
running more often returns nothing new. Uses: sharp-vs-soft drop baseline, Pinnacle closing lines, model inputs.
Never prints the key or the service address.
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

LEAGUES = (None,)   # None = every league the provider prices (no league filter)
MARKETS = ("1x2", "asian_handicap", "over_under_15", "over_under_25", "over_under_35", "total_corners")
BOOKS = frozenset({
    # sharp and exchanges
    "pinnacle", "sbo", "betinasia", "betfairexchange", "matchbook",
    # UK
    "bet365", "william-hill", "ladbrokes", "paddypower", "skybet", "betfred", "unibetuk", "betvictor",
    "grosvenor", "888sport", "betfair",
    # Italy
    "sisal", "snai", "goldbet", "lottomatica", "eurobetit", "bet365it", "betflagit", "planetwin365", "williamhillit",
})
MAX_PAGES = 400


class SourceError(Exception):
    pass


def book(row):
    value = row.get("bookmaker")
    if isinstance(value, dict):
        value = value.get("slug") or value.get("name")
    value = value or row.get("bookmaker_slug")
    return str(value).strip().casefold() if value else ""


def cursor_of(nxt):
    if not nxt:
        return None
    query = parse_qs(urlsplit(str(nxt)).query)
    return (query.get("cursor") or [None])[0] or (None if "://" in str(nxt) else str(nxt))


def sweep(get, leagues=LEAGUES, markets=MARKETS, since=None, failed=None):
    """One refused league/market is skipped and named in `failed`; only a run where every read fails stops."""
    rows, calls, ok = [], 0, 0
    failed = [] if failed is None else failed
    for league in leagues:
        for market in markets:
            cursor = ""
            for _ in range(MAX_PAGES):
                params = {"market": market, "is_live": "false", "limit": 200}
                if league is not None:
                    params["league_id"] = league
                if cursor:
                    params["cursor"] = cursor
                if since:
                    params["updated_after"] = since
                status, body = get("/api/v2/odds/", params)
                calls += 1
                if status != 200:
                    failed.append(f"{league or 'all'}/{market}:{status}")
                    break
                ok += 1
                rows += [r for r in body.get("results") or [] if book(r) in BOOKS]
                cursor = cursor_of(body.get("next"))
                if not cursor:
                    break
    if not ok:
        raise SourceError(f"every odds read refused ({', '.join(failed[:3])})")
    return rows, calls


def run(get, folder, now, leagues=LEAGUES, markets=MARKETS):
    folder = Path(folder)
    state_path = folder / "state.json"
    state = json.loads(state_path.read_text("utf-8")) if state_path.exists() else {}
    started = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    failed = []
    rows, calls = sweep(get, leagues, markets, state.get("last_start"), failed)
    if rows:
        out = folder / now.strftime("%Y-%m-%d") / (now.strftime("%H%M%S") + ".jsonl.gz")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(gzip.compress("\n".join(json.dumps(r, sort_keys=True) for r in rows).encode() + b"\n", mtime=0))
    folder.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"last_start": started, "last_rows": len(rows), "last_calls": calls}) + "\n", "utf-8")
    return {"rows": len(rows), "calls": calls, "since": state.get("last_start"), "books": len({book(r) for r in rows}),
            "failed": failed}


def client():
    import requests
    from hosted_match_store import checksum
    from published_team_context_job import ORIGIN_HASH
    from soccer_data_feed import PrivateStore

    origin = ((PrivateStore().get("published-team-xg-v1/connection.json") or {}).get("origin") or "").rstrip("/")
    if checksum(origin.encode()) != ORIGIN_HASH:
        raise SystemExit("Unexpected private connection")
    http = requests.Session()
    http.headers["Authorization"] = "Token " + os.environ["FOOTBALL_CONTEXT_KEY"]

    def get(path, params):
        for attempt in range(3):
            res = http.get(origin + path, params=params, timeout=30, allow_redirects=False)
            if res.status_code != 429:
                return res.status_code, (res.json() if res.status_code == 200 else {})
            time.sleep(min(60, int(res.headers.get("Retry-After") or 10)))
        return 429, {}

    return get


def main():
    receipt = run(client(), sys.argv[1], datetime.now(timezone.utc))
    print("Football book prices:", json.dumps(receipt))


if __name__ == "__main__":
    main()
