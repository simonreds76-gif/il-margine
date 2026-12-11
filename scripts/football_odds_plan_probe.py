"""Read-only, counts-only check of the paid football odds plan (11 Dec 2026).

Answers: does our key now return every bookmaker by name, which bookmakers price upcoming matches, are
Pinnacle and SBO collected directly (external false), how many Asian handicap lines Pinnacle carries, how
fresh the reads are, and how many matches the Italian books cover. Prints counts only, never the key, the
service address or any price.
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

SHARP = ("pinnacle", "sbo", "betinasia", "betfairexchange", "matchbook")
ITALIAN = ("sisal", "snai", "eurobetit", "goldbet", "lottomatica", "betflagit", "planetwin365", "bet365it",
           "williamhillit", "betssonit")


def stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def slug(row):
    book = row.get("bookmaker")
    if isinstance(book, dict):
        book = book.get("slug") or book.get("name")
    book = book or row.get("bookmaker_slug")
    return str(book).strip().casefold() if book else None


def summarise(rows, now):
    books = defaultdict(lambda: dict(rows=0, matches=set(), external_rows=0, ah_lines=set(), newest=None))
    for r in rows:
        name = slug(r)
        if not name or name == "consensus":
            continue
        b = books[name]
        b["rows"] += 1
        b["matches"].add(r.get("event_id") or (r.get("event") or {}).get("id"))
        b["external_rows"] += bool(r.get("external"))
        if str(r.get("market") or "").startswith("asian_handicap") and r.get("line") is not None:
            b["ah_lines"].add(r.get("line"))
        at = stamp(r.get("updated_at"))
        if at and (b["newest"] is None or at > b["newest"]):
            b["newest"] = at

    def view(b):
        age = round((now - b["newest"]).total_seconds() / 60) if b["newest"] else None
        return dict(rows=b["rows"], matches=len(b["matches"]), external_rows=b["external_rows"],
                    asian_handicap_lines=len(b["ah_lines"]), newest_minutes=age)

    return dict(named_bookmakers=bool(books), bookmakers=len(books),
                sharp={k: view(books[k]) for k in SHARP if k in books},
                italian={k: len(books[k]["matches"]) for k in ITALIAN if k in books},
                external_books=sorted(k for k, b in books.items() if b["external_rows"]),
                matches_by_book=dict(sorted(((k, len(b["matches"])) for k, b in books.items()),
                                            key=lambda kv: -kv[1])))


def main():
    import requests
    from hosted_match_store import checksum
    from published_team_context_job import ORIGIN_HASH
    from soccer_data_feed import PrivateStore

    origin = ((PrivateStore().get("published-team-xg-v1/connection.json") or {}).get("origin") or "").rstrip("/")
    if checksum(origin.encode()) != ORIGIN_HASH:
        raise SystemExit("Unexpected private connection")
    http = requests.Session()
    http.headers["Authorization"] = "Token " + os.environ["FOOTBALL_CONTEXT_KEY"]
    now = datetime.now(timezone.utc)
    report = {"checked_at": now.isoformat()}

    test = http.get(origin + "/api/v2/odds/", params={"bookmaker_slug": "pinnacle", "limit": 1}, timeout=20,
                    allow_redirects=False)
    report["named_bookmaker_status"] = test.status_code   # 403 means the paid plan is not active on this key

    rows, cursor, pages = [], "", 0
    while pages < int(os.environ.get("MAX_PAGES", "25")):
        r = http.get(origin + "/api/v2/odds/", params={"is_live": "false", "limit": 200, "cursor": cursor}, timeout=30, allow_redirects=False)
        pages += 1
        if r.status_code != 200:
            report["page_error"] = r.status_code
            break
        body = r.json()
        rows += body.get("results") or []
        nxt = body.get("next")
        if not nxt:
            break
        cursor = nxt.split("cursor=")[-1].split("&")[0] if "cursor=" in str(nxt) else nxt
    report.update(pages=pages, rows=len(rows), window="default last 48h of observations", ratelimit=bool(r.headers.get("ratelimit")))
    report.update(summarise(rows, now))
    print(json.dumps(report, indent=1, default=str))
    return 0 if report["named_bookmakers"] else 1


if __name__ == "__main__":
    sys.exit(main())
