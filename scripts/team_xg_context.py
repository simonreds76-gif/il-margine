"""Join verified published team xG to prospective model inputs, never to settlements."""
import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from football_team_names import football_form_team_key as club

POLICY = "published-team-xg-v1"
# Clubs whose feed name does not reduce to our name for them, by their id in the feed. Until 28 Dec 2026 every match
# of these four was left without xG. The other 92 clubs of the five leagues join by name (checked by id that day).
OUR_NAMES = {93: "Mainz", 105: "Brest", 106: "Lille", 1400: "Santander"}


def time_utc(text):
    d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("Missing observation timezone")
    return d.astimezone(timezone.utc)


def numeric(value):
    return type(value) in (int,float) and math.isfinite(value) and value >= 0


def identity(league, day, home, away):
    return (league,day,club(home),club(away))


def load_context(now):
    path = os.environ.get("FOOTBALL_TEAM_XG_FILE")
    if not path:
        return {}, ""
    raw = Path(path).read_bytes()
    doc = json.loads(raw)
    if doc["policy"] != POLICY:
        raise ValueError("Unknown team xG contract")
    index = {}
    used = defaultdict(set)
    for f in doc["records"]:
        f = dict(f, home=OUR_NAMES.get(f.get("home_id"), f["home"]), away=OUR_NAMES.get(f.get("away_id"), f["away"]))
        if not (numeric(f["home_xg"]) and numeric(f["away_xg"])):
            raise ValueError("Invalid team xG")
        kick, seen = time_utc(f["kickoff"]),time_utc(f["seen"])
        if seen > now or seen < kick or kick >= now:
            continue
        day = kick.date().isoformat()
        k = identity(f["league"],day,f["home"],f["away"])
        for t in k[2:]:
            used[k[:2]+(t,)].add(k)
        if k in index:
            index[k] = None  # duplicate identities fail closed
        else:
            index[k] = f
    unique = {k:f for k,f in index.items() if f and k[2] and k[3] and k[2] != k[3] and
              all(len(used[k[:2]+(t,)])==1 for t in k[2:])}
    return unique,hashlib.sha256(raw).hexdigest()


def count_view(rows, context):
    """Preserve original result inputs. Replace only xG on reciprocal verified pairs."""
    if not context:
        return rows,0
    groups = defaultdict(list)
    occupied = defaultdict(set)
    for i,r in enumerate(rows):
        k = identity(r["league"],r["date"],r["home_team"],r["away_team"])
        if k in context:
            groups[k].append((i,r))
        for team in k[2:]:
            occupied[k[:2]+(team,)].add(k)
    result = list(rows)
    matched = 0
    for k, pair in groups.items():
        if len(pair)!=2 or set(r["venue"] for _,r in pair)!={"home","away"} or any(
            len(occupied[k[:2]+(team,)])!=1 for team in k[2:]):
            continue
        f = context[k]
        valid = True
        additions = []
        for idx,r in pair:
            home = r["venue"]=="home"
            a,b = ("home","away") if home else ("away","home")
            try:
                valid &= (club(r["team"])==club(f[a]) and club(r["opponent"])==club(f[b])
                          and float(r["goals_for"])==f[a+"_goals"] and float(r["goals_against"])==f[b+"_goals"])
            except (TypeError,ValueError,KeyError):
                valid=False
            additions.append((idx,dict(r,xg_for=str(f[a+"_xg"]),xg_against=str(f[b+"_xg"]),xg_source=POLICY)))
        if valid:
            matched+=1
            for idx,row in additions:
                result[idx]=row
    return result,matched


def scorer_summary(summary, past, context, league, name, day, decay, window=20):
    """Replace only xG and xGA means in the current scorer's club context.

    Historical player shots, npxG, weights, penalty counts and number of
    player-log games stay intact. A new final can extend only the xG series.
    """
    if not summary or not context:
        return summary
    team = club(name)
    history = {}
    for d,opponent,home,team_xg,team_xga in past:
        if d < day:
            history[d] = (club(opponent),home,team_xg,team_xga)
    used=0
    for (lg,d,h,a),f in context.items():
        if lg!=league or d>=day or team not in (h,a):continue
        home = team==h
        opponent = a if home else h
        old = history.get(d)
        if old and old[:2]!=(opponent,home):continue
        history[d]=(opponent,home,f["home_xg"] if home else f["away_xg"],f["away_xg"] if home else f["home_xg"])
        used+=1
    if not used:return summary
    recent=sorted(history.items())[-window:]
    result=dict(summary)
    for idx,field in ((2,"xg_per_match"),(3,"xga_per_match")):
        pairs=[(r[idx],decay**(len(recent)-j-1)) for j,(_,r) in enumerate(recent) if numeric(r[idx])]
        if pairs:result[field]=sum(v*w for v,w in pairs)/sum(w for _,w in pairs)
    return result


def write_count_view(base, output, now):
    """Write a disposable publisher input without touching the registered input or source CSV."""
    base, output = Path(base), Path(output)
    if base.resolve() == output.resolve():
        raise ValueError("The forecast view must have a separate path")
    context, _ = load_context(now)
    if not context:
        return 0
    with base.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames
        if not fields or not {"xg_for","xg_against","xg_source"}.issubset(fields):
            raise ValueError("Unexpected team history columns")
        rows, matched = count_view(list(reader), context)
    if matched:
        with output.open("x", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    return matched


def publish_vnext():
    root = Path(__file__).resolve().parents[1]
    command = [sys.executable, str(root/"scripts"/"publish-football-vnext-shadow.py")]
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP")) as temp:
        view = Path(temp)/"team-match-base.csv"
        try:
            matched = write_count_view(root/"data"/"football-form"/"team-match-base.csv", view, datetime.now(timezone.utc))
        except (KeyError, TypeError, ValueError, OSError, csv.Error) as error:
            print(f"::warning::Team xG view unavailable ({type(error).__name__}); using the existing team history.", flush=True)
            matched = 0
        if matched:
            command.extend(["--team-base", str(view)])
        print(f"Published team xG applied to {matched} matched fixtures in the forecast input.", flush=True)
        subprocess.run(command, cwd=root, check=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["--publish-vnext"]:
        raise SystemExit("Expected --publish-vnext")
    publish_vnext()
