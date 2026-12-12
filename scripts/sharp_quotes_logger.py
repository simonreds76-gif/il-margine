"""Saturday sharp-book logger (first test 12 Dec 2026): Crown and SBO quotes, changes only.

Polls the free sharp-odds feed (key in INFERSPORTS_API_KEY) every ~30 seconds for the five big leagues' matches
kicking off in the next 8 hours, and writes a row only when a bookmaker's quote changes (price, status or its own
as_of time). Rows carry our read time (seen_at) and the feed's as_of, so we can measure which book moves first
and compare with the 15-minute soft-book snapshots (prices/football-books/). Read-only; never prints the key.
Chunks are written every 10 minutes to <out>/<day>/<HHMMSS>-sharp.jsonl.gz.
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://api.infersports.dev"
LEAGUES = {"lg_T9268DXK": "epl", "lg_PYBWSDEA": "la-liga", "lg_QXCSBRME": "serie-a", "lg_PGYWSDEA": "bundesliga",
           "lg_CNSP3BPA": "ligue-1"}
BOOKS = "crown,sbobet,hkjc,macau,nova88,m8bet,pinnacle"
DAILY_ALLOWANCE = 5000
RESERVE = 500


def stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def iso(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def upcoming(events, now, hours=8):
    out = []
    for e in events:
        start = stamp(e.get("scheduled_at"))
        if e.get("status") == "scheduled" and start and now < start <= now + timedelta(hours=hours):
            out.append(e)
    return sorted(out, key=lambda e: e["scheduled_at"])


def discover_all(get, days):
    """Every football match on the given days, all leagues, following pages."""
    found = {}
    for day in days:
        cursor = ""
        for _ in range(60):
            params = {"sport": "football", "date": str(day), "limit": 100}
            if cursor:
                params["cursor"] = cursor
            status, body = get("/v1/events", params)
            if status != 200:
                break
            found.update({e["id"]: e for e in body.get("data") or []})
            cursor = (body.get("page") or {}).get("next_cursor")
            if not cursor:
                break
    return found


def answer(send):
    """One request; a network failure (timeout, reset) is returned as status 0 so the run carries on."""
    try:
        r = send()
    except Exception:  # requests' timeouts and connection errors must never end a 5-hour run
        return 0, {}
    try:
        return r.status_code, (r.json() if r.status_code == 200 else {})
    except ValueError:
        return r.status_code, {}


def poll_gap(batches, calls_left, seconds_left, floor=30):
    """Seconds between polls so the remaining run fits the daily allowance (never faster than floor)."""
    if batches <= 0 or calls_left <= 0:
        return floor
    polls = max(1, calls_left // batches)
    return max(floor, int(seconds_left // polls))


def batches(ids, size=20):
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def quotes_by_event(body):
    out = {}
    for entry in (body or {}).get("data") or []:
        odds = entry.get("odds")
        if isinstance(odds, dict):
            odds = odds.get("odds")
        if entry.get("event_id") and isinstance(odds, list):
            out[entry["event_id"]] = odds
    return out


def changes(by_event, seen, now):
    rows = []
    for event_id, quotes in by_event.items():
        for q in quotes:
            key = (event_id, q.get("bookmaker"), q.get("market_type"), q.get("period"), json.dumps(q.get("line")))
            value = json.dumps([q.get("prices"), q.get("status"), q.get("as_of")], sort_keys=True)
            if seen.get(key) == value:
                continue
            seen[key] = value
            rows.append(dict(q, event_id=event_id, seen_at=iso(now)))
    return rows


def within_budget(calls_used, calls_next):
    return calls_used + calls_next <= DAILY_ALLOWANCE - RESERVE


def save_chunk(folder, now, rows):
    if not rows:
        return None
    path = Path(folder) / now.strftime("%Y-%m-%d") / (now.strftime("%H%M%S") + "-sharp.jsonl.gz")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress("\n".join(json.dumps(r, sort_keys=True) for r in rows).encode() + b"\n", mtime=0))
    return path


def main():
    import requests

    out = Path(sys.argv[1])
    minutes = int(os.environ.get("RUN_MINUTES", "330"))
    interval = int(os.environ.get("POLL_SECONDS", "30"))
    http = requests.Session()
    http.headers["Authorization"] = "Bearer " + os.environ["INFERSPORTS_API_KEY"]
    calls = 0

    def get(path, params=None):
        nonlocal calls
        calls += 1
        return answer(lambda: http.get(BASE + path, params=params, timeout=20, allow_redirects=False))

    def post(path, body):
        nonlocal calls
        calls += 1
        return answer(lambda: http.post(BASE + path, json=body, timeout=20, allow_redirects=False))

    def discover(now):
        return discover_all(get, sorted({now.date(), (now + timedelta(hours=8)).date()}))

    started = datetime.now(timezone.utc)
    end = started + timedelta(minutes=minutes)
    seen, pending, errors = {}, [], {}
    answered, quoted, shape = 0, 0, None
    events, discovered_at, last_flush = {}, None, started
    while datetime.now(timezone.utc) < end:
        now = datetime.now(timezone.utc)
        if discovered_at is None or now - discovered_at > timedelta(minutes=30):
            events.update(discover(now))
            discovered_at = now
        ids = [e["id"] for e in upcoming(events.values(), now, hours=int(os.environ.get("WINDOW_HOURS", "8")))]
        groups = batches(ids)
        if not within_budget(calls, len(groups) + 1):
            print("Stopping: daily allowance reserve reached.")
            break
        for group in groups:
            status, body = post("/v1/odds/batch", {"event_ids": group, "bookmakers": BOOKS})
            if status != 200:
                errors[str(status)] = errors.get(str(status), 0) + 1
                if status == 429:
                    time.sleep(30)
                elif status == 0:
                    time.sleep(5)  # network blip: brief pause, then carry on
                continue
            got = quotes_by_event(body)
            answered += 1
            quoted += sum(len(v) for v in got.values())
            if not got and not shape:
                shape = sorted((body.get("data") or [{}])[0].keys()) if isinstance(body, dict) else type(body).__name__
            pending += changes(got, seen, now)
        if now - last_flush >= timedelta(minutes=10):
            save_chunk(out, now, pending)
            pending, last_flush = [], now
        left = (end - datetime.now(timezone.utc)).total_seconds()
        gap = poll_gap(len(groups), DAILY_ALLOWANCE - 500 - calls - 60, left, interval)
        time.sleep(max(1, gap - (datetime.now(timezone.utc) - now).total_seconds()))
    save_chunk(out, datetime.now(timezone.utc), pending)
    meta = {"started": iso(started), "ended": iso(datetime.now(timezone.utc)), "calls": calls, "errors": errors,
            "events": [{"id": e["id"], "league": LEAGUES.get(e["league"]["id"], e["league"].get("name")), "home": e["home_team"]["name"],
                        "away": e["away_team"]["name"], "scheduled_at": e["scheduled_at"]} for e in events.values()]}
    day = Path(out) / started.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    (day / (started.strftime("%H%M%S") + "-run.json")).write_text(json.dumps(meta, indent=1) + "\n", "utf-8")
    print("Sharp quotes run:", json.dumps({k: meta[k] for k in ("started", "ended", "calls", "errors")} |
                                          {"events": len(meta["events"]), "quote_keys": len(seen), "batches_answered": answered,
                                           "quotes_read": quoted, "empty_answer_keys": shape}))


if __name__ == "__main__":
    main()
