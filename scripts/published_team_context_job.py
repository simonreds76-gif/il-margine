"""Collect the published full-match team metric for the existing football refresh."""
import argparse
import hashlib
import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from soccer_data_feed import PrivateStore

UTC = timezone.utc
POLICY = "published-team-xg-v1"
PREFIX = POLICY + "/"
LEAGUES = {1:"epl",3:"la-liga",4:"serie-a",5:"bundesliga",6:"ligue-1"}
MAX_DAILY_READS = 65
# The first match in this feed is from 20 Nov 2026 and it only looks back 14 days; the source before it stopped on 29 Oct.
# 'fill' reads the matches in between once: about 96, plus one list per league.
FILL = (date(2026,10,30),date(2026,11,19))
FILL_READS = 120


def dated(s):
    d=datetime.fromisoformat(s.replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("Missing time zone")
    return d.astimezone(UTC)


def digest(o):
    return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def number(x):
    return type(x) in (int,float) and math.isfinite(x) and x>=0


def parse_fixture(f, league, first_day, last_day):
    if f.get("league_id")!=league or f.get("status")!="finished":return None
    kick=dated(f["event_date"])
    if not first_day<=kick.date()<=last_day:return None
    if any(type(f.get(k)) is not int or f[k]<=0 for k in ("id","home_team_id","away_team_id","season_id")):return None
    if f["home_team_id"]==f["away_team_id"] or any(not isinstance(f.get(k),str) or not f[k].strip() for k in ("home_team","away_team")):return None
    if any(type(f.get(k)) is not int or f[k]<0 for k in ("home_score","away_score")):return None
    return dict(event=f["id"],league=LEAGUES[league],season=f["season_id"],kickoff=kick.isoformat(),
                home=f["home_team"],away=f["away_team"],home_id=f["home_team_id"],away_id=f["away_team_id"],
                home_goals=f["home_score"],away_goals=f["away_score"])


def parse_detail(f, doc, seen):
    if doc.get("event_id")!=f["event"] or dated(f["kickoff"])>=seen:
        return None
    side=doc.get("stats") or {}
    values=[(side.get(s) or {}).get("expected_goals") for s in ("home","away")]
    if not all(number(v) for v in values):
        return None
    extra={}
    for s in ("home","away"):
        other=(side[s].get("xg") or {})
        if isinstance(other,dict):
            extra[s+"_alternative_xg"]=other.get("actual") if number(other.get("actual")) else None
            extra[s+"_alternative_estimated"]=other.get("estimated")
    return dict(f,home_xg=values[0],away_xg=values[1],seen=seen.isoformat(),
                response_estimated=doc.get("xg_estimated"),**extra)


class Reader:
    def __init__(self,store,folder="reads",limit=MAX_DAILY_READS):
        self.store=store
        self.folder=folder
        self.limit=limit
        self.used=0
        self.next=1
        self.day=datetime.now(UTC).date()
        self.key=os.environ["FOOTBALL_CONTEXT_KEY"]
        config=store.get(PREFIX+"connection.json") or {}
        self.origin=config.get("origin","").rstrip("/")
        if hashlib.sha256(self.origin.encode()).hexdigest()!=ORIGIN_HASH:
            raise ValueError("Missing or unexpected private data connection")

    def get(self,route,params=None):
        if self.day!=datetime.now(UTC).date():raise RuntimeError("UTC day changed during collection")
        while self.next<=self.limit:
            n=self.next
            self.next+=1
            if self.store.put(PREFIX+f"{self.folder}/{self.day}/{n:02}.json",{"at":datetime.now(UTC).isoformat()},False):
                break
        else:
            raise StopIteration
        self.used+=1
        r=requests.get(self.origin+route,params=params,headers={"Authorization":"Token "+self.key},
                       timeout=(5,18),allow_redirects=False)
        if route.endswith("/stats/") and r.status_code in (404,410):return {}
        if r.status_code!=200:raise RuntimeError("Provider read failed with status "+str(r.status_code))
        return r.json()


def get_state(store):
    head=store.get(PREFIX+"current.json")
    if head is None:return {}
    if head.get("slot") not in ("a","b"):raise ValueError("Invalid private checkpoint pointer")
    state=store.get(PREFIX+"checkpoint-"+head["slot"]+".json")
    if not isinstance(state,dict) or digest(state)!=head["hash"]:
        raise ValueError("Invalid private team context revision")
    return state


def save_state(store, before, state, now, pause=time.sleep):
    # Retain exact changes once. Two rotating verified snapshots bound the cost of
    # the fast read path while immutable deltas preserve the fixture's full history.
    deltas={k:v for k,v in state.items() if k not in before or
            any(v.get(field)!=before[k].get(field) for field in ("record","fixture","availability"))}
    if deltas:
        name=now.strftime("%Y/%m/%d/%H%M%S%f")+"-"+digest(deltas)
        store.put(PREFIX+"changes/"+name+".json",deltas,False)
    state={k:v for k,v in state.items() if now-dated(v["fixture"]["kickoff"])<timedelta(days=420)}
    head=store.get(PREFIX+"current.json") or {}
    slot="b" if head.get("slot")=="a" else "a"
    sha=digest(state)
    path=PREFIX+"checkpoint-"+slot+".json"
    store.put(path,state)
    # Storage can serve the replaced object for a short while after an overwrite, so the read-back
    # is repeated, also under a fresh address, before the write is called unverified.
    for wait in (0,2,5,10,20,30):
        if wait:pause(wait)
        if digest(store.get(path))==sha:break
        try:
            if digest(store.get(path+"?revision="+sha[:16]))==sha:break
        except requests.RequestException:pass
    else:raise ValueError("Private state write verification failed")
    store.put(PREFIX+"current.json",{"slot":slot,"hash":sha,"previous":{k:head[k] for k in ("slot","hash") if k in head}})


def refresh(read, store, state, now, single=False, window=None):
    last=datetime(2026,11,28,tzinfo=UTC).date() if single else now.date()
    first=last if single else last-timedelta(days=14)
    if window:first,last=window
    deadline=time.monotonic()+175
    candidates=[]
    for league in ([4] if single else LEAGUES):
        params={"league_id":league,"status":"finished","date_from":str(first),"date_to":str(last),"limit":200}
        board=read.get("/api/v2/events/",params)
        if board.get("next"):raise RuntimeError("Recent fixture list exceeds first page")
        for item in board["results"]:
            f=parse_fixture(item,league,first,last)
            if f and (not single or (f["home"]=="Torino" and f["away"]=="Lazio" and f["kickoff"][:10]=="2026-11-28" and (f["home_goals"],f["away_goals"])==(1,2))):
                candidates.append(f)
    if single and len(candidates)!=1:raise ValueError("Rehearsal identity unavailable")
    checked=0
    unavailable=0
    # First obtain the latest unseen finals; recheck later corrections after 24h.
    def order(f):
        prior=state.get(str(f["event"]),{})
        return bool(prior), -dated(f["kickoff"]).timestamp() if not prior else dated(prior["checked"]).timestamp()
    for f in sorted(candidates,key=order):
        if time.monotonic()>deadline:break
        k=str(f["event"])
        old=state.get(k)
        if window and old and old.get("record"):continue
        if not single and old and now-dated(old["checked"])<timedelta(days=1) and old["fixture"]==f:continue
        try:doc=read.get(f"/api/v2/events/{f['event']}/stats/")
        except StopIteration:break
        at=datetime.now(UTC)
        fact=parse_detail(f,doc,at)
        checked+=1
        availability="verified"
        if fact is None:
            unavailable+=1
            availability="unavailable"
            if not single and old and old["fixture"]==f and old.get("record"):
                fact=old["record"]
                availability="missing_at_recheck_retained_prior"
        if fact and old and old.get("record") and {a:b for a,b in old["record"].items() if a!="seen"}=={a:b for a,b in fact.items() if a!="seen"}:
            fact=old["record"]
        state[k]={"fixture":f,"checked":at.isoformat(),"record":fact,"availability":availability}
    if single:
        fact=state[str(candidates[0]["event"])]["record"]
        if not fact or (fact["home_xg"],fact["away_xg"],fact["home_alternative_xg"],fact["away_alternative_xg"])!=(1.10,2.43,1.07,1.83):
            raise ValueError("Fixture publication fields changed")
    return dict(eligible=len(candidates),checked=checked,missing=unavailable,requests=read.used)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["refresh","fill","read","rehearse"])
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    store=PrivateStore()
    now=datetime.now(UTC)
    state=get_state(store) if args.mode!="rehearse" else {}
    before=dict(state)
    stats={}
    if args.mode!="read":
        fill=args.mode=="fill"
        reader=Reader(store,"fill-reads",FILL_READS) if fill else Reader(store)
        try:stats=refresh(reader,store,state,now,args.mode=="rehearse",FILL if fill else None)
        except (StopIteration,RuntimeError,requests.RequestException) as e:
            if args.mode=="rehearse":raise RuntimeError("Bounded cloud rehearsal failed") from None
            # Keep all successfully acquired rows and let unchanged inputs continue.
            print("::warning::Team context coverage is partial; previous verified observations retained.")
            stats={"partial":True,"requests":reader.used,"failure_type":type(e).__name__}
        if args.mode in ("refresh","fill") and state:save_state(store,before,state,now)
    rows=[v["record"] for _,v in sorted(state.items()) if v.get("record")]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({"policy":POLICY,"records":rows},sort_keys=True,separators=(",",":")),encoding="utf8")
    print(json.dumps(dict(mode=args.mode,verified_fixtures=len(rows),**stats)))


ORIGIN_HASH = "a94fedf2430589d6ddb3b0ad065bb1c333913154eae6f71afd81be912241e646"

if __name__=="__main__":
    main()
