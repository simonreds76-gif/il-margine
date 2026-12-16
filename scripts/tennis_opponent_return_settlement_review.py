"""Check the two sealed Turin contracts against the native result and box-score rows."""
import csv
import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from tennis_opponent_return_forward import RELATIVE, encoded, grade_match, now, records
from tennis_settlement_evidence import game_key
from tennis_indoor_paper import game_index
from tennis_hardcourt_scout import atomic

SEALED={
    "21364|8|22807|68074":"51d4a996ef09f4878f8b19fc582338317d35131bc8048ccfd63e75ee274b5ed4",
    "21364|8|29939|67546":"61507f50f78bae21ec9cd15028c4f0e777af280065389c5c057527df165a1ac3",
}

def check_box(r,out,evidence,rows):
    """Use reciprocal return points as an independent arithmetic check."""
    if not rows:
        raise ValueError("no matching native box score")
    if hashlib.sha256(encoded(rows)).hexdigest()!=evidence["rows_sha256"]:
        raise ValueError("native box source changed since settlement")
    actual=evidence["actual"]
    for row in rows:
        if row["winner_id"]!=out["winner_id"] or game_key(row)!=r["fixture_key"]:
            raise ValueError("winner or fixture disagreement")
        for i,pid in enumerate(r["players"]):
            own,opp=("w_","l_") if pid==row["winner_id"] else ("l_","w_")
            faced=int(row[opp+"rpwof"])
            won=faced-int(row[opp+"rpw"])
            if not (faced==int(row[own+"fsof"])==actual[i]["total"] and
                    won==int(row[own+"w1s"])+int(row[own+"w2s"])==actual[i]["won"]):
                raise ValueError("service and return point counts disagree")
    return [{"player":name,**s} for name,s in zip(r["names"],actual,strict=True)]

def review(root):
    root=Path(root)
    folder=root/RELATIVE
    target=folder/"turin-verification.json"
    if not (folder/"research.sqlite3").is_file():
        return
    if target.exists() and json.loads(target.read_bytes()).get("both_verified"):
        return
    with closing(sqlite3.connect((folder/"research.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("begin")
        forecasts,results,stats=(records(db,t) for t in ("forecast","result","service"))
    terminal=SEALED.keys() & results.keys()
    games=game_index(root,terminal) if terminal else {}
    boxes=defaultdict(list)
    if terminal & stats.keys():
        with (root/"data/oncourt/stat_atp.csv").open(encoding="utf-8-sig",newline="") as stream:
            for row in csv.DictReader(stream):
                k=game_key(row)
                if k in terminal:
                    boxes[k].append(row)
    verified={}
    for key,pin in SEALED.items():
        r=forecasts.get(key)
        if r is None or hashlib.sha256(encoded(r)).hexdigest()!=pin:
            verified[key]={"state":"review_required","reason":"frozen forecast checksum mismatch"}
            continue
        item={"players":r["names"],"scheduled":r["quote"]["scheduled_start"],"odds":r["odds"],"forecast_sha256":pin,"state":"awaiting_result"}
        verified[key]=item
        if key not in terminal:
            continue
        out=results[key]
        rechecked=grade_match(r,games.get(key,[]),root,now())
        if any(rechecked.get(k)!=out.get(k) for k in ("status","score","winner_id","source_row_sha256")):
            item.update(state="review_required",reason="settled and current native result disagree")
            continue
        item.update(score=out.get("score"),winner_id=out.get("winner_id"),source_row_sha256=out.get("source_row_sha256"))
        item["arms"]={}
        for arm,a in r["arms"].items():
            side=a["selection"]
            stake=int(out["status"]=="settled" and side is not None)
            win=stake and r["players"][side]==out["winner_id"]
            item["arms"][arm]={"stake":stake,"profit":(r["odds"][side]-1 if win else -1) if stake else 0,"forecast_serve":a["serve"]}
        if out["status"]=="void":
            item["state"]="verified_void"
        elif key not in stats:
            item["state"]="result_verified_waiting_for_box"
        else:
            try:
                item["service_points"]=check_box(r,out,stats[key],boxes[key])
                item["state"]="verified"
            except ValueError as exc:
                item.update(state="review_required",reason=str(exc))
    atomic(target,{"checked_at":now().isoformat(),"fixtures":verified,"both_verified":all(i["state"] in ("verified","verified_void") for i in verified.values())})


def settle_and_review(root):
    from tennis_opponent_return_forward import automatic
    if not (Path(root)/RELATIVE/"registration.json").is_file():
        return
    automatic(root,settlement=True)
    review(root)
