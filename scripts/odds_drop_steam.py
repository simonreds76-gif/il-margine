"""Consensus moves ("steam") and a running tally of which book moves first.

A wave is three or more books each shortening the same selection by 2% or
more within 15 minutes, each book measured from its own odds 15 minutes
before. The desk's Steam view uses the same rule. Waves are rebuilt from the
rolling moves each scan and kept for good once their moves leave the store,
so the tally keeps adding up across days.

Each wave is also judged: did the odds keep shortening to kick-off (beat the
close), and did the selection win, settled at the post-move median odds.
Results come from the provider's results feed, only for matches that had a
wave, a few per scan inside the shared request budget. Half-time markets are
judged on the close only: the feed has no half-time score.
"""

import bisect
import json
import statistics

import odds_drop as d

WINDOW = 15 * 60
MIN_BOOKS = 3
MIN_EACH = 2.0
KEY = ("event", "kickoff", "market", "period", "line", "side")
PERIODS = {"day": d.DAY, "week": 7 * d.DAY, "all": None}
RESULT_AFTER = 3 * 3600  # ask for a result this long after kick-off
RESULT_RETRY = 30 * 60
RESULT_GIVE_UP = 4 * d.DAY
RESULTS_PER_SCAN = 4


def connect(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS steam_waves(sport TEXT,event TEXT,kickoff REAL,
        market TEXT,period TEXT,line TEXT,side TEXT,end_at REAL,leaders TEXT,books TEXT,
        median REAL,price REAL,close REAL,
        PRIMARY KEY(sport,event,kickoff,market,period,line,side,end_at)) WITHOUT ROWID"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS moves_selection ON moves(sport,event,market,period,line,side,book,received)"
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS steam_results(sport TEXT,event TEXT,state TEXT,
        home INTEGER,away INTEGER,checked REAL,PRIMARY KEY(sport,event)) WITHOUT ROWID"""
    )


def standing(series, t):
    """The odds a book stood at, at time t: last change at or before t, else the odds before its first change."""
    times, olds, news = series
    i = bisect.bisect_right(times, t)
    return news[i - 1] if i else olds[0]


def waves(db, sport, since):
    rows = db.execute(
        """SELECT event,kickoff,market,period,line,side,book,old,new,drop_pct,quoted,received
        FROM moves WHERE sport=? AND kind='price' AND received>=? ORDER BY received""",
        (sport, since - WINDOW),
    )
    by_sel = {}
    for r in rows:
        r = dict(r)
        by_sel.setdefault(tuple(r[k] for k in KEY), []).append(r)
    out = []
    for sel, moves in by_sel.items():
        drops = [m for m in moves if m["drop_pct"] > 0]
        if len({m["book"] for m in drops}) < MIN_BOOKS:
            continue
        series = {}
        for m in moves:
            times, olds, news = series.setdefault(m["book"], ([], [], []))
            times.append(m["received"])
            olds.append(float(m["old"]))
            news.append(float(m["new"]))
        wave = None
        start = 0
        for n, end in enumerate(drops):
            t = end["received"]
            while drops[start]["received"] <= t - WINDOW:
                start += 1
            stop = n + 1
            while stop < len(drops) and drops[stop]["received"] <= t:
                stop += 1
            inside = drops[start:stop]
            moved = []
            for book in {m["book"] for m in inside}:
                before = standing(series[book], t - WINDOW)
                after = standing(series[book], t)
                if not before or before <= 1 or after is None:
                    continue
                change = 100 * (before - after) / before
                if change >= MIN_EACH:
                    first = min((m for m in inside if m["book"] == book), key=lambda m: m["quoted"])
                    moved.append((book, first["quoted"], change))
            if len(moved) < MIN_BOOKS:
                continue
            lead = min(q for _, q, _ in moved)
            kickoff = sel[1]
            found = {
                "sel": sel,
                "end": t,
                "leaders": sorted(b for b, q, _ in moved if q == lead),
                "books": sorted(
                    (
                        {
                            "book": b,
                            "after": round(q - lead),
                            "change": round(c, 1),
                            "price": standing(series[b], t),
                            "last": standing(series[b], kickoff),
                        }
                        for b, q, c in moved
                    ),
                    key=lambda x: (x["after"], x["book"]),
                ),
                "median": round(statistics.median(c for _, _, c in moved), 1),
            }
            found["price"] = round(statistics.median(b["price"] for b in found["books"]), 3)
            found["detected"] = t
            # Overlapping windows are one wave. Keep its strongest reading for the
            # move itself, but judge it at the odds when it was first seen: the
            # deepest point is only known afterwards, so judging there would make
            # every move look worse against the close than it is.
            if wave and t - wave["end"] <= WINDOW:
                if (len(found["books"]), found["median"]) >= (len(wave["books"]), wave["median"]):
                    found["price"], found["detected"] = wave["price"], wave["detected"]
                    out[-1] = wave = found
                continue
            out.append(found)
            wave = found
    return [w for w in out if w["end"] >= since] if since else out


def closing(books, now, kickoff):
    """Median of the wave books' last odds, once the match has started."""
    if kickoff > now:
        return None
    return round(statistics.median(b["last"] for b in books), 3)


def update(db, sport, now):
    """Rebuild the waves the rolling moves still cover, keep older ones' last odds
    up to date until kick-off, then report the tally."""
    connect(db)
    # Only waves whose whole 15-minute look-back is still in the store are rebuilt.
    cutoff = now - d.DAY + WINDOW
    found = waves(db, sport, cutoff)
    with db:
        db.execute("DELETE FROM steam_waves WHERE sport=? AND end_at>=?", (sport, cutoff))
        db.executemany(
            "INSERT OR REPLACE INTO steam_waves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    sport,
                    *w["sel"],
                    w["end"],
                    json.dumps(w["leaders"]),
                    json.dumps(w["books"]),
                    w["median"],
                    w["price"],
                    closing(w["books"], now, w["sel"][1]),
                )
                for w in found
            ],
        )
        # Older waves: their books' odds can still move until kick-off.
        for row in db.execute(
            """SELECT event,kickoff,market,period,line,side,end_at,books FROM steam_waves
            WHERE sport=? AND end_at<? AND close IS NULL""",
            (sport, cutoff),
        ).fetchall():
            event, kickoff, market, period, line, side, end, books = row
            books = json.loads(books)
            for b in books:
                latest = db.execute(
                    """SELECT new FROM moves WHERE sport=? AND kind='price' AND event=? AND kickoff=?
                    AND market=? AND period=? AND line=? AND side=? AND book=? AND received<=?
                    ORDER BY received DESC LIMIT 1""",
                    (sport, event, kickoff, market, period, line, side, b["book"], kickoff),
                ).fetchone()
                if latest:
                    b["last"] = float(latest[0])
            db.execute(
                """UPDATE steam_waves SET books=?,close=? WHERE sport=? AND event=? AND kickoff=?
                AND market=? AND period=? AND line=? AND side=? AND end_at=?""",
                (json.dumps(books), closing(books, now, kickoff), sport, event, kickoff, market, period, line, side, end),
            )
    return tally(db, sport, now)


def pending_results(db, now):
    connect(db)
    return db.execute(
        """SELECT DISTINCT w.sport,w.event,w.kickoff FROM steam_waves w
        LEFT JOIN steam_results r USING(sport,event)
        WHERE w.kickoff<? AND (r.state IS NULL OR (r.state='pending' AND r.checked<?))
        ORDER BY w.kickoff LIMIT ?""",
        (now - RESULT_AFTER, now - RESULT_RETRY, RESULTS_PER_SCAN),
    ).fetchall()


def fetch_results(db, now, ask=d.request):
    """Ask for a few final scores of matches that had a wave. Raises d.Stop with the budget."""
    for sport, event, kickoff in pending_results(db, now):
        found = ask(db, "results/" + event)
        score = found.get("score") if isinstance(found, dict) else None
        home = score.get("home") if isinstance(score, dict) else None
        away = score.get("away") if isinstance(score, dict) else None
        if isinstance(home, int) and isinstance(away, int) and found.get("event_id") in (None, event):
            row = (sport, event, "final", home, away, now)
        else:
            row = (sport, event, "none" if now - kickoff > RESULT_GIVE_UP else "pending", None, None, now)
        with db:
            db.execute("INSERT OR REPLACE INTO steam_results VALUES(?,?,?,?,?,?)", row)


def halves(line):
    """A quarter line is two bets of half the stake on the lines either side."""
    line = float(line)
    if (line * 4) % 2:
        return (line - 0.25, line + 0.25)
    return (line, line)


def settle(market, line, side, home, away, price):
    """Profit on one unit at `price`, or None when the market cannot be settled."""
    if market == "1x2":
        won = {"home": home > away, "draw": home == away, "away": away > home}.get(side)
        return None if won is None else (price - 1 if won else -1.0)
    profit = 0.0
    for part in halves(line):
        if market == "totals" and side in ("over", "under"):
            margin = (home + away - part) * (1 if side == "over" else -1)
        elif market == "asian_handicap" and side in ("home", "away"):
            margin = (home - away + part) if side == "home" else (away - home - part)
        else:
            return None
        profit += 0.5 * ((price - 1) if margin > 0 else (-1.0 if margin < 0 else 0.0))
    return round(profit, 4)


def size_band(median):
    return "2–4%" if median < 4 else "4–8%" if median < 8 else "8%+"


def time_band(seconds):
    return "under 1h" if seconds < 3600 else "1–6h" if seconds < 6 * 3600 else "6–24h" if seconds < d.DAY else "over 24h"


def judge(group):
    """Beat the close and results for a group of waves."""
    closed = [w for w in group if w["close"]]
    settled = [w for w in group if w["profit"] is not None]
    profit = sum(w["profit"] for w in settled)
    return {
        "waves": len(group),
        "closed": len(closed),
        "beat": sum(w["close"] < w["price"] for w in closed),
        "clv": round(100 * statistics.mean(w["price"] / w["close"] - 1 for w in closed), 2) if closed else None,
        "settled": len(settled),
        "won": sum(w["profit"] > 0 for w in settled),
        "profit": round(profit, 2),
        "roi": round(100 * profit / len(settled), 1) if settled else None,
    }


def tally(db, sport, now):
    connect(db)
    rows = db.execute(
        """SELECT w.end_at,w.kickoff,w.market,w.period,w.line,w.side,w.leaders,w.books,w.median,
        w.price,w.close,r.state,r.home,r.away FROM steam_waves w
        LEFT JOIN steam_results r USING(sport,event) WHERE w.sport=? ORDER BY w.end_at""",
        (sport,),
    ).fetchall()
    found = []
    for end, kickoff, market, period, line, side, leaders, books, median, price, close, state, home, away in rows:
        profit = None
        if state == "final" and period == "full_time" and price:
            profit = settle(market, line, side, home, away, price)
        found.append(
            {
                "end": end,
                "leaders": json.loads(leaders),
                "books": json.loads(books),
                "market": market,
                "period": period,
                "size": size_band(median),
                "timing": time_band(kickoff - end),
                "price": price,
                "close": close,
                "profit": profit,
            }
        )
    report = {"since": found[0]["end"] if found else None, "periods": {}}
    for name, span in PERIODS.items():
        group = [w for w in found if not span or w["end"] >= now - span]
        books = {}
        for w in group:
            for b in w["books"]:
                row = books.setdefault(b["book"], {"book": b["book"], "led": 0, "followed": 0, "lags": []})
                if b["book"] in w["leaders"]:
                    row["led"] += 1
                else:
                    row["followed"] += 1
                    row["lags"].append(b["after"])
        listed = []
        for row in books.values():
            lags = row.pop("lags")
            row["lag"] = round(statistics.median(lags)) if lags else None
            row.update({"when_led": judge([w for w in group if row["book"] in w["leaders"]])})
            listed.append(row)
        listed.sort(key=lambda r: (-r["led"], r["followed"], r["book"]))
        splits = {}
        for key in ("market", "period", "size", "timing"):
            values = sorted({w[key] for w in group})
            splits[key] = [dict(judge([w for w in group if w[key] == v]), key=v) for v in values]
        splits["books"] = [
            dict(judge([w for w in group if len(w["books"]) == n]), key=str(n))
            for n in sorted({len(w["books"]) for w in group})
        ]
        report["periods"][name] = {"waves": len(group), "overall": judge(group), "books": listed, "splits": splits}
    return report
