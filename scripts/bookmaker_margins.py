"""How much margin each UK bookmaker builds into match odds, from the odds match_odds_board.py already reads.

No extra reads. Each match counts once, at our last reading in the day before kick-off.
Early odds are left out: bookmakers price days ahead with a bigger margin and we reread them less often. We keep each bookmaker's
margin and how many of the three outcomes it had the best odds on, never the odds. The public file holds averages only.
"""
from __future__ import annotations

import json
import os
from datetime import timedelta
from statistics import mean, median

PATHNAME = "bookmaker-margins/football.json"
STATE = "bookmaker-margins-v1/state.json"
WINDOW = 45            # days of matches in the averages
MIN_SHARE = 0.6        # a bookmaker must price this share of a group's matches to be ranked
LAST = timedelta(hours=24)          # only readings this close to kick-off count
TOGETHER = timedelta(minutes=10)     # a bookmaker's three odds must be read within this of each other
MIN_GROUP = 8          # fewest matches before a league gets its own table


def together(held):
    times = [read for _, _, read in held.values()]
    return max(times) - min(times) <= TOGETHER


def reading(rows, event_id, kickoff, now):
    """{bookmaker: [margin %, outcomes with the best odds]} for one match, or {} when too few can be read."""
    import match_odds_board as board
    limit = now - board.allowed_age(kickoff - now)
    books = {book: [held[s][0] for s in board.SIDES] for book, held in board.quotes(rows, event_id).items()
             if book != board.REFERENCE and min(held[s][2] for s in board.SIDES) >= limit and together(held)}
    if len(books) < board.MIN_BOOKS:
        return {}
    middle = [median(odds[i] for odds in books.values()) for i in range(3)]
    books = {book: odds for book, odds in books.items() if all(o <= m * board.OUTLIER for o, m in zip(odds, middle))}
    margins = {book: (sum(1 / o for o in odds) - 1) * 100 for book, odds in books.items()}
    books = {book: odds for book, odds in books.items() if 0 <= margins[book] <= 25}
    if len(books) < board.MIN_BOOKS:
        return {}
    best = [max(odds[i] for odds in books.values()) for i in range(3)]
    return {board.BOOKS[book]: [round(margins[book], 3), sum(o == b for o, b in zip(odds, best))] for book, odds in books.items()}


def note(state, event_id, league, kickoff, books, now):
    """The last reading in the day before kick-off replaces the one before it."""
    import match_odds_board as board
    if books and now < kickoff <= now + LAST:
        state[str(event_id)] = dict(league=league, kickoff=board.stamp(kickoff), at=board.stamp(now), books=books)


def table(matches):
    """Average margin per bookmaker. Each is compared with the others on the same matches, so missing a cheap or dear match changes nothing."""
    level = [mean(margin for margin, _ in m["books"].values()) for m in matches]
    overall = mean(level)
    out = []
    for book in {name for m in matches for name in m["books"]}:
        seen = [(m["books"][book], average) for m, average in zip(matches, level) if book in m["books"]]
        if len(seen) < MIN_SHARE * len(matches):
            continue
        gap = mean(found[0] - average for found, average in seen)
        out.append(dict(book=book, margin=round(overall + gap, 2), best=round(100 * sum(found[1] for found, _ in seen) / (3 * len(seen))), matches=len(seen)))
    return sorted(out, key=lambda row: (row["margin"], row["book"]))


def summary(state, now):
    import match_odds_board as board
    for key in [k for k, m in state.items() if board.instant(m["kickoff"]) < now - timedelta(days=WINDOW)]:
        del state[key]
    groups = {"all": list(state.values())}
    for match in state.values():
        groups.setdefault(match["league"], []).append(match)
    tables = {name: dict(matches=len(found), books=table(found)) for name, found in groups.items() if len(found) >= MIN_GROUP}
    days = sorted(m["kickoff"][:10] for m in state.values())
    return dict(schema=1, checkedAt=board.stamp(now), first=days[0] if days else None, last=days[-1] if days else None, groups=tables)


def load(store):
    saved = store.get(STATE)
    # Readings saved before 24 Dec 2026 have no time on them and could be days early.
    return {key: match for key, match in saved["matches"].items() if match.get("at")} if saved else {}


def publish(store, state, now):
    out = summary(state, now)
    store.put(STATE, dict(schema=1, matches=state))
    if "all" in out["groups"] and os.environ.get("BLOB_READ_WRITE_TOKEN"):
        from vercel import blob
        blob.sync.put_blob(PATHNAME, json.dumps(out, separators=(",", ":")).encode(), access="public", content_type="application/json",
                           allow_overwrite=True, add_random_suffix=False, cache_control_max_age=300)
    return out
