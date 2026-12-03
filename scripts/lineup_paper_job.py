"""Private, prospective football comparison. Reads cached data without upstream or delivery access."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from hosted_match_consumers import BAD, COMPETITIONS, Reader, SIDES, clubs
from hosted_match_store import PREFIX, current_path, load_payload, packed
from soccer_data_feed import PrivateStore, dt, norm
from lineup_paper_model import blended, composition, prob, ranking, report, sot_mean

ROOT = "lineup-counts-paper-v1/"
FAMILIES = ("lineups","incidents","stats","player-stats")
SOT_CONFIG = Path(__file__).with_name("lineup_paper_sot.json")
GK_PARAMS = "data/goalkeeper-saves/gk-saves-v1-params.json"
V4_PARAMS = "data/team-shots/team-shots-v4-params.json"
SHOTS = "data/football-form/football-counts-vnext-candidates.csv"
SAVES = "data/goalkeeper-saves/gk-saves-v1-candidates.csv"
FORM = "data/football-form/team-match-base.csv"
SOT_BOARD = "data/goalkeeper-saves/grosvenor-direct-latest.json.gz"


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def csv_rows(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def final_facts(reader, doc):
    f=doc["fixture"]
    reader.final(doc)
    squads=reader.lineups(doc)
    stats=reader.payload(doc,"stats")["stats"]
    people=reader.payload(doc,"player-stats")["player_stats"]
    ids={p["player_id"]:p for p in people}
    if len(ids)!=len(people) or any(p["event_id"]!=f["id"] or p["team_id"] not in
            (f["home_team_id"], f["away_team_id"]) for p in people):
        raise ValueError("player box score identity mismatch")
    try:
        shots,_=reader.shots(doc)
    except BAD:
        shots=None
    out={}
    for side in SIDES:
        team=f[side+"_team_id"]
        all_players=[p for p in people if p["team_id"]==team]
        raw=squads[side]["players"]
        starter_rows=[dict(id=p["id"],position=p["position"]) for p in raw]
        record=dict(team=team,starters=starter_rows)
        for name,field in (("shots","total_shots"),("sot","shots_on_target")):
            total=stats[side].get(field)
            played=[p for p in all_players if type(p.get("minutes_played")) is int and p["minutes_played"]>0]
            ok=(type(total) is int and total>=0 and len(played)>=11 and
                all(type(p.get(field)) is int and p[field]>=0 for p in played) and
                sum(p[field] for p in played)==total and
                all(p["id"] in ids and ids[p["id"]]["team_id"]==team for p in raw))
            record[name]=total if ok else None
            for p in starter_rows:
                p[name]=ids.get(p["id"],{}).get(field) if ok else None
        keeper=next(p for p in raw if p["position"]=="G")
        k=ids.get(keeper["id"],{})
        total=stats[side].get("goalkeeper_saves")
        opposition=sum(s["type"]=="save" and s["home"]==(side=="away") for s in shots) if shots is not None else None
        active_gks=[p["id"] for p in raw+(squads[side].get("substitutes") or [])
                    if p.get("position")=="G" and (ids.get(p["id"],{}).get("minutes_played") or 0)>0]
        record["unused_keepers"]=[p["name"] for p in squads[side].get("substitutes",[])
                    if p.get("position")=="G" and ids.get(p["id"],{}).get("minutes_played")==0]
        record.update(keeper=keeper["name"],keeper_id=keeper["id"],saves=total if type(total) is int
                   and total==k.get("saves")==opposition and active_gks==[keeper["id"]]
                   and k.get("minutes_played")==90 else None)
        out[side]=record
    return dict(fixture=f, sides=out,
                sources={k:doc["resources"][k]["path"] for k in FAMILIES},
                seen=max(doc["resources"][k]["first_seen"] for k in FAMILIES))


def sot_offers(payload):
    """Require both OPEN sides on an explicit team line in the same pre-match snapshot."""
    leagues={"Premier League":"epl","La Liga":"la-liga","Serie A":"serie-a","Ligue 1":"ligue-1"}
    for native,packet in payload.items():
        data=packet.get("data") or {}
        events=[e for e in data.get("events",[]) if str(e.get("id"))==str(native)]
        if len(events)!=1:
            continue
        event=events[0]
        league=leagues.get(event.get("group"))
        if not league or event.get("state") not in ("NOT_STARTED", "NOT_STARTED_YET"):
            continue
        home,away=event.get("homeName"),event.get("awayName")
        captured,kick=dt(packet["captured_at"]),dt(event["start"])
        if not home or not away or captured>=kick:
            continue
        pairs=defaultdict(lambda:defaultdict(set))
        for offer in data.get("betOffers",[]):
            c=offer.get("criterion") or {}
            match=re.fullmatch(r"Total Shots on Target by (.+?) \(Settled using Opta data\)",c.get("englishLabel",""),re.I)
            if (not match or c.get("lifetime")!="FULL_TIME" or str(offer.get("eventId"))!=str(native)
                    or offer.get("suspended") or "OFFERED_PREMATCH" not in offer.get("tags",[])
                    or offer.get("betOfferType",{}).get("englishName")!="Over/Under"):
                continue
            teams=[t for t in (home,away) if clubs(t)==clubs(match.group(1))]
            if len(teams)!=1:
                continue
            for o in offer.get("outcomes",[]):
                side={"OT_OVER":"over","OT_UNDER":"under"}.get(o.get("type"))
                if (not side or o.get("englishLabel","").lower()!=side or o.get("status")!="OPEN"
                        or o.get("betOfferId")!=offer.get("id") or type(o.get("odds")) is not int
                        or o["odds"]<=1000 or type(o.get("line")) is not int or o["line"]%1000!=500):
                    continue
                pairs[teams[0],o["line"]/1000][side].add(o["odds"]/1000)
        for (team,line),sides in pairs.items():
            if set(sides)!={"over","under"} or any(len(s)!=1 for s in sides.values()):
                continue
            for side,val in sides.items():
                yield dict(league=league,home_team=home,away_team=away,team=team,kickoff_at=event["start"],
                           captured_at=packet["captured_at"],bookmaker="Grosvenor",odds_decimal=next(iter(val)),
                           side=side,line=line,market_event=native)


def offers(data):
    results=defaultdict(list)
    board=data/SOT_BOARD
    sot=sot_offers(json.loads(gzip.decompress(board.read_bytes()))) if board.exists() else ()
    for market,rows in (("shots",csv_rows(data/SHOTS)),("saves",csv_rows(data/SAVES)),("sot",sot)):
        for r in rows:
            if market=="shots" and r["model"]!="team_shots_v4":
                continue
            try:
                ident=(r["league"],clubs(r["home_team"]),clubs(r["away_team"]),dt(r.get("kickoff_utc") or r["kickoff_at"]))
                results[ident].append((market,r))
            except (ValueError,KeyError):
                continue
    return results


def build_row(market,r,f,venue,stage,x,now,alpha,w,sot_mu=None,lineup_seen=None):
    at=now.isoformat()
    side=r.get("side","over")
    line=float(r["line"])
    odds=float(r.get("odds_decimal") or r.get("book_odds") or 0)
    book=r.get("bookmaker") or ""
    who="team"
    scope="team"
    blockers=set()
    if side not in ("over","under") or line%1!=.5:
        raise ValueError("Unsupported line")
    if market=="sot":
        mu=sot_mu
        price=dt(r["captured_at"]) if odds else None
        control=now
        alpha=0
    elif market=="shots":
        mu=float(r["model_mean"])
        alpha=float(r["distribution_parameter"])
        price=dt(r["price_captured_at_utc"])
        control=dt(r["published_at_utc"])
        blockers=set(filter(None,r["blocked_reason"].split(";")))-{"edge_below_3pct","early_market_gap_cap"}
        if int(r["matchday"])<=3:
            blockers.add("early_season")
    else:
        mu=float(r["model_mean"])
        price=dt(r["captured_at"])
        control=dt(r["generated_at"])
        scope=r["contract_scope"]
        if scope=="named_player":
            if book.casefold()!="bet365":
                raise ValueError("unknown named-keeper contract")
            v=json.loads(r.get("quote_verification") or "{}")
            if (v.get("version")!="keeper_display_cell_v1" or v.get("event_id")!=r["event_id"] or
                v.get("venue")!=venue or dt(v["kickoff"])!=dt(f["event_date"]) or
                norm(v.get("player"))!=norm(r["goalkeeper"]) or v.get("milestone")!=f"{int(line+.5)}+" or
                side!="over" or abs(1+float(Fraction(v["fraction"]))-odds)>.000051 or
                clubs(v.get("home"))!=clubs(f["home_team"]) or clubs(v.get("away"))!=clubs(f["away_team"])):
                raise ValueError("Unverified keeper line")
            who=r["goalkeeper"]
            if dt(v["observed_at"])>now or abs((dt(v["observed_at"])-price).total_seconds())>600:
                blockers.add("display_age")
        elif not (scope=="team_goalkeeper_"+venue and book=="Grosvenor" and
                  r["goalkeeper"]==venue.title()+" goalkeeper" and r["three_way_source"].startswith("offer=")):
            raise ValueError("Unverified keeper scope")
        blockers.update(filter(None,r["blockers"].split("|")))
    if control>now or (now-control).total_seconds()>86400 or price and price>now:
        raise ValueError("Expired control or future timestamp")
    base_raw=prob(mu,line,alpha)
    adjusted=mu*x["factor"]
    cand_raw=prob(adjusted,line,alpha)
    base,candidate=base_raw,cand_raw
    if market=="shots":
        market_side=float(r["market_fair_probability"])
        market_over=market_side if side=="over" else 1-market_side
        base,candidate=blended(base_raw,market_over,w),blended(cand_raw,market_over,w)
        if abs((base_raw if side=="over" else 1-base_raw)-float(r["raw_model_probability"]))>5e-5:
            raise ValueError("Raw shots control parity")
    if market!="sot":
        stored=float(r.get("model_implied_prob") or r["model_probability"])
        if abs((base if side=="over" else 1-base)-stored)>5e-5:
            raise ValueError("Published probability parity")
        base=stored if side=="over" else 1-stored
    fresh=bool(book and odds>1 and price and 0 <= (now-price).total_seconds() <= 600 and
               abs((control-price).total_seconds())<=600)
    if market=="shots":
        reference=dt(r["probability_reference_captured_at_utc"])
        fresh=fresh and 0 <= (now-reference).total_seconds() <= 600
    if price and lineup_seen and price < lineup_seen:
        fresh=False
    def bet(p,raw):
        selection=p if side=="over" else 1-p
        if market=="saves" and not 1.7<=odds<=3.0:
            return False
        if market=="shots" and 4<=int(r["matchday"])<=6 and abs(raw-market_over)>.12:
            return False
        return bool(fresh and not blockers and selection*odds-1 >= (.03 if market=="shots" else .05))
    if fresh and market!="sot":
        expected=r["signal_status"]=="eligible" if market=="shots" else r["candidate_status"]=="eligible_shadow"
        if bet(base,base_raw)!=expected:
            raise ValueError("original selection policy disagreement")
    contract=digest([f["id"],f["event_date"],venue,market,scope,who,line,side,book])
    return dict(id=f["id"],kick=f["event_date"],match=f["home_team"]+" v "+f["away_team"],market=market,
             league=f["league_id"],venue=venue,stage=stage,scope=scope,who=who,line=line,side=side,
             at=at,control_at=control.isoformat(),price_at=price.isoformat() if price else None,
             odds=odds or None,book=book,fresh=fresh,blockers=sorted(blockers),base=base,candidate=candidate,
             base_mean=mu,candidate_mean=adjusted,composition=x,base_bet=bet(base,base_raw),candidate_bet=bet(candidate,cand_raw),
             contract=contract,key=digest([contract,stage,"fresh" if fresh else "calibration"]))


def period_reports(scored, now):
    uk=ZoneInfo("Europe/London")
    today=now.astimezone(uk).date()
    this_month=today.replace(day=1)
    previous_month=(this_month-timedelta(days=1)).replace(day=1)
    ranges={"last_week":(today-timedelta(days=7),today),"previous_month":(previous_month,this_month)}
    dated=[(dt(row["kick"]).astimezone(uk).date(),row) for row in scored]
    return {name:dict(start=start.isoformat(),end_exclusive=end.isoformat(),
                      metrics=report([row for day,row in dated if start<=day<end],stages=("first",)))
            for name,(start,end) in ranges.items()}


def run(store, data, revision):
    now=datetime.now(timezone.utc)
    queue=store.get(PREFIX+"queue.json") or {}
    cache=store.get(ROOT+"history.json") or {}
    ledger=store.get(ROOT+"ledger.json") or {}
    counts=Counter()
    exclusions=[]
    new_rows={}
    reader=Reader(store,lambda:datetime.now(timezone.utc),PREFIX,load_payload)
    forms=csv_rows(data/FORM)
    for r in forms:
        r["club"]=clubs(r["team"])
    original=offers(data)
    alpha=json.loads((data/GK_PARAMS).read_bytes())["alpha"]
    w=json.loads((data/V4_PARAMS).read_bytes())["market"]["model_weight"]
    cfg=json.loads(SOT_CONFIG.read_bytes())
    code=digest([hashlib.sha256(p.read_bytes()).hexdigest() for p in
        (Path(__file__),Path(__file__).with_name("lineup_paper_model.py"),SOT_CONFIG)])
    for key,item in queue.items():
        f=item["fixture"]
        if f["league_id"] not in COMPETITIONS or f["status"]!="finished" or item.get("missing_from_calendar"):
            continue
        stamp=digest([f,item["checks"]])
        if cache.get(key,{}).get("stamp")==stamp:
            continue
        try:
            doc=reader.document(current_path(f["id"]))
            if not doc or doc["fixture"]!=f or any(doc["resources"].get(k,{}).get("phase")!="final" for k in FAMILIES):
                raise ValueError("incomplete final")
            value=final_facts(reader,doc)
        except BAD:
            if reader.read_error:
                raise
            cache.pop(key,None)
            counts["final_unverified"]+=1
            continue
        cache[key]=dict(value,stamp=stamp)
    store.put(ROOT+"history.json",cache)
    for key,item in queue.items():
        f=item["fixture"]
        lg=COMPETITIONS.get(f["league_id"])
        if not lg or item.get("missing_from_calendar") or f.get("replaced_by") or f["status"] not in ("scheduled","notstarted","not_started","upcoming"):
            continue
        kick=dt(f["event_date"])
        if not now<kick<=now+timedelta(hours=48):
            continue
        counts["upcoming_fixtures"]+=1
        try:
            doc=reader.document(current_path(f["id"]))
            if not doc or doc["fixture"]!=f:
                raise ValueError("fixture mismatch")
            ref=doc["resources"]["lineups"]
            stage=ref["status"]
            if stage not in ("predicted","confirmed") or ref["phase"]!="prematch" or dt(ref["first_seen"])>now:
                raise ValueError("teamsheet unavailable at cutoff")
            if (now-dt(ref["last_checked"])).total_seconds()>(3600 if stage=="confirmed" else 21600):
                raise ValueError("teamsheet stale")
            squads=reader.lineups(doc, now, stage)
        except BAD:
            if reader.read_error:
                raise
            counts["no_verified_prematch_xi"]+=1
            exclusions.append(dict(fixture=f["id"],reason="no_verified_prematch_xi"))
            continue
        decision=datetime.now(timezone.utc)
        if decision >= kick:
            continue
        ident=(lg,clubs(f["home_team"]),clubs(f["away_team"]),kick)
        priced=original.get(ident,[])
        for venue in SIDES:
            histories=sorted((c for c in cache.values() if c["fixture"]["league_id"]==f["league_id"] and
                 c["fixture"]["season_id"]==f["season_id"] and dt(c["fixture"]["event_date"])<now and dt(c["seen"])<=now),
                 key=lambda c:c["fixture"]["event_date"],reverse=True)
            for market in ("shots","sot","saves"):
                attacking=("away" if venue=="home" else "home") if market=="saves" else venue
                team=f[attacking+"_team_id"]
                history=[s for c in histories for s in c["sides"].values() if s["team"]==team]
                feature=composition(history,squads[attacking]["players"],"shots" if market=="shots" else "sot",stage)
                if feature is None:
                    counts[market+"_insufficient_player_history"]+=1
                    exclusions.append(dict(fixture=f["id"],venue=venue,market=market,reason="insufficient_player_history"))
                    continue
                opp_mu=None
                rows=[r for m,r in priced if m==market and clubs(r["team"])==ident[1 if venue=="home" else 2]]
                if market=="sot":
                    opp_mu=sot_mean(cfg,forms,ident[1],ident[2],venue,lg,now.date().isoformat())
                    if opp_mu is None:
                        counts["sot_control_unavailable"]+=1
                        exclusions.append(dict(fixture=f["id"],venue=venue,market=market,reason="control_unavailable"))
                        continue
                    rows=rows+[{"line":line} for line in (3.5,4.5,5.5)]
                if not rows:
                    counts[market+"_no_current_control_or_odds"]+=1
                    exclusions.append(dict(fixture=f["id"],venue=venue,market=market,reason="no_current_control_or_odds"))
                for r in rows:
                    try:
                        row=build_row(market,r,f,venue,stage,feature,decision,alpha,w,opp_mu,
                                      lineup_seen=dt(ref["first_seen"]))
                    except (ValueError,TypeError,KeyError,ZeroDivisionError) as exc:
                        counts[market+"_invalid_contract_or_control"]+=1
                        exclusions.append(dict(fixture=f["id"],venue=venue,market=market,reason=str(exc)[:100]))
                        continue
                    if row["key"] in ledger:
                        continue
                    row.update(data_revision=revision,code=code,lineup_ref=ref["revision"],
                        lineup_first_seen=ref["first_seen"],lineup_last_checked=ref["last_checked"],
                        input_fixtures=[dict(id=c["fixture"]["id"],seen=c["seen"],refs=c["sources"]) for c in histories
                          if any(s["team"]==team and s.get("shots" if market=="shots" else "sot") is not None for s in c["sides"].values())][:8])
                    ledger[row["key"]]=row
                    new_rows[row["key"]]=row
                    counts[market+"_new"]+=1
    # Commit forecasts before reading target results. Keep the original prediction hash across reruns.
    if new_rows:
        store.put(ROOT+"forecasts/"+digest(new_rows)+".json",new_rows,replace=False)
        store.put(ROOT+"ledger.json",ledger)
    scored=[]
    for forecast in ledger.values():
        row=dict(forecast)
        c=cache.get(str(row["id"]))
        if c and c["fixture"]["event_date"]==row["kick"] and dt(row["at"])<dt(row["kick"]):
            side=c["sides"][row["venue"]]
            actual=side.get(row["market"])
            if row["scope"]=="named_player" and norm(side["keeper"])!=norm(row["who"]):
                actual=None
                unused=[p for p in side.get("unused_keepers",[]) if norm(p)==norm(row["who"])]
                if len(unused)==1 and side.get("saves") is not None:
                    row.update(void=True,reason="verified_unused_named_keeper",settled_at=c["seen"])
            if row["market"] in ("shots","sot"):
                f=c["fixture"]
                peers=[r for r in forms if r["league"]==COMPETITIONS.get(f["league_id"])
                     and r["date"]==row["kick"][:10] and r["venue"]==row["venue"]
                     and clubs(r["home_team"])==clubs(f["home_team"]) and clubs(r["away_team"])==clubs(f["away_team"])]
                if len(peers)!=1 or str(actual)!=peers[0][row["market"]+"_for"].split(".")[0]:
                    actual=None
            if actual is not None:
                row.update(actual=actual,settled_at=c["seen"])
        scored.append(row)
    result=dict(at=now.isoformat(),code=code,data_revision=revision,checks=dict(counts),
                history=len(cache),forecasts=len(ledger),metrics=report(scored),ledger_sha=digest(ledger),
                exclusions=exclusions,periods=period_reports(scored,now))
    store.put(ROOT+"runs/"+now.strftime("%Y-%m-%d/%H%M%S%f")+".json",result,replace=False)
    store.put(ROOT+"current.json",result)
    print(json.dumps({k:v for k,v in result.items() if k not in ("metrics","periods","exclusions")}))
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--data",type=Path,required=True)
    parser.add_argument("--revision",required=True)
    args=parser.parse_args()
    run(PrivateStore(),args.data,args.revision)
