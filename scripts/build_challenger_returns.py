"""Build the separate public Challenger singles index from paired odds and verified results."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

from challenger_result_match import edition_links, recover
from return_atlas_identity import source_player_id
from vbt_price_integrity import pair, suspicious_close

COURTS = {"1":"outdoor-hard", "2":"clay", "3":"indoor-hard", "5":"grass"}
SURFACES = list(COURTS.values())

def normal(value):
    return "".join(ch for ch in unicodedata.normalize("NFKD",value.casefold().replace("ø","o")) if ch.isalnum())

def rows(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream,delimiter=delimiter)

def score(value):
    value = re.sub(r"\(\d+\)", "", value.strip())
    if not re.fullmatch(r"\d+-\d+(?:\s+\d+-\d+){1,2}", value):
        return ()
    return tuple(tuple(map(int, s.split("-"))) for s in value.split())

def finished(sets):
    wins = [0, 0]
    for a,b in sets:
        hi,lo=max(a,b),min(a,b)
        if max(wins)==2 or not (hi==6 and lo<=4 or hi==7 and lo in (5,6) or hi>7 and hi-lo==2):
            return False
        wins[int(b>a)] += 1
    return wins[0]==2 and wins[1]<2

def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()

CAPTURE_BASIS = "Il Margine capture"

def reviewed_captures():
    path = Path(__file__).resolve().parents[1] / "config/challenger-prematch-20261130.json"
    return json.loads(path.read_bytes())

def checked_captures(records):
    review = reviewed_captures()
    for mid, expected in review.items():
        record = records.get(mid)
        if (not record or record[0] != expected['date'] or record[-1] != expected['score']
                or record[5] != 0 or record[7] != CAPTURE_BASIS
                or list(record[3:5]) != expected['odds']):
            raise ValueError(f"Reviewed pre-match capture missing or changed: {mid}")
    fingerprint = sha256(compact(sorted((mid, records[mid]) for mid in review))).hexdigest()
    return set(review), fingerprint

def keep_player(pid, native_id, atlas, public):
    """A player stays under the id he is already public with when the odds source starts to list him."""
    archive_id = "oc-" + native_id
    return archive_id if archive_id in public or archive_id in atlas and pid not in atlas else pid


def build(native, cache, output, as_of, public_players=frozenset()):
    manifest=json.loads((output/"src/data/return-atlas-release.json").read_bytes())
    first_year=min(manifest["years"])
    people={r["id"]:r for r in rows(native/"players_atp.csv") if r["name"] and "/" not in r["name"]}
    tours={r["id"]:r for r in rows(native/"tours_atp.csv") if r["rank"]=="1" and r["court_id"] in COURTS}
    games=defaultdict(list)
    seen_native=set(); results_through=None
    eligible=Counter()
    denominators=Counter()
    atp=json.loads((output/"public"/manifest["indexUrl"].lstrip("/")).read_bytes())
    published={p["id"]:p for p in atp["players"]}
    joined=[]
    rejects=Counter()
    for g in rows(native/"games_atp.csv"):
        day=g["date"]
        t=tours.get(g["tour_id"])
        w,l=g["winner_id"],g["loser_id"]
        if not t or not str(first_year)<=day<=as_of or w==l or w not in people or l not in people or int(g["round_id"])<4:
            continue
        settled=score(g["result"])
        if not finished(settled):
            continue
        fixture=(g["tour_id"],g["round_id"],w,l,day)
        if fixture in seen_native: raise ValueError("Duplicate native Challenger fixture")
        seen_native.add(fixture)
        results_through=max(results_through or day,day)
        key=(normal(t["name"]),g["round_id"],normal(people[w]["name"]),normal(people[l]["name"]))
        games[key].append((g,t,settled))
        s=COURTS[t["court_id"]]
        denominators[day[:4]]+=1
        for pid in (w,l):
            eligible[pid,day[:4],s]+=1
    identity=defaultdict(set)
    reverse=defaultdict(set)
    for year in range(first_year,int(as_of[:4])+1):
        raw = [r for r in rows(cache/f"valuebetennis-{year}.csv",";")
               if r["genre"]=="atp" and r["categorie"]=="Challenger" and int(r["tour"])>=4 and r["date"][:10]<=as_of]
        editions=edition_links(raw,games,normal,score)
        for r in raw:
            o=pair(r,"ouverture" if year==2021 else "cloture")
            if not o or year!=2021 and suspicious_close(r):
                rejects["missing or flagged odds"]+=1
                continue
            a,b=r["joueur1_id"],r["joueur2_id"]
            win=r["vainqueur_id"]
            if win not in (a,b) or a==b:
                rejects["winner identity"]+=1
                continue
            home=win==a
            w,l=(r["joueur1"],r["joueur2"]) if home else (r["joueur2"],r["joueur1"])
            key=(normal(r["tournoi"]),r["tour"],normal(w),normal(l))
            raw_score=score(r["score"])
            oriented=raw_score if home else tuple((y,x) for x,y in raw_score)
            day=date.fromisoformat(r["date"][:10])
            hits=[(g,t) for g,t,ss in games.get(key,()) if abs((date.fromisoformat(g["date"])-day).days)<=1 and ss in (oriented,raw_score)]
            if not hits:
                hits=recover(r,games.get(key,()),day,editions)
            if len(hits)!=1:
                rejects["unverified fixture or score"]+=1
                continue
            g,t=hits[0]
            surface=COURTS[t["court_id"]]
            if {"dur":"outdoor-hard","terre battue":"clay","gazon":"grass","dur intérieur":"indoor-hard","dur int\ufffdrieur":"indoor-hard"}.get(r["surface"])!=surface:
                rejects["surface disagreement"]+=1
                continue
            gkey=(g["tour_id"],g["round_id"],g["winner_id"],g["loser_id"],g["date"])
            pair_ids=(g["winner_id"],g["loser_id"]) if home else (g["loser_id"],g["winner_id"])
            try:
                ids=[source_player_id(raw,n) for raw,n in zip((a,b),pair_ids)]
            except ValueError:
                rejects["conflicting player identity"]+=1
                continue
            for pid,native_id in zip(ids,pair_ids):
                pid=keep_player(pid,native_id,published,public_players)
                identity[native_id].add(pid)
                reverse[pid].add(native_id)
            joined.append((gkey,r["match_id"],pair_ids,o,home,surface,t["name"],g["result"],year))
    # A subsequently supplied archive price must not replace a reviewed entry.
    supplements = reviewed_captures()
    def fixture_id(key):
        return "ch-"+sha256(compact(key)).hexdigest()[:20]
    joined = [j for j in joined if fixture_id(j[0]) not in supplements]
    for group in games.values():
        for g,t,_ in group:
            w,l = g['winner_id'],g['loser_id']
            key = (g['tour_id'],g['round_id'],w,l,g['date'])
            mid = fixture_id(key)
            capture = supplements.get(mid)
            if capture is None:
                continue
            if capture['date'] != g['date'] or capture['score'] != g['result']:
                raise ValueError(f"Reviewed result changed: {mid}")
            for native_id in (w,l):
                if not identity[native_id]:
                    # Use the result identity where a player has no established odds archive ID.
                    pid = "oc-" + native_id
                    matches_by_name = [p['id'] for p in published.values()
                                       if normal(p['name']) == normal(people[native_id]['name'])]
                    if matches_by_name and matches_by_name != [pid]:
                        raise ValueError(f"Unresolved published ATP player alias in {mid}")
                    identity[native_id].add(pid)
                    reverse[pid].add(native_id)
            joined.append((key,mid,(w,l),capture['odds'],True,COURTS[t['court_id']],
                           t['name'],g['result'],int(g['date'][:4])))
    # Ambiguous duplicates and identity conflicts must never create extra bets.
    gcounts=Counter(j[0] for j in joined)
    scounts=Counter(j[1] for j in joined)
    player_idx={}; players=[]; matches=[]; events={}; scores={}; priced=defaultdict(list)
    def player(native_id):
        if native_id not in player_idx:
            p=people[native_id]; pid=next(iter(identity[native_id]))
            i=player_idx[native_id]=len(players)
            players.append(dict(id=pid,name=p["name"],country=p["country"],index=i,
                                initials="".join(part[0] for part in p["name"].split()[:2])))
        return player_idx[native_id]
    for gkey,sid,ids,o,home,s,event,result,year in sorted(joined,key=lambda j:(j[0][-1],j[0])):
        if gcounts[gkey]!=1 or scounts[sid]!=1 or any(len(identity[n])!=1 or len(reverse[next(iter(identity[n]))])!=1 for n in ids):
            rejects["duplicate or ambiguous identity"]+=1
            continue
        mid="ch-"+sha256(compact(gkey)).hexdigest()[:20]
        day=gkey[-1]; priced[day[:4]].append(day)
        matches.append([mid,day,player(ids[0]),player(ids[1]),*o,0 if home else 1,SURFACES.index(s),2 if mid in supplements else (0 if year==2021 else 1),
                        events.setdefault(event,len(events)),scores.setdefault(result,len(scores))])
    assert matches and len({m[0] for m in matches})==len(matches)
    def date_pair(data, roster):
        return {(m[1],*sorted((roster[m[2]]["id"],roster[m[3]]["id"]))) for m in data}
    if date_pair(matches,players) & date_pair(atp["matches"],atp["players"]):
        raise ValueError("A date and player pair appears in both tours; manual review required")
    coverage={y:dict(accepted=len(priced[y]),archive_completed_main_draw_matches=n,
                     first=min(priced[y],default=None),last=max(priced[y],default=None)) for y,n in sorted(denominators.items())
              if priced[y] or y<as_of[:4]}          # a season the odds source has not published yet is left out
    metadata=dict(matches=len(matches),players=len(players),years=[int(y) for y in coverage],through=max(m[1] for m in matches),resultsThrough=results_through,coverage=coverage)
    data=dict(schema=1,tour="Challenger",metadata=metadata,players=players,surfaces=SURFACES,
              sources=["Opening odds","Last recorded pre-match",CAPTURE_BASIS],events=list(events),scores=list(scores),matches=matches,
              eligible=[[player_idx[n],y,SURFACES.index(s),v] for (n,y,s),v in eligible.items() if n in player_idx and y in coverage])
    checked_captures(fixture_records(data))
    content=compact(data)
    version=sha256(content).hexdigest()[:14]
    url=f"/return-atlas/challenger/{version}.json"
    dest=output/"public"/url[1:]; dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(content)
    pointer=dict(indexUrl=url,version=version,checkedAt=as_of,**metadata)
    (output/"src/data/challenger-atlas-release.json").write_bytes(compact(pointer)+b"\n")
    (output/"public/return-atlas/challenger-release.json").write_bytes(compact(pointer)+b"\n")
    print("Challenger",len(matches),len(players),metadata["through"],len(content),"bytes",dict(rejects))

def fixture_records(data):
    players, events, scores = data['players'], data['events'], data['scores']
    return {m[0]:(m[1],players[m[2]]['id'],players[m[3]]['id'],m[4],m[5],m[6],data['surfaces'][m[7]],
                  data['sources'][m[8]],events[m[9]],scores[m[10]]) for m in data['matches']}


def checked_recovery(records):
    path = Path(__file__).resolve().parents[1] / 'config/challenger-recovery-20261130.json'
    review = json.loads(path.read_bytes())
    ids = set(review['ids'])
    if not ids.issubset(records):
        raise ValueError('Previously verified Challenger recovery is incomplete')
    digest = sha256(compact(sorted((mid,records[mid]) for mid in ids))).hexdigest()
    if digest != review['sha256']:
        raise ValueError('Verified Challenger recovery changed')
    return ids, digest


def validate_preserved(previous, current):
    old, new = fixture_records(previous), fixture_records(current)
    if len(new) != len(current['matches']) or any(new.get(k)!=v for k,v in old.items()):
        raise ValueError('Previously published Challenger result or odds changed; review the candidate')
    additions = new.keys()-old.keys()
    if len(additions)>400:
        reviewed, _ = checked_recovery(new)
        captures, _ = checked_captures(new)
        if len(additions-reviewed-captures)>400:
            raise ValueError('Challenger backfill exceeds the automatic release size')

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for arg in ("native","cache","output"): parser.add_argument(arg,type=Path)
    parser.add_argument("as_of")
    build(**vars(parser.parse_args()))
