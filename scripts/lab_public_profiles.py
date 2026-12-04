"""Project verified league finals onto the published season baseline. No upstream calls."""
from collections import defaultdict
from datetime import timedelta
import copy
import math
import re
import unicodedata

from hosted_match_collect import validate
from hosted_match_consumers import COMPETITIONS, Reader, require
from hosted_match_store import PREFIX, load_payload
from soccer_data_feed import dt

LEAGUE = {"epl": "Premier League", "serie-a": "Serie A", "la-liga": "La Liga",
          "bundesliga": "Bundesliga", "ligue-1": "Ligue 1"}
PLAYER = {"goals":"goals", "assists":"goal_assist", "shots":"total_shots", "onTarget":"shots_on_target",
          "xg":"expected_goals", "fouls":"fouls", "foulsWon":"was_fouled", "tackles":"total_tackle", "saves":"saves"}
TEAM = {"xg":"expected_goals", "shots":"total_shots", "onTarget":"shots_on_target",
        "corners":"corner_kicks", "fouls":"fouls", "saves":"goalkeeper_saves"}
POSITIONS = {"G":"Goalkeeper","D":"Defender","M":"Midfielder","F":"Forward"}
FINAL = ("lineups","player-stats","stats")
INACTIVE = {"cancelled","canceled","abandoned","postponed","walkover"}


def stamp(value):
    return value.isoformat().replace("+00:00","Z")


def slug(name):
    name = unicodedata.normalize("NFKD", name.casefold().translate(str.maketrans({"ø":"o","ł":"l","đ":"d","ð":"d","þ":"th","æ":"ae","œ":"oe"})))
    return re.sub("[^a-z0-9]+", "-", "".join(c for c in name if not unicodedata.combining(c))).strip("-")


def key(name):
    return slug(name).replace("-","")


def numeric(value):
    return value if type(value) in (int,float) and math.isfinite(value) and value>=0 else None


def counts(row, fields):
    result = {name:numeric(row.get(source)) for name,source in fields.items()}
    if result["shots"] is not None and result["onTarget"] is not None and result["onTarget"]>result["shots"]:
        raise ValueError("Inconsistent shot counts")
    return result


def club_registry(rows):
    lookup = defaultdict(set)
    for row in rows:
        for alias in row["aliases"]:
            lookup[(row["league"], key(alias))].add(row["slug"])
    return lookup


def one(items):
    require(len(items)==1)
    return next(iter(items))


def exact_sides(f, lookup):
    league = LEAGUE[COMPETITIONS[f["league_id"]]]
    return [one(lookup[(league,key(f[s+"_team"]))]) for s in ("home","away")]


def final_rows(reader, doc, fixture, club_slugs, player_metrics, team_metrics):
    identity=("id","league_id","season_id","event_date","home_team_id","away_team_id","home_score","away_score","status")
    require(all(doc["fixture"][k]==fixture[k] for k in identity))
    require(fixture["status"]=="finished" and all(type(fixture[s+"_score"]) is int for s in ("home","away")))
    for family in FINAL:
        require(doc["resources"][family]["phase"]=="final" and family not in doc.get("unverified_rechecks",{}))
    lineups = reader.lineups(doc)
    box = reader.payload(doc,"player-stats")
    team = reader.payload(doc,"stats")
    require(validate("player-stats",box,fixture)=="available" and validate("stats",team,fixture)=="available")
    require(len({p["player_id"] for p in box["player_stats"]})==len(box["player_stats"]))
    result=[]
    for side,other,club in zip(("home","away"),("away","home"),club_slugs):
        t=team["stats"][side]
        own=counts(t, TEAM)
        own.update(gf=fixture[side+"_score"], ga=fixture[other+"_score"],
                   xga=numeric(team["stats"][other].get("expected_goals")))
        vals=[]
        for metric in team_metrics:
            k=metric["key"]
            value=t.get(k)
            if value is None and k.rsplit("_",1)[-1] in ("value","total","pct"):
                group,sub=k.rsplit("_",1)
                value=(t.get(group) or {}).get(sub) if isinstance(t.get(group),dict) else None
            if k=="distance_covered" and isinstance(value,str) and re.fullmatch(r"\d+(?:\.\d+)? km",value):
                value=float(value[:-3])
            vals.append(numeric(value))
        own["metricValues"]=vals
        require(own["shots"] is not None and own["onTarget"] is not None)
        squad=lineups[side]
        sheet={p["id"]:(p,bucket=="players") for bucket in ("players","substitutes") for p in squad.get(bucket,[])}
        played={}
        for row in box["player_stats"]:
            if row["team_id"]!=fixture[side+"_team_id"]: continue
            require(type(row.get("minutes_played")) in (int,float) and row["minutes_played"]>=0)
            if not row["minutes_played"]: continue
            pid=row["player_id"]
            person,starter=sheet[pid]
            fields=counts(row,PLAYER)
            require(fields["shots"] is not None and fields["onTarget"] is not None)
            metric_values=[row.get(re.sub(r"(?<!^)(?=[A-Z])","_",m["key"]).lower()) for m in player_metrics]
            require(all(x is None or (type(x) in (int,float) and math.isfinite(x)) for x in metric_values))
            played[pid]=dict(name=person["name"], position=POSITIONS.get(person.get("position"),""),
                             fields=dict(**fields,minutes=row["minutes_played"],started=starter,
                                         metricValues=metric_values,priorSeriesXg=None))
        require(len(played)>=11)
        date=stamp(dt(fixture["event_date"]))
        bench=[p["name"] for p in squad.get("substitutes",[]) if p["id"] not in played]
        result.append(dict(club=club,date=date,venue=side,opponent=fixture[other+"_team"],team=own,
                           players=list(played.values()),bench=bench))
    return result


def update_club(club,side):
    base={k:side[k] for k in ("date","opponent","venue")}
    old=[m for m in club["matches"] if m["date"]==base["date"]]
    require(all(m["venue"]==base["venue"] and key(m["opponent"])==key(base["opponent"]) for m in old))
    club["matches"]=[m for m in club["matches"] if m["date"]!=base["date"]]+[dict(**base,**side["team"])]
    players=club["players"]
    by_name=defaultdict(list)
    for p in players:
        for name in {key(n) for n in (p["name"],p["slug"],*p["aliases"])}:
            by_name[name].append(p)
        for field in ("matches","bench"):
            if field in p: p[field]=[m for m in p[field] if m["date"]!=base["date"]]
    touched=set()
    for row in side["players"]+[dict(name=n,fields=None,position="") for n in side["bench"]]:
        candidates=by_name[key(row["name"])]
        if candidates: p=one(candidates)
        else:
            ident=slug(row["name"])
            require(ident and not any(q["slug"]==ident for q in players))
            p=dict(slug=ident,name=row["name"],aliases=[],position=row["position"],matches=[],quotes=[])
            players.append(p);by_name[key(row["name"])].append(p)
        require(p["slug"] not in touched);touched.add(p["slug"])
        if row["fields"] is None: p.setdefault("bench",[]).append(dict(**base,status="unused"))
        else: p["matches"].append(dict(**base,**row["fields"]))


def run_profiles(store, seed, registry, metrics, club_metrics, state, receipt, now):
    """The seed is a verified complete season through seed.asOf; later incomplete fixtures remain queued."""
    checked=dt(receipt["at"])
    require(receipt["mode"]=="daily" and type(receipt.get("listed")) is int and checked<=now)
    baseline=dt(seed["asOf"])
    require(checked>=baseline and baseline.year==int(seed["season"].split("/")[0]) and
            now.date().isoformat()<seed["season"].split("/")[1]+"-07-01")
    first=dt(state.get("through",seed["asOf"])).date()
    start=max(baseline.date(),first-timedelta(days=3))
    require(receipt["window"][0]<=str(first) and receipt["window"][1]>=str(checked.date()))
    reader=Reader(store,lambda:now,PREFIX,load_payload)
    matches=state.setdefault("matches",{})
    gaps=state.setdefault("gaps",{})
    day=start
    lookup=club_registry(registry)
    while day<=checked.date():
        calendar=store.get(PREFIX+"calendar/"+str(day)+".json")
        require(isinstance(calendar,dict) and isinstance(calendar.get("fixtures"),list))
        for f in calendar["fixtures"]:
            if f.get("league_id") not in COMPETITIONS or dt(f["event_date"])<baseline: continue
            event=str(f["id"])
            if dt(f["event_date"])>checked or f["status"] in INACTIVE or f.get("replaced_by"):
                gaps.pop(event,None); matches.pop(event,None)
                continue
            gaps[event]=f
        day+=timedelta(days=1)
    for event,f in list(gaps.items()):
        if f["status"]!="finished": continue
        doc=store.get(PREFIX+"fixtures/"+event+"/current.json") or {}
        try:
            sig=[doc["resources"][family]["path"] for family in FINAL]
            require(not set(doc.get("unverified_rechecks",{})).intersection(FINAL))
            identity=[f[k] for k in ("event_date","home_team_id","away_team_id","home_score","away_score","season_id")]
            if matches.get(event,{}).get("version")!=[identity,sig]:
                records=final_rows(reader,doc,f,exact_sides(f,lookup),metrics,club_metrics)
                matches[event]=dict(version=[identity,sig],sides=records,at=stamp(max(dt(doc["resources"][k]["first_seen"]) for k in FINAL)))
            del gaps[event]
        except (TypeError,ValueError,KeyError,IndexError,AttributeError):
            continue
    clubs={c["slug"]:copy.deepcopy(c) for c in seed["clubs"]}
    dates={k:seed["asOf"] for k in clubs}
    held=set()
    for event,record in sorted(matches.items(),key=lambda pair:pair[1]["sides"][0]["date"]):
        sides=record["sides"]
        try:
            patches=[copy.deepcopy(clubs[s["club"]]) for s in sides]
            for c,s in zip(patches,sides):update_club(c,s)
            for c in patches:
                clubs[c["slug"]]=c;dates[c["slug"]]=max(dates[c["slug"]],record["at"])
        except (TypeError,KeyError,ValueError):
            held.update(s["club"] for s in sides)
    for f in gaps.values():
        try: held.update(exact_sides(f,lookup))
        except ValueError:
            held.update(c["slug"] for c in clubs.values() if c["league"]==LEAGUE[COMPETITIONS[f["league_id"]]])
    for club in clubs.values():
        club["matches"].sort(key=lambda r:r["date"],reverse=True)
        for p in club["players"]:
            for field in ("matches","bench"):
                if field in p:p[field].sort(key=lambda r:r["date"],reverse=True)
    state["through"]=stamp(checked)
    return clubs,dates,held
