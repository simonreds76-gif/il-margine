"""Best UK match odds for the website's fixture pages: one small public file.

For each top-five league match in the next days we publish the best home, draw and away odds
among UK bookmakers, the next best two, the win chances with the bookmaker margin removed, and
how far the market has moved since opening. Single bookmaker lists are never published.

Clubs are matched by ID (data/football-identity/match-odds-clubs.json), never by name.
A match that cannot be read, or whose odds are too old, is left out; the page then shows no odds.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import bookmaker_margins
from football_book_prices import SourceError, client

ROOT = Path(__file__).resolve().parents[1]
CLUBS = ROOT / "data/football-identity/match-odds-clubs.json"
PATHNAME = "match-odds/football.json"
PUBLIC_URL = "https://jsuu8rjgs8aaukun.public.blob.vercel-storage.com/" + PATHNAME
DAYS = 9
SIDES = ("HOME", "DRAW", "AWAY")
# Licensed UK bookmakers, in the order used when two offer the same odds.
BOOKS = {"bet365": "Bet365", "william-hill": "William Hill", "skybet": "Sky Bet", "ladbrokes": "Ladbrokes",
         "paddypower": "Paddy Power", "betfred": "Betfred", "unibetuk": "Unibet", "betvictor": "BetVictor",
         "grosvenor": "Grosvenor", "888sport": "888sport", "betfair": "Betfair"}
REFERENCE = "pinnacle"
MIN_BOOKS = 3
OUTLIER = 1.35                       # an odd this far above the middle UK odds is a feed error, not an offer
MAX_PAGES = 5
UPCOMING_BLOCK = {"live", "finished", "postponed", "cancelled", "abandoned", "unresolved"}


def instant(value):
    try:
        found = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found.astimezone(timezone.utc) if found.tzinfo else None


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def allowed_age(until_kickoff):
    """The feed rereads a match more often as kick-off nears, so our limit tightens with it."""
    if until_kickoff > timedelta(hours=24):
        return timedelta(hours=8)
    if until_kickoff > timedelta(hours=3):
        return timedelta(hours=3)
    return timedelta(hours=1)


def fair_chances(odds):
    """Win chances with the margin removed (power method), as used on the Return Atlas."""
    low, high = 0.5, 3.0
    for _ in range(60):
        power = (low + high) / 2
        if sum(value ** -power for value in odds) > 1:
            low = power
        else:
            high = power
    chances = [value ** -power for value in odds]
    total = sum(chances)
    return [value / total for value in chances]


def quotes(rows, event_id):
    """Every bookmaker with all three current odds: {book: {side: (odds, opening, read at)}}."""
    found = {}
    for row in rows:
        if row.get("event_id") != event_id:
            raise ValueError("Wrong match in the reply")
        book, side = str(row.get("bookmaker_slug") or "").strip().casefold(), row.get("outcome")
        if row.get("is_live") or row.get("market") != "1x2" or side not in SIDES or (book not in BOOKS and book != REFERENCE):
            continue
        read = instant(row.get("updated_at"))
        try:
            odds = float(row["decimal_odds"])
            opening = float(row.get("opening_decimal_odds") or 0)
        except (TypeError, ValueError, KeyError):
            continue
        if read is None or not 1 < odds < 1001:
            continue
        held = found.setdefault(book, {})
        if side not in held or read > held[side][2]:
            held[side] = (odds, opening if opening > 1 else None, read)
    return {book: held for book, held in found.items() if len(held) == 3}


def price_match(rows, event_id, kickoff, now):
    """The public numbers for one match, or None when the odds are too few, too old or do not add up."""
    limit = now - allowed_age(kickoff - now)
    books = {book: held for book, held in quotes(rows, event_id).items() if min(held[s][2] for s in SIDES) >= limit}
    reference = books.pop(REFERENCE, None)
    if len(books) < MIN_BOOKS:
        return None
    order = list(BOOKS)
    top = []
    for side in SIDES:
        middle = median(held[side][0] for held in books.values())
        offers = sorted(((held[side][0], book) for book, held in books.items() if held[side][0] <= middle * OUTLIER),
                        key=lambda offer: (-offer[0], order.index(offer[1])))
        top.append([dict(odds=odds, book=BOOKS[book]) for odds, book in offers[:3]])
    if not 0.97 <= sum(1 / offers[0]["odds"] for offers in top) <= 1.25:
        return None
    base = [reference[side][0] for side in SIDES] if reference else [median(h[s][0] for h in books.values()) for s in SIDES]
    move = None
    if reference and all(reference[side][1] for side in SIDES):
        move = [round((reference[side][0] / reference[side][1] - 1) * 100, 1) for side in SIDES]
    read = min(min(held[side][2] for side in SIDES) for held in books.values())
    return dict(top=top, books=len(books), chance=[round(value, 4) for value in fair_chances(base)], move=move, readAt=stamp(read))


def pages(get, path, **filters):
    for page in range(MAX_PAGES):
        status, body = get(path, dict(filters, limit=200, offset=page * 200))
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise ValueError(f"Read refused ({status})")
        yield from body["results"]
        if not body.get("next"):
            return
    raise ValueError("Too many pages")


def upcoming(get, league, now):
    found, unknown = [], set()
    clubs = league["clubs"]
    for event in pages(get, "/api/v2/events/", league_id=league["id"], date_from=str(now.date()),
                       date_to=str((now + timedelta(days=DAYS)).date())):
        kickoff = instant(event.get("event_date"))
        if (event.get("league_id") != league["id"] or event.get("status") in UPCOMING_BLOCK or event.get("replaced_by")
                or not kickoff or not now < kickoff <= now + timedelta(days=DAYS)):
            continue
        sides = [clubs.get(str(event.get(side + "_team_id"))) for side in ("home", "away")]
        if None in sides:
            unknown.add(event["id"])
            continue
        found.append((event["id"], kickoff, *sides))
    return found, unknown


def still_good(match, now):
    kickoff, read = instant(match.get("kickoff")), instant(match.get("readAt"))
    return bool(kickoff and read and now < kickoff and now - read <= allowed_age(kickoff - now))


def build(get, clubs, now, previous=(), margins=None):
    """One file for all five leagues. A failed read keeps that match's last good odds while they are still fresh.
    With margins, each bookmaker's margin on the same reading is noted there (bookmaker_margins.py)."""
    last = {(m["league"], m["home"], m["away"]): m for m in previous if still_good(m, now)}
    matches, report = [], dict(matches=0, priced=0, kept=0, no_odds=0, unknown_clubs=0, failed=0, leagues_failed=0)
    for name, league in clubs["leagues"].items():
        try:
            events, unknown = upcoming(get, league, now)
        except (ValueError, SourceError):
            report["leagues_failed"] += 1
            kept = [m for m in last.values() if m["league"] == name]
            matches += kept
            report["kept"] += len(kept)
            continue
        report["unknown_clubs"] += len(unknown)
        for event_id, kickoff, home, away in events:
            report["matches"] += 1
            key = dict(league=name, home=home["club"], away=away["club"])
            try:
                rows = list(pages(get, "/api/v2/odds/", event_id=event_id, is_live="false", market="1x2"))
                priced = price_match(rows, event_id, kickoff, now)
            except (ValueError, SourceError):
                report["failed"] += 1
                held = last.get(tuple(key.values()))
                if held:
                    matches.append(held)
                    report["kept"] += 1
                continue
            if margins is not None and priced is not None:
                bookmaker_margins.note(margins, event_id, name, kickoff, bookmaker_margins.reading(rows, event_id, kickoff, now), now)
            if priced is None:
                report["no_odds"] += 1
                continue
            matches.append(dict(key, kickoff=stamp(kickoff), **priced))
            report["priced"] += 1
    matches.sort(key=lambda m: (m["kickoff"], m["league"], m["home"]))
    return dict(schema=1, checkedAt=stamp(now), matches=matches), report


def due(previous, now):
    """Every run when a match is within 48 hours, otherwise once an hour."""
    checked = instant((previous or {}).get("checkedAt"))
    if checked is None or now - checked >= timedelta(minutes=55):
        return True
    near = [instant(m.get("kickoff")) for m in previous.get("matches", [])]
    return any(k and now < k <= now + timedelta(hours=48) for k in near) and now - checked >= timedelta(minutes=10)


def read_previous():
    try:
        with urllib.request.urlopen(f"{PUBLIC_URL}?at={int(datetime.now().timestamp())}", timeout=10) as reply:
            data = json.load(reply)
        return data if data.get("schema") == 1 else {}
    except (OSError, ValueError):
        return {}


def upload(body):
    from vercel import blob
    blob.sync.put_blob(PATHNAME, body, access="public", content_type="application/json", allow_overwrite=True,
                       add_random_suffix=False, cache_control_max_age=60)


def main(argv):
    now = datetime.now(timezone.utc)
    previous = read_previous()
    if "--force" not in argv and not due(previous, now):
        print("Match odds board: not due yet.")
        return 0
    store = margins = None
    try:
        from soccer_data_feed import PrivateStore
        store = PrivateStore()
        margins = bookmaker_margins.load(store)
    except Exception as error:  # the odds board never waits for the margins
        print(f"::warning::Bookmaker margins could not be opened: {type(error).__name__}")
    board, report = build(client(), json.loads(CLUBS.read_text(encoding="utf-8")), now, previous.get("matches", []), margins)
    print("Match odds board:", json.dumps(report))
    if report["leagues_failed"] == 5 or (report["matches"] and report["failed"] == report["matches"]):
        print("::error::No match odds could be read; the last file stays.")
        return 1
    if report["unknown_clubs"]:
        print(f"::warning::{report['unknown_clubs']} matches have a club missing from match-odds-clubs.json.")
    body = json.dumps(board, ensure_ascii=False, separators=(",", ":")).encode()
    if "--out" in argv:
        Path(argv[argv.index("--out") + 1]).write_bytes(body)
        return 0
    if not os.environ.get("BLOB_READ_WRITE_TOKEN"):
        print("::error::No storage token; nothing published.")
        return 1
    upload(body)
    if margins:
        try:
            found = bookmaker_margins.publish(store, margins, now)
            print("Bookmaker margins:", json.dumps({name: dict(matches=group["matches"], books=len(group["books"])) for name, group in found["groups"].items()}))
            seen = Counter(book for match in margins.values() for book in match["books"])
            print("Matches read per bookmaker, last day before kick-off:", json.dumps(dict(sorted(seen.items())), ensure_ascii=False), "of", len(margins))
        except Exception as error:
            print(f"::error::Bookmaker margins were not saved: {type(error).__name__}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
