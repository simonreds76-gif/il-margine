"""Overlapping pre-match price reads for the private football-books archive.

Read from 30 minutes before the previous start to cover delayed publication.
Keep last-seen prices across quiet reads. Dated JSONL files contain first
sightings and changes only, timestamped when we observed the page.
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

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
FEED_DELAY_MINUTES = 15
OVERLAP = timedelta(minutes=30)


class SourceError(Exception):
    pass


def book(row):
    value = row.get("bookmaker")
    if isinstance(value, dict):
        value = value.get("slug") or value.get("name")
    value = value or row.get("bookmaker_slug")
    return str(value).strip().casefold() if value else ""


def stamp(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class PageError(SourceError):
    """An incomplete event must not replace a good baseline."""


def continuation(nxt):
    # Only borrow pagination parameters. Keep the verified origin, path and filters.
    if not nxt:
        return None
    link = str(nxt)
    query = parse_qs(urlsplit(link).query)
    for field in ("cursor", "offset", "page"):
        if field in query:
            return {field: query[field][0]}
    if not any(c in link for c in "/?:&"):
        return {"cursor": link}
    raise PageError("Unknown pagination link")


def pages(get, path, **filters):
    extra, seen = {}, set()
    for _ in range(MAX_PAGES):
        key = tuple(extra.items())
        if key in seen:
            raise PageError("Repeated pagination link")
        seen.add(key)
        status, body = get(path, dict(filters, limit=200, **extra))
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise PageError(f"Price feed read failed ({status})")
        yield body["results"]
        extra = continuation(body.get("next"))
        if not extra:
            return
    raise PageError("Page limit reached")


# The feed sends only a number for the league. These five are checked in the match store.
LEAGUES = {1: "England - Premier League", 3: "Spain - La Liga", 4: "Italy - Serie A", 5: "Germany - Bundesliga",
           6: "France - Ligue 1"}


def named(value):
    name = value.get("name") if isinstance(value, dict) else value
    return name.strip() if isinstance(name, str) else ""


def fixtures(get, start, matches=None):
    end = start + timedelta(hours=48)
    found = {}
    # Date filtering can also return postponed fixtures. Check the exact UTC window.
    for batch in pages(get, "/api/v2/events/", date_from=str(start.date()), date_to=str(end.date())):
        for event in batch:
            if event.get("status") in {"live", "finished", "postponed", "cancelled", "abandoned", "unresolved"}:
                continue
            kickoff = datetime.fromisoformat(event["event_date"])
            if start < kickoff <= end:
                found[event["id"]] = kickoff
                if matches is not None:
                    matches[str(event["id"])] = dict(
                        home=named(event.get("home_team")), away=named(event.get("away_team")),
                        league=named(event.get("league")) or LEAGUES.get(event.get("league_id"), ""), kickoff=stamp(kickoff))
    return sorted(found.items(), key=lambda item: (item[1], item[0]))


def event_changes(get, event, kickoff, clock, previous_start):
    """Scope each walk to one fixture to keep offsets shallow, including on first run."""
    since = stamp(datetime.fromisoformat(previous_start) - OVERLAP)
    quotes = {}
    for batch in pages(get, "/api/v2/odds/", event_id=event, is_live="false", updated_after=since):
        observed = clock()
        if observed >= kickoff:
            return None
        for row in batch:
            if row.get("event_id") != event:
                raise PageError("Wrong event scope")
            if row.get("is_live") or row.get("market") not in MARKETS or book(row) not in BOOKS:
                continue
            if row.get("decimal_odds") is None:
                continue
            line = row.get("line")
            if line is not None:
                line = format(Decimal(str(line)).normalize(), "f")
            key = json.dumps([book(row), row["market"], line, row["outcome"]], separators=(",", ":"))
            quotes[key] = dict(row, observed_at=stamp(observed), feed_delay_minutes=FEED_DELAY_MINUTES,
                               capture_method="overlap_diff")
    return quotes


def save_names(path, matches, now):
    """Team names of the matches ahead and of the last day and a half, for the private desk."""
    old = json.loads(path.read_text("utf-8")) if path.exists() else {}
    keep = {k: v for k, v in old.items() if v["kickoff"] >= stamp(now - timedelta(hours=36))}
    path.write_text(json.dumps(dict(keep, **matches), sort_keys=True, indent=0) + "\n", "utf-8")


def run(get, folder, now, *, clock=None):
    folder = Path(folder)
    state_path = folder / "state.json"
    state = json.loads(state_path.read_text("utf-8")) if state_path.exists() else {}
    prior = state.get("prices", {})
    retry_starts = {}
    now = now.astimezone(timezone.utc)
    # With no checkpoint, use one normal interval plus overlap. A full scan can time out.
    last_start = state.get("last_start") or stamp(now - timedelta(minutes=15))
    clock = clock or (lambda: now)
    calls = 0
    initial = getattr(get, "requests", 0)

    def read(path, params):
        nonlocal calls
        calls += 1
        return get(path, params)

    matches = {}
    events = fixtures(read, now, matches)
    changed, prices = [], {}
    failed = completed = expired = first = 0
    for event, kickoff in events:
        if clock() >= kickoff:
            expired += 1
            continue
        eid = str(event)
        previous = prior.get(eid, {})
        previous_start = state.get("retry_starts", {}).get(eid) or last_start
        try:
            rows = event_changes(read, event, kickoff, clock, previous_start)
        except PageError:
            failed += 1
            prices[eid] = previous
            retry_starts[eid] = previous_start
            continue
        if rows is None:
            expired += 1
            continue
        completed += 1
        # A line absent from the response may simply be unchanged.
        prices[eid] = previous.copy()
        for key, row in rows.items():
            value = str(Decimal(str(row["decimal_odds"])).normalize())
            prices[eid][key] = value
            if previous.get(key) != value:
                changed.append(row)
                first += key not in previous
    if failed and not completed:
        raise SourceError("Every event price read failed")

    requests = getattr(get, "requests", calls) - initial
    if changed:
        path = folder / now.strftime("%Y-%m-%d/%H%M%S.jsonl.gz")
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.GzipFile(filename=str(path), mode="wb", mtime=0, compresslevel=5) as out:
            for row in changed:
                out.write(json.dumps(row, sort_keys=True).encode() + b"\n")
    folder.mkdir(parents=True, exist_ok=True)
    state = dict(last_start=stamp(now), last_rows=len(changed), last_calls=requests,
                 prices=prices, retry_starts=retry_starts)
    save_names(folder / "matches.json", matches, now)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, sort_keys=True, separators=(",", ":")) + "\n", "utf-8")
    tmp.replace(state_path)
    return dict(requests=requests, calls=calls, rows=len(changed), first_seen=first,
                price_changes=len(changed)-first, books=len({book(r) for r in changed}),
                events=len(events), completed=completed, expired=expired, failed=failed)


class PacedClient:
    """One in-flight request, at most four starts/sec including retries."""

    def __init__(self, request, timer=time.monotonic, sleep=time.sleep):
        self.request, self.timer, self.sleep = request, timer, sleep
        self.next_start = 0
        self.requests = 0

    def __call__(self, path, params):
        for _ in range(3):
            wait = self.next_start - self.timer()
            if wait > 0:
                self.sleep(wait)
            self.next_start = self.timer() + 0.25
            self.requests += 1
            status, body, retry = self.request(path, params)
            if status != 429:
                return status, body
            if retry > 60:
                break
            self.next_start = self.timer() + max(1, retry)
        raise SourceError("Rate limited, leaving the previous snapshot intact")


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

    def request(path, params):
        try:
            res = http.get(origin + path, params=params, timeout=30, allow_redirects=False)
            if res.status_code == 429:
                retry = res.headers.get("Retry-After", "")
                return 429, {}, int(retry) if retry.isdigit() else 10
            return res.status_code, (res.json() if res.status_code == 200 else {}), 0
        except (requests.RequestException, ValueError):
            return 503, {}, 0

    return PacedClient(request)


def main():
    started = time.monotonic()
    get = None
    try:
        get = client()
        receipt = run(get, sys.argv[1], datetime.now(timezone.utc), clock=lambda: datetime.now(timezone.utc))
    except Exception as exc:
        # Do not emit connection errors, response bodies or URLs in Actions.
        receipt = dict(requests=getattr(get, "requests", 0), rows=0, aborted=1,
                       setup_failed=int(get is None), source_failed=int(isinstance(exc, SourceError)))
    receipt["duration_seconds"] = round(time.monotonic() - started, 1)
    print("Football book prices:", json.dumps(receipt))
    if receipt.get("aborted"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
