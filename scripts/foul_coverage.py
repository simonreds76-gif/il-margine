import csv
from collections import Counter,defaultdict
from fable_fouls import METRICS


def export_coverage(db,folder,fixtures,coverage):
    teams={f["id"]:f for f in fixtures}
    checks={(fid,market):status for fid,market,status in db.execute("select fixture,market,status from foul_checks")}
    linked=defaultdict(set)
    for fixture,market,club,player,rule,qualified in db.execute("""
        select distinct fixture,market,club,native_player,rule,qualified_at<=kickoff from offer_audit
        where source='paddy-power' and market in ('fouls_committed','fouls_won') and quote_status='pre-match'
        and status in ('confirmed','probable') and rule in ('verified-sheet','repeated-near-match')"""):
        modes=linked[fixture,market,club,player]
        modes.add("retrospective")
        if rule=="verified-sheet":modes.add("exact")
        if qualified or rule=="verified-sheet":modes.add("kickoff")
    totals={market:Counter() for market in METRICS}
    with (folder/"foul-starter-coverage.csv").open("w",encoding="utf-8-sig",newline="") as a,(folder/"unpriced-foul-starters.csv").open("w",encoding="utf-8-sig",newline="") as b:
        fixtures_out,missing=csv.writer(a),csv.writer(b)
        fixtures_out.writerow(["fixture","kickoff","home","away","market","status","outfield_starts","missing_exact","missing_at_kickoff","missing_retrospective"])
        missing.writerow(["fixture","kickoff","market","club","starter","native_player","qualified_later"])
        for game in coverage["fixtures"]:
            fid=game["fixture"]
            for market,total in totals.items():
                status=game["status"]
                if status=="assessed" and checks.get((fid,market))=="differ":status="excluded-foul-totals"
                prefix=[fid,game["kickoff"],game["home_text"],game["away_text"],market,status]
                if status!="assessed":
                    fixtures_out.writerow(prefix+[None]*4)
                    continue
                starts=exact=kickoff=retrospective=0
                for club,side in teams[fid]["starters"].items():
                    for pid,name,pos in side:
                        if pos.strip().upper() in {"G","GK","GOALKEEPER"}:continue
                        modes=linked[fid,market,club,pid]
                        starts+=1
                        exact+="exact" not in modes
                        kickoff+="kickoff" not in modes
                        retrospective+="retrospective" not in modes
                        if "kickoff" not in modes:
                            missing.writerow([fid,game["kickoff"],market,club,name,pid,int(bool(modes))])
                fixtures_out.writerow(prefix+[starts,exact,kickoff,retrospective])
                total.update(fixtures=1,starters=starts,missing_exact=exact,missing_at_kickoff=kickoff,missing_retrospective=retrospective)
    return totals
