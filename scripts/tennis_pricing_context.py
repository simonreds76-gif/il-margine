"""Validated ATP context inputs for the existing pricing equations.

No fitting, odds download, signals, database writes or experimental residuals.
One atomic snapshot replaces the three obsolete context lookup tables.
"""
from __future__ import annotations
import argparse
import ast
import csv
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

VERSION = "pricing-context-inputs-v1"
SURFACES = {"1": "Hard", "2": "Clay", "3": "I.hard", "4": "Carpet", "5": "Grass", "6": "Acrylic"}

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for part in iter(lambda: f.read(1024*1024), b""):
            h.update(part)
    return h.hexdigest()

def read(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)

def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            json.dump(value, f, ensure_ascii=False, allow_nan=False)
        os.replace(tmp, path)
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()

def load_module(root):
    path = root / "scripts/refresh-tennis-context-research.py"
    spec = importlib.util.spec_from_file_location("pricing_context_geo", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def venue(t, day, editions, reviewed, stored, geo):
    # The numeric IDs belong to ATP only. Never call this resolver for WTA.
    exact = editions.get(int(t["id"]))
    if exact:
        if any(str(t[k]) != str(exact[k]) for k in ("name", "country", "court_id")):
            raise ValueError("Venue identity changed for ATP edition " + str(t["id"]))
        if exact["valid_from"] <= day <= exact["valid_to"]:
            if exact.get("altitude_m") is None:
                return None, "unresolved_edition", ""
            return float(exact["altitude_m"]), exact["confidence"], exact["venue"]
    # Stored oncourt_tours altitudes are unreviewed and often wrong (Antalya 1,472 m,
    # Yokohama 2,333 m; found 15 Dec 2026), so they are never used: reviewed only.
    return geo.elevation(t, "atp", day, reviewed, {})

def profile_big_set(rows, threshold):
    found = set()
    for r in rows:
        value = r.get("hold_pct")
        if value is None:
            continue
        value = float(value)
        if not 0 <= value <= 1:
            raise ValueError("Invalid service-point percentage")
        if value >= threshold:
            found.add((int(r["player_id"]), str(r["surface"]).strip()))
    return found

def compile_records(games, names, tours, left, big, resolve, as_of, valid_score, phase):
    grouped = {}; conflicts = set(); audit = Counter()
    for g in games:
        try:
            w, l, tid, rnd = (int(g[k]) for k in ("winner_id", "loser_id", "tour_id", "round_id"))
            dt = date.fromisoformat(g["date"])
            if dt >= as_of:
                audit["same_day_or_future"] += 1; continue
            if w == l or w not in names or l not in names:
                audit["non_singles_or_unknown_player"] += 1; continue
            if tid not in tours or str(tours[tid]["court_id"]) not in SURFACES:
                audit["unknown_tour_or_surface"] += 1; continue
            if phase(rnd) is None or not valid_score(g["result"]):
                audit["unfinished_or_invalid"] += 1; continue
            key = (tid, rnd, min(w,l), max(w,l))
            value = (w,l,tid,dt.isoformat(),g["result"])
            if key in grouped:
                if grouped[key] != value:
                    conflicts.add(key)
                else:
                    audit["duplicate_identical"] += 1
            else:
                grouped[key] = value
        except (KeyError, ValueError, TypeError):
            audit["invalid_identity_or_date"] += 1
    for key in conflicts:
        grouped.pop(key, None)
    audit["conflicting_fixtures"] = len(conflicts)
    stats = defaultdict(Counter); locations = {}; missing = Counter(); latest = ""
    for w,l,tid,dt,_ in grouped.values():
        t = tours[tid]; sf = SURFACES[str(t["court_id"])]
        # Day is part of the key: an edition's qualifying date can differ.
        key = (tid,dt)
        if key not in locations:
            locations[key] = resolve(t,dt)
        altitude, status, _ = locations[key]
        if altitude is not None and not -500 <= altitude <= 6000:
            raise ValueError("Invalid venue elevation")
        latest = max(latest,dt); audit["valid_matches"] += 1
        audit["matches_"+status] += 1
        if altitude is None:
            missing[tid] += 1
        for pid, opp, y in ((w,l,1),(l,w,0)):
            s = stats[pid,sf]
            s["matches"] += 1
            if opp in left:
                s["left_n"] += 1; s["left_w"] += y
            if (opp,sf) in big:
                s["big_n"] += 1; s["big_w"] += y
            if altitude is not None and altitude >= 200:
                s["alt_n"] += 1; s["alt_w"] += y
            if altitude is None:
                s["unknown_alt_n"] += 1
    if not latest or (as_of-date.fromisoformat(latest)).days > 7:
        raise ValueError("Completed history is more than seven days old")
    records=[]
    for (pid,sf), s in sorted(stats.items()):
        records.append({"player_id":pid,"surface":sf,**dict(s),
            **{kind+"_pct":s[kind+"_w"]/s[kind+"_n"] if s[kind+"_n"] else None
               for kind in ("left","big","alt")}})
    return records, dict(audit,last_result=latest), missing

def fetch_big_profiles(root):
    """Preserve the live classifier exactly: existing table hold_pct >= .68.

    Do not substitute the research 500-point/rolling historical classifier.
    """
    import requests
    for name in (".env.local","env.local"):
        path = root/name
        if path.exists():
            for line in path.read_text(encoding="utf8").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k,v=line.split("=",1);os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))
    url=os.environ["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/")+"/rest/v1/player_surface_stats"
    key=os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    rows=[]
    with requests.Session() as session:
        session.headers.update(apikey=key, Authorization="Bearer "+key)
        for off in range(0,100000,1000):
            for attempt in range(3):
                r=session.get(url,params={"select":"player_id,surface,hold_pct,match_count,service_pts,updated_at",
                    "order":"player_id.asc,surface.asc","offset":off,"limit":1000},timeout=20)
                if r.status_code not in (429,500,502,503,504) or attempt==2:
                    break
                import time
                time.sleep(attempt+1)
            r.raise_for_status(); chunk=r.json();rows.extend(chunk)
            if len(chunk)<1000:
                break
        else:
            raise ValueError("Profile pagination exceeded bound")
    keys=[(int(r["player_id"]),r["surface"]) for r in rows]
    if not rows or len(keys)!=len(set(keys)):
        raise ValueError("Empty or duplicate service profiles")
    return rows

def freshness(root, as_of):
    now=datetime.now(timezone.utc).timestamp()
    for kind in ("players","tours","games","categories"):
        path=root/f"data/oncourt/{kind}_atp.csv"
        if now-path.stat().st_mtime>96*3600:
            raise ValueError("Source older than 96 hours: "+path.name)
    if as_of != date.today():
        raise ValueError("Production refresh must use today's date")

def profile_freshness(rows, as_of, completed_at):
    # The compatibility upsert does not update updated_at on existing rows.
    # Its contract is written only after BOTH profile-table uploads succeed.
    built=date.fromisoformat(completed_at[:10])
    if not rows or not 0 <= (as_of-built).days <= 9:
        raise ValueError("Weekly service-profile completion record is stale or invalid")
    return {"newest":built.isoformat(),"completed_at":completed_at,
            "source":"successful weekly upload contract file timestamp",
            "database_row_updated_at_is_not_refresh_timestamp":True}

def load_inputs(root, today=None, directory=None, editions_path=None):
    """No silent fallback to old DB data if the production snapshot is bad."""
    today=today or date.today()
    out=Path(directory) if directory else root/"data/tennis-context-live"
    status=json.loads((out/"status.json").read_text(encoding="utf8"))
    if status.get("status")!="READY" or status.get("version")!=VERSION or status.get("as_of")!=today.isoformat():
        raise ValueError("Pricing context refresh missing/failed/stale; run tennis_pricing_context.py")
    path=out/status["snapshot"]
    if path.resolve().parent!=out.resolve() or sha(path)!=status["snapshot_sha256"]:
        raise ValueError("Pricing context snapshot integrity failed")
    data=json.loads(path.read_text(encoding="utf8"))
    if data["as_of"]!=today.isoformat():
        raise ValueError("Snapshot date mismatch")
    if not 0 <= (today-date.fromisoformat(data["profile_freshness"]["newest"])).days <= 9:
        raise ValueError("Snapshot service profiles are stale")
    editions_path=editions_path or root/"config/tennis-context-challenger-editions.json"
    if sha(editions_path)!=data["edition_sha256"] or sha(__file__)!=data["builder_sha256"]:
        raise ValueError("Context builder or venue registry changed; refresh required")
    for name,digest in data["source_hashes"].items():
        if sha(root/name)!=digest:
            raise ValueError("Context source changed after refresh: "+name)
    freshness(root,today)
    left=set(data["left_ids"])
    big={tuple(x) for x in data["big_server_keys"]}
    lookups={k:{} for k in ("left","big","alt")}
    for r in data["records"]:
        for k in lookups:
            if r[k+"_pct"] is not None:
                lookups[k][r["player_id"],r["surface"]]=r[k+"_pct"]
    return data,left,big,lookups

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument("--output",type=Path)
    p.add_argument("--editions",type=Path)
    p.add_argument("--profiles",type=Path,help="Saved read-only profile capture for validation")
    a=p.parse_args(); root=a.root.resolve(); out=a.output or root/"data/tennis-context-live"
    out.mkdir(parents=True,exist_ok=True)
    lock=(out/".refresh.lock").open("a+b")
    try:
        lock.seek(0);lock.write(b"0");lock.flush();lock.seek(0)
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close()
        print("Context refresh already running; refusing concurrent publication")
        return 1
    try:
        as_of=date.today(); freshness(root,as_of)
        model_tree=ast.parse((root/"scripts/oncourt-compute-fair-odds.py").read_text(encoding="utf-8-sig"))
        constants={n.targets[0].id:ast.literal_eval(n.value) for n in model_tree.body
            if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)
            and n.targets[0].id in ("BIG_SERVER_HOLD_PCT","ALTITUDE_THRESHOLD_M")}
        if constants!={"BIG_SERVER_HOLD_PCT":.68,"ALTITUDE_THRESHOLD_M":200}:
            raise ValueError("Pricing thresholds changed; explicitly review data contract")
        sys.path.insert(0,str(root/"scripts"))
        from tennis_event_integrity import completed_score,event_phase
        geo=load_module(root)
        reviewed_path=root/"config/tennis-context-venue-registry.json"
        edition_path=a.editions or root/"config/tennis-context-challenger-editions.json"
        stored_path=root/"data/tennis-ml-research/context-records-v1/stored-atp-tours.json"
        geo.refresh_metadata(root,stored_path)
        sourcepaths=[root/f"data/oncourt/{kind}_atp.csv" for kind in ("players","tours","games","categories")]
        sourcepaths += [reviewed_path,stored_path,root/"scripts/tennis_event_integrity.py",
            root/"scripts/refresh-tennis-context-research.py"]
        profile_contract_path=root/"data/oncourt/player-profile-contract.json"
        sourcepaths.append(profile_contract_path)
        today_path=root/"data/oncourt/today_atp.csv"
        if today_path.exists():
            sourcepaths.append(today_path)
        hashes={str(x.relative_to(root)).replace("\\","/"):sha(x) for x in sourcepaths}
        edition_hash=sha(edition_path)
        profiles=json.loads(a.profiles.read_text()) if a.profiles else fetch_big_profiles(root)
        from tennis_source_contract import VERSION as PROFILE_VERSION
        profile_contract=json.loads(profile_contract_path.read_text(encoding="utf8"))
        if profile_contract.get("source_contract")!=PROFILE_VERSION:
            raise ValueError("Unsupported service-profile completion contract")
        profile_health=profile_freshness(profiles,as_of,
            datetime.fromtimestamp(profile_contract_path.stat().st_mtime,timezone.utc).isoformat())
        current_keys={tuple(k) for k in profile_contract["profile_keys"]}
        profile_health["rows_outside_current_weekly_contract"]=sum(
            (int(r["player_id"]),r["surface"]) not in current_keys for r in profiles)
        atomic(out/"profile-source.json",profiles)
        big=profile_big_set(profiles,.68)
        profile_hash=hashlib.sha256(json.dumps(profiles,sort_keys=True).encode()).hexdigest()
        fingerprint=hashlib.sha256(json.dumps([hashes,edition_hash,profile_hash,sha(__file__),as_of.isoformat()],sort_keys=True).encode()).hexdigest()
        previous={}
        if (out/"status.json").exists():
            previous=json.loads((out/"status.json").read_text())
            if previous.get("status")=="READY" and previous.get("fingerprint")==fingerprint:
                path=out/previous["snapshot"]
                if path.exists() and sha(path)==previous["snapshot_sha256"]:
                    print("Current context inputs verified unchanged; no rebuild needed")
                    return 0
        names={int(r["id"]):r["name"] for r in read(sourcepaths[0]) if "/" not in r["name"]}
        tours={int(r["id"]):r for r in read(sourcepaths[1])}
        left={int(r["player_id"]) for r in read(sourcepaths[3])
              if r.get("cat1","").lower()=="true" and int(r["player_id"]) in names}
        if not left or not big:
            raise ValueError("Empty handedness or big-server source")
        reviewed=json.loads(reviewed_path.read_text())
        edition_rows=json.loads(edition_path.read_text(encoding="utf8"))
        editions={int(r["tour_id"]):r for r in edition_rows}
        if len(editions)!=len(edition_rows):
            raise ValueError("Duplicate edition mapping")
        stored={str(r["id"]):r for r in json.loads(stored_path.read_text())["rows"]}
        resolve=lambda t,d:venue(t,d,editions,reviewed,stored,geo)
        records,audit,missing=compile_records(read(sourcepaths[2]),names,tours,left,big,resolve,as_of,completed_score,event_phase)
        venue_records={}
        for tid,t in tours.items():
            # Resolve the actual edition date, never today's date for old editions.
            day=(t.get("date") or "")[:10]
            if not day:
                continue
            alt,status,place=resolve(t,day)
            venue_records[str(tid)]={"altitude":alt,"status":status,"venue":place,
                "name":t["name"],"court_id":t["court_id"],"date":day,
                "threshold_200m_ambiguous":editions.get(tid,{}).get("threshold_200m_ambiguous",False)}
        current_gaps=[]
        if today_path.exists():
            known={(r["player_id"],r["surface"]):r for r in records}
            for f in read(today_path):
                try:
                    tid=int(f["tour_id"]);t=tours[tid];sf=SURFACES[str(t["court_id"])]
                    p1,p2=int(f["player1_id"]),int(f["player2_id"])
                except (KeyError,ValueError):
                    continue
                if (f.get("result") or "").strip() or p1 not in names or p2 not in names:
                    continue
                if str(t["rank"]) not in ("1","2","3","4"):
                    continue
                issues=[]
                if venue_records.get(str(tid),{}).get("altitude") is None:
                    issues.append("unknown_venue_elevation")
                elif venue_records[str(tid)]["threshold_200m_ambiguous"]:
                    issues.append("terrain_range_crosses_200m_threshold")
                for field in ("player1_id","player2_id"):
                    try:pid=int(f[field])
                    except (KeyError,ValueError):continue
                    row=known.get((pid,sf),{})
                    for kind in ("left","big","alt"):
                        if not row.get(kind+"_n"):
                            issues.append(str(pid)+":no_"+kind+"_history")
                if issues:
                    current_gaps.append({"tour_id":tid,"tournament":t["name"],
                        "player1":names.get(int(f.get("player1_id") or 0)),
                        "player2":names.get(int(f.get("player2_id") or 0)),"gaps":issues})
        if any(sha(root/name)!=digest for name,digest in hashes.items()) or sha(edition_path)!=edition_hash:
            raise ValueError("Source changed during rebuild; retain last good generation")
        payload={"version":VERSION,"as_of":as_of.isoformat(),"source_hashes":hashes,
            "profile_freshness":profile_health,
            "edition_sha256":edition_hash,"profiles_sha256":profile_hash,"builder_sha256":sha(__file__),
            "profile_source_dates":{"oldest":min(str(r.get("updated_at") or "") for r in profiles),
                "newest":max(str(r.get("updated_at") or "") for r in profiles)},
            "left_ids":sorted(left),"big_server_keys":sorted(big),"records":records,"venues":venue_records,
            "audit":audit,"current_gaps":current_gaps,
            "definitions":{"scope":"ATP live match-odds engine; WTA research remains separate",
                "surface":"Hard and I.hard remain separate, matching live court names",
                "history":"All valid completed singles strictly before today, including qualifying",
                "left":"OnCourt categories cat1=True, same source as live hand-reference loader",
                "big":"Same live classifier: current player_surface_stats.hold_pct >= 0.68; all prior matches against those classified opponents. Not the experimental 500-point chronological classifier.",
                "altitude":"Existing 200m threshold, reviewed editions and venues only; unreviewed stored altitudes ignored",
                "formula":"No change to raw win fractions, pricing coefficients, caps, calibration or selection gates"}}
        name="snapshot-"+fingerprint[:16]+".json"
        atomic(out/name,payload)
        # Status switches last. Failed/interrupted refresh cannot expose partial data.
        atomic(out/"status.json",{"status":"READY","version":VERSION,"as_of":as_of.isoformat(),
            "generated_at":datetime.now(timezone.utc).isoformat(),"fingerprint":fingerprint,
            "snapshot":name,"snapshot_sha256":sha(out/name),"previous_snapshot":previous.get("snapshot"),
            "audit":audit,"records":len(records),"current_gap_count":len(current_gaps)})
        atomic(out/"gaps.json",{"as_of":as_of.isoformat(),"current":current_gaps,
            "historical_missing_venues":[{"tour_id":tid,"tournament":tours[tid]["name"],"matches":n}
                for tid,n in sorted(missing.items())]})
        # Retain current and immediately previous generations, not daily bulk copies.
        keep={name,previous.get("snapshot"),previous.get("last_good_snapshot")}
        for old_path in out.glob("snapshot-*.json"):
            if (old_path.name not in keep and re.fullmatch(r"snapshot-[0-9a-f]{16}\.json",old_path.name)
                    and old_path.resolve().parent==out.resolve() and not old_path.is_symlink()):
                old_path.unlink()
        print(json.dumps({"status":"READY","records":len(records),"left_ids":len(left),
            "big_server_keys":len(big),"current_gaps":len(current_gaps),"audit":audit}))
        return 0
    except Exception as exc:
        old=json.loads((out/"status.json").read_text()) if (out/"status.json").exists() else {}
        atomic(out/"status.json",{"status":"FAILED","version":VERSION,
            "checked_at":datetime.now(timezone.utc).isoformat(),"error":type(exc).__name__+": "+str(exc)[:220],
            "last_good_snapshot":old.get("snapshot",old.get("last_good_snapshot"))})
        print("Context refresh failed:",type(exc).__name__,str(exc)[:220])
        return 1
    finally:
        lock.close()

if __name__=="__main__":
    raise SystemExit(main())
