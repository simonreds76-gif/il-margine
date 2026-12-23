"""Private odds drop lab: read the archive, rebuild every consensus move and score it.

Paper only. Nothing here places a bet, publishes or alerts. The public log gets
counts; the full report is a private file. The rules being tested are fixed in
docs/research/odds-drop-verdict-v1.md and must not be tuned on the test matches.
"""
import bisect
import json
import math
import os
import random
import re
import statistics
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path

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
MIN_EDGE = 0.01
LOOKBACK = 6 * 3600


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


def standing(runs, t, grace=GRACE):
    """A book's odds on a line at time t, or None if it was not quoting then."""
    i = bisect.bisect_right(runs, t, key=lambda r: r[0])
    if not i:
        return None
    _, end, prices = runs[i - 1]
    return prices if t <= end + grace else None


def market_at(books, market, side, t, grace=GRACE):
    """Each book's odds on the side at t, with its margin and fair chance by method."""
    out = []
    for book, runs in sorted(books.items()):
        prices = standing(runs, t, grace)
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


def verdict(opp, period, to_kickoff, moved):
    """Bet, Watch or Skip for one consensus move from what the board shows now. Fixed v1."""
    p = opp["p"][MAIN]
    edge = opp["edge"][MAIN]
    out = {"fair": round(1 / p, 3), "minimum": round(1.01 / p, 3), "edge": round(100 * edge, 1)}

    def say(call, grade, reason):
        return dict(out, verdict=call, grade=grade, reason=reason)

    if to_kickoff < 120:
        return say("Skip", "D", "Under two minutes to kick-off.")
    if not BAND[0] <= opp["odds"] <= BAND[1]:
        return say("Skip", "D", "Best odds are outside 1.50 to 4.00, where fair odds are least reliable.")
    if edge <= -MIN_EDGE:
        return say("Skip", "D", f"Best odds {opp['odds']} are {-out['edge']}% under fair odds {out['fair']}: the move is already in the odds.")
    if edge < MIN_EDGE or period != "full_time":
        why = "Half-time market: judged on the close only." if period != "full_time" else "Best odds are within 1% of fair."
        return say("Watch", "C", f"{why} Bet only at {out['minimum']} or better.")
    strong = opp["margin"] < 0.06 and moved >= 4
    return say(
        "Bet",
        "A" if strong else "B",
        f"{opp['book']} still offers {opp['odds']} against fair odds {out['fair']} from the other books ({out['edge']}% above)."
        + (" Low margin and four or more books moved." if strong else ""),
    )


def timeline(chart_rows, wanted):
    """Book by book runs of odds for each wanted (event, kickoff, market, period, line)."""
    out = {}
    for series, start, end, prices in chart_rows:
        try:
            key = json.loads(series)
            _, event, kickoff, book, market, period, line = key
            found = {s: float(v) for s, v in json.loads(prices).items()}
        except (ValueError, TypeError):
            continue
        key = (event, round(kickoff), market, period, line)
        if key in wanted:
            out.setdefault(key, {}).setdefault(book, []).append((start, end, found))
    for books in out.values():
        for runs in books.values():
            runs.sort(key=lambda r: r[0])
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


def score(waves, lines, results, events, now):
    """One row per wave and entry delay. Counts what could not be scored."""
    rows, missed = [], {"no chart": 0, "under three books": 0, "no close on that line": 0}
    confirmed = confirmations(waves)
    for number, x in enumerate(waves):
        event, kickoff, market, period, line, side = x["sel"]
        books = lines.get((event, round(kickoff), market, period, line))
        if not books:
            missed["no chart"] += 1
            continue
        t0 = x["detected"]
        closing = market_at(books, market, side, kickoff, CLOSE_WITHIN) if kickoff <= now else []
        close = (
            {m: statistics.median(q["fair"][m] for q in closing) for m in METHODS}
            if len(closing) >= 2
            else None
        )
        result = results.get(event)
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
            "market": market,
            "period": period,
            "timing": steam.time_band(kickoff - t0),
            "size": steam.size_band(x["median"]),
            "moved": str(min(len(x["books"]), 5)) + ("+" if len(x["books"]) >= 5 else ""),
            "speed": "under 1 min" if after[2] < 60 else "1 to 5 min" if after[2] < 300 else "5 to 15 min",
            "leader": x["leaders"][0] if len(x["leaders"]) == 1 else "tie",
            "shape": shape(x, books, side),
            "agree": ("yes" if other else "no") if market in ("1x2", "asian_handicap") else "totals",
            "league": events.get(event, "unknown"),
            "closed": close is not None,
        }
        scored = False
        for delay in DELAYS:
            t = t0 + delay
            opp = opportunity(market_at(books, market, side, t)) if t < kickoff else None
            if not opp:
                continue
            scored = True
            call = verdict(opp, period, kickoff - t, len(x["books"]))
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
                )
            )
        if not scored:
            missed["under three books"] += 1
        elif not close and kickoff <= now:
            missed["no close on that line"] += 1
    return rows, missed


def bucket(edge):
    return (
        "1 more than 4% short" if edge < -0.04
        else "2 short by 1 to 4%" if edge <= -MIN_EDGE
        else "3 about equal" if edge < MIN_EDGE
        else "4 more than 1% above"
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
    # A leading digit only sets the order of the rows.
    return [(re.sub(r"^\d ", "", str(n)), [r for r in rows if key(r) == n]) for n in names]


def league_groups(rows):
    count = {}
    for r in rows:
        count.setdefault(r["league"], set()).add(r["match"])
    big = {name for name, matches in count.items() if len(matches) >= 8}
    return split(rows, lambda r: r["league"] if r["league"] in big else "all leagues with under 8 matches")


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
    if not full:
        return out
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
    for sport, event, league, competition in checkpoint.execute("SELECT sport,event,league,competition FROM events"):
        events[event] = competition or league or "unknown"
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
            events.setdefault(e["event"], e.get("competition") or e.get("league") or "unknown")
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


def report(checkpoint, days, inventories, now):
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
    counts = {}
    for sport in d.MARKETS:
        found = waves_of(moves, sport)
        wanted = {(x["sel"][0], round(x["sel"][1]), *x["sel"][2:5]) for x in found}
        rows, missed = score(found, timeline(runs, wanted), results, events, now)
        counts[sport] = (len(found), len(rows))
        out += ["", f"# {sport.title()}", "", f"{len(found)} consensus moves rebuilt. Not scored: " + ", ".join(f"{k} {v}" for k, v in missed.items()) + "."]
        if sport == "football":
            flags = sum(
                1
                for x in found
                if x["sel"][3] == "half_time"
                and not any(y["sel"][0] == x["sel"][0] and y["sel"][3] == "full_time" and abs(y["detected"] - x["detected"]) <= 1800 for y in found)
            )
            out += [f"Half-time moves with no full-time move within 30 minutes: {flags}."]
        out += section("Test matches (not seen when the rules were fixed)", [r for r in rows if r["test"]], False)
        out += section("Earlier matches (already seen, exploratory only)", [r for r in rows if not r["test"]], sport == "football")
    return "\n".join(out) + "\n", counts


def main(target):
    now = time.time()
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
            text, counts = report(checkpoint, days, inventories, now)
        finally:
            checkpoint.close()
    name = "lab-" + datetime.fromtimestamp(now, w.UK).strftime("%Y%m%d-%H%M") + ".md"
    Path(target).mkdir(parents=True, exist_ok=True)
    (Path(target) / name).write_text(text, encoding="utf8")
    for sport, (found, scored) in counts.items():
        print(f"{sport}: {found} consensus moves rebuilt, {scored} scored entries.", flush=True)
    print("Private report saved as " + name, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(sys.argv[1])
    except Exception as exc:  # noqa: BLE001 - no data or addresses in a public log
        where = exc.__traceback__
        while where.tb_next:
            where = where.tb_next
        sys.exit(f"Lab stopped ({type(exc).__name__} in {Path(where.tb_frame.f_code.co_filename).stem} line {where.tb_lineno}).")
