"""Rebuild the two foul sums directly from the original verified observations."""
import gzip, json, sqlite3, sys
from collections import Counter
from pathlib import Path
from fable_dataset import observation,resource

def verify(folder,warehouse,source,previous=None):
    db=sqlite3.connect((folder/"shots.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)
    native=sqlite3.connect(warehouse.resolve().as_uri()+"?mode=ro",uri=True)
    native.execute("begin")
    checked=Counter()
    gaps={k:Counter() for k in ("fixtures","sides","fixtures_after_shot_exclusions","sides_after_shot_exclusions")}
    shot_exclusions={r[0] for r in db.execute("select fixture from match_checks where team_totals='differ'")}
    def band(value):
        if value<0:return "negative"
        return str(value) if value<=2 else "3+"
    for fixture,market,status,home_sum,away_sum,home_ref,away_ref in db.execute(
        "select fixture,market,status,home_player,away_player,home_reference,away_reference from foul_checks where status in ('agree','differ')"):
        teams=native.execute("select home_id,away_id from fixture where provider=? and match_id=?",(source,fixture)).fetchone()
        raw=observation(native,resource(native,source,fixture,"player-stats"),source,f"/api/v2/events/{fixture}/player-stats/")
        summary=observation(native,resource(native,source,fixture,"stats"),source,f"/api/v2/events/{fixture}/stats/")
        assert raw["event_id"]==summary["event_id"]==int(fixture)
        key="fouls" if market=="fouls_committed" else "was_fouled"
        sums=tuple(sum(p[key] for p in raw["player_stats"] if p["team_id"]==int(team)) for team in teams)
        refs=tuple(summary["stats"][s]["fouls"] for s in (("home","away") if key=="fouls" else ("away","home")))
        assert sums==(home_sum,away_sum) and refs==(home_ref,away_ref)
        expected=(sums==refs if key=="fouls" else
                  refs[0]-2<=sums[0]<=refs[0] and refs[1]-2<=sums[1]<=refs[1])
        assert expected==(status=="agree")
        if market=="fouls_won":
            side_gaps=[r-s for r,s in zip(refs,sums)]
            fixture_band="negative" if any(g<0 for g in side_gaps) else band(max(side_gaps))
            gaps["sides"].update(band(g) for g in side_gaps)
            gaps["fixtures"][fixture_band]+=1
            if fixture not in shot_exclusions:
                gaps["sides_after_shot_exclusions"].update(band(g) for g in side_gaps)
                gaps["fixtures_after_shot_exclusions"][fixture_band]+=1
        checked[market+"/"+status]+=1
    reported=json.loads((folder/"report.json").read_bytes())["fouls_won_gaps"]
    assert all(Counter(reported[k])==counts for k,counts in gaps.items())
    masks=["o.fixture=f.fixture","o.market=f.market","o.native_player=f.native_player","o.native_club=f.native_club","o.player=f.player"]
    assert db.execute("select count(*) from fable_research_with_repeated o left join foul_outcomes f on "+" and ".join(masks)+
                      " where o.market in ('fouls_committed','fouls_won') and (f.value is null or f.value!=o.outcome_value)").fetchone()==(0,)
    if previous:
        db.execute("attach database ? as prior",((previous/"shots.sqlite3").resolve().as_uri()+"?mode=ro",))
        fields="key,market,price,native_player,native_club,shots,shots_on_target,status,rule"
        for a,b in (("main","prior"),("prior","main")):
            assert not db.execute(f"select {fields} from {a}.fable_research_with_repeated where market in ('shots','shots_on_target') except select {fields} from {b}.fable_research_with_repeated limit 1").fetchall()
        assert db.execute("select count(*) from main.match_checks where team_totals='differ'").fetchone()==(70,)
        assert not db.execute("select fixture from main.match_checks where team_totals='differ' except select fixture from prior.match_checks where team_totals='differ'").fetchall()
    print(json.dumps(checked,sort_keys=True))
if __name__=="__main__":
    verify(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]) if len(sys.argv)>4 else None)
