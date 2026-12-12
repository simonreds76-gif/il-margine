"""One manual, read-only comparison of pre-kickoff full-time 1X2 histories."""
import json
import os
import re
import statistics
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import requests

from oddspapi_probe import BASE, KEEP, remaining

LIMIT = 17
START = datetime(2026, 12, 12, tzinfo=timezone.utc)
# Pin the sample by ordered team names and exact UTC kickoff. Never substitute games.
SAMPLE = (
    (17, "england-premier-league", (
        ("ipswich", "newcastle", 15), ("liverpool", "leeds", 15), ("fulham", "brentford", 15))),
    (23, "italy-serie-a", (("cagliari", "venezia", 14),)),
)
REFERENCES = ("singbet", "pinnacle")
COMPARISONS = ("sisal.it", "snai.it", "goldbet.it", "lottomatica.it", "eurobet.it")
LABELS = ("Sisal IT", "Snai IT", "Goldbet IT", "Lottomatica IT", "Eurobet IT")
EMPTY = ((), (), ())


class Reader:
    """Shared limit for both services, including lists, allowance and failed attempts."""

    def __init__(self):
        self.keys = {"A": os.getenv("ODDSPAPI_API_KEY", "").strip(),
                     "B": (os.getenv("ODDS_API_KEY") or os.getenv("ODDS_API_IO_KEY") or "").strip()}
        if not all(self.keys.values()):
            raise ValueError("Missing configuration")
        self.calls = {"A": 0, "B": 0}
        self.last = {}
        self.failed = 0

    def get(self, source, path, **params):
        if sum(self.calls.values()) >= LIMIT:
            raise RuntimeError("Request limit")
        base = BASE if source == "A" else "https://api.odds-api.io/v3"
        if source in self.last:
            interval = 5.3 if source == "A" else 1.5
            time.sleep(max(0, interval - (time.monotonic() - self.last[source])))
        self.calls[source] += 1
        try:
            response = requests.get(base + path, params={**params, "apiKey": self.keys[source]},
                                    timeout=40, allow_redirects=False)
            if response.status_code == 200:
                return response.json()
        except (requests.RequestException, ValueError):
            pass  # Exception messages can contain credentials.
        finally:
            self.last[source] = time.monotonic()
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


def identify(rows, target, source):
    home, away, hour = target
    if source == "A":
        h, a, t, key = "participant1Name", "participant2Name", "startTime", "fixtureId"
    else:
        h, a, t, key = "home", "away", "date", "id"
    matches = [r[key] for r in rows if r.get(key) and not r.get("replacedBy")
               and (source != "A" or r.get("statusId") == 2)
               and club(r[h]) == home and club(r[a]) == away and timestamp(r[t]) == START.replace(hour=hour)]
    return matches[0] if len(matches) == 1 else None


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


def read_b(body, end):
    # The usual response is for a single book. Also accept named histories bundled together.
    result = {}
    books = body.get("bookmakers") or {body.get("bookmaker", LABELS[0]): body}
    lookup = {label.casefold(): slug for label, slug in zip(LABELS, COMPARISONS)}
    for label, history in books.items():
        name = lookup.get(label.casefold())
        if name is None:
            continue
        entries = [history.get("opening"), *(history.get("movements") or []), history.get("latest")]
        result[name] = [timeline(((r["timestamp"], r.get(side)) for r in entries if r and r.get("timestamp")), end)
                        for side in ("home", "draw", "away")]
    return result


def changes(series):
    for (_, before), (t, after) in zip(series, series[1:]):
        if before and after and before != after:
            yield t, before, after


def delays(reference, comparison):
    """Independent triggers. The first qualifying tick at or after each trigger can serve several."""
    lags, never, unavailable = [], 0, 0
    for t, before, after in changes(reference):
        # |1/before - 1/after| >= 0.02, without division or rounding.
        if 50 * abs(after - before) < before * after:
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


def reactions(fixtures, ref, name):
    lags, never, unavailable = [], 0, 0
    for a, _ in fixtures:
        for source, target in zip(a.get(ref, EMPTY), a.get(name, EMPTY)):
            times, missed, unknown = delays(source, target)
            lags.extend(times)
            never += missed
            unavailable += unknown
    q1, median, q3 = quartiles(lags)
    return dict(moves=len(lags) + never + unavailable, followed=len(lags), never_followed=never,
                unavailable=unavailable, simultaneous=lags.count(0), q1_minutes=q1, median_minutes=median,
                q3_minutes=q3)


def transitions(legs):
    times = defaultdict(list)
    for side, series in enumerate(legs):
        for t, before, after in changes(series):
            times[side, before, after].append(t)
    return times


def compare(fixtures, name):
    # Pair exact transitions within one fixture and side. Do not match by nearest time.
    gaps, total_a, total_b, ambiguous, paired = [], 0, 0, 0, 0
    for a, b in fixtures:
        previous_count = len(gaps)
        left, right = transitions(a.get(name, EMPTY)), transitions(b.get(name, EMPTY))
        total_a += sum(map(len, left.values()))
        total_b += sum(map(len, right.values()))
        for k in left.keys() & right.keys():
            if len(left[k]) != len(right[k]):
                ambiguous += 1
                continue
            gaps.extend(abs(x - y).total_seconds() for x, y in zip(left[k], right[k]))
        paired += len(gaps) > previous_count
    over = sum(g > 120 for g in gaps)
    status = "INVESTIGATE DATA" if over else ("OK" if gaps and paired == len(fixtures) else "INSUFFICIENT DATA")
    return dict(changes_a=total_a, changes_b=total_b, matched=len(gaps), paired_histories=paired,
                ambiguous_groups=ambiguous,
                median_seconds=statistics.median(gaps) if gaps else None, max_seconds=max(gaps, default=None),
                over_120_seconds=over, status=status)


def listed(body, key):
    return body if isinstance(body, list) else body.get("data") or body.get(key) or []


def collect(reader):
    # Keep the existing reserve even if every remaining A request is metered.
    remaining(reader.get("A", "/account"), KEEP + len(SAMPLE) + sum(len(games) for _, _, games in SAMPLE))
    window = {"from": START.strftime("%Y-%m-%dT00:00:00Z"), "to": START.strftime("%Y-%m-%dT23:59:59Z")}
    fixtures = []
    found_a = found_b = paired = 0
    for tournament, league, games in SAMPLE:
        rows_a = listed(reader.get("A", "/fixtures", tournamentId=tournament, statusId=2, **window), "fixtures")
        rows_b = listed(reader.get("B", "/historical/events", sport="football", league=league, **window), "events")
        for target in games:
            aid, bid = identify(rows_a, target, "A"), identify(rows_b, target, "B")
            found_a += aid is not None
            found_b += bid is not None
            if aid is None:
                continue
            end = START.replace(hour=target[2])
            raw = reader.get("A", "/historical-odds", fixtureId=aid, bookmakers=",".join((*REFERENCES, COMPARISONS[0])))
            a = read_a(raw, end) if str(raw.get("fixtureId", aid)) == str(aid) else {}
            b = {}
            if bid is not None:
                paired += 1
                raw = reader.get("B", "/odds/movements", eventId=bid, bookmaker=LABELS[0], market="ML")
                if str(raw.get("eventid", raw.get("eventId", bid))) == str(bid):
                    b = read_b(raw, end)
            fixtures.append((a, b))

    def coverage(source, name):
        return sum(any(p for leg in pair[source].get(name, EMPTY) for _, p in leg) for pair in fixtures)

    report = dict(fixtures_a=found_a, fixtures_b=found_b, paired_fixtures=paired)
    for i, ref in enumerate(REFERENCES, 1):
        row = {"fixtures": coverage(0, ref)}
        for j, name in enumerate(COMPARISONS, 1):
            row[f"comparison_{j}"] = reactions(fixtures, ref, name)
        report[f"reference_{i}"] = row
    for j, name in enumerate(COMPARISONS, 1):
        report[f"comparison_{j}"] = dict(fixtures_a=coverage(0, name), fixtures_b=coverage(1, name),
                                         **compare(fixtures, name))
    return report


def main():
    reader = None
    try:
        reader = Reader()
        report = collect(reader)
        print(json.dumps(report, indent=2))
        incomplete = (report["comparison_1"]["paired_histories"] != 4 or
                      any(report[ref]["fixtures"] != 4 for ref in ("reference_1", "reference_2")))
        return int(bool(reader.failed) or incomplete)
    except Exception:
        print("INSUFFICIENT DATA")
        return 1
    finally:
        if reader:
            print(json.dumps(dict(requests=reader.calls, total=sum(reader.calls.values()),
                                  failed=reader.failed, limit=LIMIT)))


if __name__ == "__main__":
    raise SystemExit(main())
