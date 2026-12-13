"""Manual OddsPapi v4 audit. No scheduled entry, no changes to the account.
Use a new private directory. Reuse it with --resume only for free history or offline analysis.
"""
import argparse
import csv
import gzip
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from oddspapi_probe import BASE, KEEP, remaining

MARKETS = ("totals-shots", "teamtotals-shots-team1", "teamtotals-shots-team2",
           "1x2-shotsongoal", "totals-corners", "teamtotals-corners-team1",
           "teamtotals-corners-team2", "totals-bookings")
LEAGUES = {17: "Premier League", 18: "Championship"}
BOOKS = ("bet365", "paddypower", "ladbrokes")
UTC = timezone.utc


class Stop(Exception):
    pass


def instant(t):
    d = datetime.fromisoformat(t.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("untimed")
    return d.astimezone(UTC)


def choose(rows, league, now):
    by_id = {str(r["fixtureId"]): r for r in rows
             if r.get("statusId") == 2 and r.get("sportId") == 10 and r.get("tournamentId") == league
             and now - timedelta(days=21) <= instant(r["startTime"]) < now}
    return sorted(by_id.values(), key=lambda r: (instant(r["startTime"]), str(r["fixtureId"])), reverse=True)[:5]


def catalogue(rows):
    return {str(r["marketId"]): (r["marketType"], r.get("handicap"),
                                {str(o["outcomeId"]): o["outcomeName"] for o in r["outcomes"]})
            for r in rows if r.get("sportId") == 10 and not r.get("playerProp")
            and r.get("marketType") in MARKETS and r.get("period") == "fulltime"}


def series(points, ko):
    live, removed = {}, []
    for pt in points:
        t = instant(pt["createdAt"])
        if t >= ko:
            continue
        if pt.get("active") is not True:
            removed.append(t)
            continue
        p = float(pt["price"])
        if not math.isfinite(p) or p <= 1:
            continue
        if t in live and live[t] != p:
            raise ValueError("conflicting timestamps")
        live[t] = p
    if not live:
        return {}
    times = sorted(live)
    prices = [live[t] for t in times]
    return dict(open_at=times[0].isoformat(), hours_before=round((ko-times[0]).total_seconds()/3600, 4),
                open_price=prices[0], last_at=times[-1].isoformat(), last_price=prices[-1],
                changes=sum(x != y for x, y in zip(prices, prices[1:])),
                withdrawn=bool(removed and max(removed) >= times[-1]))


class Client:
    def __init__(self, credential):
        self.credential = credential
        self.billed = 0
        self.last = None

    def read(self, route, **params):
        if route in ("fixtures", "markets"):
            if self.billed >= 2:
                raise Stop("quota guard")
            self.billed += 1
        elif route not in ("account", "historical-odds"):
            raise Stop("unexpected endpoint")
        if self.last is not None:
            time.sleep(max(0, 5.5 - (time.monotonic() - self.last)))
        try:
            response = requests.get(BASE + "/" + route, params=dict(params, apiKey=self.credential),
                                    timeout=60, allow_redirects=False)
            self.last = time.monotonic()
            if response.status_code != 200:
                raise Stop(f"{route} HTTP {response.status_code}")
            return response.json()
        except (requests.RequestException, ValueError):
            raise Stop("provider read failed") from None


def dump(path, data):
    if path.exists():
        raise Stop("audit output exists")
    pending = path.with_suffix(".partial")
    with gzip.open(pending, "wt", encoding="utf-8") as f:
        json.dump(data, f)
    pending.replace(path)


def load(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def csvout(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        if rows:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def analyse(folder):
    idx = catalogue(load(folder / "catalogue.gz"))
    fixtures = load(folder / "sample.gz")
    prices, coverage = [], []
    kinds = {v[0] for v in idx.values()}
    for i, f in enumerate(fixtures):
        ko = min(instant(f["startTime"]), instant(f.get("trueStartTime") or f["startTime"]))
        path = folder / f"history-{i}.gz"
        raw = load(path) if path.exists() else {}
        if raw and str(raw.get("fixtureId")) != str(f["fixtureId"]):
            raise Stop("wrong fixture")
        books = raw.get("bookmakers") or raw.get("bookmakerOdds") or {}
        for slug in sorted(set(BOOKS) | set(books)):
            base = dict(sample="recent" if i < 10 else "last season", league=LEAGUES[f["tournamentId"]],
                        fixture=f["fixtureId"], match=f.get("label") or
                        f"{f['participant1Name']} v {f['participant2Name']}", kickoff=ko.isoformat(), book=slug)
            found = {k: [] for k in MARKETS}
            for mid, market in (books.get(slug) or {}).get("markets", {}).items():
                if mid not in idx:
                    continue
                kind, number, sides = idx[mid]
                observed = 0
                for oid, name in sides.items():
                    node = market.get("outcomes", {}).get(oid) or {}
                    points = (node.get("players") or {}).get("0", [])
                    rec = series(points, ko)
                    if rec:
                        observed += 1
                        prices.append(dict(**base, market=kind, market_id=mid,
                                           line="" if kind.startswith("1x2") else number, side=name, **rec))
                if observed:
                    found[kind].append(observed == (3 if kind.startswith("1x2") else 2))
            for k, flags in found.items():
                state = ("no response" if not raw else "book unavailable" if slug not in books
                         else "unmapped" if k not in kinds else "present" if flags else "no pre-match price")
                coverage.append(dict(**base, market=k, status=state, lines=len(flags), complete_lines=sum(flags)))
    csvout(folder / "prices.csv", prices)
    csvout(folder / "coverage.csv", coverage)
    print("Fixtures:", len(fixtures), "mapped market types:", len(kinds), "pre-match sides:", len(prices))


def manual(folder, client, now, prior, resume=False):
    if not resume:
        if remaining(client.read("account"), KEEP) < KEEP + 2:
            raise Stop("reserve protected")
        folder.mkdir(parents=True, exist_ok=False)
        # Both divisions in one under-ten-day window. No filtering on prices or outcomes.
        end = now - timedelta(hours=3)
        stamp = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
        raw = client.read("fixtures", sportId=10, statusId=2,
                          **{"from": stamp(end-timedelta(days=9, hours=12)), "to": stamp(end)})
        rows = raw if isinstance(raw, list) else raw.get("data") or raw["fixtures"]
        picked = [r for league in LEAGUES for r in choose(rows, league, now)]
        print("Selected:", len(picked), "recent finished fixtures", flush=True)
        dump(folder / "selected.gz", picked)
        if len(picked) != 10:
            raise Stop("insufficient fixtures")
        dump(folder / "sample.gz", picked + [prior])
        markets = client.read("markets", sportId=10, language="en")
        dump(folder / "catalogue.gz", markets if isinstance(markets, list) else markets["data"])
    fixtures = load(folder / "sample.gz")
    if len(fixtures) != 11:
        raise Stop("invalid sample")
    for i, row in enumerate(fixtures):
        path = folder / f"history-{i}.gz"
        if path.exists():
            continue
        data = client.read("historical-odds", fixtureId=row["fixtureId"], bookmakers=",".join(BOOKS))
        if str(data.get("fixtureId")) != str(row["fixtureId"]):
            raise Stop("history fixture mismatch")
        dump(path, data)
        print("History saved", i+1, flush=True)
    analyse(folder)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--resume", action="store_true")
    parser.add_argument("--prior", type=Path, help="Saved last-season fixture object")
    args = parser.parse_args()
    if args.offline:
        return analyse(args.folder)
    prior = None
    if args.run:
        if args.folder.exists() or not args.prior:
            raise Stop("supply a new folder and a prior fixture")
        prior = json.loads(args.prior.read_text("utf-8-sig"))
        if prior.get("tournamentId") not in LEAGUES or not prior.get("fixtureId"):
            raise Stop("wrong prior fixture")
        if not "2025-08" <= prior["startTime"][:7] <= "2026-05":
            raise Stop("wrong prior season")
    client = Client(os.environ["ODDSPAPI_API_KEY"])
    try:
        manual(args.folder, client, datetime.now(UTC), prior, args.resume)
    finally:
        print("Billable calls attempted:", client.billed)


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        sys.exit(str(e))
    except Exception as e:
        sys.exit("Audit stopped: " + type(e).__name__)
