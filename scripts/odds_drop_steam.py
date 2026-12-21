"""Consensus moves ("steam") and a running tally of which book moves first.

A wave is three or more books each shortening the same selection by 2% or
more within 15 minutes, each book measured from its own odds 15 minutes
before. The desk's Steam view uses the same rule. Waves are rebuilt from the
rolling moves each scan and kept for good once their moves leave the store,
so the tally keeps adding up across days.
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


def connect(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS steam_waves(sport TEXT,event TEXT,kickoff REAL,
        market TEXT,period TEXT,line TEXT,side TEXT,end_at REAL,leaders TEXT,books TEXT,
        median REAL,PRIMARY KEY(sport,event,kickoff,market,period,line,side,end_at)) WITHOUT ROWID"""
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
            found = {
                "sel": sel,
                "end": t,
                "leaders": sorted(b for b, q, _ in moved if q == lead),
                "books": sorted(
                    ({"book": b, "after": round(q - lead), "change": round(c, 1)} for b, q, c in moved),
                    key=lambda x: (x["after"], x["book"]),
                ),
                "median": round(statistics.median(c for _, _, c in moved), 1),
            }
            # Overlapping windows are one wave. Keep its strongest reading.
            if wave and t - wave["end"] <= WINDOW:
                if (len(found["books"]), found["median"]) >= (len(wave["books"]), wave["median"]):
                    out[-1] = wave = found
                continue
            out.append(found)
            wave = found
    return [w for w in out if w["end"] >= since] if since else out


def update(db, sport, now):
    """Rebuild the waves the rolling moves still cover, then report the tally."""
    connect(db)
    # Only waves whose whole 15-minute look-back is still in the store are rebuilt.
    cutoff = now - d.DAY + WINDOW
    found = waves(db, sport, cutoff)
    with db:
        db.execute("DELETE FROM steam_waves WHERE sport=? AND end_at>=?", (sport, cutoff))
        db.executemany(
            "INSERT OR REPLACE INTO steam_waves VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [
                (sport, *w["sel"], w["end"], json.dumps(w["leaders"]), json.dumps(w["books"]), w["median"])
                for w in found
            ],
        )
    return tally(db, sport, now)


def tally(db, sport, now):
    rows = db.execute(
        "SELECT end_at,leaders,books FROM steam_waves WHERE sport=? ORDER BY end_at", (sport,)
    ).fetchall()
    report = {"since": rows[0][0] if rows else None, "periods": {}}
    for name, span in PERIODS.items():
        count = 0
        books = {}
        for end, leaders, members in rows:
            if span and end < now - span:
                continue
            count += 1
            leaders = json.loads(leaders)
            for b in json.loads(members):
                row = books.setdefault(b["book"], {"book": b["book"], "led": 0, "followed": 0, "lags": []})
                if b["book"] in leaders:
                    row["led"] += 1
                else:
                    row["followed"] += 1
                    row["lags"].append(b["after"])
        listed = []
        for row in books.values():
            lags = row.pop("lags")
            row["lag"] = round(statistics.median(lags)) if lags else None
            listed.append(row)
        listed.sort(key=lambda r: (-r["led"], r["followed"], r["book"]))
        report["periods"][name] = {"waves": count, "books": listed}
    return report
