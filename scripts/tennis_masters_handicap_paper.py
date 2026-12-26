"""Forward-only outdoor-hard Masters handicap comparison on existing Pinnacle receipts."""
from collections import Counter
from contextlib import closing, ExitStack
from datetime import datetime, timedelta
import ast
import hashlib
import inspect
import json
import math
from pathlib import Path
import sqlite3
from types import SimpleNamespace

from tennis_hardcourt_scout import atomic, fixture_key, immutable, locked
from tennis_indoor_paper import game_index
from tennis_first_return_paper import handicap, identity_context, quote_for, quote_identity, saved_quotes
from tennis_match_shape import decision, settings
from tennis_match_shape_j1 import solve
from tennis_match_shape_kernel import complete_score, contract, joint, marginal, tilt
from tennis_opponent_return_forward import Replay, encoded, fingerprints, grade_match, latest_packet, native_state, now, read, require, utc

PATH = Path("data/tennis-ml-research/match-shape-v1/hard-masters-handicap-v1")
PROTOCOL = Path("config/hard-masters-handicap-paper-v1.json")
# Freeze the numerical dependencies, allowing independent collector and reporting repairs.
NUMERICS = {"scripts/tennis_masters_handicap_paper.py":("price_shapes","grade_arms","POLICY"),
            "scripts/tennis_match_shape.py":("decision",),
            "scripts/tennis_match_shape_kernel.py":("joint","tilt","marginal","contract"),
            "scripts/tennis_match_shape_j1.py":("solve",),
            "scripts/matchup_model.py":("MatchupStats","compute_matchup_point_probs","SURFACE_AVG","DEFAULT_SURFACE_AVG"),
            "scripts/handicap_probs.py":("set_score_distribution",),
            "src/lib/tennis_prob.py":("prob_game","prob_tiebreak","prob_match_best_of_3"),
            "scripts/tennis_opponent_return_forward.py":("point_pair",)}
POLICY = {"minimum_ev": .10, "minimum_probability_edge": .05}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pins(root):
    result={"protocol":digest(encoded(read(root/PROTOCOL)))}
    for path,expected in NUMERICS.items():
        nodes={}
        for node in ast.parse((root/path).read_text(encoding="utf-8-sig")).body:
            if isinstance(node,(ast.FunctionDef,ast.ClassDef)):
                nodes[node.name]=node
            elif isinstance(node,ast.Assign):
                for target in node.targets:
                    if isinstance(target,ast.Name):
                        nodes[target.id]=node
        queue=list(expected)
        chosen={}
        while queue:
            name=queue.pop()
            if name in chosen:
                continue
            node=nodes[name]
            chosen[name]=ast.dump(node,include_attributes=False)
            queue.extend(n.id for n in ast.walk(node) if isinstance(n,ast.Name) and n.id in nodes and n.id not in chosen)
        result[path]=digest(encoded(chosen))
    return result


def register(root):
    folder=root/PATH
    with locked(folder):
        target=folder/"registration.json"
        if target.exists():
            return read(target)
        entry={"registered_at":now().isoformat(),"protocol":read(root/PROTOCOL),"frozen_files":pins(root),"real_stake":0}
        immutable(target,entry)
        return entry


def connect(folder):
    db=sqlite3.connect(folder/"paper.sqlite3",timeout=10)
    db.execute("pragma foreign_keys=on")
    db.execute("create table if not exists forecast (id text primary key, quote_token text unique not null, record blob not null)")
    db.execute("create table if not exists result (id text primary key references forecast(id), record blob not null)")
    return db


def eligible(row):
    return row.get("official_category")=="Masters 1000" and row.get("surface")=="Hard" and row.get("best_of")==3


def price_shapes(venue_pair, neutral_pair, match_win, line):
    raw=joint(*venue_pair)
    anchor=tilt(raw,match_win,0)
    try:
        solved=solve(match_win,sum(neutral_pair)/2)
    except ValueError as exc:
        if str(exc)!="market_winner_solve_failed":
            raise
        solved=None
    candidate=tilt(joint(*solved),match_win,0) if solved is not None else anchor
    probs={}
    for name,dist in (("anchor",anchor),("candidate",candidate)):
        mass=math.fsum(v for (win,m,t),v in dist.items() if win)
        require(abs(mass-match_win)<1e-12,"match-winner anchor mismatch")
        probs[name]=contract(marginal(dist,1),"handicap",line)
    return probs,solved


def grade_arms(probs, terms):
    arms={}
    for name,p in probs.items():
        require(all(math.isfinite(v) and 0<=v<=1 for v in p) and abs(sum(p)-1)<1e-9 and p[1]<1,"invalid spread distribution")
        arms[name]={"probabilities":list(p),**decision(p,terms,POLICY)}
    return arms


def production_allows_handicap(model, issued_probability, markets):
    """Run the deployed BO3 moneyline guard on the very same quote and orientation."""
    tree=ast.parse(inspect.getsource(model.main))
    guards=[node for node in ast.walk(tree) if isinstance(node,ast.If)
            and isinstance(node.test,ast.BoolOp)
            and {n.id for n in ast.walk(node.test) if isinstance(n,ast.Name)}=={"pin_ml_odds1","pin_ml_odds2"}
            and any(isinstance(n,ast.Continue) for n in ast.walk(node))]
    require(len(guards)==1,"production moneyline guard changed")
    loop=ast.parse("for _ in (1,):\n    allowed = True").body[0]
    loop.body.insert(0,guards[0])
    ml=markets.get("ml") or {}
    context=dict(pin_ml_odds1=ml.get("odds1",0),pin_ml_odds2=ml.get("odds2",0),
                 p1_win_prob=issued_probability,args=SimpleNamespace(bo5_only=False),allowed=False)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[loop],type_ignores=[])),"<production-moneyline-guard>","exec"),
         dict(vars(model)),context)
    return context["allowed"]


def production_price(row,quote,model,config,calibration):
    terms=quote["markets"]["handicap"]
    request={**terms,"league":"ATP"}
    try:
        probabilities=handicap(row,request,model,config,calibration)
        source="issued serve pair"
    except ValueError as exc:
        if str(exc)!="production_handicap_requires_reverse_solve":
            raise
        inputs=row["opportunity_diagnostics"]
        centre=inputs["venue_spw"]
        if centre is None:
            require(not inputs["cpi_used_in_totals"],"unverified production reverse-solve centre")
            centre=inputs["spw_center"]
        pair=model._solve_spw_for_match_prob(row["p1_win_prob"],centre,"bo3")
        probabilities=handicap({**row,"p_a":pair[0],"p_b":pair[1]},request,model,config,calibration)
        source="deployed reverse solve"
    allowed=production_allows_handicap(model,row["p1_win_prob"],quote["markets"])
    return probabilities,allowed,source


def capture(root,db,reg,clock):
    path=latest_packet(root,clock)
    packet=read(path)
    require(digest(encoded(packet["rows"]))==packet["payload_sha256"],"forecast checksum mismatch")
    rows=[r for r in packet["rows"] if eligible(r)]
    coverage={"checked_at":clock.isoformat(),"packet_at":packet["captured_at"],"eligible_rows":len(rows),"fixtures":[]}
    if not rows:
        coverage["state"]="NO_ELIGIBLE_FIXTURES"
        return coverage
    require(pins(root)==reg["frozen_files"],"registered method changed; review required")
    opened=utc(reg["registered_at"])
    require(utc(packet["captured_at"])>=opened,"no post-registration forecast yet")
    native=native_state(root)
    ctx=identity_context(root)
    prices,hashes=saved_quotes(root,clock)
    keys=Counter(fixture_key(r) for r in rows)
    games=game_index(root,set(keys))
    fitted=None
    chosen=[]
    for row in rows:
        key=fixture_key(row)
        note={"fixture":key,"players":[row["player1"],row["player2"]]}
        coverage["fixtures"].append(note)
        if db.execute("select 1 from forecast where id=?",(key,)).fetchone():
            note["state"]="previously captured"
            continue
        try:
            require(keys[key]==1 and not games.get(key),"duplicate forecast or fixture already played")
            ids=[str(row["player1_id"]),str(row["player2_id"])]
            entries=native.get((str(row["tour_id"]),str(row["round_id"]),tuple(sorted(ids))),[])
            require(len(entries)==1,"current draw unresolved")
            entry=entries[0]
            require(not entry["result"].strip() and all(str(entry[k]).strip().lower() not in ("1","true","yes","-1")
                    for k in ("complete","live")),"draw already started")
            q=quote_for(row,prices,ctx)
            require("handicap" in q["markets"],"missing two-sided handicap")
            start=utc(q["scheduled_start"])
            require(opened<=utc(q["captured_at"]) and start<utc(reg["protocol"]["last_kickoff_exclusive"]),"outside registration window")
            if entry["date"].strip():
                require(abs((start.date()-datetime.fromisoformat(entry["date"]).date()).days)<=1,"draw date disagrees with quote")
            chosen.append((key,row,ids,note,q))
        except (KeyError,ValueError,TypeError) as exc:
            note["state"]=str(exc)
    uses=Counter(quote_identity(q) for *_,q in chosen)
    for key,row,ids,note,q in chosen:
        try:
            token=quote_identity(q)
            require(uses[token]==1 and not db.execute("select 1 from forecast where quote_token=?",(token,)).fetchone(),"quote reused for another fixture")
            if fitted is None:
                replay=Replay(root,path,fingerprints(root))
                h,cfg,cal=settings(root)
                fitted=(replay,h,cfg,cal)
            replay,h,cfg,cal=fitted
            variants,inputs,fallback=replay.price(row)
            require(not fallback,"detailed player profiles unavailable")
            terms=q["markets"]["handicap"]
            diagnostics=row["opportunity_diagnostics"]
            match_win=variants["after"]["match_p1"]
            venue_pair=[diagnostics["p_a_unrounded"],diagnostics["p_b_unrounded"]]
            neutral=variants["before"]["serve"]
            probs,solved=price_shapes(venue_pair,neutral,match_win,terms["line"])
            probs["current"],allowed,point_source=production_price(row,q,h,cfg,cal)
            arms=grade_arms(probs,terms)
            current=arms["current"]
            current["selected_before_market_guard"]=current["selected"]
            current["production_market_guard_allows"]=allowed
            current["production_point_source"]=point_source
            current["selected"]=current["selected"] and allowed
            stamp=now()
            require(utc(q["captured_at"])<=stamp<utc(q["scheduled_start"]) and stamp-utc(q["captured_at"])<=timedelta(hours=2)
                    and timedelta(0)<=stamp-utc(packet["captured_at"])<=timedelta(hours=24),"quote or forecast expired before seal")
            record={"fixture_key":key,"tour_id":str(row["tour_id"]),"round_id":str(row["round_id"]),"players":ids,"names":note["players"],
                    "edition":row["tour_name"],"surface":row["surface"],"category":row["official_category"],"best_of":3,
                    "qualifying":int(row["round_id"]) in (1,2,3),"captured_at":stamp.isoformat(),"quote":q,
                    "lines":[terms["line"],-terms["line"]],"odds":[terms["odds1"],terms["odds2"]],"arms":arms,
                    "match_win":match_win,"venue_serve":venue_pair,"neutral_serve":neutral,"candidate_serve":solved,
                    "bounded_fallback":solved is None,"forecast_at":packet["captured_at"],"input_trace_sha256":packet["input_trace_sha256"],
                    "profile_sha256":replay.profile_hash,"price_file_hashes":hashes,"model_sha256":packet["model_file_sha256"],
                    "handicap_sha256":digest((root/"scripts/compute-handicap-values.py").read_bytes()),
                    "handicap_settings_sha256":digest(encoded(cal)),"registration_sha256":digest(encoded(reg)),"real_stake":0}
            db.execute("insert into forecast values (?,?,?)",(key,token,encoded(record)))
            note["state"]="captured"
        except (KeyError,ValueError,TypeError) as exc:
            note["state"]=str(exc)
    coverage["state"]="CHECKED"
    coverage["counts"]=dict(Counter(n["state"] for n in coverage["fixtures"]))
    return coverage


def settle(root,db,clock):
    due={k:json.loads(raw) for k,raw in db.execute("select f.id,f.record from forecast f left join result r on f.id=r.id where r.id is null")}
    due={k:r for k,r in due.items() if utc(r["quote"]["scheduled_start"])<=clock}
    games=game_index(root,set(due)) if due else {}
    holds={}
    for key,r in due.items():
        outcome=grade_match(r,games.get(key,[]),root,clock)
        if outcome["status"] not in ("void","settled"):
            holds[key]=outcome.get("reason",outcome["status"])
            continue
        if outcome["status"]=="settled":
            margin,_=complete_score(outcome["score"])
            margin=margin if r["players"][0]==outcome["winner_id"] else -margin
            adjusted=margin+r["lines"][0]
            outcome.update(p1_game_margin=margin,cover="push" if adjusted==0 else ("p1" if adjusted>0 else "p2"))
        outcome["verified_at"]=clock.isoformat()
        db.execute("insert into result values (?,?)",(key,encoded(outcome)))
    return holds


def refresh(root, *, capture_prices=True):
    root=Path(root)
    folder=root/PATH
    if not (folder/"registration.json").is_file():
        return
    reg=read(folder/"registration.json")
    clock=now()
    with ExitStack() as stack:
        try:
            stack.enter_context(locked(folder))
        except (BlockingIOError,PermissionError) as exc:
            if getattr(exc,"errno",None) not in (11,13):
                raise
            print("Masters paper comparison deferred during concurrent access.")
            return
        db=stack.enter_context(closing(connect(folder)))
        with db:
            holds=settle(root,db,clock)
        atomic(folder/"settlement-health.json",{"checked_at":clock.isoformat(),"holds":holds})
        if capture_prices:
            with db:
                coverage=capture(root,db,reg,clock)
            atomic(folder/"capture-health.json",coverage)


def automatic(root, *, capture_prices=True):
    folder=Path(root)/PATH
    if not (folder/"registration.json").is_file():
        return
    try:
        refresh(root,capture_prices=capture_prices)
    except Exception as exc:
        name="capture-health.json" if capture_prices else "settlement-health.json"
        atomic(folder/name,{"state":"CHECK_REQUIRED","checked_at":now().isoformat(),"reason":str(exc)[:180]})
        print("Masters paper comparison requires review:",type(exc).__name__)
