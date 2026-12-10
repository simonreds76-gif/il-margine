"""Validate each full-match foul market independently on both sides of the fixture."""
from collections import Counter

METRICS = {"fouls_committed":"fouls","fouls_won":"was_fouled"}


def schema(db):
    db.executescript("""
    create table foul_outcomes(fixture text,market text,native_player integer,native_club integer,
      player text,minutes integer,value integer,observation integer,primary key(fixture,market,native_player));
    create table foul_checks(fixture text,market text,status text,home_player integer,away_player integer,
      home_reference integer,away_reference integer,removed_quotes integer default 0,primary key(fixture,market));
    """)


def nonnegative(value):
    return type(value) is int and value>=0


def write_fouls(db,eid,home,away,players,summary,people,obs):
    teams=(home,away)
    totals=summary.get("stats",{}) if summary.get("event_id")==int(eid) else {}
    published=[(totals.get(side) or {}).get("fouls") for side in ("home","away")]
    counts=Counter(r.get("player_id") for r in players)
    for market,field in METRICS.items():
        reference=published if market=="fouls_committed" else list(reversed(published))
        values={team:[] for team in teams}
        records=[]
        complete=True
        for r in players:
            pid,team,minutes=r.get("player_id"),r.get("team_id"),r.get("minutes_played")
            if (r.get("event_id")!=int(eid) or team not in teams or type(pid) is not int or pid<=0 or
                    counts[pid]!=1 or not nonnegative(r.get(field)) or (minutes is not None and not nonnegative(minutes))):
                complete=False
                continue
            values[team].append(r[field])
            records.append((eid,market,pid,team,people.get(pid),minutes,r[field],obs))
        sums=[sum(values[t]) if values[t] else None for t in teams]
        status="unavailable"
        if complete and all(nonnegative(v) for v in [*reference,*sums]):
            max_gap = 2 if market=="fouls_won" else 0
            accepted = all(0 <= ref - total <= max_gap for ref,total in zip(reference,sums))
            status="agree" if accepted else "differ"
        db.execute("insert into foul_checks values(?,?,?,?,?,?,?,0)",(eid,market,status,*sums,*reference))
        db.executemany("insert into foul_outcomes values(?,?,?,?,?,?,?,?)",records)


def won_gap_report(db):
    """Group each checked fixture by its larger side gap, with any overcount kept separate."""
    def bucket(gap):
        return "negative" if gap<0 else "3+" if gap>=3 else str(gap)

    report={k:dict.fromkeys(("negative","0","1","2","3+"),0) for k in
            ("fixtures","sides","fixtures_after_shot_exclusions","sides_after_shot_exclusions")}
    rows=db.execute("""select f.home_reference-f.home_player, f.away_reference-f.away_player, c.team_totals
                       from foul_checks f join match_checks c using(fixture)
                       where f.market='fouls_won' and f.status in ('agree','differ')""")
    for home,away,shot in rows:
        fixture=bucket(min(home,away) if min(home,away)<0 else max(home,away))
        for suffix in (("",) if shot=="differ" else ("","_after_shot_exclusions")):
            report["fixtures"+suffix][fixture]+=1
            for gap in (home,away):
                report["sides"+suffix][bucket(gap)]+=1
    return report


def exclude_fouls(db):
    db.execute("""delete from foul_outcomes where fixture in
        (select fixture from match_checks where team_totals='differ')""")
    db.execute("""update foul_checks set removed_quotes=(select count(*) from offers o where
        o.fixture=foul_checks.fixture and o.market=foul_checks.market) where status='differ'""")
    for table in ("offers","foul_outcomes"):
        db.execute(f"""delete from {table} where (fixture,market) in
            (select fixture,market from foul_checks where status='differ')""")
