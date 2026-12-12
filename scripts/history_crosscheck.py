"""One read-only check of pre-kickoff full-time 1X2 change times on the original four games."""
import json
import os
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import requests

import history_timing as source
from prop_history_budget import (Budget, CROSSCHECK_CAP, CROSSCHECK_DAY, DAILY_STOP, balance,
                                 history_limit, hour_share, moment)

BOOK_A = "ladbrokes"
BOOK_B = "Ladbrokes"
HISTORY_BOOKS = (*source.REFERENCES, BOOK_A)
LEAGUES = {17: "england-premier-league", 23: "italy-serie-a"}
WINDOW = {"from": "2026-12-12T13:59:00Z", "to": "2026-12-12T15:01:00Z"}


def read_b(body, end):
    """Collapse repeated opening/latest quotes. Never join across missing or conflicting quotes."""
    rows = [body.get("opening"), *(body.get("movements") or []), body.get("latest")]
    history = source.History()
    for index, side in enumerate(("home", "draw", "away")):
        values = {}
        for row in rows:
            if not row:
                continue
            t = source.timestamp(row["timestamp"])
            if t >= end:
                continue
            value = row.get(side)
            price = Decimal(str(value)) if value else None
            if price is not None and (not price.is_finite() or price <= 1):
                price = None
            history.raw[index, t, price is not None, price] += 1
            values[t] = price if values.get(t, price) == price else None
        history.legs[index] = sorted(values.items())
    return history


def lag_views(histories):
    """Use the same reference moves for each feed's independently observed quotes."""
    return {
        feed: {
            f"reference_{i}": {f"{pp}pp": source.reactions(histories, ref, book, pp) for pp in (1, 2)}
            for i, ref in enumerate(source.REFERENCES, 1)
        }
        for feed, book in (("a", BOOK_A), ("b", BOOK_B))
    }


def transitions(legs):
    updates = defaultdict(list)
    for side, leg in enumerate(legs):
        for t, old, new in source.changes(leg):
            updates[side, old, new].append(t)
    return updates


def compare(fixtures):
    gaps = []
    counts = dict(changes_a=0, changes_b=0, a_only=0, b_only=0, ambiguous_a=0, ambiguous_b=0)
    for first, second in fixtures:
        a, b = transitions(first), transitions(second)
        for key in a.keys() | b.keys():
            x, y = a[key], b[key]
            counts["changes_a"] += len(x)
            counts["changes_b"] += len(y)
            if not x or not y:
                counts["a_only"] += len(x)
                counts["b_only"] += len(y)
            elif len(x) != len(y):
                counts["ambiguous_a"] += len(x)
                counts["ambiguous_b"] += len(y)
            else:
                gaps.extend(abs(i - j).total_seconds() for i, j in zip(x, y))
    return dict(counts, fixtures=len(fixtures), matched=len(gaps),
                median_seconds=statistics.median(gaps) if gaps else None,
                max_seconds=max(gaps, default=None), over_120_seconds=sum(g > 120 for g in gaps))


def identify_b(rows, tournament, target):
    home, away, kickoff = target
    ids = [r["id"] for r in rows if r.get("id") and not r.get("replacedBy")
           and r.get("status") == "settled" and (r.get("league") or {}).get("slug") == LEAGUES[tournament]
           and source.club(r["home"]) == home and source.club(r["away"]) == away
           and source.timestamp(r["date"]) == kickoff]
    return ids[0] if len(ids) == 1 else None


class SharedReader:
    def __init__(self, ledger, clock):
        self.clock = clock
        self.start = clock()
        self.key = os.environ["ODDS_API_KEY"].strip()
        if not self.key:
            raise ValueError("Missing configuration")
        self.budget = Budget(self.start, ledger, history_limit(self.start), 45)
        self.calls = Counter(b_list=0, b_movements=0)
        self.codes = defaultdict(Counter)
        self.stop = None
        self.error = False
        self.seen = set()

    def guard(self):
        now = self.clock()
        b = self.budget
        if (now.date().isoformat() != CROSSCHECK_DAY or now.hour != self.start.hour or
                (now.minute == 59 and now.second >= 55)):
            return "outside window"
        if self.stop or b.stop():
            return self.stop or b.stop()
        if sum(self.calls.values()) and b.low():
            return "hourly reserve"
        return None

    def preflight(self):
        b = self.budget
        return self.guard() or (
            "insufficient budget" if min(b.cap - b.spent - b.crosscheck, DAILY_STOP - b.estimated(),
                                         hour_share(self.start, b.hour) - b.own[b.hour]) < CROSSCHECK_CAP
            else None)

    def get(self, event=None):
        label = "b_list" if event is None else "b_movements"
        if event in self.seen or self.calls[label] >= (1 if event is None else 4):
            raise RuntimeError("Duplicate or excess request")
        if event is not None:
            time.sleep(1.5)
        self.stop = self.guard()
        if self.stop:
            return None
        self.seen.add(event)
        self.calls[label] += 1
        if event is None:
            path = "/events"
            params = dict(WINDOW, sport="football", status="settled", limit=5000)
        else:
            path = "/odds/movements"
            params = dict(eventId=event, bookmaker=BOOK_B, market="ML")
        try:
            response = requests.get("https://api.odds-api.io/v3" + path, params={**params, "apiKey": self.key},
                                    timeout=15, allow_redirects=False)
        except requests.RequestException:
            self.budget.record(balance({}))
            self.codes[label]["no_status"] += 1
            self.stop, self.error = "transport", True
            return None
        self.budget.record(balance(response.headers))
        self.codes[label][str(response.status_code)] += 1
        if response.status_code == 404 and event is not None:
            return None
        if response.status_code != 200:
            self.stop, self.error = "refused", True
            return None
        data = response.json()
        if not isinstance(data, (list, dict)) or (isinstance(data, dict) and data.get("error")):
            raise ValueError("Invalid response")
        return data


def paired_ids(rows_a, rows_b):
    pairs = []
    for tournament, games in source.SAMPLE:
        league = [r for r in rows_a if r.get("tournamentId") == tournament]
        for home, away, hour in games:
            target = home, away, source.START.replace(hour=hour)
            aid = source.identify(league, target)
            bid = identify_b(rows_b, tournament, target)
            if aid is not None and bid is not None:
                pairs.append((aid, bid, target[2]))
    if len({i for i, _, _ in pairs}) != len(pairs) or len({j for _, j, _ in pairs}) != len(pairs):
        raise ValueError("Duplicate identity")
    return pairs


def collect(a, b, histories):
    source.remaining(a.get("/account"), source.KEEP + 1)
    raw = a.get("/fixtures", sportId=10, statusId=2, **WINDOW)
    rows_a = raw if isinstance(raw, list) else raw.get("data") or raw.get("fixtures") or []
    if a.failed or not rows_a:
        return [], 0
    raw = b.get()
    rows_b = raw if isinstance(raw, list) else (raw or {}).get("data") or (raw or {}).get("events") or []
    pairs = paired_ids(rows_a, rows_b)
    fixtures = []
    for aid, bid, end in pairs:
        if b.guard() or a.stopped:
            break
        if a.calls >= 6:
            raise RuntimeError("Request limit")
        first = a.get("/historical-odds", fixtureId=aid, bookmakers=",".join(HISTORY_BOOKS))
        if str(first.get("fixtureId", aid)) != str(aid):
            raise ValueError("Wrong fixture")
        books = source.read_a(first, end, allowed=HISTORY_BOOKS)
        histories.append(books)
        history = books.get(BOOK_A, source.EMPTY)
        if not books:
            continue
        second = b.get(bid)
        if not second:
            continue
        if (str(second.get("eventid", second.get("eventId", bid))) != str(bid)
                or second.get("bookmaker", "").casefold() != BOOK_B.casefold()):
            raise ValueError("Wrong event or source")
        books[BOOK_B] = read_b(second, end)
        if all(any(p for leg in h.legs for _, p in leg) for h in (history, books[BOOK_B])):
            fixtures.append((history.legs, books[BOOK_B].legs))
    return fixtures, len(pairs)


def run(ledger, clock):
    a, b = source.Reader(), SharedReader(ledger, clock)
    fixtures, paired = [], 0
    histories = []
    b.stop = b.preflight()
    if not b.stop:
        try:
            fixtures, paired = collect(a, b, histories)
        except Exception:
            b.error = True
    result = compare(fixtures)
    result["lag"] = lag_views(histories)
    result.update(calls=dict(a=a.calls, **b.calls), quota_a=a.counted, codes_a=a.codes, codes_b=b.codes,
                  paired_ids=paired, missing_histories=paired - len(fixtures), reserve=b.budget.reserve,
                  remaining=b.budget.last["allowance_left"],
                  stopped=b.stop or (b.guard() if b.calls["b_movements"] < paired else None))
    if a.failed or b.error:
        status = "ERROR"
    elif result["over_120_seconds"]:
        status = "INVESTIGATE DATA"
    elif len(fixtures) < 4 or not result["matched"]:
        status = "INSUFFICIENT DATA"
    else:
        status = "OK"
    return dict(result, status=status)


def main():
    try:
        now = datetime.now(timezone.utc)
        if now.date().isoformat() != CROSSCHECK_DAY:
            print("Outside the approved UTC date. No requests.")
            return 0
        start = moment(json.loads(Path(os.environ["HISTORY_RESERVATIONS"]).read_text())["current"])
        if start is None or start.date() != now.date() or start.hour != now.hour:
            print("Dispatch hour changed. No requests.")
            return 0
        ledger = json.loads(Path(os.environ["HISTORY_LEDGER"]).read_text())
        report = run(ledger, lambda: datetime.now(timezone.utc))
        summary = json.dumps(report, indent=2)
        print(summary)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as page:
                page.write(f"**{report['status']}**\n\n```json\n{summary}\n```\n")
        return int(report["status"] == "ERROR")
    except Exception:
        print("ERROR")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
