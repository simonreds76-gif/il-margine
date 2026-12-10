import csv,gzip,hashlib,json,sqlite3,sys
from collections import Counter
from pathlib import Path
p=Path(sys.argv[1])
db=sqlite3.connect((p/"shots.sqlite3").as_uri()+"?mode=ro",uri=True)
def rows(q):
    cur=db.execute(q)
    return [dict(zip([v[0] for v in cur.description],row)) for row in cur]
report=json.loads((p/"report.json").read_bytes())
assert db.execute("pragma integrity_check").fetchone()==("ok",)
assert db.execute("select count(*) from player_match where shots_on_target>shots or shots<0").fetchone()==(0,)
assert db.execute("select count(*) from clean_prematch where match_team_totals!='agree' or minutes<=0 or quote_status!='pre-match'").fetchone()==(0,)
assert db.execute("select count(*) from confirmed_only where status!='confirmed'").fetchone()==(0,)
assert db.execute("""select count(*) from clean_prematch o where market in ('fouls_committed','fouls_won')
    and (outcome_value is null or outcome_value<0 or not exists(select 1 from foul_checks f where f.fixture=o.fixture
    and f.market=o.market and f.status='agree' and
    ((f.market='fouls_committed' and f.home_player=f.home_reference and f.away_player=f.away_reference) or
     (f.market='fouls_won' and f.home_reference-f.home_player between 0 and 2 and f.away_reference-f.away_player between 0 and 2))))""").fetchone()==(0,)
for table in ("foul_outcomes","offers"):
    assert db.execute(f"select count(*) from {table} o join foul_checks f using(fixture,market) where f.status='differ'").fetchone()==(0,)
assert db.execute("select count(*) from joined_offers j left join match_checks f on f.fixture=j.fixture where f.home is not j.home or f.away is not j.away or f.kickoff is not j.kickoff").fetchone()==(0,)
exports={}
for f,sql in (("joined_offers","select count(*) from joined_offers"),("unmatched","select count(*) from offer_audit where outcome_status!='joined'"),("clean_prematch","select count(*) from clean_prematch"),("match_checks","select count(*) from match_checks"),
              ("fable_research","select count(*) from fable_research"),
              ("fable_repeated_near","select count(*) from fable_repeated_near"),
              ("fable_research_with_repeated","select count(*) from fable_research_with_repeated"),
              ("dated_registry","select count(*) from offer_audit where status='probable' and rule='dated-registry'")):
    with gzip.open(p/(f+".csv.gz"),"rt",encoding="utf-8",newline="") as stream:
        actual=sum(1 for row in csv.DictReader(stream))
    assert actual==db.execute(sql).fetchone()[0]
    exports[f]=actual
with gzip.open(p/"fixture_coverage.csv.gz","rt",encoding="utf8",newline="") as stream:
    assert sum(int(r["offers"]) for r in csv.DictReader(stream))==exports["joined_offers"]+exports["unmatched"]
projection=json.loads(gzip.decompress((p/"prop-name-evidence.json.gz").read_bytes()))
assert all(set(n)<=set("source name event kickoff home away scope home_text away_text club club_text source_id error priced_markets".split())
           and set(n.get("priced_markets",[])) <= {"shots","shots_on_target"} for n in projection["names"])
def plain(name):
    with (p/name).open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))
excluded=plain("excluded-fixtures.csv")
ids={r["fixture"] for r in excluded}
assert len(ids)==len(excluded)==report["excluded_fixtures"]
assert ids=={r["fixture"] for r in rows("select fixture from match_checks where team_totals='differ'")}
assert sum(int(r["removed_quotes"]) for r in excluded)==report["excluded_quotes"]
for r in excluded:
    assert any(r[side+"_player_"+k] != r[side+"_team_"+k] for side in ("home","away") for k in ("shots","on_target"))
for table in ("offers","player_match"):
    assert db.execute(f"select count(*) from {table} x join match_checks c on c.fixture=x.fixture where c.team_totals='differ'").fetchone()==(0,)
assert db.execute("select count(*) from fable_research where status!='confirmed' and (status!='probable' or rule!='verified-sheet')").fetchone()==(0,)
assert exports["fable_research"]==db.execute("select count(*) from clean_prematch where status='confirmed' or (status='probable' and rule='verified-sheet')").fetchone()[0]
assert exports["fable_research_with_repeated"]==exports["fable_research"]+exports["fable_repeated_near"]
assert db.execute("""select count(*) from fable_repeated_near where source!='paddy-power' or
   status!='probable' or rule!='repeated-near-match' or qualified_at is null or julianday(qualified_at)>julianday(kickoff)""").fetchone()==(0,)
proofs=plain("repeated-near-links.csv")
assert len(proofs)==report["repeated_spellings"]
fixture_dates={r["id"]:r["kickoff"] for r in projection["fixtures"]}
for proof in proofs:
    support=proof["fixtures"].split(" | ")
    assert len(set(support))==len(support)==int(proof["distinct_fixtures"])>=3
    assert sorted(fixture_dates[f] for f in support)[2]==proof["qualified_at"]
coverage=json.loads(gzip.decompress((p/"starter-coverage.json.gz").read_bytes()))
assert coverage["absent_names_by_source"]==report["absent_names_by_source"]
assert coverage["totals"]==report["starter_coverage"]
assessed={r["fixture"]:r for r in coverage["fixtures"] if r["status"]=="assessed"}
assert len(assessed)==coverage["totals"]["assessed_fixtures"]
assert set(assessed).isdisjoint(ids)
missing=plain("missing-starters.csv")
assert Counter(r["fixture"] for r in missing)==Counter({k:v["missing"] for k,v in assessed.items()})
assert len(missing)==coverage["totals"]["missing"]
assert len(plain("missing-at-kickoff.csv"))==coverage["totals"]["missing_at_kickoff"]
for metric in ("starters","goalkeepers","missing","missing_exact_only","recovered_by_repeated","missing_at_kickoff","missing_shots","missing_shots_on_target"):
    assert sum(r[metric] for r in assessed.values())==coverage["totals"][metric]
assert len(plain("starter-coverage.csv"))==len(coverage["fixtures"])
foul_games=plain("foul-starter-coverage.csv")
foul_missing=plain("unpriced-foul-starters.csv")
for market,expected in report["foul_starter_coverage"].items():
    selected=[g for g in foul_games if g["market"]==market and g["status"]=="assessed"]
    missing_by_game=Counter(x["fixture"] for x in foul_missing if x["market"]==market)
    assert len(selected)==expected["fixtures"]
    assert sum(int(g["outfield_starts"]) for g in selected)==expected["starters"]
    for col in ("missing_exact","missing_at_kickoff","missing_retrospective"):
        assert sum(int(g[col]) for g in selected)==expected[col]
    assert all(missing_by_game[g["fixture"]]==int(g["missing_at_kickoff"]) for g in selected)
    assert sum(x["qualified_later"]=="0" for x in foul_missing if x["market"]==market)==expected["missing_retrospective"]
assert all(r["missing"]==len(r["missing_players"])<=r["starters"] for r in assessed.values())
assert all(r["missing_exact_only"]-r["recovered_by_repeated"]==r["missing"]<=r["missing_at_kickoff"]<=r["missing_exact_only"] for r in assessed.values())
assert all(r["reason"] in {"no-eligible-price-in-fixture","missing-native-id","no-qualifying-price-link"} for r in missing)
totals=rows("select source,market,count(*) as quotes,sum(status='probable') as linked,count(outcome_value) as joined,sum(status='review') as held,count(distinct event) as fixtures from offer_audit group by 1,2")
timing=rows("select source,min(kickoff) as first,max(kickoff) as last,min(captured) as first_quote,max(captured) as last_quote from offers group by source")
print(json.dumps(dict(exports=exports,totals=totals,timing=timing,report={k:report[k] for k in ('raw_offers','native_matches','outcomes','match_checks','clean_prematch','confirmed_only','sources','identity_counts')}),indent=2))
