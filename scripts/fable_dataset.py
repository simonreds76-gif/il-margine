"""Build the private shots and fouls dataset from original observations."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import zlib

from football_identity_evidence import packed
from football_evidence_handoff import send_evidence
from fable_fouls import schema as foul_schema, write_fouls, exclude_fouls, won_gap_report
from foul_coverage import export_coverage
from football_identity_names import ClubNames
from football_pitchapi_map import games as pitch_games
from football_identity_review import disputed_keys, open_by_kind
from football_prop_names import apply_names, exact, source_key, utc
from football_prop_inputs import capture_rows
from football_prop_coverage import starter_report
from football_prop_projection import PROJECTION, archive_fixtures, load_projection, retain_paddy_evidence, squad_observations
from football_shots_extract import exclude_mismatches, research_views, shot_counts, verified_roster

BUILD_SCRATCH = Path("D:/IlMargine/tmp/fable-shots-build")


def document(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def observation(db, obs, source, route):
    record = db.execute("select o.provider,o.route,o.status,b.sha,b.raw from observation o "
                        "join body b on b.sha=o.sha where o.id=?", (obs,)).fetchone()
    if not record or record[:3] != (source,route,200):
        raise ValueError("Native observation source or fixture mismatch")
    raw = zlib.decompress(record[4])
    if hashlib.sha256(raw).hexdigest() != record[3]:
        raise ValueError("Native observation checksum mismatch")
    return json.loads(raw)


def setup(db):
    foul_schema(db)
    db.executescript("""
    create table player_match(fixture text, native_player integer, native_club integer, player text,
      minutes integer, shots integer not null, shots_on_target integer not null, observation integer,
      primary key(fixture,native_player), unique(fixture,native_player,native_club));
    create table offers(key text primary key, source text,event text,kickoff text,home text,away text,
      name text,stated_club text,source_player text,player text,club text,status text,rule text,
      fixture text,native_player integer,native_club integer,market text,line real,direction text,book text,
      price real,captured text,qualified_at text,conflict integer default 0);
    create table match_checks(fixture text primary key,kickoff text,home text,away text,
      reason text,stat_rows integer,rejected_rows integer,team_totals text);
    create table team_checks(fixture text, team integer, player_shots integer, player_on_target integer,
      team_shots integer,team_on_target integer);
    """)


def remove_excluded(db, clubs):
    rows = rows_as_dicts(db, """select c.fixture,c.kickoff,c.home,c.away,count(o.key) as removed_quotes
      from match_checks c left join offers o on o.fixture=c.fixture where c.team_totals='differ'
      group by c.fixture order by c.kickoff,c.fixture""")
    for r in rows:
        r.update(home_name=clubs[r["home"]]["name"],away_name=clubs[r["away"]]["name"])
        for side in ("home","away"):
            team=clubs[r[side]].get("ids",{}).get("feed")
            values=db.execute("select player_shots,team_shots,player_on_target,team_on_target from team_checks "
                              "where fixture=? and team=?",(r["fixture"],team)).fetchone()
            for k,v in zip(("player_shots","team_shots","player_on_target","team_on_target"),values or (None,)*4):
                r[side+"_"+k]=v
    exclude_mismatches(db)
    return rows


def store_offer(db,r,q,pid,tid):
    vals = [*source_key(r),r["player"],r["linked_club"],r["status"],r["reason"],r["fixture"],pid,tid,
            q["market"],q["line"],q["direction"],q["book"],q["price"],q["captured"]]
    # Stable identity per source selection, book and timestamp. Different prices at the same
    # observation key are retained as a conflict and excluded from usable quotes.
    key = hashlib.sha256(json.dumps([*source_key(r),*vals[15:19],q["captured"]],ensure_ascii=False).encode()).hexdigest()
    db.execute("insert into offers values ("+",".join(["?"]*23)+",0) on conflict(key) do update set "
               "conflict=(offers.conflict or excluded.price is not offers.price)", [key,*vals,r.get("qualified_at")])


def finish(db):
    db.executescript("""
    create view offer_outcomes as select o.*,
      case when o.market in ('fouls_won','fouls_committed') then f.minutes else p.minutes end as minutes,
      p.shots,p.shots_on_target,
      case o.market when 'shots' then p.shots when 'shots_on_target' then p.shots_on_target else f.value end as outcome_value,
      case when o.market in ('fouls_won','fouls_committed') then coalesce(fc.status,'unavailable') else c.team_totals end as match_team_totals,
      c.reason as fixture_reason from offers o left join player_match p on p.fixture=o.fixture and p.native_player=o.native_player
        and p.native_club=o.native_club and p.player=o.player left join match_checks c on c.fixture=o.fixture
      left join foul_outcomes f on f.fixture=o.fixture and f.market=o.market and f.native_player=o.native_player
        and f.native_club=o.native_club and f.player=o.player
      left join foul_checks fc on fc.fixture=o.fixture and fc.market=o.market;
    create view offer_audit as select o.*,
      case when o.status in ('review','absent') then o.rule when o.fixture is null then 'no-native-fixture'
       when outcome_value is null then coalesce(nullif(fixture_reason,'ok'),'no-player-stats')
       else 'joined' end as outcome_status,
      case when conflict then 'conflicting-quote' when price is null or price<=1 or line is null or line<0
        or direction not in ('over','under') then 'invalid-quote'
       when captured is null or o.kickoff is null then 'unknown-time'
       when julianday(captured)>=julianday(o.kickoff) then 'at-or-after-kickoff' else 'pre-match' end as quote_status
      from offer_outcomes o;
    create view joined_offers as select * from offer_audit where outcome_status='joined';
    create view clean_prematch as select * from joined_offers where quote_status='pre-match' and minutes>0
      and match_team_totals='agree';
    create view confirmed_only as select * from clean_prematch where status='confirmed';
    """)
    research_views(db)


def pitchapi_requests(golden, clubs, as_of):
    by_source = {r["ids"]["pitchapi"]: cid for cid, r in clubs.items()
                 if r["ids"].get("pitchapi") and r.get("links", {}).get("pitchapi", {}).get("status") in {"confirmed", "probable"}}
    requests = set()
    for _, _, _, game, sides in pitch_games(golden, as_of[:10], require_saved=False):
        if not any((sides.get(s) or {}).get("confirmed") is True for s in ("home", "away")):
            continue
        home, away = (by_source.get(game[s].get("team_id") or game[s].get("id")) for s in ("home", "away"))
        kickoff = utc(game.get("time_utc"))
        if kickoff and home and away and home != away:
            requests.add((kickoff, home, away))
    return requests


def split_native_fixtures(captured, boards_and_quotes):
    priced, pitch_only = [], {}
    for fixture in captured:
        if (fixture["kickoff"], fixture["home"], fixture["away"]) in boards_and_quotes:
            priced.append(fixture)
        else:
            # A current unverified sheet must shadow an older priced copy for the same native ID.
            pitch_only[fixture["id"]] = fixture
    return priced, pitch_only


def native_data(source, archive, by_club, by_player, requests, coverage_requests, data, feed):
    # Single read transaction pins all fixtures, resources and bodies to the same WAL snapshot.
    source.execute("begin")
    candidates = []
    events = {}
    for eid, when, h, a in source.execute("select match_id,when_utc,home_id,away_id from fixture where provider=?",(feed,)):
        home, away = by_club.get(int(h)), by_club.get(int(a))
        when = utc(when)
        if ((when,home,away) not in requests and (when,home,away) not in coverage_requests) or not home or not away:
            continue
        eid = str(eid)
        events[eid] = (when,int(h),int(a))
        ctx = dict(id=eid,kickoff=when,home=home,away=away,sheet=None)
        candidates.append(ctx)
        obs = resource(source,feed,eid,"lineups")
        if obs is not None:
            body = observation(source,obs,feed,f"/api/v2/events/{eid}/lineups/")
            starters, kit = {}, {}
            sides = verified_roster(int(eid),int(h),int(a),body,starters=starters,kit=kit)
            if sides is not None:
                ctx["sheet"] = ({home:sides["home"],away:sides["away"]} if sides else {})
                if sides:
                    ctx["kit"] = {home:kit["home"],away:kit["away"]}
                    ctx["starters"] = {home:starters["home"],away:starters["away"]}
                    if any(pid is None for side in sides.values() for pid,_ in side):
                        refs = [resource(source,feed,eid,family) for family in ("stats","player-stats")]
                        if all(ref is not None for ref in refs):
                            stats, players = [observation(source,ref,feed,f"/api/v2/events/{eid}/{family}/")
                                              for ref,family in zip(refs,("stats","player-stats"))]
                            proof = sheet_id_evidence(int(eid),int(h),int(a),sides,stats,players)
                            if proof:
                                ctx["native_sheet_ids"] = {home:proof["home"],away:proof["away"]}
    # Never join a changed kickoff, reversed fixture or reschedule merely by native event id.
    for ctx in candidates:
        eid=ctx["id"]
        when,h,a=events[eid]
        if (when,ctx["home"],ctx["away"]) not in requests:
            ctx["outcome_check"]="coverage-only"
            continue
        reason, n, rejected, totals = collect_match(source,data,feed,eid,h,a,by_player)
        ctx["outcome_check"]=totals
        data.execute("insert into match_checks values(?,?,?,?,?,?,?,?)",
                     (eid,when,ctx["home"],ctx["away"],reason,n,rejected,totals))
    return candidates


def sheet_id_evidence(event, home, away, roster, stats, players):
    """Read native identifiers only. No minutes, shots or coordinates enter the proof."""
    if stats.get("event_id") != event or players.get("event_id") != event:
        return {}
    sides=stats.get("average_positions")
    if not isinstance(sides,dict) or not all(isinstance(sides.get(s),list) for s in ("home","away")):
        return {}
    teams=defaultdict(set)
    for p in players.get("player_stats",[]):
        if p.get("event_id")==event:
            teams[p.get("player_id")].add(p.get("team_id"))
    ids=defaultdict(set)
    names=defaultdict(set)
    for side in ("home","away"):
        for p in sides[side]:
            if isinstance(p,dict) and isinstance(p.get("name"),str):
                name=exact(p["name"])
                native=p.get("player_id")
                ids[name].add((native,side))
                names[native].add((name,side))
    occurrences=Counter(exact(n) for rows in roster.values() for _,n in rows)
    present={pid for rows in roster.values() for pid,_ in rows if pid is not None}
    result={"home":[],"away":[]}
    for side,club in (("home",home),("away",away)):
        for pid,label in roster[side]:
            name=exact(label)
            if pid is not None or occurrences[name]!=1 or len(ids[name])!=1:
                continue
            native,observed_side=next(iter(ids[name]))
            if (type(native) is int and native>0 and native not in present and observed_side==side
                    and len(names[native])==1 and teams[native]=={club}):
                result[side].append([native,label])
    return result


def resource(db,feed,eid,family):
    rows = db.execute("select distinct source_observation from resource where provider=? and match_id=? "
                      "and family=? and status='available'",(feed,eid,family)).fetchall()
    if len(rows)>1:
        raise ValueError("Conflicting native resource observations")
    return rows[0][0] if rows else None


def compare_totals(sums, rows):
    checked=set()
    for team, shots, on in rows:
        if team and int(team) in sums and shots is not None and on is not None:
            if sums[int(team)] != (shots,on):
                return "differ"
            checked.add(int(team))
    return "agree" if checked == sums.keys() else "unavailable"


def collect_match(db,out,feed,eid,home,away,people,pick=None):
    """Read one finished match into the working tables.

    pick names the downloads to read (keys: fixture, stats, player-stats), for a history as it stood at an
    earlier moment. Without it the current warehouse pointers are used."""
    obs=pick["player-stats"] if pick else resource(db,feed,eid,"player-stats")
    if obs is None:
        return "no-match-stats",0,0,"unavailable"
    # The warehouse fixture rows are finished-event extracts. Verify original final status.
    fixture=(pick["fixture"],) if pick else \
        db.execute("select source_observation from fixture where provider=? and match_id=?",(feed,eid)).fetchone()
    route=db.execute("select route from observation where id=?",(fixture[0],)).fetchone()[0]
    doc=observation(db,fixture[0],feed,route)
    games=doc.get("results",[doc]) if isinstance(doc,dict) else doc
    matches=[r for r in games if r.get("id")==int(eid)]
    if len(matches)!=1:
        return "unverified-result",0,0,"unavailable"
    f=matches[0]
    when=db.execute("select when_utc from fixture where provider=? and match_id=?",(feed,eid)).fetchone()[0]
    if (f.get("status")!="finished" or f.get("replaced_by") is not None or
            (f.get("home_team_id"),f.get("away_team_id"),utc(f.get("event_date"))) != (home,away,utc(when))):
        return "unverified-result",0,0,"unavailable"
    body=observation(db,obs,feed,f"/api/v2/events/{eid}/player-stats/")
    rows=body.get("player_stats",[])
    if body.get("event_id")!=int(eid) or body.get("count",len(rows))!=len(rows):
        return "invalid-stat-body",0,len(rows),"unavailable"
    stats_obs=pick["stats"] if pick else resource(db,feed,eid,"stats")
    summary=observation(db,stats_obs,feed,f"/api/v2/events/{eid}/stats/") if stats_obs is not None else {}
    write_fouls(out,eid,home,away,rows,summary,people,obs)
    valid=[shot_counts(int(eid),{home,away},r) for r in rows]
    rejected=valid.count(None)
    valid=[v for v in valid if v is not None]
    if len({v[0] for v in valid})!=len(valid):
        return "duplicate-player-stats",0,len(rows),"unavailable"
    sums={team:tuple(sum(v[i] for v in valid if v[1]==team) for i in (3,4)) for team in (home,away)}
    if pick:
        # Team totals parsed from the picked stats body: any saved version made from a download with that content.
        rows=db.execute("select team_id,total_shots,shots_on_target from team_stats_version "
                 "where provider=? and match_id=? and source_observation=(select min(t.source_observation) "
                 "from team_stats_version t join observation o on o.id=t.source_observation "
                 "where t.provider=? and t.match_id=? and o.sha=(select sha from observation where id=?))",
                 (feed,eid,feed,eid,stats_obs))
    else:
        rows=db.execute("select team_id,total_shots,shots_on_target from team_stats_version "
                 "where provider=? and match_id=? and source_observation=(select max(source_observation) "
                 "from team_stats_version where provider=? and match_id=?)",(feed,eid,feed,eid))
    rows=list(rows)
    totals=compare_totals(sums,rows)
    out.executemany("insert into team_checks values(?,?,?,?,?,?)",
                    ((eid,int(t),*sums[int(t)],s,on) for t,s,on in rows if t and int(t) in sums))
    out.executemany("insert into player_match values(?,?,?,?,?,?,?,?)",
                    ((eid,p,t,people.get(p),minutes,s,on,obs) for p,t,minutes,s,on in valid))
    return ("ok" if valid else "no-usable-player-stats"),len(valid),rejected,totals


def rows_as_dicts(db, query):
    cur=db.execute(query)
    keys=[c[0] for c in cur.description]
    return [dict(zip(keys,row)) for row in cur]


def export(db,folder, name, query):
    cur=db.execute(query)
    with gzip.open(folder/(name+".csv.gz"),"wt",encoding="utf-8",newline="") as f:
        writer=csv.writer(f)
        writer.writerow([c[0] for c in cur.description])
        writer.writerows(cur)


def build(args,folder):
    archive=args.archive
    identity=archive/"identity"
    people,clubs,leagues,review=[document(identity/(k+".json")) for k in ("players","clubs","leagues","review")]
    cache=document(identity/"verified-lineups.json.gz")
    club_index=ClubNames(clubs,leagues,args.golden,document(archive/"registry/state.json")["teams"],disputed_keys(review))
    @lru_cache(None)
    def club(scope,text):
        if not text:
            return None
        hits=club_index.find(scope,text)
        return next(iter(hits)) if len(hits)==1 else None
    names={}
    db=sqlite3.connect(folder/"shots.sqlite3")
    setup(db)
    # Stage source quotes on D: once. Join them to identity decisions after detecting cross-event collisions.
    db.execute("create table staged (name_row integer, quote text)")
    lookup={}
    boards=[]
    for r,q in capture_rows(archive,args.snapshots,club,boards):
        k=source_key(r)
        if k not in names:
            lookup[k]=len(names)
            names[k]=r
        elif "priced_markets" in r:
            names[k]=r
        if q:
            db.execute("insert into staged values(?,?)",(lookup[k],json.dumps(q)))
    by_club={r["ids"]["feed"]:k for k,r in clubs.items() if "feed" in r["ids"]}
    by_player={r["ids"]["feed"]:k for k,r in people.items() if "feed" in r["ids"]}
    requests={(r["kickoff"],r["home"],r["away"]) for r in names.values()}
    with sqlite3.connect(args.warehouse.resolve().as_uri()+"?mode=ro",uri=True) as src:
        coverage_requests={(r["kickoff"],r["home"],r["away"]) for r in boards}
        pitch_requests = pitchapi_requests(args.golden, clubs, args.as_of)
        captured = native_data(src, archive, by_club, by_player, requests, coverage_requests | pitch_requests,
                               db, args.native_source)
    fixtures, pitch_only = split_native_fixtures(captured, requests | coverage_requests)
    if (archive/PROJECTION).exists():
        from football_prop_inputs import remap
        old=load_projection(archive)
        current_events={b["event"] for b in boards}
        boards.extend(remap(b,club) for b in old.get("paddy_boards",[]) if b["event"] not in current_events)
        for row in old["names"]:
            row=remap(row,club)
            if row["source"]=="paddy-power" and row["event"] in current_events:
                row=dict(row,priced_markets=[])
            key = source_key(row)
            names[key] = retain_paddy_evidence(names[key], row) if key in names else row
        # A current missing or rescheduled sheet supersedes the old projection for that ID.
        refreshed = {r["id"] for r in captured}
        pitch_only.update((r["id"], r) for r in old.get("pitchapi_fixtures", []) if r["id"] not in refreshed)
        retained={r["id"]:r for r in old["fixtures"]}
        retained.update((r["id"],r) for r in fixtures)
        fixtures=list(retained.values())
    evidence={"version":1,"names":list(names.values()),"fixtures":fixtures,"paddy_boards":boards,
              "pitchapi_fixtures":[pitch_only[key] for key in sorted(pitch_only)]}
    (folder/Path(PROJECTION).name).write_bytes(packed(evidence))
    native_matches=db.execute("select count(*) from match_checks").fetchone()[0]
    fixtures=archive_fixtures(archive,fixtures,by_club,cache,review,with_kit=True)
    results=apply_names(people,review,evidence["names"],fixtures,args.as_of[:10],squad_observations(archive))
    coverage=starter_report(people,review,results,fixtures,boards,args.as_of[:10])
    (folder/"starter-coverage.json.gz").write_bytes(packed(coverage))
    with (folder/"starter-coverage.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        fields=["fixture","kickoff","home_text","away_text","status","outcome_check","starters","goalkeepers",
                "missing_exact_only","recovered_by_repeated","recovered_by_fixture","missing","missing_at_kickoff",
                "missing_shots","missing_shots_on_target"]
        w=csv.DictWriter(stream,fields,extrasaction="ignore")
        w.writeheader()
        w.writerows(coverage["fixtures"])
    with (folder/"missing-starters.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        w=csv.writer(stream)
        w.writerow(["fixture","kickoff","club_id","club","native_player","starter","reason","suggestions"])
        for f in coverage["fixtures"]:
            for missing in f.get("missing_players",[]):
                c=missing["club"]
                w.writerow([f["fixture"],f["kickoff"],c,clubs[c]["name"],missing["native_player"],
                            missing["name"],missing["reason"]," | ".join(missing["suggestions"])])
    aliases={}
    with (folder/"missing-at-kickoff.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        w=csv.writer(stream)
        w.writerow(["fixture","kickoff","club_id","club","native_player","starter","reason"])
        for f in coverage["fixtures"]:
            for x in f.get("missing_players",[])+f.get("qualified_later",[]):
                w.writerow([f["fixture"],f["kickoff"],x["club"],clubs[x["club"]]["name"],x["native_player"],
                            x["name"],x.get("reason","qualified-after-fixture")])
    for r in results:
        if r["reason"]=="repeated-near-match" and r.get("player"):
            aliases[r["linked_club"],exact(r["name"]),r["player"]]=r
    with (folder/"repeated-near-links.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        w=csv.writer(stream)
        w.writerow(["club_id","club","spelling","player_id","player","qualified_at","distinct_fixtures","fixtures"])
        for (club,_,pid),r in sorted(aliases.items()):
            refs=r["support_fixtures"]
            w.writerow([club,clubs[club]["name"],r["name"],pid,people[pid]["name"],r["qualified_at"],len(refs)," | ".join(refs)])
    for n,q in db.execute("select name_row,quote from staged"):
        r=results[n]
        pid=people[r["player"]]["ids"]["feed"] if r["player"] else None
        tid=clubs[r["linked_club"]]["ids"]["feed"] if r["linked_club"] else None
        store_offer(db,r,json.loads(q),pid,tid)
    # If an updated archive pointer differs from the warehouse fixture, the observations cannot join.
    db.execute("""update offers set fixture=null where exists(select 1 from match_checks c where
       c.fixture=offers.fixture and (c.home!=offers.home or c.away!=offers.away or c.kickoff!=offers.kickoff))""")
    inputs=db.execute("select count(*) from staged").fetchone()[0]
    db.execute("drop table staged")
    excluded=remove_excluded(db,clubs)
    exclude_fouls(db)
    with (folder/"excluded-fixtures.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        fields=["fixture","kickoff","home","away","home_name","away_name","removed_quotes"]
        fields.extend(side+"_"+stat for side in ("home","away") for stat in
                      ("player_shots","team_shots","player_on_target","team_on_target"))
        w=csv.DictWriter(stream,fields)
        w.writeheader()
        w.writerows(excluded)
    finish(db)
    db.commit()
    db.execute("vacuum")
    integrity=db.execute("pragma integrity_check").fetchone()[0]
    if integrity!="ok": raise ValueError("Dataset integrity check failed")
    audit=rows_as_dicts(db,"select source,market,outcome_status,quote_status,count(*) as n from offer_audit group by 1,2,3,4")
    counts=rows_as_dicts(db,"select source,count(*) as offers,count(outcome_value) as joined,count(distinct event) as events,"
                        "count(distinct case when outcome_value is not null then event end) as joined_events,"
                        "count(distinct case when outcome_value is not null then player end) as joined_players "
                        "from offer_audit group by 1")
    report=dict(as_of=args.as_of,source_main_commit=args.require_main,private_archive=revision(archive),map_sha256=sha(identity/"players.json"),
                clubs_sha256=sha(identity/"clubs.json"), review_sha256=sha(identity/"review.json"),
                evidence_sha256=sha(folder/Path(PROJECTION).name), input_files={p.name+":"+p.parent.name:sha(p)
                for p in sorted((archive/"prices/odds-api-io").glob("*/*.json.gz"))+sorted(args.snapshots.glob("statshub-props-*.json.gz"))},
                raw_offers=inputs,sources=counts,offer_audit=audit,identity_counts=dict(Counter(
                r["source"]+"/"+r["reason"] for r in results)),native_matches=native_matches,
                outcomes=db.execute("select count(*) from player_match").fetchone()[0],
                match_checks=rows_as_dicts(db,"select reason,team_totals,count(*) as matches,sum(rejected_rows) as rejected_rows from match_checks group by 1,2"),
                clean_prematch=rows_as_dicts(db,"select source,market,count(*) as quotes,count(distinct fixture) as fixtures from clean_prematch group by 1,2"),
                confirmed_only=db.execute("select count(*) from confirmed_only").fetchone()[0],integrity=integrity,
                starter_coverage=coverage["totals"],absent_names_by_source=coverage["absent_names_by_source"],
                foul_starter_coverage=export_coverage(db,folder,fixtures,coverage),
                fouls_won_gaps=won_gap_report(db),
                repeated_spellings=len(aliases),
                repeated_research=rows_as_dicts(db,"select source,market,count(*) as quotes from fable_repeated_near group by 1,2"),
                excluded_fixtures=len(excluded),
                excluded_quotes=sum(r["removed_quotes"] for r in excluded),
                open_reviews=open_by_kind(review),
                research=rows_as_dicts(db,"select source,market,rule,count(*) as quotes from fable_research group by 1,2,3"),
                link_rules=rows_as_dicts(db,"select source,market,rule,count(*) as offers,count(outcome_value) as outcomes "
                                        "from offer_audit where status in ('confirmed','probable') group by 1,2,3"))
    export(db,folder,"fable_research","select * from fable_research order by source,event,player,market,book,captured")
    for view in ("fable_repeated_near","fable_research_with_repeated"):
        export(db,folder,view,"select * from "+view+" order by source,event,player,market,book,captured")
    export(db,folder,"dated_registry","select * from offer_audit where status='probable' and rule='dated-registry'")
    export(db,folder,"joined_offers","select * from joined_offers order by source,event,player,market,book,captured")
    export(db,folder,"clean_prematch","select * from clean_prematch order by source,event,player,market,book,captured")
    export(db,folder,"unmatched","select * from offer_audit where outcome_status!='joined'")
    export(db,folder,"match_checks","select * from match_checks")
    export(db,folder,"foul-match-checks","""with markets(market) as (values ('fouls_committed'),('fouls_won'))
        select c.fixture,c.kickoff,c.home,c.away,m.market,c.team_totals as shot_check,coalesce(f.status,'unavailable') as foul_check,
        f.home_player,f.away_player,f.home_reference,f.away_reference,
        f.home_reference-f.home_player as home_gap,f.away_reference-f.away_player as away_gap,
        coalesce(f.removed_quotes,0) as removed_quotes
        from match_checks c cross join markets m left join foul_checks f on f.fixture=c.fixture and f.market=m.market
        order by c.kickoff,c.fixture,m.market""")
    export(db,folder,"fixture_coverage","select source,event,kickoff,home,away,market,outcome_status,count(*) as offers from offer_audit group by 1,2,3,4,5,6,7")
    db.close()
    (folder/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report


def revision(folder):
    return subprocess.check_output(["git","-C",folder,"rev-parse","HEAD"],text=True).strip()


def checked_main_revision(repo, expected):
    head, main = subprocess.check_output(
        ["git", "-C", repo, "rev-parse", "HEAD", "refs/remotes/origin/main"], text=True
    ).splitlines()
    if head != main or main != expected:
        raise ValueError("The build requires the exact fetched origin/main commit.")
    changes = subprocess.check_output(
        ["git", "-C", repo, "status", "--porcelain", "--untracked-files=all"], text=True
    )
    if changes:
        raise ValueError("The build requires a clean source checkout.")
    return head


def verify_build(folder, args):
    scripts = Path(__file__).resolve().parent
    for module, inputs in (("verify_delivery", []), ("verify_outfield", [args.archive.resolve()]),
                           ("verify_foul_sources", [args.warehouse.resolve(), args.native_source])):
        subprocess.run([sys.executable, "-E", "-s", "-B", "-m", "fable_checks." + module, folder.resolve(), *inputs],
                       cwd=scripts, check=True)


def save_handoff_status(folder, report, status):
    # Keep the previous complete report readable if the process stops during the write.
    with tempfile.TemporaryDirectory(dir=folder, prefix=".handoff-") as temp:
        updated = Path(temp) / "report.json"
        updated.write_text(json.dumps(dict(report, evidence_handoff=status), indent=2), encoding="utf-8")
        updated.replace(folder / "report.json")


def resend_verified(args):
    repo = Path(__file__).resolve().parents[1]
    checked_main_revision(repo, args.require_main)
    report = json.loads((args.folder / "report.json").read_bytes())
    producer = report.get("source_main_commit")
    if not isinstance(producer, str) or len(producer) != 40 or any(c not in "0123456789abcdef" for c in producer):
        raise ValueError("The completed build requires a full source commit")
    subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", producer, args.require_main], check=True)
    if revision(args.archive) != report["private_archive"]:
        raise ValueError("Use the same private archive revision as the completed build")
    verify_build(args.folder, args)
    checked_main_revision(repo, args.require_main)
    BUILD_SCRATCH.mkdir(parents=True, exist_ok=True)
    save_handoff_status(args.folder, report, "pending")
    status = send_evidence(args.folder, BUILD_SCRATCH, retry=True)
    save_handoff_status(args.folder, report, status)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for opt in ("archive","golden","snapshots","warehouse","out"):
        parser.add_argument("--"+opt,type=Path,required=True)
    parser.add_argument("--native-source",required=True)
    parser.add_argument("--as-of",default=datetime.now(timezone.utc).isoformat())
    parser.add_argument("--require-main", required=True, metavar="SHA",
                        help="Full SHA of freshly fetched origin/main for this build")
    args=parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    try:
        checked_main_revision(repo, args.require_main)
    except (ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    if args.out.exists():
        parser.error("Choose a new output directory")
    args.out.parent.mkdir(parents=True,exist_ok=True)
    BUILD_SCRATCH.mkdir(parents=True,exist_ok=True)
    for variable in ("TEMP","TMP","SQLITE_TMPDIR"):
        os.environ[variable]=str(BUILD_SCRATCH)
    with tempfile.TemporaryDirectory(dir=BUILD_SCRATCH,prefix="extract-") as tmp:
        folder=Path(tmp)/"result"
        folder.mkdir()
        report=build(args,folder)
        verify_build(folder, args)
        checked_main_revision(repo, args.require_main)
        save_handoff_status(folder, report, "pending")
        folder.rename(args.out)
    try:
        status = send_evidence(args.out, BUILD_SCRATCH)
    except Exception as exc:
        print(f"WARNING: The verified Friday dataset was saved. Its evidence handoff is pending ({type(exc).__name__})."
              "\nTo resend, run this in the Friday build's PowerShell session from the merged-main scripts directory:"
              "\n& $python -E -s -B football_evidence_handoff.py resend $outputFolder --archive $archive "
              "--warehouse $warehouse --require-main $codeSha --native-source (Read-Host 'Original native source')",
              file=sys.stderr)
    else:
        save_handoff_status(args.out, report, status)
    print(json.dumps(report["sources"]))


if __name__=="__main__":
    main()
