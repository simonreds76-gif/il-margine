"""One manual, read-only comparison of pre-kickoff full-time 1X2 histories."""
import json
import os
import re
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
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
SIDES = ("101", "102", "103")
PAIRS = (COMPARISONS[:2], COMPARISONS[2:4])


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
        self.mismatches = 0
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
                    data = response.json()
                    if not isinstance(data, (dict, list)) or (isinstance(data, dict) and data.get("error")):
                        raise ValueError("Invalid response")
                    return data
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


@dataclass
class History:
    legs: list = field(default_factory=lambda: [[], [], []])
    inactive: list = field(default_factory=lambda: [set(), set(), set()])
    raw: Counter = field(default_factory=Counter)
    stamps: dict = field(default_factory=dict)


EMPTY = History()


def read_a(body, end, *, allowed=REFERENCES + COMPARISONS):
    """Retain pre-kickoff evidence separately from the deduplicated timing series."""
    result = {}
    for name, book in (body.get("bookmakers") or {}).items():
        if name not in allowed:
            continue
        outcomes = book.get("markets", {}).get("101", {}).get("outcomes", {})
        history = History()
        for side, code in enumerate(SIDES):
            by_time = {}
            for row in outcomes.get(code, {}).get("players", {}).get("0", []):
                raw = row["createdAt"]
                if not isinstance(raw, str) or not re.fullmatch(r"[0-9TZ:.+ -]{10,40}", raw):
                    raise ValueError("Unexpected timestamp")
                t = timestamp(raw)
                if t >= end:
                    continue
                active = row.get("active")
                price = Decimal(str(row["price"])) if row.get("price") else None
                history.raw[side, t, active, price] += 1
                history.stamps[t] = raw
                if active is False:
                    history.inactive[side].add(t)
                if not active or price is None or not price.is_finite() or price <= 1:
                    price = None
                # Conflicting updates break continuity, just like an inactive quote.
                by_time[t] = price if by_time.get(t, price) == price else None
            leg = history.legs[side]
            for t, p in sorted(by_time.items()):
                if not leg or leg[-1][1] != p:
                    leg.append((t, p))
        result[name] = history
    return result


def raw_sample(history):
    times = sorted(history.stamps)
    if len(times) > 5:
        times = [times[i * (len(times) - 1) // 4] for i in range(5)]
    return [history.stamps[t] for t in times]


def pair_counts(fixtures, first, second):
    comparable = identical = 0
    for books in fixtures:
        a, b = books.get(first, EMPTY), books.get(second, EMPTY)
        if a.raw and b.raw:
            comparable += 1
            identical += a.raw == b.raw
    return dict(comparable=comparable, identical=identical)


def changes(series):
    for (_, before), (t, after) in zip(series, series[1:]):
        if before and after and before != after:
            yield t, before, after


def qualifies(before, after, pp):
    # |1/before - 1/after| >= pp/100, without division or rounding.
    return 100 * abs(after - before) >= pp * before * after


def gap_summary(gaps):
    p90 = statistics.quantiles(gaps, n=10, method="inclusive")[8] if len(gaps) > 1 else None
    return dict(n=len(gaps), median_minutes=round(statistics.median(gaps), 4) if gaps else None,
                p90_minutes=round(p90, 4) if p90 is not None else next(iter(gaps), None))


def coverage(fixtures, name):
    count = points = total = reopenings = 0
    book_gaps, side_gaps = [], []
    for books in fixtures:
        history = books.get(name, EMPTY)
        updates, breaks = set(), set()
        active = 0
        for leg in history.legs:
            previous_change = previous_price = None
            seen = False
            for t, price in leg:
                if price is None:
                    breaks.add(t)
                    previous_change = None
                else:
                    active += 1
                    if seen and previous_price is None:
                        reopenings += 1
                    seen = True
                    if previous_price is not None:
                        updates.add(t)
                        total += 1
                        if previous_change is not None:
                            side_gaps.append((t - previous_change).total_seconds() / 60)
                        previous_change = t
                previous_price = price
        count += active > 0
        points += active
        # One observation per distinct change time, never bridge a break or two fixtures.
        previous = None
        for t in sorted(updates | breaks):
            if t in breaks:
                previous = None
            else:
                if previous is not None:
                    book_gaps.append((t - previous).total_seconds() / 60)
                previous = t
    return dict(fixtures=count, active_points=points, changes=total, reopenings=reopenings,
                change_gaps=gap_summary(book_gaps),
                outcome_gaps=gap_summary(side_gaps))


def delays(reference, comparison, pp=2, reasons=None, inactive=frozenset(), no_book=False):
    """Keep the original observation rule and classify the first obstacle only."""
    lags, never, unavailable = [], 0, 0
    for t, before, after in changes(reference):
        if not qualifies(before, after, pp):
            continue
        reason = "no_book_history" if no_book else ("no_outcome_history" if not comparison else "no_prior_quote")
        last = None
        for when, current in comparison:
            if when >= t:
                if current is None and when == t:
                    reason = "inactive_at_move" if when in inactive else "invalid_or_conflicting"
                    break
                if last is None:
                    break
                if current is None:
                    reason = "inactive_before_follow" if when in inactive else "invalid_or_conflicting"
                    break
                if (current - last) * (after - before) > 0:
                    lags.append((when - t).total_seconds() / 60)
                    reason = None
                    break
            last = current
            if last is None:
                reason = "inactive_at_move" if when in inactive else "invalid_or_conflicting"
        else:
            if last is not None:
                never += 1
                reason = None
        if reason:
            unavailable += 1
            if reasons is not None:
                reasons[reason] += 1
    return lags, never, unavailable


def quartiles(values):
    if len(values) < 2:
        return (values or [None]) * 3
    return [round(v, 4) for v in statistics.quantiles(values, n=4, method="inclusive")]


def reactions(fixtures, ref, name, pp):
    lags, never, unavailable = [], 0, 0
    reasons = Counter()
    for books in fixtures:
        reference, other = books.get(ref, EMPTY), books.get(name, EMPTY)
        for source, target, inactive in zip(reference.legs, other.legs, other.inactive):
            times, missed, unknown = delays(source, target, pp, reasons, inactive, not other.raw)
            lags.extend(times)
            never += missed
            unavailable += unknown
    q1, median, q3 = quartiles(lags)
    return dict(moves=len(lags) + never + unavailable, followed=len(lags), never_followed=never,
                unavailable=unavailable, unavailable_reasons=dict(reasons), simultaneous=lags.count(0),
                q1_minutes=q1, median_minutes=median, q3_minutes=q3)


def collect(reader, samples=None):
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
                sample[fid] = target

    fixtures = []
    for fid, (home, away, end) in sample.items():
        if reader.stopped:
            break
        books = {}
        for batch, names in enumerate(BATCHES, 1):
            raw = reader.get("/historical-odds", batch=batch, fixtureId=fid, bookmakers=",".join(names))
            if reader.stopped:
                break
            if str(raw.get("fixtureId", fid)) != str(fid):
                reader.mismatches += 1
                continue
            parsed = read_a(raw, end)
            books.update({name: parsed[name] for name in names if name in parsed})
        fixtures.append(books)
        if samples is not None:
            samples.append({
                "match": f"{home} v {away}", "kickoff": end.isoformat(),
                "createdAt": {name: raw_sample(books.get(name, EMPTY)) for name in REFERENCES + COMPARISONS},
                "pairs": [pair_counts([books], *pair) for pair in PAIRS],
            })

    report = dict(target=SIZE, fixtures=len(sample), histories_attempted=len(fixtures))
    for j, name in enumerate(COMPARISONS, 1):
        report[f"comparison_{j}"] = coverage(fixtures, name)
    for i, ref in enumerate(REFERENCES, 1):
        row = coverage(fixtures, ref)
        for pp in (2, 1):
            row[f"{pp}pp"] = {f"comparison_{j}": reactions(fixtures, ref, name, pp)
                              for j, name in enumerate(COMPARISONS, 1)}
        report[f"reference_{i}"] = row
    for i, pair in enumerate(PAIRS, 1):
        report[f"pair_{i}"] = pair_counts(fixtures, *pair)
    report["incomplete_books"] = sum(report[f"{role}_{i}"]["fixtures"] < SIZE
                                     for role, names in (("reference", REFERENCES), ("comparison", COMPARISONS))
                                     for i in range(1, len(names) + 1))
    rows = [result for i in (1, 2) for view in ("2pp", "1pp")
            for result in report[f"reference_{i}"][view].values()]
    report["insufficient_views"] = sum(not r["followed"] for r in rows)
    flags = []
    if reader.failed or reader.mismatches:
        flags.append("ERROR")
    if report["incomplete_books"] or report["insufficient_views"]:
        flags.append("INSUFFICIENT DATA")
    if any(r["unavailable"] for r in rows) or any(report[f"pair_{i}"]["identical"] for i in (1, 2)):
        flags.append("INVESTIGATE DATA")
    report["status"] = flags[0] if flags else "OK"
    report["flags"] = flags
    return report


def main():
    reader = None
    try:
        reader = Reader()
        samples = []
        report = collect(reader, samples)
        print(json.dumps(report, indent=2))
        if os.getenv("TIMING_REPORT"):
            artifact = dict(summary=report, matches=samples)
            Path(os.environ["TIMING_REPORT"]).write_text(json.dumps(artifact, indent=2), encoding="utf-8")
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as page:
                status = " / ".join(report["flags"]) or "OK"
                print(f"**{status}** · {report['fixtures']} fixtures · "
                      f"{report['incomplete_books']} incomplete books · "
                      f"{report['insufficient_views']} views without a measured follow", file=page)
        return int(report["status"] == "ERROR")
    except Exception:
        print("ERROR")
        return 1
    finally:
        if reader:
            print(json.dumps(dict(requests=reader.calls, limit=LIMIT, quota_calls=reader.counted,
                                  quota_limit=QUOTA_LIMIT, failed=reader.failed, codes=reader.codes,
                                  mismatches=reader.mismatches, decode_failures=reader.decode_failures)))


if __name__ == "__main__":
    raise SystemExit(main())
