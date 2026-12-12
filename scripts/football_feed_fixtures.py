"""Read the common calendar for the goalscorer planner and existing fixture files."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import os
from pathlib import Path

from football_feed_consumers import game_id, scheduled
from soccer_data_feed import Feed, LEAGUES, Pending, dt, norm
from hosted_match_consumers import archived_lineup, atlas_agrees, fixture_lineup, lineup_horizon

@lru_cache(maxsize=1)
def shared():
    return Feed()


def planner_board(date_str, leagues):
    day = datetime.strptime(date_str, "%Y%m%d").date()
    result = []
    for league in leagues:
        rows, _ = shared().calendar(league)
        matches = []
        for f in rows:
            if dt(f["utc_date"]).date() != day:
                continue
            status = f["status"]
            allowed = {"scheduled","timed","finished","live","in_play","halftime"}
            matches.append(dict(fixture_id=game_id(league,f), home=f["home_team"], away=f["away_team"],
                                status=dict(utcTime=f["utc_date"],finished=status=="finished",
                                            cancelled=status not in allowed)))
        result.append(dict(id=LEAGUES[league][1],matches=matches))
    return {"leagues":result}


def fixture_output(legacy, args, roster, team_key):
    feed = shared()
    league = next(k for k, (_,lid,_) in LEAGUES.items() if lid == args.league_id)
    path = Path(args.out)
    start = datetime.strptime(args.date,"%Y%m%d").date()
    end = start + timedelta(days=args.days_ahead)
    old = legacy._read_existing_fixtures(path)
    fixtures = scheduled(league,start,end,old,feed)
    raw_scope = os.getenv("GOALSCORER_PREMATCH_FIXTURES")
    scope = set(json.loads(raw_scope)) if raw_scope is not None else None
    if scope is not None:
        fixtures = [row for row in fixtures if row["fixture_id"] in scope]
    calendar,_ = feed.calendar(league)
    by_id = {game_id(league,f):f for f in calendar}
    for row in fixtures:
        f = by_id[row["fixture_id"]]
        until = dt(f["utc_date"]) - feed.clock()
        # A confirmed row is read again until kickoff: a confirmed flag has carried the wrong XI before.
        in_window = (timedelta(0) <= until <= timedelta(minutes=75) if scope is not None
                     else -timedelta(minutes=15) < until <= lineup_horizon())
        if not in_window:
            continue
        try:
            if scope is not None:
                packet = fixture_lineup(feed, league, f, ttl=timedelta(minutes=9))
                if row["lineup_type"] == "standard" and packet.get("confirmed") is not True:
                    continue
            elif row["lineup_type"] == "standard":
                # Only a later confirmed team sheet replaces a confirmed one. The archive is read
                # for this, so the daily allowance stays with the fixtures still waiting.
                packet = archived_lineup(feed, league, f)
                if not packet or packet.get("confirmed") is not True:
                    continue
            else:
                packet = fixture_lineup(feed, league, f)
            if packet.get("match_id") != f["id"]:
                raise Pending("Lineup fixture mismatch")
            confirmed = packet.get("confirmed") is True and packet.get("type") in {"confirmed","official","played","starting"}
            if not confirmed and packet.get("type") not in {"predicted","expected","provisional"}:
                raise Pending("Unverified lineup type")
            updated = {}
            for side in ("home","away"):
                body = packet[side]
                starters = body["starting_xi"]
                if (body.get("id") != f[side+"_team"]["id"] or len(starters) != 11 or
                        len({p.get("id") for p in starters if p.get("id") and p.get("name")}) != 11 or
                        starters[0].get("position") != "G"):
                    raise Pending("Incomplete starting eleven")
                formation = body.get("formation") or ""
                entries = legacy._build_starter_entries(starters,row[side+"_team"],roster,team_key,formation)
                updated.update({side+"_starters":entries, side+"_players":[p["name"] for p in entries],
                                side+"_formation":formation,side+"_status":"Confirmed Lineup" if confirmed else "Expected XI"})
            row.update(updated,lineup_type="standard" if confirmed else "predicted")
        except Pending as exc:
            print(f"Lineup pending for {row['home_team']} v {row['away_team']}: {exc}")
    if scope is None:
        merged,_ = legacy._preserve_future_fixtures(path,fixtures,args.date,end.strftime("%Y%m%d"))
    else:
        updates = {legacy._fixture_key(row): row for row in fixtures}
        merged = {legacy._fixture_key(row): row for row in old}
        merged.update(updates)
        merged = sorted(merged.values(), key=legacy._fixture_key)
    legacy.write_output(path,merged)
    print(f"{league}: {len(fixtures)} fixtures in window, {feed.used} new football feed requests")


def reconcile_results(existing, aliases, canonical, now, feed=None):
    from football_feed_consumers import unique_name, fixture_teams
    feed = feed or shared()
    def identity(f):
        return f["league"], f["home"], f["away"], dt(f["kickoff"]).date()
    result = {identity(f):f for f in existing}
    if len(result) != len(existing):
        raise ValueError("Ambiguous existing Atlas calendar")
    for league in LEAGUES:
        name = "premier-league" if league=="epl" else league
        rows,_ = feed.calendar(league)
        for f in rows:
            if f["status"] != "finished":
                continue
            if not atlas_agrees(feed,league,f):
                print("A completed fixture has conflicting final scores; retained for verification.")
                continue
            score = f.get("score") or {}
            if score.get("went_to_extra_time") or score.get("went_to_penalties"):
                continue
            reg = score.get("regulation") or {}
            goals = [reg.get("home"),reg.get("away")]
            if any(type(n) is not int or not 0 <= n <= 30 for n in goals):
                continue
            names=[]
            for raw in fixture_teams(f):
                club = aliases.get(name,{}).get(norm(raw))
                names.append(club if club in canonical else unique_name(raw,canonical))
            kick = dt(f["utc_date"])
            year = kick.year if kick.month>=7 else kick.year-1
            row=dict(id=game_id(league,f),league=name,home=names[0],away=names[1],season=f"{year}-{year+1}",
                     status=-1,kickoff=kick.isoformat(),score=goals)
            key=identity(row)
            prior=result.get(key)
            if prior and (abs(dt(prior["kickoff"])-kick)>timedelta(minutes=15) or
                          prior["status"] == -1 and prior["score"] != goals):
                # The existing weekly matcher holds unresolved results per fixture.
                result[key]=dict(prior,status=0,score=None)
            elif not prior or prior["status"] != -1:
                result[key]=dict(row,id=prior["id"] if prior else row["id"])
    return list(result.values())
