"""Read exact player-goal lines after the daily private player-prop edition has finished."""
from datetime import datetime, timezone
from math import isfinite
from collections import defaultdict
import re
import hashlib
import requests
from lab_public_profiles import key, LEAGUE, one, stamp
from soccer_data_feed import dt
from statshub_daily_io import RemoteError, ToolUnavailable

BOOKING_PREFIX="referee-bookings/v1"
OFFERS_PREFIX="fair-odds-lab/v1/market-captures"
DAILY_CAP=300
SPARE=20


def available(report, delivery, day):
    if not report or report.get("day")!=day or report.get("preview") is not False or report.get("providerStop"):return 0
    if (not report.get("lookupRecovery",{}).get("done") or not report.get("foulFollowup")
            or not report.get("foulsChecked") or (delivery or {}).get("state")!="sent"):return 0
    used=report.get("reads")
    return min(80,max(0,DAILY_CAP-SPARE-used)) if type(used) is int and used>=0 else 0


def player_prices(raw,club,panel,aliases):
    names=[raw.get("teamName") or ""]
    for note in raw.get("inputNotes") or []:
        m=re.fullmatch(r'teamId ".+" was read as (.+) \([^)]+\), .+\.',note)
        if m:names.append(m[1])
    if raw.get("statType")!="goals" or raw.get("requestedLine")!=0.5 or not any(key(n) in aliases for n in names):
        return {}
    book_names={k.casefold():k for k in panel["bookmakers"]}
    book_names.update({a.casefold():b for a,b in panel["aliases"].items()})
    members=defaultdict(set)
    for p in club["players"]:
        for n in (p["name"],p["slug"],*p["aliases"]):members[key(n)].add(p["slug"])
    prices={};dupes=set()
    for row in raw.get("players") or []:
        line=row.get("line")
        if row.get("requestedLineFound") is not True or not (line==0.5 or (line is None and row.get("bestLine")==0.5
            and "price is for 1 or more" in (row.get("lineNote") or ""))):continue
        matches=members[key(row.get("name") or "")]
        if len(matches)!=1:continue
        who=one(matches)
        if who in prices:dupes.add(who);continue
        offers={};conflicts=set()
        for book,price in (row.get("prices") or {}).items():
            canonical=book_names.get(book.casefold().strip())
            if not canonical or type(price) not in (int,float) or not isfinite(price) or price<=1:continue
            if canonical in offers and price!=offers[canonical]:conflicts.add(canonical)
            offers[canonical]=price
        for book in conflicts:offers.pop(book,None)
        if offers:prices[who]=offers
    for who in dupes:prices.pop(who,None)
    return prices


def get_offers(store, api, board, clubs, registry, panel, now):
    day=now.date().isoformat()
    prefix=f"{BOOKING_PREFIX}/{day}"
    report=store.get(prefix+"/report.json")
    limit=available(report,store.get(prefix+"/delivery.json"),day)
    if not limit:return [],0,0
    known={(f["league"],dt(f["kickoffUtc"]),tuple(t["name"] for t in f["teams"])) for f in board["fixtures"]}
    lookup=defaultdict(set);valid_names={}
    for r in registry:
        names={key(n) for n in r["aliases"]}
        valid_names[r["slug"]]=names
        for n in names:lookup[(r["league"],n)].add(r["slug"])
    def sides(league,names):
        options=[lookup[league,key(n)] for n in names]
        return tuple(one(v) for v in options) if all(len(v)==1 for v in options) else None
    valid={(LEAGUE[l],ko,sides(LEAGUE[l],teams)) for l,ko,teams in known if l in LEAGUE}
    result=[];used=slot=0
    for game in sorted(report.get("fixtures",[]),key=lambda x:x.get("ko","")):
        league=game.get("league");ko=dt(game["ko"])
        if league not in LEAGUE.values() or ko.date()!=now.date() or ko<=now:continue
        names=(game["home"],game["away"]);teams=sides(league,names)
        if not teams or len(set(teams))!=2 or (league,ko,teams) not in valid:continue
        captured=[]
        for team,name in zip(teams,names):
            ident=hashlib.sha256(repr((day,str(ko),league,game["id"],team)).encode()).hexdigest()
            path=f"{OFFERS_PREFIX}/{day}/{ident}"
            saved=store.get(path+".json")
            if not saved:
                if store.get(path+"-claim.json"):break
                while slot<limit:
                    index=slot;slot+=1
                    if store.put(f"{OFFERS_PREFIX}/{day}/usage-{index}.json",{"key":ident},replace=False):break
                else:break
                if not store.put(path+"-claim.json",{"at":stamp(now)},replace=False):break
                captured_at=datetime.now(timezone.utc)
                if captured_at>=ko:break
                used+=1
                try:
                    raw=api.read("getPlayerStatsWithOdds",dict(matchId=game["id"],teamId=name,statType="goals",line=0.5))
                except (RemoteError,ToolUnavailable,requests.RequestException) as exc:
                    if getattr(exc,"limited",False) or getattr(exc,"status_code",None) in (401,403,429):return result,used,limit
                    raw={}
                if datetime.now(timezone.utc)>=ko:break
                saved=dict(club=team,capturedAt=stamp(captured_at),players=player_prices(raw,clubs[team],panel,valid_names[team]))
                store.put(path+".json",saved)
            captured.append(saved)
        if captured:
            captured += [dict(club=t,capturedAt=None,players={}) for t in teams[len(captured):]]
            result.append(dict(league=next(k for k,v in LEAGUE.items() if v==league),kickoff=stamp(ko),sides=captured))
    return result,used,limit
