"""All-league collector shared by the daytime worker and offline tests."""

import csv
import json
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from itertools import chain, zip_longest
from math import ceil
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://api.infersports.dev/v1/"
BOOKS = ("crown", "sbobet", "macau", "m8bet", "nova88", "hkjc")
MARKETS = {
    "football": ("1x2", "asian_handicap", "totals"),
    "basketball": ("asian_handicap", "totals"),
}
MAX_AGE = 300
MAX_GAP = 300
DAY = 86400
KEYED_CAP = 4500
PERIODS = ("full_time", "half_time")
KEYLESS_CAP = 180
PACE = 4000
GRACE = 60
CONFIRM = 600
DISCOVERY_INTERVAL = 15 * 60
UNPRICED_INTERVAL = 15 * 60
# Matches kicking off within NEAR are checked on every scan, the rest every
# FAR_INTERVAL. Scans are never closer than MIN_INTERVAL.
NEAR = 6 * 3600
FAR_INTERVAL = 5 * 60
MIN_INTERVAL = 45


def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


def stamp(value):
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo:
            return dt.timestamp()
    except (ValueError, OverflowError, OSError):
        pass
    return None


class Ledger(sqlite3.Connection):
    before_request = None
    scan_limit = None


def connect(path):
    db = sqlite3.connect(path, factory=Ledger)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA journal_mode=WAL")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS chart_runs(
            series TEXT, start REAL, end_at REAL, prices TEXT, joined INTEGER,
            PRIMARY KEY(series,start)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS calls(at REAL, path TEXT, code INTEGER);
        CREATE INDEX IF NOT EXISTS recent_calls ON calls(at);
        CREATE TABLE IF NOT EXISTS gates(name TEXT PRIMARY KEY, until REAL);
        CREATE TABLE IF NOT EXISTS coverage(poll REAL,sport TEXT,event TEXT,book TEXT,market TEXT);
        CREATE TABLE IF NOT EXISTS runs(poll REAL PRIMARY KEY,state TEXT,calls INTEGER,due REAL);
        CREATE TABLE IF NOT EXISTS sweeps(poll REAL,sport TEXT,PRIMARY KEY(sport,poll));
        CREATE TABLE IF NOT EXISTS discovery_cache(
            sport TEXT PRIMARY KEY,poll REAL,payload TEXT);
        CREATE TABLE IF NOT EXISTS unpriced(
            sport TEXT,event TEXT,kickoff REAL,poll REAL,PRIMARY KEY(sport,event));
        CREATE TABLE IF NOT EXISTS deferred(
            sport TEXT,poll REAL,fixtures INTEGER,PRIMARY KEY(sport,poll));
        CREATE TABLE IF NOT EXISTS skips(sport TEXT,poll REAL,event TEXT,
            PRIMARY KEY(sport,poll,event)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS slate(poll REAL,sport TEXT,event TEXT,league TEXT,competition TEXT,
            PRIMARY KEY(sport,poll,event));
        CREATE TABLE IF NOT EXISTS freshness(poll REAL,sport TEXT,event TEXT,flagged INTEGER,
            old_snapshot INTEGER,old_quote INTEGER,invalid_clock INTEGER,priced INTEGER,
            PRIMARY KEY(sport,poll,event));

        CREATE TABLE IF NOT EXISTS health(poll REAL, sport TEXT, event TEXT, received REAL,
            state TEXT, rows INTEGER, stale INTEGER, accepted INTEGER);
        CREATE INDEX IF NOT EXISTS health_event ON health(sport,poll,event);
        CREATE INDEX IF NOT EXISTS last_event_poll ON health(sport,event,poll);
        CREATE TABLE IF NOT EXISTS events(sport TEXT, event TEXT, league TEXT, competition TEXT,
            home TEXT, away TEXT, kickoff REAL, local_id TEXT, PRIMARY KEY(sport,event,kickoff));
        CREATE TABLE IF NOT EXISTS closed(sport TEXT,event TEXT,PRIMARY KEY(sport,event));
        CREATE TABLE IF NOT EXISTS observations(sport TEXT,event TEXT,kickoff REAL,book TEXT,
            market TEXT,period TEXT,line TEXT,side TEXT,price TEXT,status TEXT,quoted REAL,
            received REAL,poll REAL,main INTEGER,
            PRIMARY KEY(sport,event,kickoff,book,market,period,line,side,quoted));
        CREATE INDEX IF NOT EXISTS main_quotes ON observations(sport,event,kickoff,book,market,period,quoted)
            WHERE main=1;
        CREATE TABLE IF NOT EXISTS open_baselines(sport TEXT,event TEXT,kickoff REAL,book TEXT,
            market TEXT,period TEXT,line TEXT,quoted REAL,snapshot REAL,received REAL,poll REAL,
            PRIMARY KEY(sport,event,kickoff,book,market,period,line));
        CREATE TABLE IF NOT EXISTS baseline_counts(sport TEXT,poll REAL,event TEXT,retained INTEGER,
            PRIMARY KEY(sport,poll,event));
        CREATE TABLE IF NOT EXISTS line_choices(
            sport TEXT,event TEXT,kickoff REAL,book TEXT,market TEXT,period TEXT,
            poll REAL,received REAL,line TEXT,source TEXT,scores TEXT,snapshot REAL,
            PRIMARY KEY(sport,event,kickoff,book,market,period)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS inferred_shifts(
            poll REAL,sport TEXT,event TEXT,book TEXT,market TEXT,period TEXT,
            PRIMARY KEY(poll,sport,event,book,market,period)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS moves(poll REAL, sport TEXT, event TEXT, kickoff REAL, book TEXT,
            market TEXT,period TEXT,line TEXT,side TEXT,kind TEXT,old TEXT,new TEXT,drop_pct REAL,
            quoted REAL,received REAL);
        CREATE INDEX IF NOT EXISTS moves_day ON moves(sport,received);
        CREATE TABLE IF NOT EXISTS first_seen(event TEXT PRIMARY KEY, payload TEXT);
        CREATE TABLE IF NOT EXISTS chart_checks(poll REAL,sport TEXT,checked INTEGER,failed INTEGER,
            PRIMARY KEY(poll,sport)) WITHOUT ROWID;
    """)
    # Checkpoints saved by the first main-line release lack this column.
    if "snapshot" not in {r[1] for r in db.execute("PRAGMA table_info(line_choices)")}:
        db.execute("ALTER TABLE line_choices ADD COLUMN snapshot REAL")
    return db


class Stop(Exception):
    """Defer to a later invocation."""


@contextmanager
def exclusive(path):
    # A separate SQLite lock releases on crash without rolling back the request ledger.
    lock = sqlite3.connect(str(path) + ".lock", timeout=0)
    try:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise Stop("another collector holds the lock") from None
        yield
    finally:
        lock.close()


def gate(db, name, until):
    db.execute(
        """INSERT INTO gates VALUES(?,?) ON CONFLICT(name)
                  DO UPDATE SET until=max(until,excluded.until)""",
        (name, until),
    )


def reserve(db, now, keyed, path="test"):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM gates WHERE name='retry' AND until>?", (now,)
        ).fetchone():
            raise Stop("Retry-After active")
        day, minute = db.execute(
            "SELECT count(*),sum(at>?) FROM calls WHERE at>?", (now - 60, now - 86400)
        ).fetchone()
        if day >= (KEYED_CAP if keyed else KEYLESS_CAP) or (minute or 0) >= 48:
            raise Stop("shared request reserve reached")
        if db.before_request is not None:
            db.before_request(now)
        return db.execute("INSERT INTO calls VALUES(?,?,0)", (now, path)).lastrowid


def request(db, path, params=None, *, body=None):
    key = os.environ.get("INFERSPORTS_API_KEY", "").strip()
    last = db.execute("SELECT max(at) FROM calls").fetchone()[0]
    if last:
        time.sleep(max(0, min(1.3, last + 1.3 - time.time())))
    call = reserve(db, time.time(), bool(key), path)
    try:
        r = requests.request(
            "POST" if body else "GET",
            BASE + path,
            params=params,
            json=body,
            headers={"Authorization": "Bearer " + key} if key else {},
            allow_redirects=False,
            timeout=15,
        )
        retry = r.headers.get("Retry-After")
        with db:
            db.execute("UPDATE calls SET code=? WHERE rowid=?", (r.status_code, call))
            if r.headers.get("X-RateLimit-Remaining") == "0":
                # Other applications can use the same key. Preserve the last
                # successful response, but honour the provider's reset globally.
                try:
                    reset = int(r.headers.get("X-RateLimit-Reset", ""))
                except (TypeError, ValueError):
                    reset = 0
                gate(db, "retry", reset if reset > time.time() else time.time() + 90)
            if retry or r.status_code == 429:
                try:
                    until = time.time() + int(retry or 90)
                except ValueError:
                    try:
                        until = parsedate_to_datetime(retry).timestamp()
                    except (ValueError, TypeError, OverflowError):
                        until = time.time() + 90
                gate(db, "retry", until)
        if r.status_code == 429 or retry:
            raise Stop("provider requested backoff")
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, dict):
                return data
    except (requests.RequestException, ValueError):
        pass
    return {}


def pages(db, path, **params):
    cursors = set()
    while True:
        response = request(db, path, dict(params, limit=200))
        if not isinstance(response.get("data"), list):
            raise Stop("discovery unavailable")
        yield from response["data"]
        cursor = (response.get("page") or {}).get("next_cursor")
        if not cursor:
            break
        if cursor in cursors:
            raise Stop("repeated discovery cursor")
        cursors.add(cursor)
        params["cursor"] = cursor


def filters(sport):
    return {
        # No period filter: one call returns full time and half time.
        "format": "decimal",
        "markets": ",".join(MARKETS[sport]),
        "bookmakers": ",".join(BOOKS),
    }


def spot(db, event, sport, opening=False):
    if not re.fullmatch(r"evt_[A-Za-z0-9]+", event):
        raise Stop("invalid event")
    # Optional provider first seen context only. Never enters the detection path.
    if opening:
        saved = db.execute(
            "SELECT payload FROM first_seen WHERE event=?", (event,)
        ).fetchone()
        if saved:
            return json.loads(saved[0])
    path = f"events/{event}/" + ("opening" if opening else "odds")
    if db.execute(
        "SELECT 1 FROM calls WHERE path=? AND at>?", (path, time.time() - 90)
    ).fetchone():
        raise Stop("spot check cooling down")
    data = request(db, path, filters(sport))
    if (
        opening
        and data.get("event_id") == event
        and isinstance(data.get("opening"), list)
    ):
        with db:
            db.execute("INSERT INTO first_seen VALUES(?,?)", (event, json.dumps(data)))
    return data


# These are verified local names only. Discovery accepts every competition.
LOCAL_COMPETITIONS = {
    "lg_T9268DXK": "Premier League",
    "lg_QXCSBRME": "Serie A",
    "lg_PYBWSDEA": "La Liga",
    "lg_PGYWSDEA": "Bundesliga",
    "lg_CNSP3BPA": "Ligue 1",
    "lg_CNBP3BPA": "Champions League",
}
# Whole names only. Never strip gender, age, reserve or other team qualifiers.
ALIASES = {
    "Nottm Forest": "Nottingham Forest",
    "Everton": "Everton FC",
    "Brighton": "Brighton & Hove Albion",
    "Ipswich": "Ipswich Town",
    "Sunderland": "Sunderland AFC",
    "Arsenal": "Arsenal FC",
    "Venezia": "Venezia FC",
    "Monza": "AC Monza",
    "Torino": "Torino FC",
    "Cagliari": "Cagliari Calcio",
    "Genoa": "Genoa CFC",
    "Udinese": "Udinese Calcio",
    "Atalanta": "Atalanta BC",
    "Napoli": "SSC Napoli",
    "Vallecano": "Rayo Vallecano",
    "Malaga": "Malaga CF",
    "Celta Vigo": "RC Celta de Vigo",
    "Getafe": "Getafe CF",
    "Levante": "Levante UD",
    "Alaves": "Deportivo Alaves",
    "Elche": "Elche CF",
    "La Coruna": "RC Deportivo de A Coruna",
    "Freiburg": "SC Freiburg",
    "Stuttgart": "VfB Stuttgart",
    "Hoffenheim": "TSG Hoffenheim",
    "Monchengladbach": "Borussia Monchengladbach",
}


def match(event, rows):
    league = LOCAL_COMPETITIONS.get(event["league"]["id"])
    start = stamp(event.get("scheduled_at"))
    if event["sport"] != "football" or not league or not start:
        return None
    home, away = [event[k]["name"] for k in ("home_team", "away_team")]
    ids = {
        r["event_id"]
        for r in rows
        if r["competition"] == league
        and r["home_team"] in (home, ALIASES.get(home, home))
        and r["away_team"] in (away, ALIASES.get(away, away))
        and stamp(r["kickoff_at"]) == start
        and r["event_id"]
    }
    return ids.pop() if len(ids) == 1 else None


def line_text(value):
    number = Decimal(str(value))
    if (
        not number.is_finite()
        or abs(number) > 1000
        or number * 4 != (number * 4).to_integral_value()
    ):
        raise ValueError
    return format(number.normalize(), "f") if number else "0"


def parse(q, sport):
    if not isinstance(q, dict):
        return None
    book, market = q.get("bookmaker"), q.get("market_type")
    if (
        book not in BOOKS
        or market not in MARKETS[sport]
        or q.get("period") not in PERIODS
        or q.get("format", "decimal") != "decimal"
        or q.get("status") != "open"
    ):
        return None
    sides = {
        "1x2": {"home", "draw", "away"},
        "asian_handicap": {"home", "away"},
        "totals": {"over", "under"},
    }[market]
    prices = q.get("prices")
    if not isinstance(prices, dict) or set(prices) != sides:
        return None
    try:
        line = "" if market == "1x2" and q.get("line") is None else line_text(q["line"])
        if market == "1x2" and line:
            return None
        parsed = {k: Decimal(str(v)) for k, v in prices.items()}
        if all(p.is_finite() and 1 < p < 1000000 for p in parsed.values()):
            return (book, market, q["period"], line), parsed
    except (InvalidOperation, ValueError, KeyError):
        pass
    return None


def record(
    db,
    fixture,
    key,
    prices,
    quoted,
    received,
    poll,
    main,
    snapshot,
    previous_poll,
    current,
    max_gap,
):
    """An unchanged open line renews receipt continuity without creating a price tick."""
    prefix = (*fixture, *key)

    def move(kind, side, old, new, drop=None):
        db.execute(
            "INSERT INTO moves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (poll, *prefix, side, kind, str(old), str(new), drop, quoted, received),
        )

    prior = db.execute(
        """SELECT * FROM open_baselines WHERE sport=? AND event=? AND kickoff=?
            AND book=? AND market=? AND period=? AND line=?""",
        prefix,
    ).fetchone()
    if prior and (
        quoted < prior["quoted"]
        or snapshot < prior["snapshot"]
        or received < prior["received"]
    ):
        return False
    # The immutable observation records the first receipt of each provider tick.
    # A repeat can refresh the baseline only if ALL sides still agree.
    latest = db.execute(
        """SELECT max(quoted) FROM observations WHERE sport=? AND event=? AND kickoff=?
            AND book=? AND market=? AND period=? AND line=?""",
        prefix,
    ).fetchone()[0]
    if latest is not None and quoted < latest:
        return False
    old = {
        r["side"]: Decimal(r["price"])
        for r in db.execute(
            """SELECT side,price FROM observations WHERE sport=? AND event=? AND kickoff=?
            AND book=? AND market=? AND period=? AND line=? AND quoted=?""",
            (*prefix, latest),
        )
    }
    if quoted == latest and old != prices:
        return False

    # as_of dates the change on the provider's clock. It is new to us only
    # if it is later than the snapshot we last received, whatever our own
    # receipt time, so provider lag and clock offsets cannot hide a move.
    if (
        prior
        and prior["snapshot"] < quoted <= snapshot
        and prior["poll"] == previous_poll
        and prior["quoted"] == latest
        and 0 < received - prior["received"] <= max_gap
        and quoted > latest
    ):
        for side, price in prices.items():
            if side in old and price != old[side]:
                move(
                    "price",
                    side,
                    old[side],
                    price,
                    float(100 * (old[side] - price) / old[side]),
                )

    if latest != quoted:
        db.executemany(
            "INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    *prefix,
                    side,
                    str(price),
                    "open",
                    quoted,
                    received,
                    poll,
                    main and current,
                )
                for side, price in prices.items()
            ],
        )
    # Record actual receipts, not inferred source times. A flat run stores
    # only its two ends. Never bridge a missing, invalid or suspended line.
    series = json.dumps(
        (*prefix[:2], float(prefix[2]), *prefix[3:]), separators=(",", ":")
    )
    continuous = bool(
        prior
        and prior["poll"] == previous_poll
        and prior["quoted"] == latest
        and 0 < received - prior["received"] <= max_gap
    )
    updated = False
    if continuous and old == prices:
        updated = (
            db.execute(
                "UPDATE chart_runs SET end_at=? WHERE series=? AND start=(SELECT max(start) FROM chart_runs WHERE series=?) AND end_at=?",
                (received, series, series, prior["received"]),
            ).rowcount
            == 1
        )
    if not updated:
        if (
            continuous
            and not db.execute(
                "SELECT 1 FROM chart_runs WHERE series=? LIMIT 1", (series,)
            ).fetchone()
        ):
            # A deployment can take over an existing baseline mid-day.
            db.execute(
                "INSERT INTO chart_runs VALUES(?,?,?,?,0)",
                (
                    series,
                    prior["received"],
                    prior["received"],
                    json.dumps({k: str(v) for k, v in old.items()}),
                ),
            )
        db.execute(
            "INSERT OR IGNORE INTO chart_runs VALUES(?,?,?,?,?)",
            (
                series,
                received,
                received,
                json.dumps(
                    {k: str(v) for k, v in prices.items()}, separators=(",", ":")
                ),
                int(continuous),
            ),
        )
    db.execute(
        "INSERT OR REPLACE INTO open_baselines VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (*prefix, quoted, snapshot, received, poll),
    )
    return True


def track_main(db, group, lines, poll, received, previous_poll, max_gap, snapshot):
    """Compare one complete two-way market at a time, independent of row order."""
    # The normalized gap between the two implied probabilities is
    # abs(a-b)/(a+b) for decimal prices a and b. Avoid float tie-breaking.
    scores = {}
    for line, (prices, _, _) in lines.items():
        a, b = prices.values()
        scores[line] = abs(a - b) / (a + b)
    if any(flag is not None for _, _, flag in lines.values()):
        source = "provider"
        winners = [line for line, (_, _, flag) in lines.items() if flag is True]
    else:
        if len(lines) < 2:
            return
        source = "inferred"
        best = min(scores.values())
        winners = [line for line, score in scores.items() if score == best]
    if len(winners) != 1:
        return
    winner = winners[0]
    prior = db.execute(
        """SELECT * FROM line_choices WHERE sport=? AND event=?
        AND kickoff=? AND book=? AND market=? AND period=?""",
        group,
    ).fetchone()
    encoded = {line: str(value.normalize()) for line, value in scores.items()}
    db.execute(
        """INSERT OR REPLACE INTO line_choices(sport,event,kickoff,book,market,period,
        poll,received,line,source,scores,snapshot) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            *group,
            poll,
            received,
            winner,
            source,
            json.dumps(encoded, separators=(",", ":")),
            snapshot,
        ),
    )
    if (
        not prior
        or prior["poll"] != previous_poll
        or prior["source"] != source
        or not 0 < received - prior["received"] <= max_gap
        or prior["line"] == winner
    ):
        return
    old = prior["line"]
    when = lines[winner][1]
    # Same rule as price ticks: a change is new to us only if it is later
    # than the provider snapshot we last received. Rows saved before this
    # column existed fall back to our receipt time.
    seen = prior["snapshot"] if prior["snapshot"] is not None else prior["received"]
    if source == "inferred":
        # Require both candidates in both scans. A line merely appearing
        # or disappearing cannot be evidence of a change of main line.
        before = json.loads(prior["scores"])
        if old not in lines or winner not in before:
            return
        changed = [
            lines[line][1] for line in (old, winner) if before[line] != encoded[line]
        ]
        if not changed or min(changed) <= seen:
            return
        when = max(changed)
        db.execute(
            "INSERT INTO inferred_shifts VALUES(?,?,?,?,?,?)",
            (poll, *group[:2], *group[3:]),
        )
    elif when <= seen:
        return
    db.execute(
        "INSERT INTO moves VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (poll, *group, winner, "", "shift", old, winner, None, when, received),
    )


def live(item):
    return (
        item.get("status") in ("live", "finished", "in_play")
        or item.get("live") is True
    )


def ingest(db, events, response, received, poll):
    entries = defaultdict(list)
    data = response.get("data")
    for entry in data if isinstance(data, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("event_id"), str):
            entries[entry["event_id"]].append(entry)
    with db:
        for e in events:
            sport, eid = e["sport"], e["id"]
            start = stamp(e.get("scheduled_at"))
            fixture = (sport, eid, start)
            entry = entries[eid][0] if len(entries[eid]) == 1 else {}
            block = entry.get("odds")
            if not isinstance(block, dict):
                block = {}
            rows = block.get("odds")
            status = "ok"
            if live(e) or live(entry) or live(block) or (start and received >= start):
                db.execute("INSERT OR IGNORE INTO closed VALUES(?,?)", (sport, eid))
            if (
                not start
                or e.get("status") != "scheduled"
                or db.execute(
                    "SELECT 1 FROM closed WHERE sport=? AND event=?", (sport, eid)
                ).fetchone()
            ):
                status = "closed"
            elif (
                entry.get("error") is not None
                or block.get("event_id") != eid
                or not isinstance(rows, list)
            ):
                status = "missing"
            previous_poll = db.execute(
                "SELECT max(poll) FROM health WHERE sport=? AND event=?", (sport, eid)
            ).fetchone()[0]
            if previous_poll is not None and previous_poll >= poll:
                continue
            planned = False
            if previous_poll is not None:
                # A scan in between breaks continuity unless it planned to skip
                # this fixture (far from kick-off).
                between = db.execute(
                    """SELECT count(*),sum(EXISTS(SELECT 1 FROM skips k WHERE k.sport=s.sport
                    AND k.poll=s.poll AND k.event=?)) FROM sweeps s
                    WHERE s.sport=? AND s.poll>? AND s.poll<?""",
                    (eid, sport, previous_poll, poll),
                ).fetchone()
                if between[0] and between[1] != between[0]:
                    previous_poll = None
                planned = bool(between[0])
            plan = db.execute(
                "SELECT due FROM runs WHERE poll=? AND state='complete'",
                (previous_poll,),
            ).fetchone()
            # Only an explicit plan extends continuity, never a failed or skipped scan.
            max_gap = MAX_GAP
            if plan and plan["due"] and poll <= plan["due"] + GRACE:
                max_gap = max(MAX_GAP, plan["due"] - previous_poll + GRACE)
            if planned:
                max_gap = max(max_gap, FAR_INTERVAL + MAX_GAP)
            stale = accepted = retained = count = 0
            excluded = Counter()
            priced = False
            identity = db.execute(
                "SELECT league,home,away FROM events WHERE sport=? AND event=? AND kickoff=?",
                fixture,
            ).fetchone()
            if identity and tuple(identity) != (
                e["league"]["id"],
                e["home_team"]["name"],
                e["away_team"]["name"],
            ):
                status = "ambiguous"
            if status == "ok":
                books = {
                    (q.get("bookmaker"), q.get("market_type"))
                    for q in rows
                    if isinstance(q, dict)
                    and q.get("bookmaker") in BOOKS
                    and q.get("market_type") in MARKETS[sport]
                }
                db.executemany(
                    "INSERT INTO coverage VALUES(?,?,?,?,?)",
                    [(poll, sport, eid, b, m) for b, m in books],
                )
                league = e["league"]
                db.execute(
                    "INSERT OR REPLACE INTO events VALUES(?,?,?,?,?,?,?,?)",
                    (
                        sport,
                        eid,
                        league["id"],
                        LOCAL_COMPETITIONS.get(league["id"], league["name"]),
                        e["home_team"]["name"],
                        e["away_team"]["name"],
                        start,
                        e.get("local_id"),
                    ),
                )
                snapshot = stamp(block.get("as_of"))
                valid = []
                mains = Counter()
                markets = defaultdict(dict)
                invalid = set()
                keys = Counter()
                for q in rows:
                    count += 1
                    when = stamp(q.get("as_of")) if isinstance(q, dict) else None
                    parsed = parse(q, sport)
                    priced |= parsed is not None
                    # Attribute each exclusion once. Only the first reason is an explicit provider flag.
                    reason = None
                    if block.get("stale") is True:
                        reason = "flagged"
                    elif (
                        block.get("stale") is not False
                        or not snapshot
                        or not when
                        or max(snapshot, when) > received
                    ):
                        reason = "invalid_clock"
                    elif received - snapshot > MAX_AGE:
                        reason = "old_snapshot"
                    elif received - when > MAX_AGE:
                        reason = "old_quote"
                    if reason:
                        excluded[reason] += 1
                        stale += 1
                        if reason in ("flagged", "invalid_clock"):
                            continue
                    if parsed:
                        key, prices = parsed
                        main = q.get("is_main") is True and key[1] != "1x2"
                        keys[key] += 1
                        mains[key[:-1]] += main
                        valid.append(
                            (key, prices, when, main, reason is None, q.get("is_main"))
                        )
                for key, prices, when, main, current, flag in valid:
                    if keys[key] == 1 and record(
                        db,
                        fixture,
                        key,
                        prices,
                        when,
                        received,
                        poll,
                        main and mains[key[:-1]] == 1,
                        snapshot,
                        previous_poll,
                        current,
                        max_gap,
                    ):
                        if current:
                            accepted += 1
                        else:
                            retained += 1
                        if key[1] != "1x2" and when <= snapshot:
                            markets[key[:-1]][key[-1]] = (prices, when, flag)
                    else:
                        invalid.add(key[:-1])
                for group, lines in markets.items():
                    if group not in invalid:
                        track_main(
                            db,
                            (*fixture, *group),
                            lines,
                            poll,
                            received,
                            previous_poll,
                            max_gap,
                            snapshot,
                        )
            db.execute(
                "INSERT INTO baseline_counts VALUES(?,?,?,?)",
                (sport, poll, eid, retained),
            )
            db.execute(
                "INSERT OR REPLACE INTO freshness VALUES(?,?,?,?,?,?,?,?)",
                (
                    poll,
                    sport,
                    eid,
                    excluded["flagged"],
                    excluded["old_snapshot"],
                    excluded["old_quote"],
                    excluded["invalid_clock"],
                    priced,
                ),
            )
            db.execute(
                "INSERT INTO health VALUES(?,?,?,?,?,?,?,?)",
                (poll, sport, eid, received, status, count, stale, accepted),
            )
            # Delay only positively empty markets. Retry malformed responses,
            # missing entries and temporary suspensions of priced fixtures normally.
            db.execute("DELETE FROM unpriced WHERE sport=? AND event=?", (sport, eid))
            if (
                status == "ok"
                and not priced
                and (not rows or block.get("stale") is False)
                and all(
                    isinstance(q, dict) and q.get("status") in ("suspended", "closed")
                    for q in rows
                )
                and not db.execute(
                    "SELECT 1 FROM open_baselines WHERE sport=? AND event=? AND kickoff=? LIMIT 1",
                    fixture,
                ).fetchone()
            ):
                db.execute("INSERT INTO unpriced VALUES(?,?,?,?)", (*fixture, poll))


def board(db, sport, now):
    rows = db.execute(
        """SELECT m.*,e.home,e.away,e.competition,e.league,e.local_id FROM moves m
        JOIN events e USING(sport,event,kickoff) WHERE m.sport=? AND received>=?
        ORDER BY poll,received""",
        (sport, now - 86400 - CONFIRM),
    )
    moves = []
    groups = {}
    for r in rows:
        m = dict(r)
        if m["kind"] == "shift":
            inferred = db.execute(
                """SELECT 1 FROM inferred_shifts WHERE poll=? AND sport=?
                AND event=? AND book=? AND market=? AND period=?""",
                (m["poll"], sport, m["event"], m["book"], m["market"], m["period"]),
            ).fetchone()
            m["main_source"] = "inferred" if inferred else "provider"
        m["drop"] = m.pop("drop_pct")
        m.update(leaders=[], books=[], lag=None)
        moves.append(m)
        if m["kind"] != "price" or m["drop"] <= 0:
            continue
        key = tuple(
            m[k] for k in ("event", "kickoff", "market", "period", "line", "side")
        )
        group = groups.get(key)
        if not group or m["poll"] - group[0]["poll"] > CONFIRM:
            group = groups[key] = []
        group.append(m)
        first = group[0]
        if m["book"] not in first["books"]:
            first["books"].append(m["book"])
            if m["poll"] == first["poll"]:
                first["leaders"].append(m["book"])
            elif first["lag"] is None:
                first["lag"] = round(m["received"] - first["received"])
        for member in group:
            member.update(
                books=first["books"], leaders=first["leaders"], lag=first["lag"]
            )
    # Include scheduled events even if the request budget ran out or a batch entry failed.
    latest = db.execute(
        """SELECT max(poll) FROM (
        SELECT max(poll) AS poll FROM sweeps WHERE sport=?
        UNION ALL SELECT max(poll) FROM health WHERE sport=?)""",
        (sport, sport),
    ).fetchone()[0]
    last = dict(
        db.execute(
            """SELECT max(received) AS at,count(*) AS fixtures,sum(rows) AS total,
        sum(stale) AS stale,sum(accepted) AS fresh,sum(state!='ok') AS missing,
        sum(flagged) AS flagged,sum(old_snapshot) AS old_snapshot,sum(old_quote) AS old_quote,
        sum(invalid_clock) AS invalid_clock,sum(priced) AS priced,sum(retained) AS retained
        FROM health LEFT JOIN freshness USING(sport,poll,event) LEFT JOIN baseline_counts USING(sport,poll,event) WHERE sport=? AND poll=?""",
            (sport, latest),
        ).fetchone()
    )
    leagues = [
        dict(r)
        for r in db.execute(
            """SELECT league,competition,count(*) AS scheduled,
        coalesce(sum(priced),0) AS priced,coalesce(sum(accepted>0),0) AS eligible
        FROM slate LEFT JOIN freshness USING(sport,poll,event) LEFT JOIN health USING(sport,poll,event)
        WHERE sport=? AND poll=? GROUP BY league,competition ORDER BY competition,league""",
            (sport, latest),
        )
    ]
    last["scheduled"] = (
        sum(l["scheduled"] for l in leagues) if leagues else last["fixtures"]
    )
    skipped = db.execute(
        "SELECT fixtures FROM deferred WHERE sport=? AND poll=?", (sport, latest)
    ).fetchone()
    last["deferred"] = skipped[0] if skipped else 0
    last["unpolled"] = last["scheduled"] - last["fixtures"] - last["deferred"]
    if last["deferred"] and last["deferred"] == last["scheduled"]:
        # Report the actual last receipt when all fixtures are waiting.
        last["at"] = db.execute(
            "SELECT max(received) FROM health WHERE sport=?", (sport,)
        ).fetchone()[0]
        last["priced"] = 0
    run = db.execute("SELECT * FROM runs WHERE poll=?", (latest,)).fetchone()
    return {
        "sport": sport,
        "run": dict(run) if run else None,
        "health": last,
        "leagues": leagues,
        # Include pre-window evidence only when a drop can still belong to
        # the first ten minutes of the visible board. Never count it in totals.
        "leadIn": [
            dict(m, uk=None)
            for m in moves
            if m["received"] < now - 86400 and m["kind"] == "price" and m["drop"] > 0
        ],
        "moves": [m for m in reversed(moves) if m["received"] >= now - 86400],
    }


def captures():
    for kind in ("1x2", "goals"):
        path = ROOT / f"data/football-form/football-{kind}-odds-history.csv"
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as stream:
                yield from csv.DictReader(stream)


def compare(moves, rows):
    pending = defaultdict(list)
    for m in moves:
        m["uk"] = None
        # UK captures are full-time markets only.
        if (
            m["sport"] == "football"
            and m["kind"] == "price"
            and m["local_id"]
            and m.get("period") == "full_time"
        ):
            pending[m["local_id"], m["market"], m["line"], m["side"]].append(m)
    if not pending:
        return
    for row in rows:
        market = {"MATCH_ODDS": "1x2", "MATCH_GOALS": "totals"}.get(row["market"])
        if not market or row["bookmaker"] not in {
            "Paddy Power",
            "Bet365",
            "Ladbrokes",
            "Grosvenor",
            "William Hill",
            "Sky Bet",
        }:
            continue
        try:
            line = line_text(row["line"]) if row["line"] else ""
            price = float(row["odds_decimal"])
        except (InvalidOperation, ValueError):
            continue
        for m in pending.get((row["event_id"], market, line, row["side"]), []):
            t = stamp(row["captured_at"])
            if (
                t
                and m["received"] < t < m["kickoff"]
                and price > 1
                and price < 1000000
                and row["snapshot_kind"] == "live_capture"
                and stamp(row["kickoff_at"]) == m["kickoff"]
                and (not m["uk"] or m["uk"]["at"] > t)
            ):
                m["uk"] = {"at": t, "book": row["bookmaker"], "price": price}


def export(db, directory, threshold):
    now = time.time()
    for sport in MARKETS:
        data = board(db, sport, now)
        data["threshold"] = threshold
        compare(data["moves"], captures())
        path = directory / (sport + ".json")
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        temp.replace(path)


def discover(db, sport, poll, day):
    found = {}
    today = datetime.fromtimestamp(poll, UTC).date()
    dates = [day] if day else [str(today), str(today + timedelta(days=1))]
    listings = (
        pages(db, "events", sport=sport, date=date, status="scheduled")
        for date in dates
    )
    for e in chain.from_iterable(listings):
        if not isinstance(e, dict) or e.get("sport") != sport:
            continue
        if not isinstance(e.get("league"), dict) or not e["league"].get("id"):
            continue
        if not all(
            isinstance(e.get(k), dict) and e[k].get("name")
            for k in ("league", "home_team", "away_team")
        ):
            continue
        eid = e.get("id")
        if not isinstance(eid, str) or not re.fullmatch(r"evt_[A-Za-z0-9]+", eid):
            continue
        if live(e):
            with db:
                db.execute("INSERT OR IGNORE INTO closed VALUES(?,?)", (sport, eid))
        if (
            e.get("status") == "scheduled"
            and (stamp(e.get("scheduled_at")) or 0) > poll
        ):
            if eid in found and found[eid] != e:
                found[eid] = None
            else:
                found[eid] = e
    events = [e for e in found.values() if e]
    if sport == "football" and events:
        fixtures = {}
        for r in captures():
            if r["kickoff_at"][:10] in dates:
                fixtures[
                    r["event_id"],
                    r["competition"],
                    r["home_team"],
                    r["away_team"],
                    r["kickoff_at"],
                ] = r
        for e in events:
            e["local_id"] = match(e, fixtures.values())
        counts = Counter(e["local_id"] for e in events)
        for e in events:
            if counts[e["local_id"]] > 1:
                e["local_id"] = None
    return sorted(events, key=lambda e: e["scheduled_at"])


def upcoming(db, sport, poll, day):
    """Cache only completed discovery, scoped to the current UTC date pair."""
    if day:
        return discover(db, sport, poll, day)
    cached = db.execute(
        "SELECT poll,payload FROM discovery_cache WHERE sport=?", (sport,)
    ).fetchone()
    if (
        cached
        and 0 <= poll - cached["poll"] < DISCOVERY_INTERVAL
        and poll // DAY == cached["poll"] // DAY
    ):
        events = json.loads(cached["payload"])
    else:
        events = discover(db, sport, poll, day)
        fields = (
            "id",
            "sport",
            "league",
            "home_team",
            "away_team",
            "scheduled_at",
            "status",
            "local_id",
        )
        minimal = [{k: e.get(k) for k in fields} for e in events]
        with db:
            db.execute(
                "INSERT OR REPLACE INTO discovery_cache VALUES(?,?,?)",
                (sport, poll, json.dumps(minimal, separators=(",", ":"))),
            )
    closed = {
        r[0] for r in db.execute("SELECT event FROM closed WHERE sport=?", (sport,))
    }
    return [
        e for e in events if e["id"] not in closed and stamp(e["scheduled_at"]) > poll
    ]


def due_fixtures(db, sport, poll, events):
    waiting = {
        tuple(r)
        for r in db.execute(
            """SELECT event,kickoff FROM unpriced
           WHERE sport=? AND poll>? AND poll<=?""",
            (sport, poll - UNPRICED_INTERVAL, poll),
        )
    }
    # Always sample near kickoff even if an earlier scan had no open lines.
    due = [
        e
        for e in events
        if stamp(e["scheduled_at"]) <= poll + UNPRICED_INTERVAL
        or (e["id"], stamp(e["scheduled_at"])) not in waiting
    ]
    # Far from kick-off, check every FAR_INTERVAL. Each planned skip is
    # recorded, so the next check still counts as continuous.
    last = dict(
        db.execute(
            "SELECT event,max(poll) FROM health WHERE sport=? AND state='ok' AND poll>? GROUP BY event",
            (sport, poll - FAR_INTERVAL),
        ).fetchall()
    )
    wait = [
        e
        for e in due
        if stamp(e["scheduled_at"]) > poll + NEAR
        and e["id"] in last
        and poll - last[e["id"]] < FAR_INTERVAL - 45
    ]
    due = [e for e in due if e not in wait]
    with db:
        db.executemany(
            "INSERT OR IGNORE INTO skips VALUES(?,?,?)", [(sport, poll, e["id"]) for e in wait]
        )
        db.execute(
            "INSERT INTO deferred VALUES(?,?,?)", (sport, poll, len(events) - len(due))
        )
    return due


def interval_for(cost, keyed):
    return max(MIN_INTERVAL, ceil(DAY * cost / (PACE if keyed else 160)))


def next_start(db):
    return db.execute(
        "SELECT coalesce(max(until),0) FROM gates WHERE name IN ('retry','poll')"
    ).fetchone()[0]


def sweep(db, day, cadence=interval_for, sports=None):
    sports = tuple(sports or MARKETS)
    poll = time.time()
    if next_start(db) > poll:
        raise Stop("poll cooling down")
    keyed = bool(os.environ.get("INFERSPORTS_API_KEY", "").strip())
    before = db.execute("SELECT count(*) FROM calls").fetchone()[0]
    state = "failed"
    with db:
        gate(db, "poll", poll + MIN_INTERVAL)
        # Commit before either discovery request so a timeout or process death
        # cannot join two observations across a missed poll on either sport.
        db.execute("INSERT INTO runs VALUES(?,'running',0,NULL)", (poll,))
        db.executemany("INSERT INTO sweeps VALUES(?,?)", [(poll, s) for s in sports])
    try:
        size = 20 if keyed else 1
        queues = {}
        for sport in sports:
            events = upcoming(db, sport, poll, day)
            with db:
                db.executemany(
                    "INSERT INTO slate VALUES(?,?,?,?,?)",
                    [
                        (
                            poll,
                            sport,
                            e["id"],
                            e["league"]["id"],
                            LOCAL_COMPETITIONS.get(
                                e["league"]["id"], e["league"]["name"]
                            ),
                        )
                        for e in events
                    ],
                )
            print(iso(poll), sport, len(events), "upcoming", flush=True)
            if not day:
                events = due_fixtures(db, sport, poll, events)
            queues[sport] = [events[i : i + size] for i in range(0, len(events), size)]
        batches = sum(len(q) for q in queues.values())
        cap = KEYED_CAP if keyed else KEYLESS_CAP
        since = time.time() - DAY
        used = db.execute("SELECT count(*) FROM calls WHERE at>?", (since,)).fetchone()[
            0
        ]
        if db.scan_limit is not None:
            discovery = db.execute("SELECT count(*) FROM calls").fetchone()[0] - before
            if discovery + batches > db.scan_limit:
                raise Stop("not enough early allowance for both sports")
        if batches + used > cap:
            # A retry also needs a fresh discovery. Include that cost when
            # deciding which rolling reservations must expire before retrying.
            discovery = db.execute("SELECT count(*) FROM calls").fetchone()[0] - before
            required = min(cap, batches + discovery)
            release = db.execute(
                "SELECT at FROM calls WHERE at>? ORDER BY at LIMIT 1 OFFSET ?",
                (since, required + used - cap - 1),
            ).fetchone()
            if release:
                with db:
                    gate(db, "poll", release[0] + DAY + 1)
            raise Stop("insufficient rolling budget for both sports")
        # Interleave the sports so large slates cannot consume every keyless call first.
        for pair in zip_longest(*queues.values()):
            for sport, batch in zip(queues, pair):
                if not batch:
                    continue
                with db:
                    gate(db, "poll", time.time() + MIN_INTERVAL)
                if keyed:
                    response = request(
                        db,
                        "odds/batch",
                        body=dict(filters(sport), event_ids=[e["id"] for e in batch]),
                    )
                else:
                    eid = batch[0]["id"]
                    response = {
                        "data": [{"event_id": eid, "odds": spot(db, eid, sport)}]
                    }
                ingest(db, batch, response, time.time(), poll)
        state = "complete"
    finally:
        cost = db.execute("SELECT count(*) FROM calls").fetchone()[0] - before
        due = max(poll + cadence(cost, keyed), time.time() + MIN_INTERVAL)
        with db:
            gate(db, "poll", due)
            if state == "failed":
                due = next_start(db)
            db.execute(
                "UPDATE runs SET state=?,calls=?,due=? WHERE poll=?",
                (state, cost, due, poll),
            )
        print(
            "Sweep",
            state,
            "requests",
            cost,
            "next eligible",
            iso(next_start(db)),
            flush=True,
        )
