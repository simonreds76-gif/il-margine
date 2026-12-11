"""Append verified StatsHub price and Theo observations to the PC research dataset."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from fable_dataset import collect_match, observation, resource, setup, sheet_id_evidence
from fable_forward_inputs import LEAGUES, document, files, prop_observations, value_observations
from fable_fouls import nonnegative
from football_identity_names import ClubNames
from football_identity_review import disputed_keys
from football_prop_names import apply_names, exact, source_key, utc
from football_prop_projection import restore_sheet_ids, squad_observations
from football_shots_extract import verified_roster

MARKET_FIELDS = ("shots","shots_on_target","fouls_committed","fouls_won","tackles")
COMPETITIONS = {"Premier League":"epl", "Serie A":"serie-a", "La Liga":"la-liga",
                "Bundesliga":"bundesliga", "Ligue 1":"ligue-1", "Champions League":"champions-league"}
COLUMNS = ("key","date","fixture","kind","book","market","side","line","price","captured_at",
           "player_identity_id","native_player","native_club","outcome_value","offset_minutes")
DATASET_FIELDS = (*COLUMNS, "kickoff","capture_label","capture_kind","capture_status","scheduled_offset_minutes",
                  "source_event","source_player","name","scope","home_text","away_text","club_text",
                  "started","position",*MARKET_FIELDS,"minutes","identity_status","identity_rule",
                  "source_book","theo_model","theo_horizon","theo_selected","bet365_t50_captured_at","theo_t50_captured_at",
                  "theo_t50_fair_odds","theo_t50_model","theo_t50_horizon","t50_status",
                  "theo_descriptive_at","theo_descriptive_fair_odds","theo_descriptive_model","theo_descriptive_horizon",
                  "starts_history")
DEFAULT_ROOT = Path("D:/IlMargine")


def now_utc():
    return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()


def obs_key(r):
    key=[r.get(k) for k in ("source_event","source_player","name","club_text","kickoff","captured_at",
        "kind","book","market","line","side","theo_model","theo_horizon")]
    if r["kind"]=="theo":
        key.append(r["theo_schema"])
    return digest(key)


def choose_observations(rows):
    staged, conflicts, late = {}, set(), set()
    for row in rows:
        key = obs_key(row)
        if row["offset_minutes"] >= 0:
            late.add(key)
        elif key in staged and staged[key]["decimal_odds"]!=row["decimal_odds"]:
            conflicts.add(key)
        elif key not in staged or row["capture_kind"] in ("fixture","value-fixture"):
            staged[key] = dict(row,key=key)
    return [r for k,r in staged.items() if k not in conflicts], conflicts, late


def supports_primary(status, rule):
    return status == "confirmed" or (status == "probable" and rule == "verified-sheet")


def reconcile_tackles(event, teams, players, totals):
    if len({r.get("player_id") for r in players}) != len(players) or any(
        r.get("event_id")!=event or r.get("team_id") not in teams or not nonnegative(r.get("total_tackle"))
        for r in players
    ):
        return "unavailable"
    references = [totals.get(side,{}).get("total_tackles") for side in ("home","away")]
    if not all(nonnegative(n) for n in references) or not all(any(r["team_id"]==t for r in players) for t in teams):
        return "unavailable"
    sums = [sum(r["total_tackle"] for r in players if r["team_id"]==t) for t in teams]
    return "agree" if sums==references else "differ"


def append(db, rows):
    db.execute("pragma busy_timeout=15000")
    db.executescript("""
    create table if not exists observations (
      key text primary key,date text not null,fixture text not null,kind text not null,book text not null,
      market text not null,side text not null,line real not null,price real not null,captured_at text not null,
      player_identity_id text not null,native_player integer not null,native_club integer not null,
      outcome_value integer not null,offset_minutes real not null,payload text not null);
    create index if not exists observation_day on observations(date,fixture,player_identity_id,market,line,side);
    create view if not exists research_observations as select * from observations
      where kind='price' or (kind='theo' and json_extract(payload,'$.theo_schema')=2);
    create trigger if not exists retain_forward_updates before update on observations
      begin select raise(abort, 'Forward records are append-only'); end;
    create trigger if not exists retain_forward_deletes before delete on observations
      begin select raise(abort, 'Forward records are append-only'); end;
    """)
    added, conflict = 0, 0
    db.execute("begin immediate")
    try:
        for row in rows:
            payload=json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(",",":"))
            prior=db.execute("select payload from observations where key=?",(row["key"],)).fetchone()
            if prior:
                conflict+=prior[0]!=payload
                continue
            db.execute("insert into observations values("+",".join(["?"]*16)+")",[*[row[c] for c in COLUMNS],payload])
            added+=1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return added,conflict


def native_result(db, working, feed, eid, home, away, native_people):
    reason, _, _, shots_ok = collect_match(db,working,feed,eid,home,away,native_people)
    if reason!="ok" or shots_ok!="agree":
        return None,reason if reason!="ok" else "shot-team-totals-"+shots_ok
    refs={family:resource(db,feed,eid,family) for family in ("lineups","stats","player-stats")}
    if not all(refs.values()):
        return None,"missing-result-or-lineup"
    bodies={family:observation(db,ref,feed,f"/api/v2/events/{eid}/{family}/") for family,ref in refs.items()}
    starters={}
    sheet=verified_roster(int(eid),home,away,bodies["lineups"],starters=starters)
    if not sheet or not all(len(starters.get(side,[]))==11 for side in ("home","away")):
        return None,"no-verified-starting-sheet"
    if any(pid is None for side in sheet.values() for pid,_ in side):
        proof=sheet_id_evidence(int(eid),home,away,sheet,bodies["stats"],bodies["player-stats"])
        repaired=dict(sheet=sheet,starters=starters,native_sheet_ids=proof)
        restore_sheet_ids(repaired)
        sheet,starters=repaired["sheet"],repaired["starters"]
    match_rows=bodies["player-stats"]["player_stats"]
    tackle_status=reconcile_tackles(int(eid),(home,away),match_rows,bodies["stats"]["stats"])
    metrics={m:s for m,s in working.execute("select market,status from foul_checks where fixture=?",(eid,))}
    metrics.update(shots="agree",shots_on_target="agree",tackles=tackle_status)
    by_player={int(p[0]):dict(minutes=p[2],shots=p[3],shots_on_target=p[4],native_club=p[1])
               for p in working.execute("select native_player,native_club,minutes,shots,shots_on_target "
                                        "from player_match where fixture=?",(eid,))}
    for market,pid,value in working.execute("select market,native_player,value from foul_outcomes where fixture=?",(eid,)):
        if pid in by_player and metrics[market]=="agree":
            by_player[pid][market]=value
    native_rows={r["player_id"]:r for r in match_rows}
    for side,tid in (("home",home),("away",away)):
        start_by_id={pid:pos for pid,_,pos in starters[side] if pid is not None}
        all_ids={pid for pid,_ in sheet[side] if pid is not None}
        if len(start_by_id)!=11:
            return None,"unverified-starter-identity"
        for pid in all_ids & by_player.keys():
            fact=by_player[pid]
            if fact["native_club"]!=tid:
                continue
            fact.update(started=pid in start_by_id,position=start_by_id.get(pid))
            if not fact["started"]:
                reserve=(bodies["lineups"]["lineups"][side].get("substitutes") or [])
                fact["position"]=next((p.get("position") for p in reserve if p.get("id")==pid),None)
            if tackle_status=="agree":
                fact["tackles"]=native_rows[pid]["total_tackle"]
    return (sheet,by_player,metrics),"ok"


def read_inputs(args, cutoff):
    bad, observations, processed = {}, [], []
    for p,capture in files(args.props,args.value):
        try:
            data=document(p)
            rows=list(value_observations(data,capture) if capture.startswith("value") else prop_observations(data,capture))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as error:
            bad[str(p)]=str(error)
            continue
        processed.append(str(p))
        observations.extend(r for r in rows if args.first<=r["kickoff"][:10]<=args.last and r["kickoff"]<cutoff and r["captured_at"]<=cutoff)
    return observations,processed,bad


def label(r):
    planned=r["scheduled_offset_minutes"]
    if r["capture_kind"] in ("fixture","value-fixture") and planned is not None:
        n=abs(planned)
        return f"T-{int(n)}" if isinstance(n,(int,float)) and n == int(n) else "fixture"
    return {"fixture":"catchup","value-fixture":"value-catchup","sweep":"daily-sweep","value-bets":"daily-value-bets"}.get(r["capture_kind"],"other")


def history_before(records, capture):
    instant=datetime.fromisoformat(capture)
    limit=instant-timedelta(hours=3)
    return [r for r in records if datetime.fromisoformat(r["kickoff"])<=limit
            and datetime.fromisoformat(r["available_at"])<=instant]


def dated_start_history(db,working,feed,native_people):
    @lru_cache(maxsize=4096)
    def historical_fixture(eid,home,away):
        try:
            return native_result(db,working,feed,eid,home,away,native_people)
        except (AttributeError,TypeError,KeyError,ValueError):
            return None,"invalid-historical-evidence"

    @lru_cache(maxsize=None)
    def records(pid):
        rows=db.execute("""select f.match_id,f.when_utc,f.home_id,f.away_id,p.team_id,
             ro.ended,po.ended,lo.ended,so.ended,ts.ended,lro.ended
           from player_match p join fixture f using(provider,match_id)
           join lineup l on l.provider=p.provider and l.match_id=p.match_id and l.team_id=p.team_id and l.player_id=p.player_id
           join observation po on po.id=p.source_observation join observation ro on ro.id=f.source_observation
           join observation lo on lo.id=l.source_observation
           join resource lr on lr.provider=p.provider and lr.match_id=p.match_id and lr.family='lineups'
           join observation lro on lro.id=lr.source_observation
           join resource sr on sr.provider=p.provider and sr.match_id=p.match_id and sr.family='stats'
           join observation so on so.id=sr.source_observation
           join team_stats_version t on t.provider=p.provider and t.match_id=p.match_id and t.team_id=p.team_id
                and t.source_observation=(select max(t2.source_observation) from team_stats_version t2
                    where t2.provider=p.provider and t2.match_id=p.match_id and t2.team_id=p.team_id)
           join observation ts on ts.id=t.source_observation
           where p.provider=? and p.player_id=? and l.confirmed=1 and f.home_id is not null and f.away_id is not null
           order by f.when_utc desc,f.match_id""",(feed,str(pid))).fetchall()
        result=[]
        for eid,when,home,away,team,*receipts in rows:
            dates=[utc(r) for r in receipts]
            if not all(dates) or not utc(when) or not team:
                continue
            result.append(dict(fixture=eid,date=utc(when)[:10],kickoff=utc(when),
                available_at=max(dates,key=datetime.fromisoformat),home=int(home),away=int(away),team=int(team)))
        return result

    @lru_cache(maxsize=None)
    def as_of(pid,market,capture):
        results=[]
        for row in history_before(records(pid),capture):
            native, _ = historical_fixture(row["fixture"],row["home"],row["away"])
            fact=native[1].get(pid) if native else None
            if not (fact and "started" in fact and fact["native_club"]==row["team"]
                    and fact.get(market) is not None and (fact.get("minutes") or 0)>0):
                continue
            results.append({**{k:row[k] for k in ("fixture","date","kickoff","available_at")},
                            "stat_value":fact[market],"minutes":fact["minutes"],"started":fact["started"]})
        return results
    return as_of


def resolve(args, captured, cutoff):
    root=args.archive
    identity=root/"identity"
    people,clubs,leagues,review=[document(identity/(k+".json")) for k in ("players","clubs","leagues","review")]
    club_names=ClubNames(clubs,leagues,args.golden,document(root/"registry/state.json")["teams"],disputed_keys(review))
    native_clubs={c["ids"]["feed"]:cid for cid,c in clubs.items() if c["ids"].get("feed")}
    native_people={p["ids"]["feed"]:pid for pid,p in people.items() if p["ids"].get("feed")
                   and p.get("status")=="confirmed" and not p.get("merged_into")}

    @lru_cache(maxsize=None)
    def club(scope,name):
        hits=club_names.find(None if scope=="champions-league" else scope,name) if name else set()
        return next(iter(hits)) if len(hits)==1 else None

    mapped={}
    names={}
    requested={}
    for row in captured:
        scope=row["scope"]
        home,away=[club(scope,row[k]) for k in ("home_text","away_text")]
        stated=club(scope,row.get("club_text"))
        n=dict(source="statshub",event=row["source_event"],kickoff=row["kickoff"],home=home,away=away,
               name=row["name"],club=stated if stated or not row.get("club_text") else "unknown",source_id=row["source_player"])
        names.setdefault(source_key(n), n)
        mapped[row["key"]]=source_key(n)
        requested.setdefault((row["kickoff"],home,away),set()).add(scope)
    outcomes={}
    checked={}
    known={}
    errors={}
    with sqlite3.connect(args.warehouse.resolve().as_uri()+"?mode=ro",uri=True) as db, sqlite3.connect(":memory:") as working, sqlite3.connect(":memory:") as history_working:
        db.execute("begin")
        setup(working)
        setup(history_working)
        candidates=[]
        for eid,competition,when,h,a in db.execute("""select match_id,competition,when_utc,home_id,away_id
             from fixture where provider=? and when_utc>=? and when_utc<?""",
             (args.feed,args.first,args.last+"T24")):
            scope=COMPETITIONS.get(competition)
            if not scope or not h or not a or not utc(when) or utc(when)>=cutoff:
                continue
            home,away=native_clubs.get(int(h)),native_clubs.get(int(a))
            known[eid]=scope
            key=(utc(when),home,away)
            if not (home and away and scope in requested.get(key,set())):
                continue
            try:
                p,why=native_result(db,working,args.feed,eid,int(h),int(a),native_people)
            except (AttributeError,TypeError,KeyError,ValueError) as error:
                p,why=None,"invalid-native-evidence"
                errors[eid]=str(error)
            if review.get("bad-sheet/"+eid,{}).get("active_failure"):
                p,why=None,"held-sheet"
            checked[eid]=why
            if not p:
                candidates.append(dict(id=eid,kickoff=utc(when),home=home,away=away,sheet=None,error=why))
                continue
            sheet,facts,market_checks=p
            outcomes[eid]=facts,market_checks
            candidates.append(dict(id=eid,kickoff=utc(when),home=home,away=away,sheet={home:sheet["home"],away:sheet["away"]}))
        decisions={source_key(r):r for r in apply_names(people,review,list(names.values()),candidates,cutoff[:10],squad_observations(root))}
        historical=dated_start_history(db,history_working,args.feed,native_people)
        rows=[]
        reasons=Counter()
        joined_names=set()
        scope_names=set()
        missed=defaultdict(set)
        for row in captured:
            key=mapped[row["key"]]
            c=decisions[key]
            if c.get("fixture"):
                scope_names.add(key)
            reason=c["reason"]
            if not c.get("fixture"):
                reason="no-exact-settled-fixture" if c["home"] and c["away"] else "unresolved-fixture-club"
            elif supports_primary(c["status"],c["reason"]) and c["fixture"] in outcomes:
                joined_names.add(key)
                pid=people[c["player"]]["ids"]["feed"]
                tid=clubs[c["linked_club"]]["ids"]["feed"]
                facts,checks=outcomes[c["fixture"]]
                f=facts.get(pid) or {}
                if f.get("native_club")==tid and "started" in f and (f.get("minutes") or 0)>0 and f.get(row["market"]) is not None and checks[row["market"]]=="agree":
                    payload={k:row[k] for k in row if k!="decimal_odds"}
                    payload.update(date=row["kickoff"][:10],fixture=c["fixture"],price=row["decimal_odds"],
                         player_identity_id=c["player"],native_player=pid,native_club=tid,outcome_value=f[row["market"]],
                         identity_rule=c["reason"],identity_status=c["status"],capture_label=label(row),
                         minutes=f["minutes"],position=f["position"],started=f["started"],
                         **{m:f.get(m) for m in MARKET_FIELDS})
                    payload["starts_history"]=historical(pid,row["market"],row["captured_at"])
                    rows.append(payload)
                    continue
                reason="market-check-"+checks[row["market"]] if checks[row["market"]]!="agree" else "no-verified-player-outcome"
            b=(row["kind"],canonical_book(row["book"]),row["market"])
            reasons[*b,reason]+=1
            missed[b].add(key)
        coverage=dict(requested_player_fixtures=len(names),verified_player_fixtures=len(joined_names),
                      exact_fixture_player_fixtures=len(scope_names),unmatched_player_fixtures=len(names)-len(joined_names),
                      share_verified=round(len(joined_names)/len(names),6) if names else None)
    return rows,coverage,reasons,missed,known,checked,errors


def t50(row):
    return row["capture_label"]=="T-50" and -60 <= row["offset_minutes"] <= -40


def canonical_book(book):
    return "Bet365" if book.casefold()=="bet365" else book


def with_theo(rows):
    matches=defaultdict(list)
    for row in rows:
        if row["kind"]=="theo" and row.get("theo_schema")!=2:
            continue
        matches[tuple(row[k] for k in ("fixture","player_identity_id","market","line","side"))].append(row)
    for entries in matches.values():
        bet365=[r for r in entries if r["kind"]=="price" and r["book"].casefold()=="bet365" and r["capture_label"]=="T-50"]
        theo=[r for r in entries if r["kind"]=="theo" and r.get("theo_selected") and r["capture_kind"]=="value-fixture"
              and r["capture_label"]=="T-50"]
        descriptive=sorted((r for r in entries if r["kind"]=="theo" and r.get("theo_selected")
                            and r["capture_kind"]=="value-bets"),key=lambda r:r["captured_at"],reverse=True)
        for row in entries:
            if row["kind"]!="price":
                continue
            capture=datetime.fromisoformat(row["captured_at"])
            def nearest(prices):
                return min(prices,key=lambda p:(abs((datetime.fromisoformat(p["captured_at"])-capture).total_seconds()),
                                                 p["captured_at"],p["key"]),default=None)
            current_b= row if row in bet365 else nearest([r for r in bet365 if t50(r)]) or nearest(bet365)
            current_t=nearest([r for r in theo if t50(r)]) or nearest(theo)
            early=next((r for r in descriptive if datetime.fromisoformat(r["captured_at"])<=capture),None)
            issues=[] if t50(row) else ["quote-not-T-50"]
            for key,item in (("bet365",current_b),("theo",current_t)):
                if not item:
                    issues.append(key+"-missing")
                elif not t50(item):
                    issues.append(key+"-outside")
            yield dict(row,source_book=row["book"],book=canonical_book(row["book"]),bet365_t50_captured_at=current_b["captured_at"] if current_b else None,
                theo_t50_captured_at=current_t["captured_at"] if current_t else None,
                theo_t50_fair_odds=current_t["price"] if current_t else None,
                theo_t50_model=current_t.get("theo_model") if current_t else None,
                theo_t50_horizon=current_t.get("theo_horizon") if current_t else None,
                theo_descriptive_at=early["captured_at"] if early else None,
                theo_descriptive_fair_odds=early["price"] if early else None,
                theo_descriptive_model=early.get("theo_model") if early else None,
                theo_descriptive_horizon=early.get("theo_horizon") if early else None,
                t50_status=";".join(issues) if issues else "eligible")


def atomic_json(path,data):
    tmp=path.with_name(path.name+"."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    os.replace(tmp,path)


def publish_readme(folder,report):
    verified=report["identity"]
    count=verified["verified_player_fixtures"]
    total=verified["requested_player_fixtures"]
    coverage=f"{count} of {total} ({count/total:.1%})" if total else "0 of 0"
    template=Path(__file__).with_name("fable_forward_readme.md").read_text(encoding="utf-8-sig")
    rendered=template.replace("{{first_capture}}",report["first_joined_capture"] or "pending")
    rendered=rendered.replace("{{identity_coverage}}",coverage)
    tmp=folder/("README-"+uuid4().hex+".tmp")
    tmp.write_text(rendered,encoding="utf-8")
    os.replace(tmp,folder/"README.md")


def deliver(args, rows, report):
    args.out.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(args.out/"forward.sqlite3") as db:
        added,collision=append(db,rows)
        if db.execute("pragma quick_check").fetchone()!=("ok",):
            raise ValueError("Forward SQLite integrity check failed")
        db.execute("begin immediate")
        all_rows=[json.loads(p[0]) for p in db.execute("select payload from observations order by date,fixture,captured_at,key")]
        return publish(args,all_rows,report,added,collision)


def publish(args,all_rows,report,added,collision):
    projected=list(with_theo(all_rows))
    assert len(projected)==sum(r["kind"]=="price" for r in all_rows)
    assert all(r["book"]!="Theo" and r["price"]>1 and r["offset_minutes"]<0 for r in projected)
    assert all(h["available_at"] and datetime.fromisoformat(h["available_at"])<=datetime.fromisoformat(r["captured_at"])
               and datetime.fromisoformat(h["kickoff"])<=datetime.fromisoformat(r["captured_at"])-timedelta(hours=3)
               for r in projected for h in r["starts_history"])
    for r in projected:
        if r["t50_status"]=="eligible":
            assert all(-60 <= (datetime.fromisoformat(r[k])-datetime.fromisoformat(r["kickoff"])).total_seconds()/60 <= -40
                       for k in ("bet365_t50_captured_at","theo_t50_captured_at"))
    tmp=args.out/("quotes-"+uuid4().hex+".tmp")
    with gzip.open(tmp,"wt",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=DATASET_FIELDS,extrasaction="ignore")
        writer.writeheader()
        writer.writerows(dict(r, starts_history=json.dumps(r["starts_history"],separators=(",",":"))) for r in projected)
    os.replace(tmp,args.out/"quotes.csv.gz")
    report.update(rows_appended=added,existing_conflicts=collision,stored_prices=len(projected),
                  stored_theo=sum(r["kind"]=="theo" and r.get("theo_schema")==2 for r in all_rows),
                  superseded_theo=sum(r["kind"]=="theo" and r.get("theo_schema")!=2 for r in all_rows),
                  first_joined_capture=min((r["captured_at"] for r in all_rows),default=None),
                  t50_status=dict(Counter(r["t50_status"] for r in projected)),
                  covered_prices_with_history=sum(bool(r["starts_history"]) for r in projected))
    atomic_json(args.out/("report-"+report["as_of"][:10]+".json"),report)
    atomic_json(args.out/"report.json",report)
    publish_readme(args.out,report)
    return report


def run(args):
    cutoff=now_utc()
    raw,inputs,bad=read_inputs(args,cutoff)
    observed, conflicts, late=choose_observations(raw)
    rows,coverage,reasons,missed,known,checked,errors=resolve(args,observed,cutoff)
    actual=[r for r in rows if r["kind"]=="price"]
    metrics=defaultdict(Counter)
    for row in rows:
        metrics[row["kind"],canonical_book(row["book"]),row["market"]]["joined"]+=1
    for (kind,book,market,reason),n in reasons.items():
        metrics[kind,book,market][reason]+=n
    for b,players in missed.items():
        metrics[b]["unmatched_players"]=len(players)
    all_books=[dict(kind=k[0],book=k[1],market=k[2],**m) for k,m in sorted(metrics.items())]
    revision=args.archive/"revision.txt"
    archive_revision=revision.read_text(encoding="ascii").strip() if revision.is_file() else None
    report=dict(as_of=cutoff,archive_revision=archive_revision,first_fixture_date=args.first,last_fixture_date=args.last,
         leagues=list(LEAGUES.values()),fixtures_seen=len(known),fixtures_with_prices_joined=len({r["fixture"] for r in actual}),
         fixtures_with_any_row_joined=len({r["fixture"] for r in rows}),prices_joined=len(actual),
         theo_quotes_joined=len(rows)-len(actual), pricing_inputs=len(inputs), input_errors=bad,
         observed_prices=sum(r["kind"]=="price" for r in observed),first_saved_capture=min((r["captured_at"] for r in observed),default=None),
         quote_conflicts=len(conflicts),at_or_after_kickoff=len(late),identity=coverage,
         fixtures_by_check=dict(Counter(checked.values())),held_body_errors=errors,by_book_and_market=all_books)
    return deliver(args,rows,report)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    today=date.today()
    p.add_argument("--first",type=date.fromisoformat,default=today-timedelta(days=14))
    p.add_argument("--last",type=date.fromisoformat,default=today)
    p.add_argument("--props",type=Path,default=DEFAULT_ROOT/"benchmark/statshub-props")
    p.add_argument("--value",type=Path,default=DEFAULT_ROOT/"benchmark/statshub")
    p.add_argument("--warehouse",type=Path,default=DEFAULT_ROOT/"private-archive/football-warehouse/football.sqlite3")
    p.add_argument("--out",type=Path,default=DEFAULT_ROOT/"benchmark/fable-shots/forward")
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--golden",type=Path,required=True)
    p.add_argument("--feed",default="bsd")
    args=p.parse_args()
    if args.first>args.last:
        p.error("--first must be no later than --last")
    args.first,args.last=args.first.isoformat(),args.last.isoformat()
    print(json.dumps(run(args),indent=2,ensure_ascii=False))


if __name__=="__main__":
    main()
