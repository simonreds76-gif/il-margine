"""Manual v4 depth and history collection. No scheduler. Run stages separately."""
import argparse
import csv
import gzip
import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

from oddspapi_probe import BASE, KEEP, remaining
from oddspapi_restart_audit import BOOKS, LEAGUES, MARKETS, Stop, catalogue, instant, load

MONTHS = tuple(f"2026-{i:02}" for i in range(5, 11))
FREE = {"account", "historical-odds"}
BILLED = {"fixtures", "tournaments"}
COST = BILLED | {"rejected-free"}
UTC = timezone.utc


def now():
    return datetime.now(UTC)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    with gzip.open(tmp, "wt", encoding="utf8", compresslevel=3) as f:
        json.dump(data, f, separators=(",",":"), ensure_ascii=False)
    tmp.replace(path)


def dump_csv(path, rows):
    temp = path.with_suffix(".partial")
    with temp.open("w", encoding="utf-8", newline="") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    temp.replace(path)


class Feed:
    def __init__(self, root, stage, credential):
        self.log = root / "requests.jsonl"
        self.stage = stage
        self.credential = credential
        self.next_call = {}
        self.charged = 0
        self.depth = 0
        self.reserve = 20
        if self.log.exists():
            for line in self.log.read_text().splitlines():
                row = json.loads(line)
                self.note(row)

    def note(self, row):
        route = row["route"]
        self.charged += int(route in COST)
        self.depth += int(route in COST and row["stage"] == "depth")
        self.next_call[route] = row["time"] + (3.35 if route == "historical-odds" else 1.1)

    def record(self,row):
        with self.log.open("a", encoding="utf8") as fp:
            fp.write(json.dumps(row)+"\n")
            fp.flush()
            os.fsync(fp.fileno())
        self.note(row)

    def get(self, route, *, retry=True, **params):
        if self.charged >= 20 or (self.stage=="depth" and self.depth >= 3 and route in FREE):
            raise Stop("quota guard")
        if route not in FREE | BILLED:
            raise Stop("unexpected endpoint")
        if route in BILLED:
            if self.charged >= 20 or self.reserve <= 0 or (self.stage=="depth" and self.depth >= 3):
                raise Stop("quota guard")
            self.reserve -= 1
        time.sleep(max(0, self.next_call.get(route,0) - time.time()))
        # Count every attempt before dispatch, including errors and interrupted calls.
        row = dict(stage=self.stage, route=route, time=time.time(), params=params)
        self.record(row)
        try:
            r = requests.get(BASE+"/"+route, params=dict(params,apiKey=self.credential),
                             timeout=(15,100), allow_redirects=False)
            if route == "historical-odds":
                self.next_call[route] = time.time() + 3.4
            if r.status_code == 429 and route in FREE:
                self.record(dict(stage=self.stage,route="rejected-free",time=time.time()))
                self.reserve -= 1
                err = r.json()
                if isinstance(err.get("error"),dict):
                    err = err["error"]
                if retry and err.get("code")=="RATE_LIMITED" and self.reserve>0:
                    delay = float(err.get("retryMs",0))/1000
                    self.next_call[route] = time.time()+max(15,delay+1)
                    return self.get(route,retry=False,**params)
            if r.status_code != 200:
                raise Stop(f"{route} HTTP {r.status_code}")
            return r.json()
        except (ValueError, requests.RequestException):
            raise Stop("read failed") from None


def cutoff(f):
    return min(instant(f["startTime"]), instant(f.get("trueStartTime") or f["startTime"]))


def month(f):
    return f["startTime"][:7]


def eligible(f, league):
    return (f.get("sportId")==10 and f.get("tournamentId")==league and f.get("statusId")==2
            and re.fullmatch("[a-zA-Z0-9_-]+",str(f.get("fixtureId") or "")))


def pick(fixtures, league, saved):
    group = [f for f in fixtures if eligible(f,league)]
    return [min((f for f in group if month(f)==m),
                key=lambda f:(f["fixtureId"] not in saved, f["startTime"], f["fixtureId"]),default=None)
            for m in MONTHS]


def inspect(f, body, idx):
    if body.get("fixtureId") != f["fixtureId"]:
        raise Stop("fixture mismatch")
    ko = cutoff(f)
    books = body.get("bookmakers") or body.get("bookmakerOdds") or {}
    result = []
    for book in BOOKS:
        stats = {k:Counter() for k in MARKETS}
        for mid,market in (books.get(book) or {}).get("markets",{}).items():
            if mid not in idx:
                continue
            kind, number, names = idx[mid]
            s = stats[kind]
            sides = 0
            for oid in names:
                records = (market.get("outcomes",{}).get(oid) or {}).get("players",{}).get("0",[])
                valid = []
                for q in records:
                    if instant(q["createdAt"]) >= ko:
                        continue
                    if q.get("active") is True and 1 < float(q["price"]) < math.inf:
                        valid.append((instant(q["createdAt"]),q["price"]))
                if valid:
                    sides += 1
                    s["quotes"] += len(valid)
                    valid.sort()
                    s["changes"] += sum(x[1]!=y[1] for x,y in zip(valid,valid[1:]))
            if sides:
                s["lines"] += 1
                s["sides"] += sides
                s["complete"] += int(sides == (3 if kind.startswith("1x2") else 2))
        for kind,s in stats.items():
            result.append(dict(league=LEAGUES.get(f["tournamentId"],f.get("tournamentName")),
                               month=month(f), fixture=f["fixtureId"], kickoff=ko.isoformat(),
                               home=f["participant1Name"],away=f["participant2Name"],
                               book=book, book_returned=book in books, market=kind, lines=s["lines"],
                               complete=s["complete"],sides=s["sides"],quotes=s["quotes"],changes=s["changes"]))
    return result


def start_month(rows):
    good = [r["month"] for r in rows if r["book"]=="bet365" and int(r["lines"])>0]
    if not good:
        raise Stop("no verified Bet365 prices")
    return min(good)


def listing(root, feed, league, start, end):
    path = root / f"fixtures-{league}-{start}.gz"
    if not path.exists():
        raw = feed.get("fixtures",tournamentId=league,statusId=2,
                       **{"from":start+"-01T00:00:00Z","to":end})
        rows = raw if isinstance(raw,list) else raw.get("data") or raw.get("fixtures",[])
        save(path,rows)
    return [f for f in load(path) if eligible(f,league) and start<=month(f) and cutoff(f)<instant(end)]


def get_history(root,feed,f,idx):
    fid = f["fixtureId"]
    if not eligible(f,f["tournamentId"]):
        raise Stop("invalid fixture")
    file = root / "history" / (fid+".json.gz")
    if file.exists():
        body = load(file)
    else:
        body = feed.get("historical-odds",fixtureId=fid,bookmakers=",".join(BOOKS))
        if not isinstance(body,dict) or body.get("fixtureId") != fid:
            raise Stop("unverified response")
        save(file,body)
    return inspect(f,body,idx)


def depth(root,feed,idx,end,sources):
    saved = {}
    for source in sources:
        records = load(source) if source.suffix==".gz" else json.loads(source.read_text("utf-8-sig"))
        for r in records:
            if any(eligible(r,t) for t in LEAGUES):
                saved[r["fixtureId"]] = r
    output, sample = [], []
    for league,name in LEAGUES.items():
        items = {i:f for i,f in saved.items() if eligible(f,league)}
        if not all(pick(items.values(),league,saved)):
            items.update({f["fixtureId"]:f for f in listing(root,feed,league,"2026-05",end)})
        print(name,"settled",dict(sorted(Counter(month(f) for f in items.values()).items())),flush=True)
        for m,f in zip(MONTHS,pick(items.values(),league,saved)):
            sample.append(dict(league=name,month=m,fixture=f["fixtureId"] if f else "",
                               prior_id=bool(f and f["fixtureId"] in saved),
                               settled=sum(month(r)==m for r in items.values())))
            if f:
                rows=get_history(root,feed,f,idx)
                output.extend(rows)
                print(name,m,"Bet365 types",sum(r["lines"]>0 for r in rows if r["book"]=="bet365"),flush=True)
    dump_csv(root/"months.csv",sample)
    dump_csv(root/"depth.csv",output)
    print("Earliest observed",start_month(output))


def bulk_set(root,end):
    if not (root/"depth.csv").exists():
        raise Stop("verify depth first")
    with (root/"depth.csv").open(encoding="utf8") as f:
        depth_rows = list(csv.DictReader(f))
    first = start_month(depth_rows)
    fixtures = {}
    for league,name in LEAGUES.items():
        start_month([r for r in depth_rows if r["league"] == name])
        for f in load(root / f"fixtures-{league}-2026-05.gz"):
            if eligible(f,league) and month(f)>=first and cutoff(f)<instant(end):
                tag = f["fixtureId"]
                if tag in fixtures and fixtures[tag]!=f:
                    raise Stop("conflicting fixture IDs")
                fixtures[tag]=f
    return sorted(fixtures.values(),key=lambda f:(cutoff(f),f["fixtureId"]))


def reuse(root, seed, fixtures):
    if not seed:
        return
    valid = {f["fixtureId"]: f for f in fixtures}
    for i,f in enumerate(load(seed/"selected.gz")):
        tag=f["fixtureId"]
        target=root/"history"/(tag+".json.gz")
        if tag not in valid or target.exists():
            continue
        if any(f.get(k)!=valid[tag].get(k) for k in ("startTime","participant1Id","participant2Id","tournamentId")):
            continue
        data=load(seed/f"history-{i}.gz")
        if data.get("fixtureId")==tag and set(BOOKS).issubset(data.get("bookmakers",{})):
            save(target,data)


EXTRA = {
    "germany": ("2bundesliga","bundesliga2"),
    "netherlands": ("eredivisie",),
    "italy": ("serieb","seriebkt"),
    "spain": ("laliga2","laligahypermotion","segundadivision","laliga2hypermotion"),
}


def extra_ids(competitions):
    matches = {}
    for country, labels in EXTRA.items():
        ids = {r["tournamentId"] for r in competitions
               if r["categorySlug"]==country and any(
                   re.sub("[^a-z0-9]", "", (r.get(field) or "").lower()) in labels
                   for field in ("tournamentName","tournamentSlug"))}
        if len(ids)!=1:
            raise Stop("check tournament names in "+country)
        matches[ids.pop()] = country
    if len(matches)!=4:
        raise Stop("non-unique leagues")
    return matches


def screen(root,feed,f,idx):
    fid = f["fixtureId"]
    if not eligible(f,f["tournamentId"]):
        raise Stop("invalid fixture")
    folder = root/"counts"
    folder.mkdir(exist_ok=True)
    dst = folder/(fid+".csv")
    if not dst.exists():
        body = feed.get("historical-odds",fixtureId=fid,bookmakers=",".join(BOOKS))
        dump_csv(dst,inspect(f,body,idx))
    with dst.open(encoding="utf8") as fp:
        rows=list(csv.DictReader(fp))
    if len(rows)!=len(BOOKS)*len(MARKETS) or any(r["fixture"]!=fid for r in rows):
        raise Stop("check counts")
    return rows


def coverage_only(root,feed,idx,end,fixtures):
    if not (root/"bulk.csv").exists():
        raise Stop("bulk required")
    with (root/"bulk.csv").open(encoding="utf8") as f:
        if {r["fixture"] for r in csv.DictReader(f)}!={f["fixtureId"] for f in fixtures}:
            raise Stop("bulk incomplete")
    path=root/"competitions.gz"
    if not path.exists():
        data=feed.get("tournaments",sportId=10,language="en")
        save(path,data if isinstance(data,list) else data["data"])
    first=min(month(f) for f in fixtures)
    games={}
    for league,country in extra_ids(load(path)).items():
        selected=listing(root,feed,league,first,end)
        if not selected or any(f["categorySlug"]!=country for f in selected):
            raise Stop("check fixture list "+country)
        print(country, len(selected), flush=True)
        for f in selected:
            fid=f["fixtureId"]
            if fid in games and games[fid]!=f:
                raise Stop("conflicting fixture")
            games[fid]=f
    rows=[]
    for n,f in enumerate(sorted(games.values(),key=cutoff,reverse=True),1):
        rows.extend(screen(root,feed,f,idx))
        if n%50==0:
            print(n,"of",len(games),"screened",flush=True)
    dump_csv(root/"coverage.csv",rows)


def collect(root,feed,idx,end,args):
    fixtures=bulk_set(root,end)
    if feed.stage == "coverage":
        return coverage_only(root,feed,idx,end,fixtures)
    reuse(root,args.seed,fixtures)
    save(root/"bulk-fixtures.gz",fixtures)
    rows=[]
    for i,f in enumerate(fixtures,1):
        rows.extend(get_history(root,feed,f,idx))
        if i%20==0:
            print(i, "of",len(fixtures),"checked",flush=True)
            dump_csv(root/"bulk.csv",rows)
    dump_csv(root/"bulk.csv",rows)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("stage",choices=["depth","bulk","coverage"])
    ap.add_argument("root",type=Path)
    ap.add_argument("--catalogue",type=Path,required=True)
    ap.add_argument("--seed",type=Path)
    ap.add_argument("--saved",type=Path,nargs="*",default=[])
    ap.add_argument("--approved",action="store_true",required=True)
    args=ap.parse_args()
    root=args.root
    root.mkdir(parents=True,exist_ok=True)
    idx=catalogue(load(args.catalogue))
    if {v[0] for v in idx.values()} != set(MARKETS):
        raise Stop("catalogue incomplete")
    lock=root/"running"
    with lock.open("x") as f:
        f.write(str(os.getpid()))
    try:
        feed=Feed(root,args.stage,os.environ["ODDSPAPI_API_KEY"])
        feed.reserve=remaining(feed.get("account"),KEEP)-KEEP
        endfile=root/"asof.txt"
        if not endfile.exists():
            endfile.write_text(now().strftime("%Y-%m-%dT%H:%M:%SZ"))
        end=endfile.read_text()
        if args.stage=="depth":
            depth(root,feed,idx,end,args.saved)
        else:
            collect(root,feed,idx,end,args)
        print("Billed attempts",feed.charged,"depth",feed.depth)
    finally:
        lock.unlink()


if __name__=="__main__":
    try:
        main()
    except Stop as e:
        sys.exit(str(e))
    except Exception as e:
        sys.exit("Stopped " + type(e).__name__)
