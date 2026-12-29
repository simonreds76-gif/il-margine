"""Private odds drop lab: read the archive, rebuild every consensus move and score it.

Paper only. Nothing here places a bet, publishes or alerts. The public log gets
counts; the full report is a private file. The rules being tested are fixed in
docs/research/odds-drop-verdict-v1.md and must not be tuned on the test matches.
"""
import bisect
import functools
import gzip
import json
import math
import os
import random
import re
import statistics
import sys
import tempfile
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

import odds_drop as d
import odds_drop_steam as steam
import odds_drop_worker as w

FIRST_DAY = "2026-12-23"
# Matches kicking off from here were not played when the rules were fixed.
TEST_FROM = datetime(2026, 12, 24, 5, tzinfo=w.UK).timestamp()
GRACE = 420  # a book's odds stand this long after their last receipt
CLOSE_WITHIN = 900  # a closing quote must have been seen this near to kick-off
SIDES = {"1x2": 3, "asian_handicap": 2, "totals": 2}
METHODS = ("proportional", "power", "shin")
MAIN = "power"
DELAYS = (0, 60, 300)
BAND = (1.5, 4.0)
MIN_EDGE = 0.01  # rules v1 and v2
V3_EDGE = 0.02  # rule v3, registered 24 Dec 2026: the one change to v2
V3_FROM = datetime(2026, 12, 25, 5, tzinfo=w.UK).timestamp()  # rule v3 is tested on matches kicking off from here
V4_FROM = datetime(2026, 12, 26, 15, tzinfo=w.UK).timestamp()  # rule v4 is tested on matches kicking off from here
V4_BOOKS = 4  # books that must have moved
V4_STEP = 0.03  # goals by which the match itself must have moved since before the drop
V4_WINDOW = (300, 100 * 60)  # seconds to kick-off in which a money move is announced
LOOKBACK = 6 * 3600
SOFT_LAGS = (0, 300, 900)
BOOK_GROUPS = {
    **dict.fromkeys(("pinnacle", "sbo", "sbobet", "betinasia"), "Sharp"),
    **dict.fromkeys(("betfairexchange", "matchbook"), "Exchange"),
    **dict.fromkeys(
        ("bet365", "william-hill", "williamhill", "ladbrokes", "paddypower", "skybet", "betfred", "unibetuk", "unibet", "betvictor",
         "grosvenor", "888sport", "betfair", "virginbet"),
        "UK",
    ),
    **dict.fromkeys(
        ("sisal", "snai", "goldbet", "lottomatica", "eurobetit", "bet365it", "betflagit", "planetwin365", "williamhillit",
         "sisal.it", "snai.it", "goldbet.it", "eurobet.it"),
        "Italy",
    ),
}
# Words that do not tell two clubs apart, and words that make it a different side of the club.
NOISE = frozenset("fc cf sc ac afc cfc club cd ud sd as ss us sv fk if bk the de calcio".split())
# Books asked for in the timed odds history; the plan decides which of them answer.
CANDIDATES = ("bet365", "pinnacle", "sbobet", "williamhill", "unibet", "virginbet", "paddypower", "ladbrokes", "sisal.it", "snai.it", "goldbet.it", "eurobet.it")
MAX_PULLS = 200
OTHER_SIDE = frozenset("w women femenino femminile ii b reserves res u17 u18 u19 u20 u21 u23".split())


def fair(prices, method=MAIN):
    """Margin-free chances from one book's odds on every side of a market."""
    raw = [1 / p for p in prices]
    total = sum(raw)
    if method == "proportional" or abs(total - 1) < 1e-9:
        return [r / total for r in raw]
    if method == "power":
        lo, hi = (1.0, 8.0) if total > 1 else (0.05, 1.0)
        for _ in range(60):
            k = (lo + hi) / 2
            lo, hi = (k, hi) if sum(r**k for r in raw) > 1 else (lo, k)
        out = [r**k for r in raw]
    else:  # Shin: the margin is charged more on the outsiders
        if total <= 1:
            return [r / total for r in raw]

        def chances(z):
            return [(math.sqrt(z * z + 4 * (1 - z) * r * r / total) - z) / (2 * (1 - z)) for r in raw]

        lo, hi = 0.0, 0.5
        for _ in range(60):
            z = (lo + hi) / 2
            lo, hi = (z, hi) if sum(chances(z)) > 1 else (lo, z)
        out = chances(z)
    scale = sum(out)
    return [x / scale for x in out]


def last_scan(scans, t):
    """The match's latest known receipt at or before t, from any book on any line."""
    if not scans:
        return None
    i = bisect.bisect_right(scans, t)
    return scans[i - 1] if i else None


def standing(runs, t, grace=GRACE, last_scan=None):
    """A book's odds on a line at time t, or None if it was not quoting then.
    Rule v2 passes last_scan: a book that was not on this line at the match's latest scan has left it,
    however recent its last receipt. Rule v1 counted it for the whole grace period."""
    i = bisect.bisect_right(runs, t, key=lambda r: r[0])
    if not i:
        return None
    _, end, prices = runs[i - 1]
    if last_scan is not None and end < last_scan - 1:
        return None
    return prices if t <= end + grace else None


def market_at(books, market, side, t, grace=GRACE, scans=None):
    """Each book's odds on the side at t, with its margin and fair chance by method."""
    out = []
    seen = last_scan(scans, t)
    for book, runs in sorted(books.items()):
        prices = standing(runs, t, grace, seen)
        if not prices or len(prices) != SIDES.get(market) or side not in prices:
            continue
        names = sorted(prices)
        values = [prices[n] for n in names]
        if min(values) <= 1:
            continue
        i = names.index(side)
        out.append(
            {
                "book": book,
                "odds": prices[side],
                "margin": sum(1 / v for v in values) - 1,
                "fair": {m: fair(values, m)[i] for m in METHODS},
            }
        )
    return out


def opportunity(quotes):
    """The best odds on offer against the fair chance taken from the OTHER books."""
    if len(quotes) < 3:
        return None
    best = max(quotes, key=lambda q: (q["odds"], q["book"]))
    others = [q for q in quotes if q is not best]
    p = {m: statistics.median(q["fair"][m] for q in others) for m in METHODS}
    return {
        "book": best["book"],
        "odds": best["odds"],
        "margin": best["margin"],
        "books": len(quotes),
        "p": p,
        "edge": {m: best["odds"] * p[m] - 1 for m in METHODS},
    }


def verdict(opp, period, to_kickoff, moved, bar=MIN_EDGE):
    """Bet, Watch or Skip for one consensus move from what the board shows now. Fixed v1.
    bar is how far above fair the best odds must be for a Bet: 1% in rules v1 and v2, 2% in rule v3."""
    p = opp["p"][MAIN]
    edge = opp["edge"][MAIN]
    out = {"fair": round(1 / p, 3), "minimum": round((1 + bar) / p, 3), "edge": round(100 * edge, 1)}

    def say(call, grade, reason):
        return dict(out, verdict=call, grade=grade, reason=reason)

    if to_kickoff < 120:
        return say("Skip", "D", "Under two minutes to kick-off.")
    if not BAND[0] <= opp["odds"] <= BAND[1]:
        return say("Skip", "D", "Best odds are outside 1.50 to 4.00, where fair odds are least reliable.")
    if edge <= -MIN_EDGE:
        return say("Skip", "D", f"Best odds {opp['odds']} are {-out['edge']}% under fair odds {out['fair']}: the move is already in the odds.")
    if edge < bar or period != "full_time":
        why = (
            "Half-time market: judged on the close only." if period != "full_time"
            else "Best odds are within 1% of fair." if edge < MIN_EDGE
            else f"Best odds are under {bar:.0%} above fair."
        )
        return say("Watch", "C", f"{why} Bet only at {out['minimum']} or better.")
    strong = opp["margin"] < 0.06 and moved >= 4
    return say(
        "Bet",
        "A" if strong else "B",
        f"{opp['book']} still offers {opp['odds']} against fair odds {out['fair']} from the other books ({out['edge']}% above)."
        + (" Low margin and four or more books moved." if strong else ""),
    )


def timeline(chart_rows, wanted, scans=None):
    """Book by book runs of odds for each wanted (event, kickoff, market, period, line).
    With scans, also fills {event: every known receipt time of that match, any book, any line}."""
    out = {}
    matches = {key[0] for key in wanted}
    times = {}
    for series, start, end, prices in chart_rows:
        try:
            key = json.loads(series)
            _, event, kickoff, book, market, period, line = key
            if scans is not None and event in matches:
                times.setdefault(event, set()).update((float(start), float(end)))
            found = {s: float(v) for s, v in json.loads(prices).items()}
        except (ValueError, TypeError):
            continue
        key = (event, round(kickoff), market, period, line)
        if key in wanted:
            out.setdefault(key, {}).setdefault(book, []).append((start, end, found))
    for books in out.values():
        for runs in books.values():
            runs.sort(key=lambda r: r[0])
    if scans is not None:
        scans.update({event: sorted(found) for event, found in times.items()})
    return out


def shape(wave, books, side):
    """Fresh low: most moved books are now under their lowest odds of the hours before.
    Pullback: the odds had been this low already, drifted out and came back."""
    t = wave["detected"]
    fresh = seen = 0
    for b in wave["books"]:
        runs = books.get(b["book"]) or []
        earlier = [
            p[side]
            for start, end, p in runs
            if side in p and end >= t - LOOKBACK and start <= t - steam.WINDOW
        ]
        if not earlier or runs[0][0] > t - 3600:
            continue
        seen += 1
        fresh += b["price"] < min(earlier) - 1e-9
    if seen < 2:
        return "short history"
    return "fresh low" if fresh * 2 > seen else "pullback"


def confirmations(waves):
    """Waves on the same team in the other of 1X2 and handicap, by event and period."""
    seen = {}
    for x in waves:
        event, _, market, period, _, side = x["sel"]
        if market in ("1x2", "asian_handicap") and side in ("home", "away"):
            seen.setdefault((event, period, side), []).append((market, x["detected"]))
    return seen


def close_of(books, market, side, kickoff, now, scans=None):
    """Margin-free closing chance of the six books on this line, or None."""
    closing = market_at(books, market, side, kickoff, CLOSE_WITHIN, scans) if kickoff <= now else []
    if len(closing) < 2:
        return None
    return {m: statistics.median(q["fair"][m] for q in closing) for m in METHODS}


TURN_GAP = 300  # moves on a match closer together than this are one burst, not a turn
SWING = 3600  # a move the other way this recently means the match is still swinging
NO_SIDE = {"way": None, "turn": "no team backed", "later": "no team backed", "swing": "no team backed"}


def turns(waves):
    """For each full-time 1X2 or handicap move on a team: which team it backs, how it sits against the last
    earlier such move on the match (known at the time), and whether a later move went the other way
    (hindsight: for study only, never for a rule)."""
    by = {}
    for n, x in enumerate(waves):
        event, _, market, period, _, side = x["sel"]
        if period == "full_time" and market in ("1x2", "asian_handicap") and side in ("home", "away"):
            by.setdefault(event, []).append((x["detected"], side, n))
    out = {}
    for seq in by.values():
        seq.sort()
        for at, way, n in seq:
            earlier = [w for t, w, _ in seq if t <= at - TURN_GAP]
            later = [w for t, w, _ in seq if t >= at + TURN_GAP]
            out[n] = {
                "way": way,
                "turn": "1) first move on the match" if not earlier
                else "2) same way as the last move" if earlier[-1] == way
                else "3) against the last move",
                "later": "2) a later move went the other way" if any(w != way for w in later) else "1) no later move the other way",
                "swing": "2) a move the other way in the last hour"
                if any(w != way for t, w, _ in seq if at - SWING <= t <= at - TURN_GAP)
                else "1) no move the other way in the last hour",
            }
    return out


def both_sides(rows):
    """(matches where the Bets back both teams, matches with a Bet on a team)."""
    ways = {}
    for r in rows:
        if r["verdict"] == "Bet" and r["way"]:
            ways.setdefault(r["match"], set()).add(r["way"])
    return sum(len(v) == 2 for v in ways.values()), len(ways)


def score(waves, lines, results, events, now, scans=None, strict=False):
    """One row per wave and entry delay. Counts what could not be scored.
    strict is rule v2: only books on the line at the match's latest scan count, for the bet, the fair odds and the close.
    Without it (rule v1) each row still says whether its best book had already left the line."""
    rows, missed = [], {"no chart": 0, "under three books": 0, "no close on that line": 0}
    confirmed = confirmations(waves)
    turned = turns(waves)
    for number, x in enumerate(waves):
        event, kickoff, market, period, line, side = x["sel"]
        books = lines.get((event, round(kickoff), market, period, line))
        if not books:
            missed["no chart"] += 1
            continue
        t0 = x["detected"]
        seen = (scans or {}).get(event)
        use = seen if strict else None
        close = close_of(books, market, side, kickoff, now, use)
        result = results.get(event) if kickoff <= now else None
        after = sorted(b["after"] for b in x["books"])
        other = [
            1
            for mk, at in confirmed.get((event, period, side), [])
            if mk != market and t0 - 1800 <= at <= t0
        ]
        base = {
            "wave": number,
            "match": event,
            "test": kickoff >= TEST_FROM,
            "test3": kickoff >= V3_FROM,
            "market": market,
            "period": period,
            "timing": steam.time_band(kickoff - t0),
            "size": steam.size_band(x["median"]),
            "moved": str(min(len(x["books"]), 5)) + ("+" if len(x["books"]) >= 5 else ""),
            "speed": "under 1 min" if after[2] < 60 else "1 to 5 min" if after[2] < 300 else "5 to 15 min",
            "leader": x["leaders"][0] if len(x["leaders"]) == 1 else "tie",
            "shape": shape(x, books, side),
            "agree": ("yes" if other else "no") if market in ("1x2", "asian_handicap") else "totals",
            "league": events.get(event, {}).get("league", "unknown"),
            "closed": close is not None,
            **turned.get(number, NO_SIDE),
        }
        scored = False
        for delay in DELAYS:
            t = t0 + delay
            opp = opportunity(market_at(books, market, side, t, scans=use)) if t < kickoff else None
            if not opp:
                continue
            scored = True
            gone = bool(seen) and not strict and opp["book"] not in {q["book"] for q in market_at(books, market, side, t, scans=seen)}
            call = verdict(opp, period, kickoff - t, len(x["books"]))
            third = verdict(opp, period, kickoff - t, len(x["books"]), V3_EDGE)
            profit = None
            if result and period == "full_time":
                profit = steam.settle(market, line, side, result[0], result[1], opp["odds"])
            rows.append(
                dict(
                    base,
                    delay=delay,
                    odds=opp["odds"],
                    band="1.50 to 4.00" if BAND[0] <= opp["odds"] <= BAND[1] else "under 1.50" if opp["odds"] < BAND[0] else "over 4.00",
                    margin="under 6%" if opp["margin"] < 0.06 else "6% or more",
                    edge=opp["edge"],
                    clv={m: opp["odds"] * close[m] - 1 for m in METHODS} if close else None,
                    profit=profit,
                    verdict=call["verdict"],
                    grade=call["grade"],
                    verdict3=third["verdict"],
                    grade3=third["grade"],
                    gone=gone,
                    # What the paper record on the desk needs for each Bet.
                    kickoff=kickoff,
                    taken=t,
                    book=opp["book"],
                    sel=(market, period, line, side),
                    fair=call["fair"],
                    minimum=call["minimum"],
                    close_fair=round(1 / close[MAIN], 3) if close else None,
                    final=result,
                )
            )
        if not scored:
            missed["under three books"] += 1
        elif not close and kickoff <= now:
            missed["no close on that line"] += 1
    return rows, missed


@functools.lru_cache(maxsize=None)
def words(name):
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().casefold()
    found = frozenset(re.findall(r"[a-z0-9]+", text))
    return found - NOISE - OTHER_SIDE, found & OTHER_SIDE


def same_team(a, b):
    (name_a, side_a), (name_b, side_b) = words(a), words(b)
    if side_a != side_b or not name_a or not name_b:
        return False
    shared = name_a & name_b
    return bool(shared) and (shared in (name_a, name_b) or 2 * len(shared) >= len(name_a | name_b))


def link(ours, theirs):
    """Our match to the book feed's match: both teams and the kick-off, and only if one fits."""
    slots = {}
    for number, (home, away, kickoff) in theirs.items():
        slots.setdefault(int(kickoff // 600), []).append((number, home, away, kickoff))
    out = {}
    for event, e in ours.items():
        if not e.get("home") or not e.get("away") or not e.get("kickoff"):
            continue
        slot = int(e["kickoff"] // 600)
        found = [
            number
            for near in (slot - 1, slot, slot + 1)
            for number, home, away, kickoff in slots.get(near, [])
            if abs(kickoff - e["kickoff"]) <= 600 and same_team(e["home"], home) and same_team(e["away"], away)
        ]
        if len(found) == 1:
            out[event] = found[0]
    return out


def soft_lines(rows):
    """Other books' odds by (match, book, market, line), each side as (time the book changed it, odds)."""
    out = {}
    for r in rows:
        try:
            market, odds = r["market"], float(r["decimal_odds"])
            at = datetime.fromisoformat(str(r["updated_at"]).replace("Z", "+00:00")).timestamp()
            if market == "1x2":
                key = ("1x2", "")
            elif market == "asian_handicap":
                key = ("asian_handicap", d.line_text(r["line"]))
            elif market.startswith("over_under"):
                key = ("totals", d.line_text(r["line"]))
            else:
                continue
            side = str(r["outcome"]).casefold()
            where = (r["event_id"], r["bookmaker_slug"], *key)
        except (KeyError, ValueError, TypeError, ArithmeticError):
            continue
        if odds > 1 and r.get("active", True):
            out.setdefault(where, {}).setdefault(side, []).append((at, odds))
        elif "active" in r:
            # A suspended price: from here the book is not offering this side.
            out.setdefault(where, {}).setdefault(side, []).append((at, None))
    for sides in out.values():
        for series in sides.values():
            series.sort(key=lambda x: x[0])
    return out


def soft_at(series, t):
    i = bisect.bisect_right(series, t, key=lambda x: x[0])
    return series[i - 1][1] if i else None


def live_odds(sides, side, t, kickoff, flagged=False):
    """A book's odds on a side at t, only if the line is provably still on offer:
    the book changed it in the half hour before, or changes it again before kick-off.
    A flagged feed marks suspended prices itself, so its standing odds are taken as they are."""
    odds = soft_at(sides.get(side, []), t)
    if not odds:
        return None
    if flagged:
        return odds
    times = [at for series in sides.values() for at, _ in series]
    recent = any(t - 1800 <= at <= t for at in times)
    later = any(t < at <= kickoff for at in times)
    return odds if recent or later else None


def main_line(lines, t, kickoff, flagged=False):
    """The line a book treats as its main one at t: both sides live and nearest to each other."""
    best = None
    for line, sides in lines.items():
        found = [live_odds(sides, side, t, kickoff, flagged) for side in sorted(sides)]
        if len(found) == 2 and all(found):
            gap = abs(found[0] - found[1])
            if best is None or gap < best[0]:
                best = (gap, line)
    return best[1] if best else None


def score_soft(waves, lines, soft, linked, results, now, flagged=False, scans=None):
    """Each other book's odds after a full-time move against the six books' fair odds at that moment."""
    offers = {}
    for (number, book, market, line), sides in soft.items():
        offers.setdefault((number, market), {}).setdefault(book, {})[line] = sides
    rows, joined, left = [], set(), 0
    for x in waves:
        event, kickoff, market, period, line, side = x["sel"]
        books = lines.get((event, round(kickoff), market, period, line))
        if period != "full_time" or event not in linked or not books:
            continue
        joined.add(event)
        seen = (scans or {}).get(event)
        close = close_of(books, market, side, kickoff, now, seen)
        result = results.get(event)
        for lag in SOFT_LAGS:
            t = x["detected"] + lag
            asian = market_at(books, market, side, t, scans=seen) if t < kickoff else []
            if len(asian) < 3:
                continue
            p = statistics.median(q["fair"][MAIN] for q in asian)
            same = {q["book"]: q["odds"] for q in asian}.get("sbobet")
            for book, by_line in sorted(offers.get((linked[event], market), {}).items()):
                if line not in by_line or not soft_at(by_line[line].get(side, []), t):
                    continue
                odds = live_odds(by_line[line], side, t, kickoff, flagged)
                if not odds or (market != "1x2" and main_line(by_line, t, kickoff, flagged) != line):
                    left += 1
                    continue
                edge = odds * p - 1
                rows.append(
                    {
                        "match": event,
                        "test": kickoff >= TEST_FROM,
                        "book": book,
                        "group": BOOK_GROUPS.get(book, "Other"),
                        "market": market,
                        "lag": lag,
                        "above": edge >= MIN_EDGE,
                        "wild": abs(edge) > 0.25,
                        # Signed: above zero means this feed still shows SBO at longer odds than the desk does.
                        "twin": odds / same - 1 if book in ("sbo", "sbobet") and same else None,
                        "clv": {MAIN: odds * close[MAIN] - 1} if close else None,
                        "profit": steam.settle(market, line, side, result[0], result[1], odds) if result else None,
                    }
                )
    return rows, len(joined), left


def soft_section(rows, joined, total, left, title="UK, Italian and other books after a move (football, full-time)", note=""):
    names = {0: "at the move", 300: "five minutes later", 900: "fifteen minutes later"}
    twins = [abs(r["twin"]) for r in rows if r["twin"] is not None]
    by_lag = "; ".join(
        f"{names[lag]} {100 * statistics.median(found):+.1f}% ({sum(x > 0.01 for x in found)} longer, {sum(x < -0.01 for x in found)} shorter, of {len(found)})"
        for lag in SOFT_LAGS
        for found in [[r["twin"] for r in rows if r["twin"] is not None and r["lag"] == lag]]
        if found
    )
    out = [
        "",
        "# " + title,
        "",
        f"Matches joined to the book feed: {joined} of {total} with a full-time move. "
        "Odds are each book's own at that moment, by the time the feed says the book changed them. Above fair means 1% or more over the six books' fair odds at that moment. "
        "Exchange odds are before commission." + note,
        f"Left out as not provably on offer or not the book's main line: {left}. "
        f"Odds more than 25% away from fair (a mismatched line): {sum(r['wild'] for r in rows)} of {len(rows)}, also left out.",
        "Two checks on the join itself. SBO is in both feeds: its odds here against its odds on the desk differ by a median of "
        + (f"{100 * statistics.median(twins):.1f}% over {len(twins)} readings." if twins else "n/a (no readings).")
        + (" By time, this feed's SBO against the desk's: " + by_lag + ". If this feed is longer and the gap closes with time, the feed is late; if it goes both ways, the join is wrong." if by_lag else "")
        + " And the Sharp row is the control: Pinnacle and SBO should sit at about fair. If they show a big gain, the join or the feed's timing is wrong and no row here can be trusted.",
    ]
    rows = [r for r in rows if not r["wild"]]
    head = ["", "| Book | Moves | Matches | With close | Against the close | Settled | ROI on results |", "|---|---|---|---|---|---|---|"]

    def listed(part, field, values):
        found = []
        for name in values:
            mine = [r for r in part if r[field] == name]
            if mine:
                above = [r for r in mine if r["above"]]
                tag = (name + " (" + mine[0]["group"] + ")" if field == "book" else str(name)) + f": {len(above)} of {len(mine)} above fair"
                found.append(line(tag, summarise(above)))
        return found

    for label, part in (("Test matches", [r for r in rows if r["test"]]), ("Earlier matches (first look, nothing tuned on them)", [r for r in rows if not r["test"]])):
        out += ["", f"## {label}"]
        if not part:
            out += ["", "No odds from other books yet."]
            continue
        for lag in SOFT_LAGS:
            at = [r for r in part if r["lag"] == lag]
            for r in at:
                r["cell"] = r["group"] + ", " + r["market"]
            out += ["", f"**Odds above fair {names[lag]}, and how those did, by kind of book**"] + head
            out += listed(at, "group", sorted({r["group"] for r in at}))
            if lag == 300:
                out += ["", "**The same five minutes later, by kind of book and market**"] + head
                out += listed(at, "cell", sorted({r["cell"] for r in at}))
                out += ["", "**The same five minutes later, book by book**"] + head
                out += listed(at, "book", sorted({r["book"] for r in at}))
    return out


def catalogue_of(rows):
    """Market number to our market, line and sides: full-time result, goals totals and Asian handicap only."""
    kinds = {"1x2": "1x2", "totals": "over_under", "spreads": "asian_handicap"}
    names = {"1": "home", "x": "draw", "2": "away", "over": "over", "under": "under"}
    out = {}
    for r in rows:
        kind = kinds.get(str(r.get("marketType")).lower())
        if not kind or r.get("playerProp") or r.get("period") != "fulltime" or r.get("statType") != "score":
            continue
        if r.get("marketLength") != (3 if kind == "1x2" else 2):
            continue
        outcomes = r.get("outcomes")
        outcomes = json.loads(outcomes) if isinstance(outcomes, str) else outcomes or []
        sides = {str(o["outcomeId"]): names.get(str(o["outcomeName"]).casefold()) for o in outcomes}
        if sides and None not in sides.values():
            out[str(r["marketId"])] = {"market": kind, "line": None if kind == "1x2" else r["handicap"], "sides": sides}
    return out


def history_rows(doc, known):
    """One match's saved history as the rows soft_lines reads."""
    out = []
    for book, body in (doc.get("bookmakers") or {}).items():
        for number, market in ((body or {}).get("markets") or {}).items():
            spec = known.get(str(number))
            if not spec:
                continue
            for outcome, held in (market.get("outcomes") or {}).items():
                side = spec["sides"].get(str(outcome))
                for entries in ((held or {}).get("players") or {}).values() if side else ():
                    for e in entries if isinstance(entries, list) else [entries]:
                        out.append(
                            {
                                "bookmaker_slug": book,
                                "event_id": doc["fixtureId"],
                                "market": spec["market"],
                                "line": spec["line"],
                                "outcome": side,
                                "decimal_odds": e.get("price") or 0,
                                "updated_at": e.get("createdAt"),
                                "active": bool(e.get("active")),
                                "limit": e.get("limit"),
                            }
                        )
    return out


def limits(rows):
    """Per book: records that carry a stake limit, of all records."""
    out = {}
    for r in rows:
        have, total = out.get(r["bookmaker_slug"], (0, 0))
        out[r["bookmaker_slug"]] = (have + (r.get("limit") is not None), total + 1)
    return out


def day_done(day, now):
    """A day's fixture list is metered and read once, so only after every match of that UTC day has finished."""
    return now > datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() + 28 * 3600


def timed_history(target, catalogue_file, now):
    """Returns pull(our matches) -> (rows, fixtures) from the paid feed's free, timed odds history.
    Fixture lists are metered: one per finished day, kept for good. Histories are kept too, so nothing is asked twice."""

    def pull(ours):
        try:
            import oddspapi_backfill as bf

            key = os.environ.get("ODDSPAPI_API_KEY", "").strip()
            if not key:
                raise bf.Stop("no key")
            root = Path(target) / "oddspapi"
            known = catalogue_of(bf.as_rows(bf.read_gz(Path(catalogue_file))["body"]))
            client = bf.Client(key)
            status, account = client.get("/account", bf.GAP_LIST)
            plans = [
                (int(p.get("request_limit") or 0), int(p.get("request_count") or 0))
                for p in ((account or {}).get("subscriptions") or [] if status == 200 else [])
                if p.get("is_active") and bf.FOOTBALL_SPORT in (p.get("sport_ids") or [])
            ]
            # Metered calls left on the football plan with the most room, or None if the account could not be read.
            left = max((limit - used for limit, used in plans), default=None)
            print(f"Timed history account: read {status}, football plans {len(plans)}, limits {[p[0] for p in plans]}, used {[p[1] for p in plans]}.", flush=True)
            fixtures, cuts, read = {}, {}, 0
            for day in sorted({datetime.fromtimestamp(e["kickoff"], timezone.utc).date() for e in ours.values() if e.get("kickoff")}):
                file = root / "lists" / f"{day}.json.gz"
                if not file.exists():
                    # A list that failed twice is not asked again: each try is a metered call.
                    tried_file = root / "lists" / "failed.json"
                    tried = json.loads(tried_file.read_text("utf8")) if tried_file.exists() else {}
                    if tried.get(str(day), 0) >= 2 or not day_done(day, now) or left is None or not bf.can_spend(left - read, 1):
                        continue
                    try:
                        status, body = client.get(
                            "/fixtures", bf.GAP_LIST, sportId=bf.FOOTBALL_SPORT, statusId=2,
                            **{"from": f"{day}T00:00:00Z", "to": f"{day + timedelta(days=1)}T00:00:00Z"},
                        )
                    except bf.Stop as stop:
                        status, body = str(stop), None
                    read += 1
                    print(f"Timed history fixture list for {day}: {status}.", flush=True)
                    if status != 200 or not bf.as_rows(body):
                        tried[str(day)] = tried.get(str(day), 0) + 1
                        tried_file.parent.mkdir(parents=True, exist_ok=True)
                        tried_file.write_text(json.dumps(tried), encoding="utf8")
                        continue
                    bf.write_gz(file, {"body": body})
                for r in bf.as_rows(bf.read_gz(file)["body"]):
                    try:
                        fixtures[r["fixtureId"]] = (str(r["participant1Name"]), str(r["participant2Name"]), bf.when(r["startTime"]).timestamp())
                        cuts[r["fixtureId"]] = r.get("trueStartTime") or r["startTime"]
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
            linked = link(ours, fixtures)
            books_file = root / "books.json"
            books = json.loads(books_file.read_text("utf8")) if books_file.exists() else None
            pulled, halted = 0, False

            def ask(number, names):
                nonlocal halted
                try:
                    status, body = client.get("/historical-odds", bf.GAP_HISTORY, fixtureId=number, bookmakers=",".join(names))
                except bf.Stop as stop:
                    halted = halted or "refused" not in str(stop)
                    return "refused", {}
                return status, ((body or {}).get("bookmakers") or {}) if status == 200 else {}

            for event, number in sorted(linked.items()):
                file = root / "raw" / f"{number}.json.gz"
                if file.exists() or halted or pulled >= MAX_PULLS or ours[event]["kickoff"] + 3 * 3600 > now:
                    continue
                merged, answered = {"fixtureId": number, "bookmakers": {}}, False
                if books is None:
                    # Learn once which books the plan answers for, one at a time on a match that has some.
                    for name in CANDIDATES:
                        status, found = ask(number, [name])
                        answered = answered or status in (200, 404)
                        merged["bookmakers"].update(found)
                    if merged["bookmakers"]:
                        books = sorted(merged["bookmakers"])
                        books_file.parent.mkdir(parents=True, exist_ok=True)
                        books_file.write_text(json.dumps(books), encoding="utf8")
                else:
                    for i in range(0, len(books), 3):
                        status, found = ask(number, books[i : i + 3])
                        answered = answered or status in (200, 404)
                        merged["bookmakers"].update(found)
                if answered and not halted:
                    kept, _ = bf.trim(merged, cuts.get(number), set(known))
                    bf.write_gz(file, {"fixtureId": number, "bookmakers": kept["bookmakers"]})
                    pulled += 1
            rows = []
            for number in sorted(set(linked.values())):
                file = root / "raw" / f"{number}.json.gz"
                if file.exists():
                    rows += history_rows(bf.read_gz(file), known)
            print(
                f"Timed history: metered allowance left {left}, fixture lists read {read}, {len(linked)} of {len(ours)} matches joined, "
                f"{pulled} histories pulled, {len(rows):,} records, books answering: {', '.join(books or []) or 'none yet'}.",
                flush=True,
            )
            return rows, fixtures
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - no addresses, keys or reply text in a public log
            # A Stop carries fixed words from the history client: a status, never an address or a key.
            reason = str(exc) if type(exc).__name__ == "Stop" else type(exc).__name__
            print("Timed history left out this run (" + reason + ").", flush=True)
            return None

    return pull


def feed_fixtures(get, pages, first, last):
    found = {}
    for batch in pages(get, "/api/v2/events/", date_from=str(first), date_to=str(last)):
        for e in batch:
            try:
                found[int(e["id"])] = (str(e["home_team"]), str(e["away_team"]), datetime.fromisoformat(e["event_date"]).timestamp())
            except (KeyError, TypeError, ValueError):
                continue
    return found


def book_data(target, prices, today):
    """Saved odds of the other books and the feed's fixture list, kept in the private copy.
    None when either cannot be had: the rest of the report does not depend on it."""
    try:
        import football_book_prices as feed

        since = date.fromisoformat(FIRST_DAY) - timedelta(days=2)
        path = Path(target) / "fixtures.json"
        known = {int(k): tuple(v) for k, v in json.loads(path.read_text("utf8")).items()} if path.exists() else {}
        known.update(feed_fixtures(feed.client(), feed.pages, today - timedelta(days=2) if known else since, today + timedelta(days=2)))
        path.write_text(json.dumps(known, separators=(",", ":")), encoding="utf8")
        rows = []
        for folder in sorted(Path(prices).iterdir()):
            if folder.is_dir() and folder.name >= since.isoformat():
                for file in sorted(folder.glob("*.jsonl.gz")):
                    with gzip.open(file, "rt", encoding="utf8") as lines:
                        rows += [json.loads(text) for text in lines if text.strip()]
        print(f"Other books: {len(rows):,} saved odds changes, {len(known):,} fixtures listed.", flush=True)
        return rows, known
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - no addresses or reply text in a public log
        print("Other books left out this run (" + type(exc).__name__ + ").", flush=True)
        return None


def bucket(edge):
    return (
        "1) more than 4% short" if edge < -0.04
        else "2) short by 1 to 4%" if edge <= -MIN_EDGE
        else "3) about equal" if edge < MIN_EDGE
        else "4) more than 1% above"
    )


def interval(pairs, boot=400, seed=7):
    """95% range for a mean, drawing whole matches so one match's moves stay together."""
    by = {}
    for match, value in pairs:
        s = by.setdefault(match, [0.0, 0])
        s[0] += value
        s[1] += 1
    groups = list(by.values())
    if len(groups) < 8:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(boot):
        total = count = 0
        for s in rng.choices(groups, k=len(groups)):
            total += s[0]
            count += s[1]
        means.append(total / count)
    means.sort()
    return means[int(0.025 * boot)], means[int(0.975 * boot) - 1]


def summarise(rows, method=MAIN):
    priced = [(r["match"], r["clv"][method]) for r in rows if r["clv"]]
    settled = [(r["match"], r["profit"]) for r in rows if r["profit"] is not None]

    def mean(pairs):
        return 100 * sum(v for _, v in pairs) / len(pairs) if pairs else None

    def span(pairs):
        found = interval(pairs)
        return tuple(round(100 * x, 1) for x in found) if found else None

    return {
        "n": len(rows),
        "matches": len({r["match"] for r in rows}),
        "priced": len(priced),
        "clv": mean(priced),
        "clv_range": span(priced),
        "settled": len(settled),
        "roi": mean(settled),
        "roi_range": span(settled),
    }


def line(label, s):
    def pct(value, span):
        if value is None:
            return "n/a"
        return f"{value:+.1f}%" + (f" ({span[0]:+.1f} to {span[1]:+.1f})" if span else " (too few matches for a range)")

    return f"| {label} | {s['n']} | {s['matches']} | {s['priced']} | {pct(s['clv'], s['clv_range'])} | {s['settled']} | {pct(s['roi'], s['roi_range'])} |"


def table(title, groups, method=MAIN):
    out = [
        "",
        f"**{title}**",
        "",
        "| Group | Moves | Matches | With close | Against the close | Settled | ROI on results |",
        "|---|---|---|---|---|---|---|",
    ]
    out += [line(label, summarise(rows, method)) for label, rows in groups if rows]
    return out if len(out) > 5 else out[:3] + ["No moves yet."]


def split(rows, key):
    names = sorted({key(r) for r in rows})
    # A leading "1) " only sets the order of the rows.
    return [(re.sub(r"^\d\) ", "", str(n)), [r for r in rows if key(r) == n]) for n in names]


def league_groups(rows):
    count = {}
    for r in rows:
        count.setdefault(r["league"], set()).add(r["match"])
    big = {name for name, matches in count.items() if len(matches) >= 8}
    return split(rows, lambda r: r["league"] if r["league"] in big else "all leagues with under 8 matches")


def third_section(rows):
    """Rule v3 beside v2: the same moves and odds, a Bet needs 2% above fair. Its own test starts later."""
    at = [r for r in rows if r["delay"] == 60]
    out = ["", "## Rule v3 (registered 24 Dec: a Bet needs 2% above fair; tested on matches from 25 Dec 05:00 UK)", ""]
    out += table("The registered v3 test: verdicts one minute after the move, matches from 25 Dec 05:00 UK", split([r for r in at if r["test3"]], lambda r: r["verdict3"] + " " + r["grade3"]))
    out += table(
        "Rule v3 on matches before that (already seen when v3 was written, not part of its test)",
        split([r for r in at if not r["test3"]], lambda r: r["verdict3"] + " " + r["grade3"]),
    )
    return out


def section(name, rows, full):
    """Tables for one set of matches. `full` adds the exploratory splits."""
    out = ["", f"## {name}", ""]
    if not rows:
        return out + ["No scored moves yet."]
    at = {delay: [r for r in rows if r["delay"] == delay] for delay in DELAYS}
    names = {0: "at the move", 60: "one minute later", 300: "five minutes later"}
    out += table("Following every move at the best of the six odds", [(names[k], at[k]) for k in DELAYS])
    in_band = {k: [r for r in at[k] if r["band"] == "1.50 to 4.00"] for k in DELAYS}
    for delay in DELAYS:
        out += table(
            f"Best odds against fair odds from the other books, odds 1.50 to 4.00, {names[delay]}",
            split(in_band[delay], lambda r: bucket(r["edge"][MAIN])),
        )
    out += table(
        "The fixed verdicts, taken one minute after the move (the registered test)",
        split(at[60], lambda r: r["verdict"] + " " + r["grade"]),
    )
    both, backed = both_sides(at[60])
    out += ["", f"Matches with a Bet on a team: {backed}. With Bets on both teams: {both}."]
    by = {}
    for r in at[60]:
        if r["verdict"] == "Bet" and r["way"]:
            by.setdefault(r["match"], []).append(r)
    for match, legs in sorted(by.items()):
        if len({r["way"] for r in legs}) < 2:
            continue
        for r in sorted(legs, key=lambda r: r["taken"]):
            market, _, handicap, side = r["sel"]
            against = f"{100 * r['clv'][MAIN]:+.1f}%" if r["clv"] else "n/a"
            out.append(
                f"- match {match}, {datetime.fromtimestamp(r['taken'], w.UK):%d %b %H:%M} UK: {market} {handicap} {side} at {r['book']} "
                f"{r['odds']:.2f}, fair {r['fair']}, {r['turn'][3:]}, against the close {against}"
            )
    if not full:
        return out
    sided = [r for r in at[60] if r["way"]]
    out += table(
        "Against the last move on the match? Full-time 1X2 and handicap moves on a team, one minute later, all odds (known at the time)",
        split(sided, lambda r: r["turn"]),
    )
    out += table("The same split for the Bets only", split([r for r in sided if r["verdict"] == "Bet"], lambda r: r["turn"]))
    out += table(
        "Is the match still swinging? The same moves, by a move the other way in the last hour (known at the time)",
        split(sided, lambda r: r["swing"]),
    )
    over = [r for r in in_band[60] if r["edge"][MAIN] >= MIN_EDGE]
    out += table(
        "Above fair, odds 1.50 to 4.00, one minute later: the same swing split (all markets on a team)",
        split([r for r in over if r["way"]], lambda r: r["swing"]),
    )
    out += table(
        "Above fair, odds 1.50 to 4.00, one minute later, by how far above (all markets)",
        split(over, lambda r: "1) 1 to 2% above" if r["edge"][MAIN] < 0.02 else "2) 2 to 3% above" if r["edge"][MAIN] < 0.03 else "3) 3% or more above"),
    )
    out += table("Above fair, odds 1.50 to 4.00, one minute later, by the book with the best odds", split(over, lambda r: r["book"]))
    out += table("Above fair, odds 1.50 to 4.00, one minute later, by time to kick-off", split(over, lambda r: r["timing"]))
    out += table(
        "Did a later move go the other way? The same moves (hindsight: shows the cost, cannot be a rule)",
        split(sided, lambda r: r["later"]),
    )
    out += table(
        "Moves that a later move went against, by time to kick-off",
        split([r for r in sided if r["later"].startswith("2")], lambda r: r["timing"]),
    )
    out += table(
        "Moves that no later move went against, by time to kick-off",
        split([r for r in sided if r["later"].startswith("1")], lambda r: r["timing"]),
    )
    for method in ("proportional", "shin"):
        out += table(
            f"Same as the first fair-odds table but with {method} margin removal, at the move",
            split(in_band[0], lambda r, m=method: bucket(r["edge"][m])),
            method,
        )
    above = {k: {r["wave"] for r in in_band[k] if r["edge"][MAIN] >= MIN_EDGE} for k in DELAYS}
    out += [
        "",
        f"Above fair at the move: {len(above[0])}. Still above fair one minute later: {len(above[0] & above[60])}. "
        f"Five minutes later: {len(above[0] & above[300])}.",
    ]
    base = in_band[60]
    for title, key in (
        ("Margin of the best book", lambda r: r["margin"]),
        ("Market", lambda r: r["market"] + " " + r["period"]),
        ("Time to kick-off", lambda r: r["timing"]),
        ("Size of the move", lambda r: r["size"]),
        ("Books that moved", lambda r: r["moved"]),
        ("Speed, first to third book", lambda r: r["speed"]),
        ("Fresh low or pullback", lambda r: r["shape"]),
        ("Handicap and 1X2 agree", lambda r: r["agree"]),
        ("First book to move", lambda r: r["leader"]),
    ):
        out += table(title + " (odds 1.50 to 4.00, one minute later)", split(base, key))
    out += table("League (one minute later, all odds)", league_groups(at[60]))
    out += table("Odds band (one minute later)", split(at[60], lambda r: r["band"]))
    return out


ALERT_AFTER = 60  # a move is judged at the first scan this long after it is seen, like the paper record
ALERT_WITHIN = 600  # a move first judged later than this is too old to act on
BOOK_NAMES = {"crown": "Crown", "sbobet": "SBOBet", "macau": "Macau", "m8bet": "M8bet", "nova88": "Nova88", "hkjc": "HKJC"}


def selection_text(sport, market, period, handicap, side):
    """The bet in words. The feed gives one handicap, from the home side: the away side takes the opposite sign."""
    half = "HT " if period == "half_time" else ""
    if market == "1x2":
        return half + {"home": "Home win", "away": "Away win"}.get(side, "Draw")
    if market == "totals":
        return half + ("Over " if side == "over" else "Under ") + handicap
    n = float(handicap) * (-1 if side == "away" else 1)
    shown = "0" if n == 0 else f"{n:+g}"
    return half + ("Spread " if sport == "basketball" else "AH ") + ("Home " if side == "home" else "Away ") + shown


def bet_alerts(db, sport, now):
    """Paper Bets to announce after this scan, as private messages. Rule v2, on the odds of the match's latest scan.
    Each consensus move is judged once, at the first scan a minute or more after it was seen."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS paper_calls(sport TEXT,event TEXT,market TEXT,period TEXT,line TEXT,side TEXT,
        until REAL,decided REAL,verdict TEXT,PRIMARY KEY(sport,event,market,period,line,side)) WITHOUT ROWID"""
    )
    # Every announced Bet on a team, so a later Bet on the other team of the match is called a turn.
    db.execute("CREATE TABLE IF NOT EXISTS paper_bets(sport TEXT,event TEXT,decided REAL,market TEXT,line TEXT,side TEXT)")
    out = []
    for x in steam.waves(db, sport, now - 3600):
        event, kickoff, market, period, handicap, side = x["sel"]
        if not ALERT_AFTER <= now - x["detected"] <= ALERT_WITHIN or kickoff <= now:
            continue
        key = (sport, event, market, period, handicap, side)
        judged = db.execute(
            "SELECT until FROM paper_calls WHERE sport=? AND event=? AND market=? AND period=? AND line=? AND side=?", key
        ).fetchone()
        # Overlapping windows are one move, as in the collector's own rule.
        if judged and x["detected"] <= judged[0] + steam.WINDOW:
            continue
        prefix = json.dumps([sport, event], separators=(",", ":"))[:-1] + ","
        rows = [tuple(r) for r in db.execute("SELECT series,start,end_at,prices FROM chart_runs WHERE series>=? AND series<?", (prefix, prefix + "\uffff"))]
        scans = {}
        where = (event, round(kickoff), market, period, handicap)
        books = timeline(rows, {where}, scans).get(where)
        latest = last_scan(scans.get(event), now)
        # A match far from kick-off is read every few minutes. Wait for a reading taken after the move.
        if not books or latest is None or latest <= x["detected"] + 1:
            continue
        opp = opportunity(market_at(books, market, side, now, scans=scans[event]))
        call = verdict(opp, period, kickoff - now, len(x["books"]), V3_EDGE) if opp else None
        with db:
            db.execute("INSERT OR REPLACE INTO paper_calls VALUES(?,?,?,?,?,?,?,?,?)", (*key, x["end"], now, call["verdict"] if call else "none"))
        if not call or call["verdict"] != "Bet":
            continue
        match = db.execute("SELECT home,away,competition,league FROM events WHERE sport=? AND event=?", (sport, event)).fetchone()
        home, away, competition, league = tuple(match) if match else ("?", "?", None, None)
        clock = lambda t: datetime.fromtimestamp(t, w.UK)  # noqa: E731
        left = int(kickoff - now)
        before = None
        if period == "full_time" and market in ("1x2", "asian_handicap") and side in ("home", "away"):
            before = db.execute(
                "SELECT decided,market,line FROM paper_bets WHERE sport=? AND event=? AND side=? ORDER BY decided DESC LIMIT 1",
                (sport, event, "away" if side == "home" else "home"),
            ).fetchone()
            with db:
                db.execute("INSERT INTO paper_bets VALUES(?,?,?,?,?,?)", (sport, event, now, market, handicap, side))
        other = "away" if side == "home" else "home"
        turn = (
            [f"Market now against the {clock(before[0]):%H:%M} paper Bet: {selection_text(sport, before[1], 'full_time', before[2], other)}"]
            if before
            else []
        )
        out.append(
            "\n".join(
                [
                    f"PAPER {'TURN' if before else 'BET'} {call['grade']} · {sport.title()}",
                    *turn,
                    f"{home} v {away} · {competition or league or ''}".rstrip(" ·"),
                    f"KO {clock(kickoff):%a %H:%M} UK, in {left // 3600}h {left % 3600 // 60:02d}m",
                    selection_text(sport, market, period, handicap, side),
                    f"{BOOK_NAMES.get(opp['book'], opp['book'])} {opp['odds']:.2f} · fair {call['fair']:.3f} · take {call['minimum']:.3f} or better · {call['edge']:+.1f}%",
                    f"{len(x['books'])} books moved {x['median']:.1f}% · seen {clock(x['detected']):%H:%M:%S} UK",
                    "Paper only. Not proven.",
                ]
            )
        )
    with db:
        db.execute("DELETE FROM paper_calls WHERE decided<?", (now - 2 * 86400,))
        db.execute("DELETE FROM paper_bets WHERE decided<?", (now - 2 * 86400,))
    return out


def send_ops(text):
    """One message to the private ops chat. True if it went. Never raises and never prints the token."""
    token = os.environ.get("OPS_ALERT_TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("OPS_ALERT_TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        return False
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat, "text": text, "disable_web_page_preview": True},
            timeout=10,
            allow_redirects=False,
        )
        return bool(response.ok and response.json().get("ok"))
    except Exception:  # noqa: BLE001 - an error text can carry the address with the token in it
        return False


# Rule v4, registered 26 Dec 2026: follow the money, not the one book that is out of line. A drop on over 2.5 and one on
# over 2.75 are the same money, and a line that moves takes its odds with it. So every book's main handicap and main total
# become two numbers for the match: how many goals the home side is better by, and how many goals are expected.
GOALS = 13
SUPS = [round(-5 + 0.1 * i, 1) for i in range(101)]
TOTALS = [round(0.3 + 0.05 * i, 2) for i in range(155)]


@functools.lru_cache(maxsize=None)
def goal_chances(mean):
    out = [math.exp(-mean)]
    for k in range(1, GOALS):
        out.append(out[-1] * mean / k)
    return out


@functools.lru_cache(maxsize=None)
def gap_chances(sup, total):
    """Chance of each goal difference, home minus away."""
    home, away = goal_chances(max(0.05, (total + sup) / 2)), goal_chances(max(0.05, (total - sup) / 2))
    out = {}
    for h, a in ((h, a) for h in range(GOALS) for a in range(GOALS)):
        out[h - a] = out.get(h - a, 0.0) + home[h] * away[a]
    return out


def no_push(chances, line):
    """Win over win plus loss, which is one over the fair odds of a two-way market."""
    won = lost = 0.0
    for part in steam.halves(line):
        for n, chance in chances:
            if n + part > 1e-9:
                won += chance
            elif n + part < -1e-9:
                lost += chance
    return won / (won + lost) if won + lost else 0.5


@functools.lru_cache(maxsize=None)
def handicap_curve(line, total):
    return [no_push(tuple(gap_chances(s, total).items()), line) for s in SUPS]


@functools.lru_cache(maxsize=None)
def total_curve(line):
    return [no_push(tuple(enumerate(goal_chances(m))), str(-float(line))) for m in TOTALS]


def read_off(curve, grid, p):
    """Where a rising curve reaches p."""
    i = bisect.bisect_left(curve, p)
    if i <= 0 or i >= len(curve):
        return None
    a, b = curve[i - 1], curve[i]
    return grid[i - 1] + (grid[i] - grid[i - 1]) * ((p - a) / (b - a) if b > a else 0.5)


def match_path(books, scans, times):
    """[time, home goals better by, goals expected, books] at each time, the median of the books then on offer.
    books: {(market, book): {line: runs}} for the two full-time line markets, each run (start, end, fair chance)."""
    out = []
    for t in times:
        seen = last_scan(scans, t)
        main = {}
        for (market, book), lines in books.items():
            best = None
            for line, runs in lines.items():
                i = bisect.bisect_right(runs, t, key=lambda r: r[0])
                if not i or runs[i - 1][1] < (seen or 0) - 1 or t > runs[i - 1][1] + GRACE:
                    continue
                p = runs[i - 1][2]
                if abs(p - 0.5) <= 0.25 and (best is None or abs(p - 0.5) < abs(best[1] - 0.5)):
                    best = (line, p)
            if best:
                main[market, book] = best
        totals = [read_off(total_curve(line), TOTALS, p) for (m, _), (line, p) in main.items() if m == "totals"]
        totals = [x for x in totals if x is not None]
        if len(totals) < 2:
            continue
        total = statistics.median(totals)
        near = round(round(total * 4) / 4, 2)
        sups = [read_off(handicap_curve(line, near), SUPS, p) for (m, _), (line, p) in main.items() if m == "asian_handicap"]
        sups = [x for x in sups if x is not None]
        if len(sups) >= 2:
            out.append([round(t), round(statistics.median(sups), 3), round(total, 3), min(len(sups), len(totals))])
    return out


OPPOSITE = {"home": "away", "away": "home", "over": "under", "under": "over"}


def subject(side):
    """What a move is about: which team is better, or how many goals."""
    return "team" if side in ("home", "away") else "goals"


def chance_of(market, line, side, sup, total):
    """The fair chance of a selection in a match with these goals. For a two-way line, one over its fair odds."""
    if market == "totals":
        p = no_push(tuple(enumerate(goal_chances(max(0.1, total)))), str(-float(line)))
        return p if side == "over" else 1 - p
    gaps = gap_chances(sup, total)
    if market == "1x2":
        return sum(chance for n, chance in gaps.items() if (n > 0) == (side == "home") and n)
    p = no_push(tuple(gaps.items()), line)
    return p if side == "home" else 1 - p


def match_lines(runs, kickoff):
    """One match's chart runs as (books for match_path, every known receipt time)."""
    books, scans = {}, set()
    for series, start, end, prices in runs:
        try:
            _, _, at, book, market, period, line = json.loads(series)
            scans.update((float(start), float(end)))
            if period != "full_time" or market not in ("asian_handicap", "totals") or round(at) != round(kickoff):
                continue
            quoted = {s: float(v) for s, v in json.loads(prices).items()}
            first, second = ("home", "away") if market == "asian_handicap" else ("over", "under")
            if min(quoted[first], quoted[second]) <= 1:
                continue
            chance = fair([quoted[first], quoted[second]])[0]
        except (ValueError, TypeError, KeyError):
            continue
        books.setdefault((market, book), {}).setdefault(line, []).append((float(start), float(end), chance))
    for by_line in books.values():
        for part in by_line.values():
            part.sort()
    return books, sorted(scans)


def path_times(books, since, until):
    """When any main-market odds changed, a minute or more apart, from `since` to `until`."""
    out = [since]
    for t in sorted({r[0] for by_line in books.values() for part in by_line.values() for r in part}):
        if since < t <= until and t - out[-1] >= 60:
            out.append(t)
    return out


def money_moves(moves, runs, kickoff, now, done=()):
    """Rule v4 for one football match, from what was known at `now`, a time the match was read.
    At most one move on the teams and one on the goals; `done` holds the subjects already announced."""
    if not V4_WINDOW[0] <= kickoff - now <= V4_WINDOW[1]:
        return []
    found = [
        x for x in waves_of([m for m in moves if now - d.DAY < m["received"] <= now], "football")
        if x["sel"][3] == "full_time" and x["sel"][5] in OPPOSITE
    ]
    fresh = [
        x for x in found
        if ALERT_AFTER <= now - x["detected"] <= ALERT_WITHIN and len(x["books"]) >= V4_BOOKS and subject(x["sel"][5]) not in done
        # Money that has already gone the other way in this match: no call.
        and not any(y["sel"][5] == OPPOSITE[x["sel"][5]] and y["detected"] < x["detected"] for y in found)
    ]
    if not fresh:
        return []
    books, scans = match_lines(runs, kickoff)
    scans = [t for t in scans if t <= now]
    path = match_path(books, scans, path_times(books, now - d.DAY, now - 1) + [now])
    if not path or path[-1][0] != round(now):
        return []
    lines = timeline(runs, {(x["sel"][0], round(kickoff), *x["sel"][2:5]) for x in fresh})
    out, taken = [], set()
    for x in sorted(fresh, key=lambda x: (x["detected"], -len(x["books"]), x["sel"][2:])):
        event, _, market, _, line, side = x["sel"]
        before = [p for p in path if p[0] <= x["detected"] - steam.WINDOW]
        if subject(side) in taken or not before or x["detected"] - before[0][0] < 3600:
            continue
        earlier = [chance_of(market, line, side, p[1], p[2]) for p in before]
        chance = chance_of(market, line, side, path[-1][1], path[-1][2])
        # A new best for the day, over 1% better than where the day began, and never a drift that is being won back.
        if chance <= max(earlier) or chance <= 1.01 * earlier[0] or min(earlier) < 0.99 * earlier[0]:
            continue
        # The number itself must have moved. More goals expected shortens an outsider's win a little with no money on that team.
        at = 1 if subject(side) == "team" else 2
        if (path[-1][at] - before[-1][at]) * (1 if side in ("home", "over") else -1) < V4_STEP:
            continue
        board = market_at(lines.get((event, round(kickoff), market, "full_time", line), {}), market, side, now, scans=scans)
        if len(board) < 3:
            continue
        fair_odds = 1 / statistics.median(q["fair"][MAIN] for q in board)
        if not BAND[0] <= fair_odds <= BAND[1]:
            continue
        best = max(board, key=lambda q: (q["odds"], q["book"]))
        taken.add(subject(side))
        out.append(
            {
                "sel": x["sel"], "subject": subject(side), "detected": x["detected"], "taken": now, "books": len(x["books"]), "median": x["median"],
                "chance": chance, "fair": round(fair_odds, 3), "opened": round(fair_odds * chance / earlier[0], 3), "minimum": round(1.02 * fair_odds, 3),
                "book": best["book"], "odds": best["odds"],
            }
        )
    return out


def kept_going(books, scans, kickoff, sel, chance):
    """How much further the market went our way after `chance`: the closing chance over it, minus one.
    Read from the match's goals, so it works when the line itself has gone by kick-off. None without a close."""
    last = [t for t in scans if t < kickoff]
    if not last or kickoff - last[-1] > CLOSE_WITHIN:
        return None
    end = match_path(books, scans, [last[-1]])
    return chance_of(sel[2], sel[4], sel[5], end[0][1], end[0][2]) / chance - 1 if end else None


def replay_money(moves, runs, results, now):
    """Rule v4 over the archive, exactly as the alerts judge it: at each time a match was read, from what was known then.
    Also the rule v3 Bets in the same window, on the same measure."""
    by_moves, by_runs = {}, {}
    for m in moves:
        if m["sport"] == "football":
            by_moves.setdefault(m["event"], []).append(m)
    for run in runs:
        try:
            sport, event = json.loads(run[0])[:2]
        except (ValueError, TypeError):
            continue
        if sport == "football" and event in by_moves:
            by_runs.setdefault(event, []).append(run)
    signals, old = [], []
    for event, mine in sorted(by_moves.items()):
        waves = [x for x in waves_of(mine, "football") if x["sel"][3] == "full_time" and x["sel"][5] in OPPOSITE]
        held = by_runs.get(event, [])
        for kickoff in sorted({x["sel"][1] for x in waves}):
            books, scans = match_lines(held, kickoff)
            of = [x for x in waves if x["sel"][1] == kickoff]
            result = results.get(event) if kickoff <= now else None

            def judged(sel, chance, odds):
                went = kept_going(books, scans, kickoff, sel, chance) if kickoff <= now else None
                profit = steam.settle(sel[2], sel[4], sel[5], *result, odds) if result else None
                return {"match": event, "went": went, "profit": profit}

            times = sorted(
                {
                    t for x in of if len(x["books"]) >= V4_BOOKS
                    for t in scans if ALERT_AFTER <= t - x["detected"] <= ALERT_WITHIN and V4_WINDOW[0] <= kickoff - t <= V4_WINDOW[1]
                }
            )
            done = set()
            for t in times:
                if len(done) == 2:
                    break
                for s in money_moves([m for m in mine if m["kickoff"] == kickoff], held, kickoff, t, done):
                    done.add(s["subject"])
                    signals.append({**s, **judged(s["sel"], s["chance"], s["odds"]), "kickoff": kickoff})
            lines = timeline(held, {(event, round(kickoff), *x["sel"][2:5]) for x in of})
            for x in of:
                t = x["detected"] + ALERT_AFTER
                if not V4_WINDOW[0] <= kickoff - t <= V4_WINDOW[1]:
                    continue
                _, _, market, period, line, side = x["sel"]
                opp = opportunity(market_at(lines.get((event, round(kickoff), market, period, line), {}), market, side, t, scans=scans))
                path = match_path(books, scans, [t])
                if opp and path and verdict(opp, period, kickoff - t, len(x["books"]), V3_EDGE)["verdict"] == "Bet":
                    old.append({**judged(x["sel"], chance_of(market, line, side, path[0][1], path[0][2]), opp["odds"]), "kickoff": kickoff})
    return signals, old


def money_line(label, rows):
    went = [(r["match"], r["went"]) for r in rows if r["went"] is not None]
    paid = [r["profit"] for r in rows if r["profit"] is not None]
    if not rows:
        return f"| {label} | 0 | 0 | n/a | n/a | n/a | n/a |"
    span = interval(went) if went else None
    return (
        f"| {label} | {len(rows)} | {len(went)} | "
        + (f"{100 * sum(v for _, v in went) / len(went):+.1f}%" + (f" ({100 * span[0]:+.1f} to {100 * span[1]:+.1f})" if span else " (too few matches for a range)") if went else "n/a")
        + " | " + (f"{100 * sum(v > 0 for _, v in went) / len(went):.0f}%" if went else "n/a")
        + " | " + (f"{100 * sum(v < -0.03 for _, v in went) / len(went):.0f}%" if went else "n/a")
        + " | " + (f"{100 * sum(paid) / len(paid):+.1f}% of {len(paid)}" if paid else "n/a") + " |"
    )


def fourth_section(signals, old, events):
    """Rule v4 beside rule v3 on one measure, test matches apart from the ones that shaped the rule."""
    out = [
        "", "## Rule v4 (registered 26 Dec: follow the money; tested on matches from 26 Dec 15:00 UK)", "",
        "Went further = the closing fair chance over the fair chance when the alert went out, minus one, read from all lines of the match. "
        "Both rules in the last 100 minutes. ROI is at the best of the six odds.",
    ]
    for title, test in (("The registered v4 test", True), ("Matches before that (they shaped the rule, not evidence)", False)):
        out += ["", f"**{title}**", "", "| Rule | Alerts | With close | Went further | Kept going | Turned back over 3% | ROI on results |", "|---|---|---|---|---|---|---|"]
        out += [money_line("v4", [r for r in signals if (r["kickoff"] >= V4_FROM) == test]), money_line("v3", [r for r in old if (r["kickoff"] >= V4_FROM) == test])]
    out += ["", "**Every v4 alert**", ""]
    for s in sorted(signals, key=lambda s: s["taken"]):
        info = events.get(s["match"], {})
        _, kickoff, market, period, line, side = s["sel"]
        out.append(
            f"- {datetime.fromtimestamp(s['taken'], w.UK):%d %b %H:%M} UK, {(kickoff - s['taken']) / 60:.0f} min to go: {info.get('home')} v {info.get('away')} ({info.get('league')}), "
            f"{selection_text('football', market, period, line, side)}, fair {s['opened']} to {s['fair']}, {s['books']} books, "
            + (f"went further {100 * s['went']:+.1f}%" if s["went"] is not None else "no close yet")
        )
    return out


def money_alerts(db, now):
    """Football money moves to announce after this scan, by rule v4. One per match on the teams and one on the goals."""
    db.execute("CREATE TABLE IF NOT EXISTS paper_money(event TEXT,kickoff REAL,subject TEXT,decided REAL,PRIMARY KEY(event,kickoff,subject)) WITHOUT ROWID")
    out = []
    recent = {
        x["sel"][:2] for x in steam.waves(db, "football", now - 3600)
        if ALERT_AFTER <= now - x["detected"] <= ALERT_WITHIN and V4_WINDOW[0] <= x["sel"][1] - now <= V4_WINDOW[1]
    }
    for event, kickoff in sorted(recent):
        done = {r[0] for r in db.execute("SELECT subject FROM paper_money WHERE event=? AND kickoff=?", (event, kickoff))}
        if len(done) == 2:
            continue
        prefix = json.dumps(["football", event], separators=(",", ":"))[:-1] + ","
        runs = [tuple(r) for r in db.execute("SELECT series,start,end_at,prices FROM chart_runs WHERE series>=? AND series<?", (prefix, prefix + "\uffff"))]
        read = max((r[2] for r in runs), default=0)
        names = [r[1] for r in db.execute("PRAGMA table_info(moves)")]
        moves = [dict(zip(names, tuple(r))) for r in db.execute("SELECT * FROM moves WHERE sport='football' AND event=? AND kickoff=?", (event, kickoff))]
        # Judged at the match's own latest reading, as in the lab. An old reading says nothing about now.
        for s in money_moves(moves, runs, kickoff, read, done) if now - read <= GRACE else []:
            with db:
                db.execute("INSERT OR REPLACE INTO paper_money VALUES(?,?,?,?)", (event, kickoff, s["subject"], now))
            out.append(money_text(db, s, runs, read, now))
    with db:
        db.execute("DELETE FROM paper_money WHERE decided<?", (now - 2 * d.DAY,))
    return out


def money_text(db, s, runs, read, now):
    event, kickoff, market, period, line, side = s["sel"]
    match = db.execute("SELECT home,away,competition,league FROM events WHERE sport='football' AND event=?", (event,)).fetchone()
    home, away, competition, league = tuple(match) if match else ("?", "?", None, None)
    left = int(kickoff - now)
    also = []
    if market == "asian_handicap":
        # Soft books are easiest to check on the match odds, so give that fair figure too when three books show it.
        scans = {}
        where = (event, round(kickoff), "1x2", "full_time", "")
        board = market_at(timeline(runs, {where}, scans).get(where, {}), "1x2", side, read, scans=scans.get(event))
        if len(board) >= 3:
            also = [f"{selection_text('football', '1x2', 'full_time', '', side)}: fair {1 / statistics.median(q['fair'][MAIN] for q in board):.2f}"]
    return "\n".join(
        [
            "PAPER MONEY MOVE · Football",
            f"{home} v {away} · {competition or league or ''}".rstrip(" ·"),
            f"KO {datetime.fromtimestamp(kickoff, w.UK):%a %H:%M} UK, in {left // 3600}h {left % 3600 // 60:02d}m",
            selection_text("football", market, period, line, side),
            f"Fair {s['fair']:.2f} · take {s['minimum']:.2f} or better",
            *also,
            f"Last 24h: fair {s['opened']:.2f} to {s['fair']:.2f} ({100 * (s['fair'] / s['opened'] - 1):+.1f}%), lowest of the day",
            f"{s['books']} books moved {s['median']:.1f}% · seen {datetime.fromtimestamp(s['detected'], w.UK):%H:%M:%S} UK · best of the six {s['odds']:.2f} {BOOK_NAMES.get(s['book'], s['book'])}",
            "Paper only. Not proven.",
        ]
    )


# Book check, 29 Dec 2026 (Simone's question): one book's odds often jump up and come back within minutes. Do the paper Bets
# and the v4 alerts lean on odds nobody could have held? Exploratory, on matches already seen: it changes no rule.
JUMPY = "m8bet"
JUMP = 600  # odds that were under the minimum this recently had jumped up, not stayed up


def jumped_back(runs, side, t, minimum):
    """True when the same book was under the minimum on this line within ten minutes before t."""
    return any(start <= t and end >= t - JUMP and prices.get(side, minimum) < minimum for start, end, prices in runs)


def lasted(runs, side, t, minimum, scans, kickoff):
    """Seconds until the book fell under the minimum or left the line, read at the match's own scans. None if it stayed to kick-off."""
    for at in scans:
        if t < at < kickoff:
            prices = standing(runs, at, GRACE, at)
            if not prices or prices.get(side, 0) < minimum:
                return round(at - t)
    return None


def without_book(moves, runs, book):
    """The archive as if we had never read this book."""
    return [m for m in moves if m["book"] != book], [r for r in runs if json.loads(r[0])[3] != book]


def football_rows(moves, runs, results, events, now):
    """Rule v2 rows for football, each Bet with whether its odds had just jumped back and how long they stayed."""
    found = waves_of(moves, "football")
    scans = {}
    lines = timeline(runs, {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}, scans)
    rows, _ = score(found, lines, results, events, now, scans, True)
    for r in rows:
        if r["delay"] == 60 and r["verdict"] == "Bet":
            market, period, handicap, side = r["sel"]
            own = lines[r["match"], round(r["kickoff"]), market, period, handicap][r["book"]]
            r["jumped"] = jumped_back(own, side, r["taken"], r["minimum"])
            r["lasted"] = lasted(own, side, r["taken"], r["minimum"], scans[r["match"]], r["kickoff"])
    return rows


def book_section(book, rows, rows_without, signals, signals_without):
    """The Bets by the book they were at, and the Bets and v4 alerts with one book left out."""
    name = BOOK_NAMES[book]
    bets = [r for r in rows if r["delay"] == 60 and r["verdict"] == "Bet"]
    other = [r for r in rows_without if r["delay"] == 60 and r["verdict"] == "Bet"]
    out = [
        "", f"## Do odds that jump up and back flatter the record? ({name}, exploratory)", "",
        "Jumped back = the book was under the minimum on this line within ten minutes before the Bet. "
        "Typical stay = the middle time the odds stayed at the minimum or better after the Bet, over every Bet at that book.", "",
        "| Best book | Bets | Jumped back | Gone in 5 min | Typical stay |", "|---|---|---|---|---|",
    ]
    for at in sorted({r["book"] for r in bets}):
        mine = [r for r in bets if r["book"] == at]
        stays = sorted(math.inf if r["lasted"] is None else r["lasted"] for r in mine)
        middle = stays[(len(stays) - 1) // 2]
        stay = "stayed to kick-off" if middle == math.inf else f"{int(middle // 60)}m {int(middle % 60):02d}s"
        out.append(f"| {BOOK_NAMES.get(at, at)} | {len(mine)} | {sum(r['jumped'] for r in mine)} | {sum(s <= 300 for s in stays)} | {stay} |")
    for title, key in (("Rule v2 Bets, all matches", "verdict"), ("Rule v3 Bets, all matches", "verdict3")):
        mine = [r for r in bets if r[key] == "Bet"]
        out += table(title, [
            ("All", mine),
            (f"{name} had the best odds", [r for r in mine if r["book"] == book]),
            ("Another book had them", [r for r in mine if r["book"] != book]),
            ("Odds had jumped back", [r for r in mine if r["jumped"]]),
            ("Odds had not", [r for r in mine if not r["jumped"]]),
            ("Odds stayed 5 minutes or more", [r for r in mine if r["lasted"] is None or r["lasted"] > 300]),
            (f"If {name} had never been read", [r for r in other if r[key] == "Bet"]),
        ])
    key = lambda s: (s["match"], round(s["kickoff"]), s["subject"])  # noqa: E731
    had, kept = {key(s) for s in signals}, {key(s) for s in signals_without}
    out += [
        "", f"**Rule v4 alerts with and without {name}, all matches**", "",
        "| Alerts | Number | With close | Went further | Kept going | Turned back over 3% | ROI on results |", "|---|---|---|---|---|---|---|",
        money_line("As sent", signals),
        money_line(f"Alerts that needed {name}", [s for s in signals if key(s) not in kept]),
        money_line("Alerts that did not", [s for s in signals if key(s) in kept]),
        money_line(f"New ones without {name}", [s for s in signals_without if key(s) not in had]),
    ]
    return out


# Book opinion, registered 27 Dec 2026 (Simone's question): does a book hold lower odds on the side that ends up winning,
# apart from any move? A book with a bigger margin is lower on everything, so margins come out first. Each side a book
# rates at least a point higher than the others is counted an hour before kick-off, and set against what they said.
OPINION_FROM = datetime(2026, 12, 27, 13, tzinfo=w.UK).timestamp()
OPINION_AT = 3600
OPINION_STEP = 0.01


def opinions(runs, results, now):
    """One row for each side a book rates higher than at least three others."""
    grouped = {}
    for series, start, end, prices in runs:
        try:
            sport, event, kickoff, book, market, period, _ = json.loads(series)
            if sport != "football" or market != "1x2" or period != "full_time" or event not in results or kickoff > now:
                continue
            quoted = {s: float(v) for s, v in json.loads(prices).items()}
        except (ValueError, TypeError):
            continue
        held = grouped.setdefault((event, round(kickoff)), ({}, set()))
        held[1].update((float(start), float(end)))
        if set(quoted) == {"home", "draw", "away"} and min(quoted.values()) > 1:
            held[0].setdefault(book, []).append((float(start), float(end), quoted))
    out = []
    for (event, kickoff), (books, scans) in sorted(grouped.items()):
        t, order = kickoff - OPINION_AT, ("home", "draw", "away")
        seen, odds = last_scan(sorted(scans), t), {}
        for book, part in books.items():
            quoted = standing(sorted(part, key=lambda r: r[0]), t, GRACE, seen)
            if quoted:
                odds[book] = [quoted[s] for s in order]
        chances = {book: fair(v) for book, v in odds.items()}
        home, away = results[event]
        for book in odds:
            others = [o for o in odds if o != book]
            for i, won in ((0, home > away), (2, away > home)):
                said = statistics.median(chances[o][i] for o in others) if len(others) >= 3 else None
                if said is not None and chances[book][i] - said >= OPINION_STEP:
                    best = max(odds[o][i] for o in others)
                    out.append({"book": book, "match": event, "kickoff": kickoff, "own": chances[book][i], "said": said, "won": won, "profit": best - 1 if won else -1.0})
    return out


def opinion_section(rows):
    out = [
        "",
        "## Which book knows the winner (registered 27 Dec: matches from 27 Dec 13:00 UK)",
        "",
        "Sides a book rates at least 1 point higher than the others an hour before kick-off, margins removed. Extra wins = how often they won "
        "less what the other books said. ROI at the best odds of the other books. First reading at 400 sides of a book, the answer at 1,100.",
        "",
        "| Book | Sides | Others said | Book said | Won | Extra wins, points | ROI |",
        "|---|---|---|---|---|---|---|",
    ]
    for book in sorted(BOOK_NAMES):
        mine = [r for r in rows if r["book"] == book and r["kickoff"] >= OPINION_FROM]
        if not mine:
            out.append(f"| {BOOK_NAMES[book]} | 0 | | | | | |")
            continue
        extra, roi = [(r["match"], r["won"] - r["said"]) for r in mine], [(r["match"], r["profit"]) for r in mine]

        def cell(pairs, unit):
            middle, spread = 100 * statistics.mean(v for _, v in pairs), interval(pairs) if len({m for m, _ in pairs}) >= 20 else None
            return f"{middle:+.1f}{unit}" + (f" ({100 * spread[0]:+.1f} to {100 * spread[1]:+.1f})" if spread else " (too few)")

        said, own, won = (100 * statistics.mean(r[k] for r in mine) for k in ("said", "own", "won"))
        out.append(f"| {BOOK_NAMES[book]} | {len(mine)} | {said:.0f}% | {own:.0f}% | {won:.0f}% | {cell(extra, '')} | {cell(roi, '%')} |")
    return out


RECORD = "paper-record-v1.bin"


def pairs(picked):
    """For each Bet: "turn" if an earlier Bet on the match backed the other team, "turned" if a later one did."""
    out = []
    for sport, r in picked:
        mark = None
        if r["way"]:
            others = [o for s, o in picked if s == sport and o["match"] == r["match"] and o["way"] and o["way"] != r["way"]]
            if any(o["taken"] < r["taken"] for o in others):
                mark = "turn"
            elif any(o["taken"] > r["taken"] for o in others):
                mark = "turned"
        out.append(mark)
    return out


def paper_record(scored, events, now):
    """Every v2 Bet, taken one minute after its move, for the desk: the odds, the close, the score, the profit.
    Totals keep test matches and earlier, already seen matches apart."""
    picked = [(sport, r) for sport, rows in scored.items() for r in rows if r["delay"] == 60 and r["verdict"] == "Bet"]
    picked.sort(key=lambda item: -item[1]["taken"])
    bets = []
    for (sport, r), pair in zip(picked, pairs(picked)):
        match = events.get(r["match"], {})
        market, period, handicap, side = r["sel"]
        bets.append(
            {
                "sport": sport,
                "home": match.get("home"),
                "away": match.get("away"),
                "league": r["league"],
                "kickoff": r["kickoff"],
                "market": market,
                "period": period,
                "line": handicap,
                "side": side,
                "grade": r["grade"],
                "taken": r["taken"],
                "book": r["book"],
                "odds": r["odds"],
                "fair": r["fair"],
                "minimum": r["minimum"],
                "edge": round(100 * r["edge"][MAIN], 1),
                "close": r["close_fair"],
                "clv": round(100 * r["clv"][MAIN], 2) if r["clv"] else None,
                "score": f"{r['final'][0]}-{r['final'][1]}" if r["final"] else None,
                "profit": round(r["profit"], 3) if r["profit"] is not None else None,
                "test": r["test"],
                "pair": pair,
                "v3": r["verdict3"] == "Bet",
            }
        )

    def totals(part):
        if not part:
            return []
        groups = [("All", part)]
        for title, key in (
            ("Grade ", lambda item: item[1]["grade"]),
            ("", lambda item: item[0]),
            ("", lambda item: item[1]["sel"][0]),
            ("", lambda item: item[1]["league"]),
        ):
            groups += [(title + str(name), [x for x in part if key(x) == name]) for name in sorted({key(x) for x in part})]
        out = []
        for name, mine in groups:
            found = summarise([r for _, r in mine])
            units = [r["profit"] for _, r in mine if r["profit"] is not None]
            out.append(
                {
                    "group": name,
                    "bets": found["n"],
                    "matches": found["matches"],
                    "priced": found["priced"],
                    "clv": None if found["clv"] is None else round(found["clv"], 2),
                    "clv_range": found["clv_range"],
                    "settled": found["settled"],
                    "roi": None if found["roi"] is None else round(found["roi"], 1),
                    "roi_range": found["roi_range"],
                    "units": round(sum(units), 3),
                }
            )
        return out

    return {
        "written": now,
        "rule": "v2",
        "test_from": TEST_FROM,
        "v3_from": V3_FROM,
        "stake": "1 unit flat, paper",
        "bets": bets,
        "totals": {
            "test": totals([x for x in picked if x[1]["test"]])
            + [
                dict(row, group="Rule v3: 2% or more above fair, matches from 25 Dec")
                for row in totals([x for x in picked if x[1]["test3"] and x[1]["verdict3"] == "Bet"])[:1]
            ],
            "earlier": totals([x for x in picked if not x[1]["test"]]),
        },
    }


def rows_of(packed):
    return [dict(zip(packed["columns"], row)) for row in packed["rows"]]


def inventory(day, saved):
    """Counts for one archive day. Nothing that names a match or an odds figure."""
    if saved is None:
        return {"day": day, "saved": False}
    moves = rows_of(saved["moves"])
    start = datetime.fromisoformat(day).replace(hour=7, tzinfo=w.UK).timestamp()
    polls = sorted({m["poll"] for m in moves if start <= m["poll"] < start + 16 * 3600})
    gaps = [b - a for a, b in zip(polls, polls[1:])]

    def clock(t):
        return datetime.fromtimestamp(t, w.UK).strftime("%d %b %H:%M")

    received = [m["received"] for m in moves]
    return {
        "day": day,
        "saved": True,
        "moves": len(moves),
        "runs": len(saved["chart_runs"]["rows"]),
        "fixtures": len(saved["events"]["rows"]),
        "first": clock(min(received)) if received else "none",
        "last": clock(max(received)) if received else "none",
        "gap": round(max(gaps) / 60) if gaps else None,
    }


def describe(item):
    if not item["saved"]:
        return f"{item['day']}: no file yet."
    return (
        f"{item['day']}: {item['moves']:,} odds changes, {item['runs']:,} chart runs, {item['fixtures']:,} fixtures, "
        f"first {item['first']}, last {item['last']} UK, longest gap between scans with a change 07:00 to 23:00: {item['gap']} min."
    )


def gather(checkpoint, days):
    """Join the working store and the archive days, each change and chart run once."""
    moves, runs, events = {}, {}, {}
    names = [r[1] for r in checkpoint.execute("PRAGMA table_info(moves)")]
    for row in checkpoint.execute("SELECT * FROM moves"):
        moves[tuple(row)] = dict(zip(names, tuple(row)))
    for series, start, end, prices, _ in checkpoint.execute("SELECT * FROM chart_runs"):
        runs[series, start] = (series, start, end, prices)
    for event, league, competition, home, away, kickoff in checkpoint.execute(
        "SELECT event,league,competition,home,away,kickoff FROM events"
    ):
        events[event] = {"league": competition or league or "unknown", "home": home, "away": away, "kickoff": kickoff}
    for saved in days:
        if not saved:
            continue
        for m in rows_of(saved["moves"]):
            moves.setdefault(tuple(m[n] for n in names), m)
        for r in rows_of(saved["chart_runs"]):
            old = runs.get((r["series"], r["start"]))
            if not old or r["end_at"] > old[2]:
                runs[r["series"], r["start"]] = (r["series"], r["start"], r["end_at"], r["prices"])
        for e in rows_of(saved["events"]):
            events.setdefault(
                e["event"],
                {"league": e.get("competition") or e.get("league") or "unknown", "home": e.get("home"), "away": e.get("away"), "kickoff": e.get("kickoff")},
            )
    return list(moves.values()), list(runs.values()), events


def waves_of(moves, sport):
    db = d.connect(":memory:")
    try:
        names = [r[1] for r in db.execute("PRAGMA table_info(moves)")]
        with db:
            db.executemany(
                "INSERT INTO moves VALUES(" + ",".join("?" * len(names)) + ")",
                [tuple(m[n] for n in names) for m in moves if m["sport"] == sport],
            )
        steam.connect(db)
        return steam.waves(db, sport, 0)
    finally:
        db.close()


def report(checkpoint, days, inventories, now, books=None, history=None):
    moves, runs, events = gather(checkpoint, days)
    results = {
        event: (home, away)
        for event, home, away in checkpoint.execute(
            "SELECT event,home,away FROM steam_results WHERE state='final'"
        )
    }
    out = [
        "# Odds drop lab report",
        "",
        "Written " + datetime.fromtimestamp(now, w.UK).strftime("%d %b %Y %H:%M") + " UK. Code " + os.environ.get("GITHUB_SHA", "local")[:7] + ". Paper only.",
        "",
        "Against the close = the odds taken times the margin-free closing chance of the six books on the same line, minus one. "
        "Ranges are 95%, drawing whole matches. Matches kicking off from 24 Dec 05:00 UK are the test; earlier ones were already seen.",
        "",
        "## Archive",
        "",
    ] + ["- " + describe(i) for i in inventories]
    stored = steam.tally(checkpoint, "football", now)["periods"]["all"]["overall"]
    out += [
        "",
        "## Stored record since 21 Dec (median odds of the books that moved, football)",
        "",
        f"{stored['waves']} moves, {stored['settled']} settled, ROI {stored['roi']}%, beat the close {stored['beat']} of {stored['closed']}.",
    ]
    counts, scored = {}, {}
    for sport in d.MARKETS:
        found = waves_of(moves, sport)
        wanted = {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}
        scans = {}
        lines = timeline(runs, wanted, scans)
        old_rows, _ = score(found, lines, results, events, now, scans, False)
        rows, missed = score(found, lines, results, events, now, scans, True)
        counts[sport] = (len(found), len(rows))
        scored[sport] = rows
        out += ["", f"# {sport.title()}", "", f"{len(found)} consensus moves rebuilt. Not scored: " + ", ".join(f"{k} {v}" for k, v in missed.items()) + "."]
        if sport == "football":
            flags = sum(
                1
                for x in found
                if x["sel"][3] == "half_time"
                and not any(y["sel"][0] == x["sel"][0] and y["sel"][3] == "full_time" and abs(y["detected"] - x["detected"]) <= 1800 for y in found)
            )
            out += [f"Half-time moves with no full-time move within 30 minutes: {flags}."]
        for label, part in (("test", [r for r in old_rows if r["test"]]), ("earlier", [r for r in old_rows if not r["test"]])):
            bets = [r for r in part if r["delay"] == 60 and r["verdict"] == "Bet"]
            out += [f"One minute after the move, rule v1 called {len(bets)} Bets on {label} matches; the best book had already left the line in {sum(r['gone'] for r in bets)} of them."]
        out += section("Test matches, rule v2 (the registered test: only books still on the line count)", [r for r in rows if r["test"]], False)
        out += third_section(rows)
        if sport == "football":
            signals, old = replay_money(moves, runs, results, now)
            out += fourth_section(signals, old, events)
            out += opinion_section(opinions(runs, results, now))
            less = without_book(moves, runs, JUMPY)
            out += book_section(
                JUMPY, football_rows(moves, runs, results, events, now), football_rows(*less, results, events, now),
                signals, replay_money(*less, results, now)[0],
            )
        out += section("Test matches, rule v1 (kept for comparison)", [r for r in old_rows if r["test"]], False)
        out += section("Earlier matches, rule v2 (already seen, exploratory only)", [r for r in rows if not r["test"]], sport == "football")
        out += section("Earlier matches, rule v1 (already seen, exploratory only)", [r for r in old_rows if not r["test"]], False)
        played = {x["sel"][0] for x in found if x["sel"][3] == "full_time"}
        if sport == "football" and history:
            ours = {e: events[e] for e in played if e in events}
            history = history(ours) if callable(history) else history
        if sport == "football" and history:
            linked = link(ours, history[1])
            soft_rows, joined, left = score_soft(found, lines, soft_lines(history[0]), linked, results, now, flagged=True, scans=scans)
            held = "; ".join(f"{book} {have:,} of {total:,}" for book, (have, total) in sorted(limits(history[0]).items()))
            out += soft_section(
                soft_rows, joined, len(played), left,
                title="Bet365 and other books from the timed odds history (football, full-time)",
                note=" This feed stamps every change to the second and marks suspended odds itself. Records that carry a stake limit: " + (held or "none") + ".",
            )
            counts["timed history"] = (joined, len(soft_rows))
        if sport == "football" and books:
            linked = link({e: events[e] for e in played if e in events}, books[1])
            soft_rows, joined, left = score_soft(found, lines, soft_lines(books[0]), linked, results, now, scans=scans)
            out += soft_section(soft_rows, joined, len(played), left)
            counts["other books"] = (joined, len(soft_rows))
            # Private file only: which of our matches was joined to which of theirs, to audit the join by eye.
            counts["_join"] = sorted(
                f"- {events[e]['home']} v {events[e]['away']} = {books[1][n][0]} v {books[1][n][1]}" for e, n in linked.items()
            )
    counts["_record"] = paper_record(scored, events, now)
    return "\n".join(out) + "\n", counts


def main(target, prices=None, catalogue=None):
    now = time.time()
    Path(target).mkdir(parents=True, exist_ok=True)
    store = w.Storage()
    today = date.fromisoformat(w.betting_day(now)[0])
    day, names = date.fromisoformat(FIRST_DAY), []
    while day <= today:
        names.append(day.isoformat())
        day += timedelta(days=1)
    days = []
    for name in names:
        try:
            days.append(json.loads(store.read(w.STATE, f"archive/{name}.bin")))
        except RuntimeError:
            days.append(None)
    inventories = [inventory(n, s) for n, s in zip(names, days)]
    for item in inventories:
        print(describe(item), flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "state.sqlite3"
        path.write_bytes(store.read(w.STATE, w.DB))
        checkpoint = d.connect(path)
        try:
            steam.connect(checkpoint)
            books = book_data(target, prices, datetime.fromtimestamp(now, timezone.utc).date()) if prices else None
            history = timed_history(target, catalogue, now) if catalogue else None
            text, counts = report(checkpoint, days, inventories, now, books, history)
        finally:
            checkpoint.close()
    name = "lab-" + datetime.fromtimestamp(now, w.UK).strftime("%Y%m%d-%H%M") + ".md"
    (Path(target) / name).write_text(text, encoding="utf8")
    record = counts.pop("_record")
    packed = json.dumps(record, separators=(",", ":")).encode()
    (Path(target) / "paper-record.json").write_bytes(packed)
    try:
        # The desk reads this one small file. Same private bucket and sealing as the desk file.
        store.put(w.DESK, RECORD, packed)
        print(f"Paper record saved for the desk: {len(record['bets'])} Bets.", flush=True)
    except RuntimeError as exc:
        print("Paper record not saved for the desk (" + w.last_reason(exc) + "); the private copy is kept.", flush=True)
    pairs = counts.pop("_join", None)
    if pairs is not None:
        (Path(target) / "join-check.md").write_text("# Matches joined to the book feed (private)\n\n" + "\n".join(pairs) + "\n", encoding="utf8")
    for sport, (found, scored) in counts.items():
        what = "matches joined" if sport in ("other books", "timed history") else "consensus moves rebuilt"
        print(f"{sport}: {found} {what}, {scored} scored entries.", flush=True)
    print("Private report saved as " + name, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(*sys.argv[1:4])
    except Exception as exc:  # noqa: BLE001 - no data or addresses in a public log
        where = exc.__traceback__
        while where.tb_next:
            where = where.tb_next
        sys.exit(f"Lab stopped ({type(exc).__name__} in {Path(where.tb_frame.f_code.co_filename).stem} line {where.tb_lineno}).")
