"""One manual, read-only comparison of pre-kickoff full-time 1X2 histories."""
import json
import os
import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import requests

from oddspapi_probe import BASE, KEEP, remaining

LIMIT = 39
QUOTA_LIMIT = 2
SIZE = 12
START = datetime(2026, 12, 12, tzinfo=timezone.utc)
# Pin the sample by ordered team names and exact UTC kickoff. Never substitute games.
SAMPLE = (
    (17, (
        ("ipswich", "newcastle", 15), ("liverpool", "leeds", 15), ("fulham", "brentford", 15))),
    (23, (("cagliari", "venezia", 14),)),
)
REFERENCES = ("singbet", "pinnacle")
COMPARISONS = ("sisal.it", "snai.it", "goldbet.it", "lottomatica.it", "eurobet.it")
BATCHES = ((*REFERENCES, COMPARISONS[0]), COMPARISONS[1:4], COMPARISONS[4:])
EMPTY = ((), (), ())


class Reader:
    """One account read, two metered fixture lists and up to 36 unmetered histories."""

    def __init__(self):
        self.key = os.getenv("ODDSPAPI_API_KEY", "").strip()
        if not self.key:
            raise ValueError("Missing configuration")
        self.calls = self.counted = self.failed = 0
        self.last = None
        self.codes = defaultdict(Counter)
        self.decode_failures = Counter()
        self.stopped = False

    def get(self, path, *, batch=0, **params):
        kind = {"/account": "account", "/fixtures": "list", "/historical-odds": "history"}.get(path)
        if not kind:
            raise ValueError("Unsupported operation")
        if self.calls >= LIMIT or (kind == "list" and self.counted >= QUOTA_LIMIT):
            raise RuntimeError("Request limit")
        if self.stopped:
            return {}
        label = f"{kind}_{batch}" if batch else kind
        if self.last is not None:
            time.sleep(max(0, 5.3 - (time.monotonic() - self.last)))
        # Charge before attempting the GET, including on timeouts or invalid replies.
        self.calls += 1
        self.counted += kind == "list"
        try:
            response = requests.get(BASE + path, params={**params, "apiKey": self.key},
                                    timeout=15, allow_redirects=False)
        except requests.RequestException:
            self.codes[label]["no_status"] += 1
        else:
            self.codes[label][str(response.status_code)] += 1
            if response.status_code in (401, 403, 429):
                self.stopped = True
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    self.decode_failures[label] += 1
        finally:
            self.last = time.monotonic()
        self.failed += 1
        return {}


def timestamp(value):
    if str(value).isdigit():
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=int(value))
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Missing time zone")
    return parsed


def club(name):
    suffixes = {"fc", "afc", "town", "united", "utd", "calcio"}
    return " ".join(w for w in re.findall("[a-z]+", name.lower()) if w not in suffixes)


def identify(rows, target):
    home, away, kickoff = target
    matches = [r["fixtureId"] for r in rows if r.get("fixtureId") and not r.get("replacedBy")
               and r.get("statusId") == 2 and club(r["participant1Name"]) == home
               and club(r["participant2Name"]) == away and timestamp(r["startTime"]) == kickoff]
    return matches[0] if len(matches) == 1 else None


def targets(games, rows):
    fixed = [(home, away, START.replace(hour=hour)) for home, away, hour in games]
    # Four additional settled fixtures per league, independent of price availability.
    candidates = set()
    for row in rows:
        if row.get("statusId") != 2 or not row.get("fixtureId"):
            continue
        t = timestamp(row["startTime"])
        if START - timedelta(days=7) <= t < START:
            candidates.add((club(row["participant1Name"]), club(row["participant2Name"]), t))
    ordered = sorted(candidates, key=lambda k: (-k[2].timestamp(), k[0], k[1]))
    return fixed + [k for k in ordered if identify(rows, k) is not None][:4]


def timeline(entries, end):
    # A conflicting tick or a suspension breaks continuity. A reopening is a new baseline.
    by_time = {}
    for raw_time, value in entries:
        t = timestamp(raw_time)
        if t >= end:
            continue
        p = Decimal(str(value)) if value else None
        if p is not None and (not p.is_finite() or p <= 1):
            p = None
        by_time[t] = p if by_time.get(t, p) == p else None
    result = []
    for t, p in sorted(by_time.items()):
        if not result or result[-1][1] != p:
            result.append((t, p))
    return result


def read_a(body, end):
    result = {}
    for name, book in (body.get("bookmakers") or {}).items():
        if name not in REFERENCES + COMPARISONS:
            continue
        outcomes = book.get("markets", {}).get("101", {}).get("outcomes", {})
        legs = []
        for code in ("101", "102", "103"):
            rows = outcomes.get(code, {}).get("players", {}).get("0", [])
            legs.append(timeline(((r["createdAt"], r.get("price") if r.get("active") else None)
                                  for r in rows), end))
        result[name] = legs
    return result


def changes(series):
    for (_, before), (t, after) in zip(series, series[1:]):
        if before and after and before != after:
            yield t, before, after


def qualifies(before, after, pp):
    # |1/before - 1/after| >= pp/100, without division or rounding.
    return 100 * abs(after - before) >= pp * before * after


def coverage(fixtures, name):
    legs = [books.get(name, EMPTY) for books in fixtures]
    counts = [sum(p is not None for side in game for _, p in side) for game in legs]
    return dict(fixtures=sum(n > 0 for n in counts), active_points=sum(counts),
                changes=sum(1 for game in legs for side in game for _ in changes(side)))


def delays(reference, comparison, pp=2):
    """Independent triggers. The first qualifying tick at or after each trigger can serve several."""
    lags, never, unavailable = [], 0, 0
    for t, before, after in changes(reference):
        if not qualifies(before, after, pp):
            continue
        last = None
        for when, current in comparison:
            if when >= t:
                if last is None or current is None:
                    unavailable += 1
                    break
                if (current - last) * (after - before) > 0:
                    lags.append((when - t).total_seconds() / 60)
                    break
            last = current
        else:
            if last is None:
                unavailable += 1
            else:
                never += 1
    return lags, never, unavailable


def quartiles(values):
    if len(values) < 2:
        return (values or [None]) * 3
    return [round(v, 4) for v in statistics.quantiles(values, n=4, method="inclusive")]


def reactions(fixtures, ref, name, pp):
    lags, never, unavailable = [], 0, 0
    for a in fixtures:
        for source, target in zip(a.get(ref, EMPTY), a.get(name, EMPTY)):
            times, missed, unknown = delays(source, target, pp)
            lags.extend(times)
            never += missed
            unavailable += unknown
    q1, median, q3 = quartiles(lags)
    return dict(moves=len(lags) + never + unavailable, followed=len(lags), never_followed=never,
                unavailable=unavailable, simultaneous=lags.count(0), q1_minutes=q1, median_minutes=median,
                q3_minutes=q3)


def collect(reader):
    # The allowance check and histories are unmetered. Preserve the existing reserve.
    remaining(reader.get("/account"), KEEP + QUOTA_LIMIT)
    window = {"from": (START - timedelta(days=7)).strftime("%Y-%m-%dT00:00:00Z"),
              "to": START.strftime("%Y-%m-%dT23:59:59Z")}
    sample = {}
    for tournament, games in SAMPLE:
        body = reader.get("/fixtures", tournamentId=tournament, statusId=2, **window)
        rows = body if isinstance(body, list) else body.get("data") or body.get("fixtures") or []
        for target in targets(games, rows):
            fid = identify(rows, target)
            if fid is not None:
                sample[fid] = target[2]

    fixtures = []
    for fid, end in sample.items():
        if reader.stopped:
            break
        books = {}
        for batch, names in enumerate(BATCHES, 1):
            raw = reader.get("/historical-odds", batch=batch, fixtureId=fid, bookmakers=",".join(names))
            if reader.stopped:
                break
            if str(raw.get("fixtureId", fid)) != str(fid):
                continue
            parsed = read_a(raw, end)
            books.update({name: parsed[name] for name in names if name in parsed})
        fixtures.append(books)

    report = dict(target=SIZE, fixtures=len(sample), histories_attempted=len(fixtures))
    for j, name in enumerate(COMPARISONS, 1):
        report[f"comparison_{j}"] = coverage(fixtures, name)
    for i, ref in enumerate(REFERENCES, 1):
        row = coverage(fixtures, ref)
        for pp in (2, 1):
            row[f"{pp}pp"] = {f"comparison_{j}": reactions(fixtures, ref, name, pp)
                              for j, name in enumerate(COMPARISONS, 1)}
        report[f"reference_{i}"] = row
    report["incomplete_books"] = sum(coverage(fixtures, name)["fixtures"] < SIZE
                                     for name in REFERENCES + COMPARISONS)
    return report


def main():
    reader = None
    try:
        reader = Reader()
        report = collect(reader)
        print(json.dumps(report, indent=2))
        return int(bool(reader.failed or report["incomplete_books"]))
    except Exception:
        print("INSUFFICIENT DATA")
        return 1
    finally:
        if reader:
            print(json.dumps(dict(requests=reader.calls, limit=LIMIT, quota_calls=reader.counted,
                                  quota_limit=QUOTA_LIMIT, failed=reader.failed, codes=reader.codes,
                                  decode_failures=reader.decode_failures)))


if __name__ == "__main__":
    raise SystemExit(main())
