"""Read-only proposal. Print a reason for every open PitchAPI player decision."""
import argparse
from collections import Counter, defaultdict
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path

from football_identity_names import folded
from football_pitchapi_map import bridge_claims, games, observations


def study(people, clubs, review, sheets, appearances, log_names, blocked, complete_pitch):
    pending = {k.partition("/")[2]:r for k,r in review.items()
               if r.get("kind")=="pitchapi-player" and r.get("status")!="resolved"}
    reverse = defaultdict(set)
    disputed_targets = {r["link"]["id"] for r in review.values() if r.get("kind")=="spot-check"
                        and r["link"].get("entity")=="player" and r["link"].get("source")=="pitchapi"}
    for pid,r in pending.items():
        for key in r["candidates"]:
            reverse[key].add(pid)
    names, dated, owners = defaultdict(set), defaultdict(list), defaultdict(set)
    for key,r in people.items():
        name = folded(r.get("name"))
        names[name].add(key)
        if r["ids"].get("pitchapi"):
            owners[r["ids"]["pitchapi"]].add(key)
        for s in r.get("clubs",[]):
            if s.get("status")=="confirmed":
                dated[name,s["club"]].append((key,s["from"],s.get("to")))
    teams = defaultdict(list)
    for key,r in clubs.items():
        if r["ids"].get("pitchapi"):
            teams[r["ids"]["pitchapi"]].append(key)
    def club(tid):
        found=teams.get(tid,[])
        return found[0] if len(found)==1 else None
    verified = defaultdict(list)
    for ref,(day,sides) in sheets.items():
        if review.get("bad-sheet/"+ref,{}).get("active_failure"):
            continue
        verified[day,sides["home"][0],sides["away"][0]].append(sides)
    pitch_names = defaultdict(set)
    for pid,rows in appearances.items():
        for _,home,away,day,_,name,_,sheet in rows:
            if sheet:
                pitch_names[home,away,day,folded(name)].add(pid)

    def assess(pid, choices, obs):
        if pid in blocked or pending[pid].get("rotated_claim"):
            return "existing dispute or rotated claim"
        if len(choices)>1:
            return "multiple stored candidates"
        if not obs:
            return "no dated PitchAPI appearance"
        if not choices:
            if not any(folded(row[5]) in names for row in obs):
                return "no exact primary name in map"
            if not any(club(row[0]) for row in obs):
                return "club has no unique map link"
            for tid,_,_,day,_,name,_,_ in obs:
                if any(start<=day and (not end or day<=end) for _,start,end in dated[folded(name),club(tid)]):
                    return "dated name exists but writer retained no candidate"
            return "no exact name at that club on that date"
        key,=choices
        if key in disputed_targets:
            return "existing dispute or rotated claim"
        person=people.get(key)
        if not person or person.get("merged_into") or person.get("status")!="confirmed":
            return "candidate identity unconfirmed"
        if person["ids"].get("pitchapi") not in (None,pid) or owners[pid]-{key}:
            return "PitchAPI ID already owned"
        if reverse[key]!={pid}:
            return "candidate claimed by multiple review items"
        if any(r.get("kind")=="club-conflict" and r.get("status")!="resolved" and
               (r.get("player")==key or r.get("player")==person["ids"].get("feed")) for r in review.values()):
            return "candidate club history disputed"
        name=folded(person.get("name"))
        if len(name.split())<2 or any(len(t)<2 for t in name.split()) or any(folded(row[5])!=name for row in obs):
            return "full primary name not corroborated"
        if any(dob and person.get("date_of_birth") and dob!=person["date_of_birth"] for *_,dob,_ in obs):
            return "date of birth conflicts"
        on_sheet=[row for row in obs if row[-1]]
        if not on_sheet:
            return "no confirmed PitchAPI sheet"
        for tid,home,away,day,_,_,_,_ in on_sheet:
            if (day,home,away) not in complete_pitch:
                return "incomplete or duplicate PitchAPI fixture"
            home_key,away_key,side=club(home),club(away),club(tid)
            if not side or not home_key or not away_key or home_key==away_key or tid not in (home,away):
                return "club has no unique map link"
            if any(clubs[k].get("status")!="confirmed" or clubs[k].get("merged_into") or
                   clubs[k].get("links",{}).get("pitchapi",{}).get("status")!="confirmed" for k in (home_key,away_key)):
                return "fixture club link unconfirmed"
            registered={k for k,start,end in dated[name,side] if start<=day and (not end or day<=end)}
            if registered!={key}:
                return "dated club spell not unique"
            pair=verified[day,clubs[home_key]["ids"].get("feed"),clubs[away_key]["ids"].get("feed")]
            if len(pair)!=1 or pitch_names[home,away,day,name]!={pid}:
                return "fixture or PitchAPI sheet ambiguous"
            target_side="home" if tid==home else "away"
            hits=[(s,r[0]) for s in ("home","away") for r in pair[0][s][1] if folded(r[1])==name]
            if hits!=[(target_side,person["ids"].get("feed"))]:
                return "private sheet does not uniquely corroborate player"
        return "eligible"

    result=[]
    for pid,row in sorted(pending.items()):
        obs=sorted(appearances.get(pid,()),key=lambda r:(r[3],r[-1],r[5],r[0],r[4]),reverse=True)
        choices=row["candidates"]
        latest=obs[0] if obs else None
        side=club(latest[0]) if latest else None
        result.append({"pitch_id":pid,"reason":assess(pid,choices,obs),
                       "name":latest[5] if latest else " / ".join(sorted(log_names.get(pid,()))) or None,
                       "club":clubs[side].get("name") if side else None,"date":latest[3] if latest else None,
                       "candidates":[{"id":k,"name":people.get(k,{}).get("name")} for k in choices]})
    return result


def sample(rows, count=20):
    groups=defaultdict(list)
    for r in sorted(rows,key=lambda r:hashlib.sha256(("pitchapi-study-v1/"+r["pitch_id"]).encode()).digest()):
        groups[r["reason"]].append(r)
    return [group[i] for i in range(count) for _,group in sorted(groups.items()) if i<len(group)][:count]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",required=True,type=Path)
    parser.add_argument("--golden",required=True,type=Path)
    parser.add_argument("--as-of",required=True,type=date.fromisoformat)
    args=parser.parse_args()
    folder=args.archive/"identity"
    people,clubs,review=[json.loads((folder/(k+".json")).read_bytes()) for k in ("players","clubs","review")]
    sheets=json.loads(gzip.decompress((folder/"verified-lineups.json.gz").read_bytes()))
    cross=json.loads((args.golden/"data/goalscorer/pitchapi/crosswalk.json").read_bytes())
    _,_,_,names=bridge_claims(cross)
    _,obs=observations(args.golden,cross,args.as_of.isoformat())
    blocked=set()
    for ref,r in review.items():
        if r.get("status")=="resolved":continue
        if r.get("kind")=="pitchapi-old-log-collision":blocked.update(r["claimants"])
        if r.get("kind")=="pitchapi-log-bridge":blocked.add(ref.partition("/")[2])
    fixtures=Counter()
    for _,day,_,game,lineups in games(args.golden,args.as_of.isoformat()):
        if all((lineups.get(side) or {}).get("confirmed") is True and lineups[side].get("starters")
               for side in ("home","away")):
            home,away=[game[s].get("team_id") or game[s].get("id") for s in ("home","away")]
            fixtures[day,home,away]+=1
    rows=study(people,clubs,review,sheets,obs,names,blocked,{k for k,n in fixtures.items() if n==1})
    counts=Counter(r["reason"] for r in rows)
    print(json.dumps({"open":len(rows),"would_clear":counts["eligible"],"by_reason":counts,
                      "samples":sample(rows)},sort_keys=True,ensure_ascii=False))


if __name__=="__main__":
    main()
