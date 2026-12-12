"""Settle existing open tickets and keep an actionable private queue for each market."""
import argparse
import csv
import io
import json
import os
import runpy
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests

from football_settlement_evidence import (CacheOnlyFeed, Evidence, SettlementFeed,
                                         club, same_club, keeper, lineup_scorer, require, reviewed_scorer, scorer)
from soccer_data_feed import LEAGUES, Pending, dt, opaque
from hosted_match_consumers import verify_selected

ROOT=Path.cwd()
SCRIPTS=ROOT/"scripts"
UTC=timezone.utc
MODES=("goalscorer","keeper")

def ledgers(mode):
    if mode=="keeper":
        return [(None,ROOT/"data/goalkeeper-saves/gk-saves-v1-shadow-signals.csv")]
    result=[]
    for league in LEAGUES:
        prefix="goalscorer" if league=="serie-a" else league
        for stem in (prefix+"-public",prefix+"-shadow","fair-odds-lab-"+league):
            result.append((league,ROOT/"data/goalscorer"/(stem+"-signals.csv")))
    return result

def csv_rows(path):
    with path.open(encoding="utf-8-sig",newline="") as handle:
        source=csv.DictReader(handle)
        require(source.fieldnames and len(set(source.fieldnames))==len(source.fieldnames),"invalid ledger headers")
        return source.fieldnames,list(source)

def save_csv(path, fields, rows):
    buf=io.StringIO(newline="")
    writer=csv.DictWriter(buf,fieldnames=fields,lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    tmp=path.with_suffix(".settlement.tmp")
    tmp.write_bytes(buf.getvalue().encode("utf-8"))
    tmp.replace(path)

def review_status(now,kickoff,confirmed,first,reason,match_date=None):
    # No guessed full-time timestamp. Use first *verified* finality when available.
    if confirmed and now>=dt(confirmed)+timedelta(hours=48):
        return "review"
    if kickoff and now>=kickoff+timedelta(hours=72):
        return "review"
    if not kickoff and match_date:
        try:
            day_end=dt(str(match_date)[:10]+"T23:59:59Z")
        except ValueError:
            pass
        else:
            if now>=day_end+timedelta(hours=72):
                return "review"
    if not kickoff and now>=dt(first)+timedelta(hours=48):
        return "review"
    return "retry"

def review_action(reason):
    if "offer" in reason or "terms" in reason:
        return "Check the original bookmaker offer and the named replacement or nonstarter rule."
    if "quarantined" in reason or "odds" in reason:
        return "Recover the original named selection, threshold and odds before grading."
    if "save" in reason or "keeper" in reason:
        return "Check each keeper's final saves and minutes, the team total and the original market."
    if "fixture" in reason or "kickoff" in reason or "final result" in reason:
        return "Confirm both teams, competition, revised kickoff and final match status."
    return "Check the final teamsheet and match report for the exact player and market."

def money(value, floor):
    try:
        v=Decimal(str(value))
        require(v.is_finite() and v>floor,"recorded odds or stake needs review")
        return v
    except InvalidOperation as e:
        raise Pending("recorded odds or stake needs review") from e

def case_id(mode,league,row):
    if mode=="keeper":
        require(row.get("signal_id"),"keeper ledger missing signal identity")
        return opaque(mode,row["signal_id"])
    return opaque(mode,league,row["date"],row["kickoff"],row["home_team"],row["away_team"],
                  row["team"],row["player"],row["best_bookmaker"],row["best_bookmaker_odds"],
                  row.get("compared_at"))

def pending(mode,r):
    if mode=="keeper":
        return r["status"].lower()=="pending"
    return r["settled"].lower() not in {"1","yes","true","settled"}

def grade(mode,row,league,fixture,details,old,now,feed=None):
    by_id,events=details
    sides=[s for s in ("home","away") if same_club(row["team"],fixture[s+"_team"]["name"])]
    require(len(sides)==1,"selected team needs identification")
    side=sides[0]
    tid=fixture[side+"_team"]["id"]
    roster=[p for p in by_id.values() if p["team_id"]==tid]
    if mode=="keeper":
        require(side==row["venue"] and row["side"] in {"over","under"},"keeper market side unverified")
        actual=keeper(row,roster,events,tid)
        if feed is not None:
            verify_selected(feed,league,fixture,mode,row,actual)
        apply_keeper(row,actual,old,now)
        return
    names=scorer_names(row,old)
    result=scorer(row,roster,names)
    if feed is not None:
        verify_selected(feed,league,fixture,mode,row,result,names)
    apply_scorer(row,result,old,now)

def scorer_names(row,old):
    return [row["player"],row.get("market_player_name"),old["_canonical_player_name"](row,old["aliases"])]

def apply_keeper(row,actual,old,now):
    require(row["side"] in {"over","under"},"keeper market side unverified")
    money(row["line"],-1); money(row["odds_decimal"],1); money(row["stake_units"],0)
    if actual is None:
        old["void_named_nonstarter"](row,now)
        row["settlement_source"]="verified_final_lineup"
    else:
        old["settle_row"](row,actual,old["latest_close"](old["odds"],row),now,"verified_final_match_stats")

def apply_scorer(row,result,old,now):
    odds=money(row["best_bookmaker_odds"],1)
    rawstake=row.get("evaluation_stake_units") or row.get("recommended_stake_units")
    # Match the historical goalscorer paper convention for a blank or zero recommended stake.
    stake=money(rawstake,0) if rawstake and Decimal(rawstake)!=0 else Decimal(1)
    outcome,goals,note=result
    pnl={"won":stake*(odds-1),"lost":-stake,"void":Decimal(0)}[outcome]
    row.update(settled="1",bet_outcome=outcome,settlement_note=note,settled_at=now,
               goals_scored=str(goals),pnl_units=format(pnl,".4f"))
    for key,val in (("super_sub_checked","1" if note=="no_replacement_scored" else "0"),
                    ("super_sub_replacement",""),("super_sub_replacement_goals","0"),
                    ("super_sub_replacement_chain","")):
        if key in row:row[key]=val
    for name,val in (("named_player_goals",str(goals)),("named_player_outcome",outcome),
                     ("super_sub_settlement_policy",old["SUPER_SUB_POLICY"] if row["best_bookmaker"].casefold()=="bet365" else "named_player_only")):
        if name in row:row[name]=val

def approved_keeper(row, league, start, now, results, lookup):
    side = row.get("venue")
    require(side in {"home", "away"} and same_club(row["team"], row[side + "_team"]),
            "selected keeper team needs identification")
    pick = dict(row, league=league, match_date=start.date().isoformat(), kickoff_utc=start.isoformat())
    result = lookup(pick, results, now) or {}
    allowed = {"private-feed", "pitchapi"}
    if row.get("contract_scope") == "team_goalkeeper_" + side:
        require(club(row["bookmaker"]) in {"grosvenor","paddypower"}, "verify team keeper contract")
        value = result.get(side + "_saves")
        source = result.get("count_sources", {}).get("saves")
        require(source in allowed and type(value) is int and value >= 0,
                result.get("pending_counts", {}).get("saves", "approved team saves missing"))
        return value, source
    require(row.get("contract_scope") == "named_player" and club(row["bookmaker"]) == "bet365",
            "verify named keeper terms")
    keeper = result.get("keepers", {}).get(side) or {}
    source = keeper.get("source")
    require(source in allowed, result.get("keeper_pending", {}).get(side, "approved keeper evidence missing"))
    require(bool(keeper.get("name")), "approved starting goalkeeper missing")
    if club(row["goalkeeper"]) != club(keeper["name"]):
        raise Pending("approved starting goalkeeper does not match the locked name")
    value = keeper.get("saves")
    require(type(value) is int and value >= 0, "approved keeper saves missing")
    return value, source


def inspect(mode,feed,old,previous,now):
    evidence=Evidence(feed)
    keeper_results, keeper_lookup = {}, lambda *_: None
    if mode == "keeper":
        sys.path.insert(0, str(SCRIPTS))
        try:
            from football_count_results import count_result_index, exact_result
        except ImportError:
            pass
        else:
            keeper_results, keeper_lookup = count_result_index(ROOT, now), exact_result
    files={}
    changed=set()
    cases={}
    todo=[]
    deferred=0
    reviewed=0
    for league,path in ledgers(mode):
        fields,rows=csv_rows(path)
        files[path]=(fields,rows)
        if mode=="keeper":
            check=[r for r in rows if pending(mode,r) and r["contract_scope"]=="named_player" and not old["recorded_quote_issue"](r)]
            reviewed=old["apply_reviewed_voids"](check,ROOT,goalkeeper=True,now=now)
            for r in check:
                if r["status"]=="void":
                    r["settlement_source"]="reviewed_nonplayed_fixture"
            if reviewed:changed.add(path)
        for row in rows:
            if not pending(mode,row):continue
            lg=league or row["league"]
            raw=row.get("kickoff_at") or row.get("kickoff")
            try:
                start=dt(raw or "")
            except (ValueError,TypeError):
                start=None
            if start and now<start+timedelta(hours=2):
                deferred+=1
                continue
            cid=case_id(mode,lg,row)
            prior=previous.get(cid,{})
            todo.append((cid,prior,path,row,lg,start))
    # New fixtures first, then backfill previously untried fixtures before revisiting old holds.
    def order(item):
        _,prior,_,_,_,start=item
        recent=start and now-start<timedelta(days=8)
        return (0 if recent else 1,prior.get("last_attempt") or "",-(start.timestamp() if start else 0))
    reads={}
    alternates={}
    count=reviewed
    stamp=now.isoformat(timespec="seconds")
    for cid,prior,path,row,league,start in sorted(todo,key=order):
        first=prior.get("first_seen") or stamp
        final=prior.get("final_verified_at")
        try:
            require(start is not None,"kickoff timezone or fixture date missing")
            if mode=="keeper":
                require(not old["recorded_quote_issue"](row),"original odds or saves line quarantined")
                actual, source = approved_keeper(row, league, start, now, keeper_results, keeper_lookup)
                candidate = dict(row)
                apply_keeper(candidate, actual, old, stamp)
                candidate["settlement_source"] = source + " | verified completed fixture"
                changed.add(path)
                row.update(candidate)
                count += 1
                continue
            elif old.get("reviewed"):
                try:
                    result=reviewed_scorer(row,league,start,old["reviewed"],scorer_names(row,old))
                except Pending:
                    pass
                else:
                    candidate=dict(row)
                    verify_selected(feed,league,None,mode,row,result,scorer_names(row,old),start)
                    apply_scorer(candidate,result,old,stamp)
                    row.update(candidate)
                    changed.add(path)
                    count+=1
                    continue
            f=evidence.fixture(league,start,row["home_team"],row["away_team"])
            if not final:
                final=stamp
            candidate=dict(row)
            try:
                if f["id"] not in reads:
                    reads[f["id"]]=evidence.details(f)
                grade(mode,candidate,league,f,reads[f["id"]],old,stamp,feed)
            except Pending as exc:
                if mode!="goalscorer" or not any(w in str(exc).lower() for w in ("unavailable","allowance","reserved","incomplete","missing data")):
                    raise
                mid=f["id"]
                if mid not in alternates:
                    try:
                        alternates[mid]=(feed.read("matches/"+mid+"/shotmap")["body"],
                                         feed.read("matches/"+mid+"/lineups")["body"]["data"])
                    except Pending:
                        alternates[mid]=None
                if alternates[mid] is None: raise
                result=lineup_scorer(f,row,scorer_names(row,old),*alternates[mid])
                verify_selected(feed,league,f,mode,row,result,scorer_names(row,old))
                apply_scorer(candidate,result,old,stamp)
        except (ValueError,KeyError,TypeError,InvalidOperation,Pending,requests.RequestException) as exc:
            if isinstance(exc,Pending):
                reason=str(exc)
                if "HTTP" in reason:reason="data service temporarily unavailable"
            else:
                reason="data service unavailable" if isinstance(exc,requests.RequestException) else "match evidence or ledger fields incomplete"
            limited=any(s in reason.lower() for s in ("allowance","reserved","rollover"))
            last_block=reason
            if limited and prior.get("last_attempt") and prior.get("reason"):
                reason=prior["reason"]
            match_day=row.get("match_date") or row.get("date")
            status=review_status(now,start,final,first,reason,match_day)
            entry=dict(first_seen=first,final_verified_at=final,stage=status,reason=reason,action=review_action(reason),
                       last_check_result=last_block,priority="escalated" if status=="review" and
                       now-(start or dt(first))>=timedelta(days=7) else "normal",
                       last_attempt=prior.get("last_attempt") if limited else stamp,
                       kickoff=start.isoformat() if start else None,date=row.get("match_date") or row.get("date"),
                       match=row["home_team"]+" v "+row["away_team"],selection=row.get("player") or row.get("goalkeeper"),
                       bookmaker=row.get("bookmaker") or row.get("best_bookmaker"),line=row.get("line",""),
                       odds=row.get("odds_decimal") or row.get("best_bookmaker_odds"),ledgers=[])
            if cid not in cases:
                cases[cid]=entry
            if path.name not in cases[cid]["ledgers"]:
                cases[cid]["ledgers"].append(path.name)
        else:
            changed.add(path)
            row.update(candidate)
            count+=1
    return files,changed,cases,count,deferred

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=MODES)
    parser.add_argument("--preview",action="store_true")
    parser.add_argument("--publish-review",action="store_true")
    args=parser.parse_args()
    mode=args.mode
    stage=Path(os.environ.get("RUNNER_TEMP","."))/("football-settlement-"+mode+".json")
    dest="settlement-review/"+mode+".json"
    if args.publish_review:
        from soccer_data_feed import PrivateStore
        report=json.loads(stage.read_bytes())
        require(report["market"]==mode,"mismatched settlement report")
        PrivateStore().put(dest,report)
        return
    sys.path.insert(0,str(SCRIPTS))
    runtime="goalkeeper-saves-settle.py" if mode=="keeper" else "goalscorer-settle.py"
    old=runpy.run_path(str(SCRIPTS/runtime))
    if mode=="keeper":
        old["odds"]=csv_rows(old["DEFAULT_ODDS"])[1]
    else:
        old["aliases"]=old["_load_aliases"](old["DEFAULT_ALIAS_PATH"])
    feed=CacheOnlyFeed() if args.preview else SettlementFeed()
    if mode=="goalscorer":
        old["reviewed"]=(feed.store.get("settlement-review/verified-scorer-facts-v1.json") or {}).get("records",[])
    previous=(feed.store.get(dest) or {}).get("cases",{})
    now=feed.clock()
    files,changed,cases,count,deferred=inspect(mode,feed,old,previous,now)
    reviews=sum(x["stage"]=="review" for x in cases.values())
    report=dict(as_of=now.isoformat(),market=mode,settled_entries=count,needs_review=reviews,
                future_entries=deferred,open_cases=len(cases),cases=cases)
    print(f"{mode}: settled {count} entries; {reviews} need review; {len(cases)} distinct open cases; {feed.used} new reads.")
    if summary:=os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary,"a",encoding="utf8") as fh:
            fh.write(f"### {mode.title()} settlements\n\n{count} ledger entries settled. {reviews} cases need manual review. "
                     f"{len(cases)} cases awaiting evidence.\n\n")
            for reason,n in Counter(x["reason"] for x in cases.values() if x["stage"]=="review").most_common():
                fh.write(f"- {n} — {reason}\n")
            if reviews:
                fh.write("\nEach case stays in the private review queue until its ledger entry closes. "
                         "Cases over seven days old are escalated.\n")
    if args.preview:
        return
    if reviews:
        print(f"::warning::{reviews} overdue {mode} cases. Inspect the private settlement review queue.")
    for path in sorted(changed):
        save_csv(path,*files[path])
        if mode=="goalscorer":
            old["write_summary"](path.with_name(path.name.replace("-signals.csv","-performance.txt")),path)
    if mode=="keeper":
        old["write_report"](old["DEFAULT_REPORT"],dict(generated_at=now.isoformat(),status="PARTIAL" if cases else "SETTLED" if count else "NOTHING_DUE",
                            settled=count,pending_total=sum(len(c["ledgers"]) for c in cases.values())+deferred,
                            pending_due=len(cases),deferred_not_due=deferred,needs_review=reviews,requests_used=feed.used,
                            reason_counts=dict(Counter(x["reason"] for x in cases.values()))))
    stage.write_text(json.dumps(report,ensure_ascii=False),encoding="utf8")

if __name__=="__main__":
    main()
