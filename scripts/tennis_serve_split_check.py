"""Private pre-pricing check for missing counts in the last played singles match."""
import ast
import csv
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.robotparser import RobotFileParser

import requests


ROOT = Path(__file__).resolve().parents[1]
HOST = "https://www.tennisabstract.com"
AGENT = "IlMargine-ServeCheck/1.0"
ALIASES = {"Cori Gauff": "Coco Gauff", "Jaume Antoni Munar Clar": "Jaume Munar",
           "Jason Murray Kubler": "Jason Kubler"}
F = ("points", "first_in", "first_won", "second_won")


def now():
    return datetime.now(timezone.utc).isoformat()


def words(value):
    plain = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return re.findall("[A-Za-z0-9]+", plain)


def norm(value):
    return "".join(words(value)).lower()


def same_name(a, b):
    return norm(ALIASES.get(a, a)) == norm(ALIASES.get(b, b))


def csvrows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def select_rows(path, criteria):
    """Stream the large exports without constructing a dictionary for every row."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f)
        header = next(rows)
        indices = [(header.index(field), targets) for field, targets in criteria]
        for row in rows:
            if any(row[i] in targets for i, targets in indices):
                yield dict(zip(header, row))


def key(tour, tid, rd, a, b):
    return "|".join([tour, str(tid), str(rd), *sorted([str(a), str(b)])])


def gamekey(tour, game):
    return key(tour, game["tour_id"], game["round_id"], game["winner_id"], game["loser_id"])


def upcoming(root, day):
    from tennis_input_health import scheduled_candidates
    from tennis_pairing_consistency import expected_props
    atp, missing = scheduled_candidates(root)
    if missing.get("export_missing"):
        raise ValueError("missing ATP schedule export")
    scope = [dict(row, tour="atp") for row in atp]
    scope.extend(dict(row, round_id=row["round_id_raw"], date=row["scheduled_date"])
                 for row in expected_props(root, day))
    report = root / "data/backtest/masters-qualifying-coverage.json"
    if report.is_file():
        qual = json.loads(report.read_bytes())
        if qual.get("target_date") == day and not qual.get("dry_run"):
            scope.extend(dict(row, tour="atp", date=row.get("match_date"),
                              kickoff=row.get("kickoff_iso")) for row in qual.get("resolved", []))
    return scope


def played(score):
    return bool(re.search(r"\d+\s*[-:]\s*\d+", score))


def split_counts(row, fields):
    try:
        values = [int(str(row[k])) for k in fields]
    except (TypeError, ValueError, KeyError):
        return None
    n, i, f, s = values
    return values if n > 0 and 0 <= f <= i <= n and 0 <= s <= n-i else None


def native_complete(row):
    if not row:
        return False
    for side in ("w_", "l_"):
        counts = split_counts(row, [side+k for k in ("fsof", "fs", "w1s", "w2s")])
        if counts is None or str(counts[1]) != row[side+"w1sof"] or str(counts[0]-counts[1]) != row[side+"w2sof"]:
            return False
    return True


def consistent(row, counts):
    if row is None:
        return True
    for side, (n, i, f, s) in zip(("w_", "l_"), counts):
        expected = dict(fsof=n, fs=i, w1s=f, w1sof=i, w2s=s, w2sof=n-i, svpt=n)
        for col, value in expected.items():
            old = row.get(side+col)
            if old not in ("", None) and str(value) != old:
                return False
    return True


def inputs(root, cutoff, schedule, archived_draw=None):
    oc = root / "data/oncourt"
    day = date.fromisoformat(cutoff)
    earliest = (day-timedelta(days=19)).isoformat()
    horizon = (day+timedelta(days=3)).isoformat()
    gaps, exceptions, complete = {}, [], 0
    active_keys, participants = set(), set()
    for tour in ("atp", "wta"):
        scope = [r for r in schedule if r["tour"].lower() == tour]
        if not scope:
            continue
        events = {r["id"]: r for r in csvrows(oc/f"tours_{tour}.csv")}
        names = {r["id"]: r["name"] for r in csvrows(oc/f"players_{tour}.csv")}
        def singles(pid):
            text = names.get(pid, "").strip()
            return text and "/" not in text and "&" not in text and norm(text) not in {
                "unknownplayer", "tbd", "bye", "qualifier", "luckyloser", "tba"}
        blocked = set()
        draw_results = defaultdict(dict)
        draw = csvrows(oc/f"today_{tour}.csv") if archived_draw is None else archived_draw.get(tour,[])
        for row in draw:
            if row["result"].strip() or any(str(row.get(k,"")).lower() in ("1","true","yes","-1") for k in ("live","complete")):
                blocked.add(key(tour,row["tour_id"],row["round_id"],row["player1_id"],row["player2_id"]))
            if played(row["result"]) and earliest <= events.get(row["tour_id"],{}).get("date","") <= horizon:
                k = key(tour,row["tour_id"],row["round_id"],row["player1_id"],row["player2_id"])
                for p in (row["player1_id"],row["player2_id"]):
                    draw_results[p][k] = (row["date"],events[row["tour_id"]]["date"])
        by_player = defaultdict(set)
        for row in scope:
            tid, rd, a, b = [str(row[k]) for k in ("tour_id","round_id","player1_id","player2_id")]
            start = str(row.get("date") or "")[:10]
            edition = events.get(tid, {}).get("date", "")
            k = key(tour, tid, rd, a, b)
            if row.get("kickoff") and datetime.fromisoformat(row["kickoff"].replace("Z","+00:00")) <= datetime.now(timezone.utc):
                continue
            if (k in blocked or not singles(a) or not singles(b) or a == b
                or (start and not cutoff <= start <= horizon)
                or (not start and not earliest <= edition <= (day+timedelta(days=9)).isoformat())):
                continue
            for p in (a,b):
                by_player[p].add(k)
        if not by_player:
            continue
        last = defaultdict(dict)
        due = set(by_player)
        for g in select_rows(oc/f"games_{tour}.csv", [("winner_id",due),("loser_id",due)]):
            a,b,d = g["winner_id"],g["loser_id"],g["date"]
            if not d or d > cutoff or not singles(a) or not singles(b):
                continue
            k = gamekey(tour,g)
            for p in (a,b):
                if p in by_player:
                    by_player[p].discard(k)
                    draw_results[p].pop(k,None)
            if not played(g["result"]):
                continue
            for p in due.intersection((a,b)):
                prev = last[p]
                prev_date = next(iter(prev.values()))["date"] if prev else ""
                if d > prev_date:
                    prev.clear()
                if d >= prev_date:
                    prev[(k,g["winner_id"],g["result"])] = g
        selected = {}
        for p, fixtures in by_player.items():
            if not fixtures:
                continue
            active_keys.update(fixtures)
            participants.add((tour,p))
            games = list(last[p].values())
            if any((d and d<=cutoff and (not games or d>=games[0]["date"]))
                   or (not d and (not games or edition >= events.get(games[0]["tour_id"],{}).get("date","")))
                   for d,edition in draw_results[p].values()):
                exceptions.append(dict(tour=tour,player=p,reason="completed draw result awaiting dated game identity",upcoming=sorted(fixtures)))
                continue
            if len(games) != 1:
                exceptions.append(dict(tour=tour, player=p, reason="ambiguous last match" if games else "no dated played result", upcoming=sorted(fixtures)))
                continue
            g = games[0]
            k = gamekey(tour,g)
            if k not in selected:
                selected[k] = dict(key=k, game=g, tour=tour, event=events.get(g["tour_id"],{}),
                                   names=[names[g["winner_id"]],names[g["loser_id"]]], upcoming=set(), due=set())
            selected[k]["upcoming"].update(fixtures)
            selected[k]["due"].add(p)
        tids = {v["game"]["tour_id"] for v in selected.values()}
        stats = defaultdict(list)
        for s in select_rows(oc/f"stat_{tour}.csv",[("tour_id",tids)]):
            k = gamekey(tour,s)
            if k in selected and s not in stats[k]:
                stats[k].append(s)
        for k,v in selected.items():
            rows = stats[k]
            if len(rows)>1 or rows and rows[0]["winner_id"] != v["game"]["winner_id"]:
                exceptions.append(dict(key=k, reason="conflicting native identity or duplicate stats"))
            elif rows and native_complete(rows[0]):
                complete += 1
            else:
                v.update(native=rows[0] if rows else None, upcoming=sorted(v["upcoming"]), due=sorted(v["due"]))
                gaps[k] = v
        early = [v for v in gaps.values() if v["tour"]==tour and v["game"]["round_id"] in ("2","3","4","5","6","7")]
        if early:
            stages=defaultdict(set)
            needed={v["game"]["tour_id"] for v in early}
            for row in select_rows(oc/f"games_{tour}.csv",[("tour_id",needed)]):
                if row["date"] and row["date"]<=cutoff and singles(row["winner_id"]) and singles(row["loser_id"]):
                    stages[row["tour_id"]].add(row["round_id"])
            for v in early:
                v["stages"]=stages[v["game"]["tour_id"]]
    return gaps, dict(upcoming_fixtures=len(active_keys), players=len(participants), complete_last_matches=complete,
                      gaps=len(gaps), exceptions=exceptions)


def valid_event(local, external):
    # Match whole event names or a complete named venue in a sponsored event.
    # Retain edition numbers; never use a substring or surname-only match.
    def variants(name):
        pieces = [name, *name.split(" - ")]
        return {norm(re.sub(r"\b(challenger|ch|masters)\b","",x,flags=re.I)) for x in pieces} - {""}
    if " - " in local and " - " in external and norm(local.rsplit(" - ",1)[1])!=norm(external.rsplit(" - ",1)[1]):
        return False
    common=variants(local) & variants(external)
    return bool(common-{"atp","wta","open","tour","challenger","davis cup","daviscup"})


def valid_round(rid, external, v, draw_size=None):
    fixed={"1":"Q1","8":"RR","9":"QF","10":"SF","12":"F"}
    if rid in fixed:
        return external==fixed[rid]
    stages=v.get("stages",set())
    if rid in ("2","3"):
        prior=[x for x in ("1","2","3") if x in stages and int(x)<=int(rid)]
        return "1" in prior and external=="Q"+str(len(prior))
    if rid not in ("4","5","6","7"):
        return False
    if draw_size and str(draw_size).isdigit() and 16<=int(draw_size)<=128:
        bracket=1<<(int(draw_size)-1).bit_length()
        return external=="R"+str(bracket//(2**(int(rid)-4)))
    # Once QFs have started, count actual main-draw rounds backwards from them.
    # Before then an OnCourt first-round code alone cannot distinguish R32/R64.
    observed=sorted(int(x) for x in stages if x in ("4","5","6","7"))
    return bool("9" in stages and int(rid) in observed
                and external=="R"+str(8*(2**(len(observed)-observed.index(int(rid))))))


def exact(v, r):
    g,e = v["game"],v["event"]
    if not e or not all(same_name(a,b) for a,b in zip(v["names"], r["names"])):
        return False
    try:
        edition = date.fromisoformat(e["date"])
        external = datetime.strptime(str(r["edition"]),"%Y%m%d").date()
        match = date.fromisoformat(g["date"])
    except (TypeError,ValueError,KeyError):
        return False
    surface = {"1":"Hard","2":"Clay","3":"Hard","4":"Carpet","5":"Grass","6":"Hard"}.get(e["court_id"])
    strip_score = lambda value: re.sub(r"\s+"," ",value.lower().strip().replace("–","-"))
    return (abs((external-edition).days)<=2 and -9 <= (match-edition).days <= 20
            and surface == r["surface"] and valid_event(e["name"],r["event"])
            and valid_round(g["round_id"],r["round"],v,r.get("draw_size"))
            and strip_score(g["result"]) == strip_score(r["score"]))


def from_archive(root, v, cache):
    year = v["event"].get("date","")[:4]
    group = v["tour"]
    cache_key=(group,year)
    if cache_key not in cache:
        records = defaultdict(list)
        for path in sorted((root/"data/sackmann").glob(f"{group}_matches*_{year}.csv")):
            for row in csvrows(path):
                if not row.get("winner_name") or not row.get("loser_name"):
                    continue
                ns = [row["winner_name"], row["loser_name"]]
                records[tuple(norm(ALIASES.get(n,n)) for n in ns)].append(dict(names=ns,
                    edition=row["tourney_date"], event=row["tourney_name"], round=row["round"], surface=row["surface"],
                    score=row["score"], draw_size=row.get("draw_size"), counts=[split_counts(row,[p+k for k in ("svpt","1stIn","1stWon","2ndWon")]) for p in ("w_","l_")],
                    source=path.name, sha256=hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()))
        cache[cache_key]=records
    return [r for r in cache[cache_key].get(tuple(norm(ALIASES.get(n,n)) for n in v["names"]),[]) if exact(v,r)]


class PageReader:
    def __init__(self, db):
        self.db=db
        self.policy=None
        self.cache={}
        self.session=requests.Session()
        self.session.headers["User-Agent"]=AGENT
        self.calls=0
        self.deadline=time.monotonic()+45
        self.next_read=0

    def get(self,url):
        if time.monotonic()>self.deadline-6 or self.calls>=6:
            raise LookupError("deferred by refresh budget")
        row=self.db.execute("select until_at from host_limit where host=?", (HOST,)).fetchone()
        if row and row[0] > time.time():
            raise LookupError("provider cooldown")
        pause=max(0,self.next_read-time.monotonic())
        if time.monotonic()+pause+6>self.deadline:
            raise LookupError("deferred by refresh budget")
        time.sleep(pause)
        self.calls+=1
        r=self.session.get(url,timeout=(3,5),allow_redirects=False)
        self.next_read=time.monotonic()+max(2,(self.policy.crawl_delay(AGENT) or 0) if self.policy else 0)
        if r.status_code==429:
            raw=r.headers.get("Retry-After","")
            try:
                delay=int(raw) if raw.isdigit() else parsedate_to_datetime(raw).timestamp()-time.time()
            except (TypeError,ValueError,OverflowError):
                delay=3600
            self.db.execute("insert or replace into host_limit values (?,?)",(HOST,time.time()+max(60,delay)))
            self.db.commit()
            raise LookupError("provider cooldown")
        if r.status_code != 200:
            raise LookupError(f"source HTTP {r.status_code}")
        return r

    def read(self, tour, player):
        slug="".join(w.capitalize() for w in words(ALIASES.get(player,player)))
        url=HOST+"/cgi-bin/"+("w" if tour=="wta" else "")+"player-classic.cgi?p="+slug
        if url in self.cache:
            return self.cache[url]
        if self.policy is None:
            body=self.get(HOST+"/robots.txt")
            self.policy=RobotFileParser()
            self.policy.parse(body.text.splitlines())
        if not self.policy.can_fetch(AGENT,url):
            raise LookupError("source path disallowed")
        response=self.get(url)
        body=response.text
        title=re.search(r"<title[^>]*>\s*Tennis Abstract:\s*(.*?) Match Results, Splits, and Analysis\s*</title>",body,re.I|re.S)
        h=re.search(r"\bvar\s+matchhead\s*=\s*(\[[^\]]*\])",body)
        m=re.search(r"\bvar\s+matchmx\s*=\s*",body)
        if not title or not same_name(player,html.unescape(title[1])) or not h or not m:
            self.cache[url]=[]
            return []
        header=ast.literal_eval(h[1])
        digest=hashlib.sha256(response.content).hexdigest()
        records=[]
        for values in json.JSONDecoder().raw_decode(body[m.end():])[0]:
            raw=dict(zip(header,values))
            if raw.get("wl") not in ("W","L"):
                continue
            names=[player,raw["opp"]]
            counts=[split_counts(raw,[p+k for k in ("pts","firsts","fwon","swon")]) for p in ("","o")]
            if raw["wl"]=="L":
                names.reverse()
                counts.reverse()
            records.append(dict(names=names,counts=counts,event=raw["tourn"],edition=raw["date"],round=raw["round"],
                                draw_size=raw.get("draw_size") or raw.get("drawsize"),
                                score=raw["score"],surface=raw["surf"],source=url,sha256=digest))
        self.cache[url]=records
        return records


def lookup(root,v,archives,reader):
    rows=from_archive(root,v,archives)
    if not rows or not any(all(r["counts"]) for r in rows):
        # Either profile can contain the full box, including the opponent's counts.
        for player in v["names"]:
            try:
                source_rows=reader.read(v["tour"],player)
            except LookupError as exc:
                if str(exc)=="source HTTP 404":
                    continue
                raise
            found=[r for r in source_rows if exact(v,r)]
            rows.extend(found)
            if found and any(all(r["counts"]) for r in found):
                break
    eligible=[r for r in rows if all(r["counts"])]
    if not eligible:
        return "no exact complete source row", None
    row=eligible[0]
    if any(r["counts"]!=row["counts"] for r in eligible) or not consistent(v["native"],row["counts"]):
        return "conflicting counts",None
    return "verified",row


def audit(root, dest, day, schedule, reader_cls=PageReader, mode="refresh", archived_draw=None):
    started=now()
    if archived_draw is not None and mode!="replay":
        raise ValueError("archived draws are for isolated replay only")
    if mode=="replay" and dest.resolve().is_relative_to((root/"data").resolve()):
        raise ValueError("replays must use isolated output")
    gaps,status=inputs(root,day,schedule,archived_draw)
    dest.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(dest/"checks.sqlite3",timeout=6)
    try:
        db.executescript("""
        create table if not exists verified (fixture text primary key, first_verified_utc text not null, evidence text not null);
        create table if not exists attempts (fixture text primary key, checked_utc text, state text);
        create table if not exists host_limit (host text primary key, until_at real);
        """)
        attempts=dict(db.execute("select fixture,checked_utc from attempts"))
        archives={}
        reader=reader_cls(db)
        details=[]
        for k in sorted(gaps,key=lambda k:(attempts.get(k,""),k)):
            v=gaps[k]
            record=db.execute("select first_verified_utc,evidence from verified where fixture=?",(k,)).fetchone()
            verification=None
            if record:
                evidence=json.loads(record[1])
                identity_ok=(evidence["game"]==v["game"] and evidence["names"]==v["names"] and evidence["event"]==v["event"])
                state="already verified" if identity_ok and consistent(v["native"],evidence["counts"]) else "conflict with verified evidence"
                if state=="already verified":
                    verification=record[0]
            else:
                try:
                    state,r=lookup(root,v,archives,reader)
                except (LookupError,requests.RequestException,ValueError,SyntaxError) as exc:
                    state=str(exc) if isinstance(exc,LookupError) and not isinstance(exc,KeyError) else "source unavailable: "+type(exc).__name__
                if state=="verified":
                    evidence=dict(game=v["game"],names=v["names"],event=v["event"],counts=r["counts"],fields=F,
                                  source=r["source"],sha256=r["sha256"],upcoming_at_verification=v["upcoming"],mode=mode)
                    inserted=db.execute("insert or ignore into verified values (?,?,?)",(k,now(),json.dumps(evidence))).rowcount
                    verification,prior=db.execute("select first_verified_utc,evidence from verified where fixture=?",(k,)).fetchone()
                    if json.loads(prior)["counts"]!=r["counts"]:
                        state="conflict with verified evidence"
                        verification=None
                    elif not inserted:
                        state="already verified"
                # Do not move budget-deferred gaps behind repeatedly attempted ones.
                if state not in ("deferred by refresh budget","provider cooldown"):
                    db.execute("insert or replace into attempts values (?,?,?)",(k,now(),state))
                db.commit()
            details.append(dict(key=k,players=v["names"],due=v["due"],upcoming=v["upcoming"],state=state,first_verified_utc=verification))
        status.update(mode=mode,schedule_date=day,started_utc=started,finished_utc=now(),source_requests=reader.calls,
                      by_state=dict(Counter(x["state"] for x in details)),checks=details)
        path=dest/("status-"+uuid.uuid4().hex+".tmp")
        path.write_text(json.dumps(status,indent=2)+"\n",encoding="utf-8")
        os.replace(path,dest/"status.json")
        return status
    finally:
        db.close()


def main():
    day=datetime.now(timezone.utc).date().isoformat()
    report=audit(ROOT,ROOT/"data/tennis-input-health/serve-split-check",day,upcoming(ROOT,day))
    print("Serve-split preflight:",json.dumps({k:v for k,v in report.items() if k not in ("checks","exceptions")}),
          "held identities:", len(report["exceptions"]))


if __name__=="__main__":
    main()
