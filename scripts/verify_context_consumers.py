"""Read only the genuine runtime's model inputs for the bounded release fixture."""
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from goalkeeper_saves_live import load_team_histories
from football_shots_inputs import load_for_capture
from team_xg_context import load_context, scorer_summary

root=Path.cwd()
now=datetime.now(timezone.utc)
path=root/"data/football-form/team-match-base.csv"
before=hashlib.sha256(path.read_bytes()).hexdigest()
ctx,fingerprint=load_context(now)
assert len(ctx)==1
f,=ctx.values()
assert (f["home"],f["away"],f["home_xg"],f["away_xg"])==("Torino","Lazio",1.10,2.43)
def selected(rows):
    r,=[r for r in rows if r["date"]=="2026-11-28" and r["venue"]=="home" and r["home_team"]=="Torino" and r["away_team"]=="Lazio"]
    assert (float(r["xg_for"]),float(r["xg_against"]))==(1.10,2.43)
    return r
keeper=selected(load_team_histories(path,context=ctx)["torino"])
shots,status,raw=load_for_capture(root,now,path)
selected(shots)
assert status["team_context_sha256"]==fingerprint and status["team_context_matches"]==1
rawrow,=[r for r in raw if r["date"]=="2026-11-28" and r["venue"]=="home" and r["team"]=="Torino"]
assert all(keeper[k]==rawrow[k] for k in ("goals_for","goals_against","shots_for","shots_against","sot_for","sot_against"))
scorer=scorer_summary({"npxg_per_match":1.0},[],ctx,"serie-a","Torino",now.date().isoformat(),0.9)
assert scorer==dict(npxg_per_match=1.0,xg_per_match=1.1,xga_per_match=2.43)
assert hashlib.sha256(path.read_bytes()).hexdigest()==before
print("Verified both team sides at keeper, shots and scorer-context inputs; original result file retained.")
