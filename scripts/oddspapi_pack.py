"""Offline. Package only the two approved leagues into a fresh private directory."""
import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import shutil
import sys
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

from oddspapi_depth import (BOOKS, LEAGUES, MARKETS, Stop, bulk_set, catalogue, cutoff,
                            dump_csv, eligible, instant, load, month)


def timeline(records, ko):
    active, off = {}, {}
    for q in records:
        t = instant(q["createdAt"])
        if t >= ko:
            continue
        if q.get("active") is not True:
            off[t] = q["createdAt"]
            continue
        price = float(q["price"])
        if not 1 < price < math.inf:
            continue
        if t in active and price != active[t][1]:
            raise Stop("ambiguous price order")
        active[t] = [q["createdAt"], q["price"]]
    if active:
        times = sorted(active)
        moves = [active[t] for prev,t in zip(times,times[1:]) if active[prev][1]!=active[t][1]]
        return dict(open=active[times[0]], moves=moves, close=active[times[-1]],
                    active_quotes=len(active), off=[off[t] for t in sorted(off)],
                    withdrawn=bool(off and max(off)>=times[-1]),
                    hours_before=round((ko-times[0]).total_seconds()/3600,4))


def contracts(f, body, idx):
    league = f["tournamentId"]
    books = body.get("bookmakers") or body.get("bookmakerOdds") or {}
    if (league not in LEAGUES or not eligible(f,league) or body.get("fixtureId")!=f["fixtureId"]
            or set(books)-set(BOOKS)):
        raise Stop("out of scope or unmatched response")
    ko = cutoff(f)
    for book, payload in books.items():
        for mid, market in payload.get("markets",{}).items():
            if mid not in idx:
                continue
            kind, line, names = idx[mid]
            for oid, outcome in market.get("outcomes",{}).items():
                if oid not in names:
                    raise Stop("catalogue outcome missing")
                data = timeline(outcome.get("players",{}).get("0",[]),ko)
                if data:
                    yield dict(fixture=f["fixtureId"], cutoff=ko.isoformat(), book=book,
                               market_id=mid, market=kind, line=line, outcome_id=oid,
                               side=names[oid], **data)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def hashes(out):
    return "".join(f"{digest(p)}  {p.relative_to(out).as_posix()}\n" for p in sorted(out.rglob("*"))
                   if p.is_file() and p!=out/"SHA256SUMS")


def verify(out):
    if (out/"SHA256SUMS").read_text("utf8")!=hashes(out):
        raise Stop("hash mismatch")


def partition(f):
    return LEAGUES[f["tournamentId"]].lower().replace(" ","-"), month(f)


def pack(root,out,fixtures,idx):
    if not fixtures or len({f["fixtureId"] for f in fixtures})!=len(fixtures):
        raise Stop("check fixture set")
    out.mkdir(parents=True, exist_ok=False)
    fixtures=sorted(fixtures,key=lambda f:(partition(f),cutoff(f),f["fixtureId"]))
    manifest=[]
    counts=defaultdict(Counter)
    lines=defaultdict(set)
    for (league,m), group in groupby(fixtures, key=partition):
        rawdir=out/"raw"/league/m
        rawdir.mkdir(parents=True)
        dest=out/"prematch"/league/(m+".jsonl.gz")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(dest,"wt",encoding="utf8",compresslevel=6) as fp:
            for f in group:
                fid=f["fixtureId"]
                if not eligible(f,f["tournamentId"]):
                    raise Stop("bad fixture")
                src=root/"history"/(fid+".json.gz")
                data=gzip.decompress(src.read_bytes())
                if re.search(rb'(?i)api[_-]?key|authorization|bearer |access[_-]?token|password',data):
                    raise Stop("unexpected private field")
                rows=list(contracts(f,json.loads(data),idx))
                shutil.copyfile(src,rawdir/src.name)
                if digest(src)!=digest(rawdir/src.name):
                    raise Stop("copy mismatch")
                for r in rows:
                    fp.write(json.dumps(r,separators=(",",":"))+"\n")
                    key=(fid,r["book"],r["market"])
                    counts[key].update(sides=1,changes=len(r["moves"]),quotes=r["active_quotes"])
                    lines[key].add(r["market_id"])
                manifest.append(dict(fixture=fid,league=LEAGUES[f["tournamentId"]],month=m,
                    scheduled=f["startTime"],true_start=f.get("trueStartTime"),cutoff=cutoff(f).isoformat(),
                    home_id=f.get("participant1Id"),home=f["participant1Name"],
                    away_id=f.get("participant2Id"),away=f["participant2Name"],
                    lines=len({(r["book"],r["market_id"]) for r in rows}),sides=len(rows),
                    changes=sum(len(r["moves"]) for r in rows)))
        print(league,m,"packed",flush=True)
    dump_csv(out/"fixtures.csv",manifest)
    if (root/"bulk.csv").exists():
        with (root/"bulk.csv").open(encoding="utf8") as f:
            expected=list(csv.DictReader(f))
        if len(expected)!=len(fixtures)*len(BOOKS)*len(MARKETS):
            raise Stop("missing audit rows")
        remaining={(f["fixtureId"],b,m) for f in fixtures for b in BOOKS for m in MARKETS}
        for row in expected:
            key=(row["fixture"],row["book"],row["market"])
            if key not in remaining:
                raise Stop("duplicate or unexpected coverage")
            remaining.remove(key)
            if len(lines[key])!=int(row["lines"]) or any(
                    counts[key][k]!=int(row[k]) for k in ("sides","changes","quotes")):
                raise Stop("mismatched contract counts")
        for field in ("lines","sides","changes"):
            if sum(int(r[field]) for r in expected)!=sum(r[field] for r in manifest):
                raise Stop("mismatched "+field)
        shutil.copyfile(root/"bulk.csv",out/"coverage.csv")
    (out/"markets.json").write_text(json.dumps(idx,sort_keys=True,indent=1)+"\n","utf8")
    if (root/"asof.txt").exists():
        shutil.copyfile(root/"asof.txt",out/"asof.txt")
    (out/"README.md").write_text(README,"utf8")
    (out/"SHA256SUMS").write_text(hashes(out),"utf8")
    verify(out)
    print("Verified",len(manifest),"fixtures",sum(r["lines"] for r in manifest),"book lines")


README = """# OddsPapi v4 private football history

Only settled Premier League and Championship fixtures. The snapshot time is in asof.txt.
Raw files are gzip JSON from historical-odds for the three requested books, re-encoded
without request headers. They can contain in-play and other markets. Never use raw files
as pre-match rows without filtering. No other leagues are stored here.

Use prematch for the eight full-time markets. Each JSONL row gives one fixture, book,
market ID and side. The opening and closing pairs give the first and last observed active
price and UTC timestamp in [timestamp, decimal odds] order. Moves includes each change
after the opening. Off lists inactive updates. Withdrawn means the last update was inactive.
A final active price need not have been tradable at kick-off. Repeated quotes, limits and
state changes can be checked in raw. The cutoff is the earlier of scheduled and actual start.
Open means first seen by this feed. It may be later than the book's true opening.

Fixtures gives the join and coverage includes explicit zeros. Lines count each book and
market ID once per fixture across its sides. Complete means every side appeared at least
once, possibly at different times. A 1X2 market is one line with three possible outcomes.
The bookings market is the provider's totals-bookings. Check settlement rules separately.
Markets maps full-time IDs to type, handicap and outcome labels. SHA256SUMS covers all files
apart from itself. Keep the data private.
"""


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("catalogue",type=Path)
    parser.add_argument("out",type=Path)
    a=parser.parse_args()
    fixtures=bulk_set(a.root,(a.root/"asof.txt").read_text())
    if not (a.root/"bulk.csv").exists():
        raise Stop("missing audit")
    pack(a.root,a.out,fixtures,catalogue(load(a.catalogue)))


if __name__=="__main__":
    try:
        main()
    except Stop as e:
        sys.exit(str(e))
