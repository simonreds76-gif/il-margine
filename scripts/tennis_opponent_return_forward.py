"""Offline paired ATP research. Reads the normal local forecast, profile and price receipts."""
from __future__ import annotations

import argparse
import copy
import csv
import gzip
import hashlib
import io
import json
import math
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

RELATIVE = Path("data/tennis-ml-research/opponent-return-paired-v1")
CATEGORIES = {"ATP250", "ATP500", "Masters 1000", "Masters Cup", "Grand Slam"}
ARMS = ("before", "after")
FILES = ("scripts/oncourt-compute-fair-odds.py", "scripts/live_model_v2.py",
         "scripts/matchup_model.py", "src/lib/tennis_prob.py", "scripts/class_gap.py",
         "scripts/tennis_elo_weights_replay.py", "scripts/tennis_adjustment_replay.py",
         "scripts/tennis_opponent_return_forward.py", "scripts/tennis_first_return_paper.py",
         "scripts/tennis_settlement_evidence.py", "scripts/tennis_source_contract.py")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def read(path):
    return json.loads(path.read_bytes())


def now():
    return datetime.now(timezone.utc)


def utc(value):
    from tennis_settlement_evidence import utc as parse
    stamp = parse(value)
    if stamp is None:
        raise ValueError("missing timezone or timestamp")
    return stamp


def require(test, reason):
    if not test:
        raise ValueError(reason)


def fingerprints(root):
    return {name: digest((root/name).read_bytes()) for name in FILES}


def select(prob, odds):
    fair = [(1 / price) / sum(1 / v for v in odds) for price in odds]
    choices = []
    for side, p in enumerate((prob, 1 - prob)):
        ev = p * odds[side] - 1
        if ev >= .1 - 1e-12 and p - fair[side] >= .05 - 1e-12:
            choices.append((ev, side))
    choices.sort(reverse=True)
    if not choices or (len(choices) == 2 and choices[0][0] == choices[1][0]):
        return None
    return choices[0][1]


def point_pair(players, surface):
    import matchup_model as mm
    average = mm.SURFACE_AVG.get(surface, mm.DEFAULT_SURFACE_AVG)
    arms = {name: [] for name in ARMS}
    for server, opponent in (players, players[::-1]):
        neutral = copy.copy(opponent)
        for field in ("ret_vs_first_win_pct", "ret_vs_second_win_pct", "return_pct"):
            if getattr(opponent, field) is not None:
                setattr(neutral, field, average[field])
        for name, ret in (("after", opponent), ("before", neutral)):
            rate, _ = mm.compute_matchup_point_probs(server, ret, surface)
            arms[name].append(min(.80, max(.42, rate)))
    return arms


class Replay:
    def __init__(self, root, packet_path, pins):
        from tennis_profile_refresh import row_key
        import tennis_elo_weights_replay as weights
        import tennis_adjustment_replay as adjustments
        self.packet = packet = read(packet_path)
        require(digest(encoded(packet["rows"])) == packet["payload_sha256"], "forecast checksum")
        def sidecar(name):
            path = (packet_path.parent / packet[name]).resolve()
            require(path.parent == (packet_path.parent / "inputs").resolve(), "invalid sidecar")
            return path.read_bytes()
        raw = gzip.decompress(sidecar("input_trace_file"))
        source = sidecar("model_source_file")
        require(digest(raw) == packet["input_trace_sha256"], "input trace checksum")
        require(digest(source) == packet["model_file_sha256"] == pins[FILES[0]], "unreviewed issued engine")
        trace = json.loads(raw)
        require(not trace["crossed_calendar_day"] and trace["model_sha256"] == digest(source), "mixed forecast dates")
        class_raw = trace["source_modules"]["class_gap"]["source"].encode()
        require(digest(class_raw) == pins["scripts/class_gap.py"], "class source checksum")
        require(trace["source_modules"]["live_model_v2"]["sha256"] == pins["scripts/live_model_v2.py"], "v2 source changed")
        self.base, self.defs, self.blocks = weights.program(source.decode("utf-8-sig"), trace["input_day"])
        self.tail, self.taildefs, self.tailblock = adjustments.program(source.decode("utf-8-sig"), class_raw.decode())
        maps = trace["loaded_inputs"]
        self.base.update({k:{int(i):v for i,v in table.items()} for k,table in maps.items() if isinstance(table,dict)})
        self.base["elo_lookup"] = {(r["player_id"],r["surface"]):r["value"] for r in trace["elo_lookup"] if r["present"]}
        self.base["stats"] = {(r["player_id"],r["surface"]):{"match_count":r["match_count"]} for r in maps["stats_match_counts"] if r["present"]}
        self.chains = {identity(r):r["stages"] for r in trace["adjustment_chains"]}
        require(len(self.chains) == len(packet["rows"]) and set(self.chains) == {identity(r) for r in packet["rows"]}, "ambiguous fixture chain")
        health = root / "data/tennis-input-health"
        receipt = read(health/"player-profile-refresh.json")
        cache = read(health/"profile-build-cache.json")
        require(receipt["state"] == "VERIFIED" and receipt["tables"]["player_surface_stats_v2"]["verified"], "unverified served profiles")
        require(receipt["as_of"] == trace["input_day"] and utc(receipt["checked_at"]) <= utc(packet["captured_at"]), "profile generation not verified at forecast")
        self.profile_hash = digest(encoded(sorted(cache["rows"], key=row_key)))
        require(cache["input_signature"] == receipt["input_signature"] and self.profile_hash == receipt["profile_digest"] == cache["profile_digest"], "profile generation mismatch")
        self.profiles = {row_key(r):r for r in cache["rows"]}
        self.profile_checked = receipt["checked_at"]

    def price(self, row):
        import matchup_model as mm
        from src.lib.tennis_prob import prob_match_best_of_3, prob_match_best_of_5
        p1, p2, tid = (int(row[k]) for k in ("player1_id","player2_id","tour_id"))
        surface = row["surface"]
        stages = {s["stage"]:s for s in self.chains[identity(row)]}
        require(len(stages) == 25 and row["model_policy"] == "category_corrected", "unreviewed forecast chain")
        profiles = [self.profiles.get((pid,surface)) for pid in (p1,p2)]
        players = [mm.MatchupStats.from_db_row(p) if p else None for p in profiles]
        fallback = not all(p and p.has_decomposed for p in players)
        if fallback:
            # With these conditions the issued midpoint is the unmodified surface
            # average. A zero residual proves the stored tournament shift is absent
            # or zero. Both factors feeding the venue speed adjustment are neutral.
            d = row["opportunity_diagnostics"]
            require(d["venue_spw"] is None and not d["cpi_used_in_totals"] and d["tournament_residual_adjustment"] == 0,
                    "fallback venue inputs not retained at sufficient precision")
            league = min(.72,max(.52,d["spw_center"]))
            values = [p for (_,s),p in self.profiles.items() if s==surface and p.get("return_pct") is not None]
            weighted = [(v["return_pct"],max(1,v.get("return_pts") or v.get("service_pts") or 0)) for v in values]
            ret_prior = sum(v*w for v,w in weighted)/sum(w for _,w in weighted)
            hold_prior = stages["big_server"]["hold"][2]
            h1,h2,r1,r2 = stages["cpi"]["hold_return"]
            profiles = [dict(hold_pct=min(.80,max(.42,h+league-hold_prior)),
                             return_pct=min(.55,max(.20,r+(1-league)-ret_prior))) for h,r in ((h1,r1),(h2,r2))]
            players = [mm.MatchupStats(**p) for p in profiles]
        rates = point_pair(players, surface)
        kernel = {3:prob_match_best_of_3, 5:prob_match_best_of_5}[row["best_of"]]
        env = self.base.copy()
        exec(self.defs, env)
        env.update(p1=p1,p2=p2,surface=surface,series_bucket=row["series"],is_challenger=False,
                   current_class_score=env["_tour_class_score"](env["tour_rank_by_id"].get(tid),env["tour_name_by_id"][tid]))
        for i,pid in enumerate((p1,p2),1):
            env["s"+str(i)] = env["stats"].get((pid,surface))
            env["has_s"+str(i)] = (pid,surface) in env["stats"]
        for block in self.blocks[:3]:
            exec(block, env)
        env.update(mc1_eff=env["mc1_12"]*env["class_sample_mult_1"],mc2_eff=env["mc2_12"]*env["class_sample_mult_2"],
                   recent_rematch_winner_id=row["recent_rematch_winner_id"],recent_rematch_days=row["recent_rematch_days"])
        arms = {}
        for name in ARMS:
            state = dict(env,p_serve_return=kernel(*rates[name]))
            exec(self.blocks[3], state)
            blend = state["p1_win"]
            delta = stages["overall_cap"]["delta"]
            tail = {**self.tail, **stages["pre_class"]["inputs"], "p1_win":blend+delta,
                    "p2_win":(1-blend)-delta, "surface_points_guarded_matches":0,"injury_adjusted_matches":0}
            exec(self.taildefs, tail)
            exec(self.tailblock, tail)
            p = tail["p1_win"]
            require(math.isfinite(p) and 0 < p < 1, "invalid fair price")
            if name == "after":
                require(abs(state["p_serve_return"]-row["p_serve_return_unrounded"]) < 1e-12, "issued raw serve kernel mismatch")
                require(abs(blend-stages["blend"]["p"]) < 1e-12 and abs(p-stages["final"]["p"]) < 1e-12 and round(p,4)==row["p1_win_prob"], "issued match price mismatch")
            arms[name] = {"serve":rates[name],"point_kernel":state["p_serve_return"],"match_p1":p,"fair_odds":[1/p,1/(1-p)]}
        fields = ("hold_pct","return_pct","first_serve_pct","first_serve_win_pct","second_serve_win_pct",
                  "ret_vs_first_win_pct","ret_vs_second_win_pct","bp_save_rate","bp_convert_rate","match_count")
        return arms, [{k:profiles[i].get(k) for k in fields} for i in (0,1)], fallback


def identity(r):
    return tuple(r.get(k) for k in ("tour_id","round_id","player1_id","player2_id","draw"))


def latest_packet(root, clock):
    folder=root/"data/tennis-ml-research/components"
    choices=[]
    for date in (clock.date(),(clock-timedelta(days=1)).date()):
        for path in (folder/str(date)).glob("*.json"):
            packet=read(path)
            stamp=utc(packet["captured_at"])
            if timedelta(0)<=clock-stamp<=timedelta(hours=24):
                choices.append((stamp,path))
    require(choices, "no issued snapshot in 24 hours")
    return max(choices)[1]


def native_state(root):
    rows=defaultdict(list)
    with (root/"data/oncourt/today_atp.csv").open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            rows[(r["tour_id"],r["round_id"],tuple(sorted((r["player1_id"],r["player2_id"]))))].append(r)
    return rows


def capture(root, db, reg, pins, clock):
    from tennis_first_return_paper import saved_quotes, identity_context, quote_for, unavailable_quote_reason
    from tennis_hardcourt_scout import fixture_key
    from tennis_indoor_paper import game_index
    coverage=[]
    packet_path=latest_packet(root,clock)
    packet=read(packet_path)
    quotes,hashes=saved_quotes(root,clock)
    history=[]
    for filename in hashes:
        with (root/"data/pinnacle-history"/filename).open(encoding="utf-8-sig",newline="") as stream:
            history.extend(csv.DictReader(stream))
    rows=[r for r in packet["rows"] if r.get("official_category") in CATEGORIES and r.get("best_of") in (3,5)]
    keys=Counter(fixture_key(r) for r in rows)
    index=identity_context(root)
    native=native_state(root)
    games=game_index(root,set(keys)) if rows else {}
    candidates=[]
    for r in rows:
        key=fixture_key(r)
        note={"key":key,"names":[r["player1"],r["player2"]]}
        coverage.append(note)
        if db.execute("select 1 from forecast where id=?",(key,)).fetchone():
            note["status"]="already captured"
            continue
        try:
            require(keys[key]==1,"duplicate forecast")
            require(not games.get(key),"already resulted")
            pair=tuple(sorted(map(str,(r["player1_id"],r["player2_id"]))))
            entries=native.get((str(r["tour_id"]),str(r["round_id"]),pair),[])
            require(len(entries)==1,"unresolved current draw")
            entry=entries[0]
            require(not entry["result"].strip() and entry["complete"].strip().lower() not in ("1","true","yes","-1") and entry["live"].strip().lower() not in ("1","true","yes","-1"),"native draw already started")
            q=quote_for(r,quotes,index)
            native_day=entry["date"].strip()
            if native_day:
                require(abs((utc(q["scheduled_start"]).date()-datetime.fromisoformat(native_day).date()).days)<=1,"draw and quote dates conflict")
            require("ml" in q["markets"],"no two-way moneyline")
            require(utc(q["scheduled_start"])<utc(reg["last_kickoff_exclusive"]),"outside registered period")
            candidates.append((r,key,note,q))
        except ValueError as exc:
            note["status"]=unavailable_quote_reason(r,history,clock,index) if str(exc)=="no_verified_fresh_schedule" else str(exc)
    assignments=Counter((q["raw"]["league_name"],tuple(sorted((q["raw"]["player1_name"],q["raw"]["player2_name"]))),q["scheduled_start"]) for _,_,_,q in candidates)
    used={(tuple(sorted(r["players"])),str(r["tour_id"]),utc(r["quote"]["scheduled_start"])) for r in records(db,"forecast").values()}
    # At the Finals the same two players can meet again in the knockouts.
    replay=Replay(root,packet_path,pins) if candidates else None
    for row,key,note,q in candidates:
        try:
            raw=q["raw"]
            token=(raw["league_name"],tuple(sorted((raw["player1_name"],raw["player2_name"]))),q["scheduled_start"])
            require(assignments[token]==1,"quote assigned to multiple rounds")
            pair=tuple(sorted(map(str,(row["player1_id"],row["player2_id"]))))
            require((pair,str(row["tour_id"]),utc(q["scheduled_start"])) not in used,"quote reused from another round")
            if row["official_category"]=="Masters Cup":
                label=raw["league_name"].lower()
                stage=int(row["round_id"])
                require((stage==8 and ("group" in label or "round robin" in label)) or
                        (stage==10 and ("semi" in label or " sf" in label)) or
                        (stage==12 and (label.endswith(" - final") or label.endswith(" - f"))),"unverified ATP Finals round")
            arms,inputs,fallback=replay.price(row)
            ml=q["markets"]["ml"]
            odds=[ml["odds1"],ml["odds2"]]
            for arm in arms.values():
                arm["selection"]=select(arm["match_p1"],odds)
            stamp=now()
            require(utc(reg["registered_at"])<=stamp<utc(q["scheduled_start"]) and timedelta(0)<=stamp-utc(q["captured_at"])<=timedelta(hours=2),"quote expired before sealing")
            record=dict(fixture_key=key,tour_id=str(row["tour_id"]),round_id=str(row["round_id"]),players=[str(row["player1_id"]),str(row["player2_id"])],
                        names=note["names"],edition=row["tour_name"],category=row["official_category"],surface=row["surface"],best_of=row["best_of"],
                        qualifying=int(row["round_id"]) in (1,2,3),forecast_generated_at=packet["captured_at"],captured_at=stamp.isoformat(),quote=q,odds=odds,arms=arms,inputs=inputs,
                        input_trace_sha256=packet["input_trace_sha256"],payload_sha256=packet["payload_sha256"],model_sha256=packet["model_file_sha256"],
                        profile_sha256=replay.profile_hash,profile_verified_at=replay.profile_checked,registration_sha256=digest(encoded(reg)),
                        branch=["fallback" if fallback else ("detailed" if p["ret_vs_first_win_pct"] is not None and p["ret_vs_second_win_pct"] is not None else "aggregate") for p in inputs[::-1]],
                        price_file_hashes=hashes,actual_stake=0)
            db.execute("insert into forecast values (?,?)",(key,encoded(record)))
            note["status"]="captured"
        except (ValueError,KeyError) as exc:
            note["status"]=str(exc)
    return {"at":clock.isoformat(),"all_engine_rows":len(packet["rows"]),"ATP_rows":len(rows),"fresh_quote_rows":len(quotes),"fixtures":coverage}


def records(db, table):
    require(table in {"forecast","result","service"}, "unknown table")
    return {k:json.loads(v) for k,v in db.execute("select id, record from "+table)}


def grade_match(r, games, root, clock):
    from tennis_settlement_evidence import resolve
    if utc(r["quote"]["scheduled_start"])>clock:
        return {"status":"pending","reason":"scheduled"}
    result=resolve(root,r,games,clock)
    if result["status"]!="ready":
        return result
    g=result["game"]
    score=g["result"].strip()
    if re.search(r"RET|W/O|WALK|DEF|ABD|ABN|BYE",score.upper()):
        return {"status":"void","score":score,"result_date":g["date"]}
    clean=re.sub(r"\(\d+\)","",score)
    needed=r["best_of"]//2+1
    wins=losses=0
    if not re.fullmatch(r"\d+-\d+(?:\s+\d+-\d+)+",clean):
        return {"status":"pending","reason":"unsupported or incomplete score"}
    for piece in clean.split():
        a,b=map(int,piece.split("-"))
        if wins==needed or losses==needed or (max(a,b),min(a,b)) not in {(6,0),(6,1),(6,2),(6,3),(6,4),(7,5),(7,6)}:
            return {"status":"quarantined","reason":"invalid completed score"}
        wins+=int(a>b)
        losses+=int(b>a)
    if wins!=needed or losses>=needed:
        return {"status":"pending","reason":"incomplete score"}
    return {"status":"settled","score":score,"winner_id":str(g["winner_id"]),"result_date":g["date"],
            "source_row_sha256":digest(encoded(g)),**result.get("provenance",{})}


def grade_points(rows, winner, players):
    from tennis_source_contract import service_points, stat_problem
    pairs=set()
    for r in rows:
        if r["winner_id"]!=winner or {r["winner_id"],r["loser_id"]}!=set(players):
            raise ValueError("statistics identity disagrees with result")
        problem=stat_problem(r)
        require(not problem,problem)
        pair=[]
        for prefix in ("w_","l_"):
            require(int(r[prefix+"w1sof"])==int(r[prefix+"fs"]),"first serve denominator mismatch")
            pair.append((int(r[prefix+"w1s"])+int(r[prefix+"w2s"]),service_points(r,prefix)))
        if winner!=players[0]:
            pair.reverse()
        pairs.add(tuple(pair))
    require(len(pairs)==1,"missing statistics" if not pairs else "conflicting statistics")
    return [dict(won=w,total=n) for w,n in pairs.pop()]


def settle(root, db, clock):
    from tennis_indoor_paper import game_index
    from tennis_settlement_evidence import game_key
    forecasts=records(db,"forecast")
    terminal=records(db,"result")
    old_points=records(db,"service")
    due={k for k,r in forecasts.items() if k not in terminal and utc(r["quote"]["scheduled_start"])<=clock}
    games=game_index(root,due) if due else {}
    holds={}
    for key in sorted(due):
        outcome=grade_match(forecasts[key],games.get(key,[]),root,clock)
        if outcome["status"] in ("settled","void"):
            outcome["observed_at"]=clock.isoformat()
            db.execute("insert into result values (?,?)",(key,encoded(outcome)))
            terminal[key]=outcome
        else:
            holds[key]=outcome.get("reason",outcome["status"])
    wanted={k for k,r in terminal.items() if r["status"]=="settled" and k not in old_points}
    if wanted:
        stats=defaultdict(list)
        with (root/"data/oncourt/stat_atp.csv").open(encoding="utf-8-sig",newline="") as stream:
            for r in csv.DictReader(stream):
                k=game_key(r)
                if k in wanted:
                    stats[k].append(r)
        for k in sorted(wanted):
            try:
                pair=grade_points(stats[k],terminal[k]["winner_id"],forecasts[k]["players"])
                evidence={"actual":pair,"observed_at":clock.isoformat(),"rows_sha256":digest(encoded(stats[k]))}
                db.execute("insert into service values (?,?)",(k,encoded(evidence)))
            except ValueError as exc:
                holds[k]=str(exc)
    return holds


def div(a,b):
    return a/b if b else None


def scores(p, won, total):
    ll=-won*math.log(p)-(total-won)*math.log1p(-p)
    brier=won*(1-p)**2+(total-won)*p**2
    return ll,brier


def summarize(db, clock, endpoint):
    forecasts=records(db,"forecast")
    outcomes=records(db,"result")
    points=records(db,"service")
    settled={k:r for k,r in forecasts.items() if outcomes.get(k,{}).get("status")=="settled"}
    output={"as_of":clock.isoformat(),"priced":len(forecasts),"settled":len(settled),
            "void":len(outcomes)-len(settled),"pending":len(forecasts)-len(outcomes),
            "settled_with_two_players_points":len(points),"settled_waiting_for_stats":len(settled)-len(points),
            "formats":dict(Counter(str(r["best_of"]) for r in forecasts.values())),
            "branches_by_server":dict(Counter(v for r in forecasts.values() for v in r["branch"]))}
    paired=defaultdict(list)
    for name in (*ARMS,"market"):
        stakes=wins=0
        profit=match_ll=match_brier=service_ll=service_bs=predicted=actual=npoints=fixture_ll=0
        bins=defaultdict(list)
        selections=sum(r["arms"][name]["selection"] is not None for r in forecasts.values()) if name in ARMS else 0
        for key,r in settled.items():
            prices=r["odds"]
            y=int(outcomes[key]["winner_id"]==r["players"][0])
            if name=="market":
                p=(1/prices[0])/(1/prices[0]+1/prices[1])
            else:
                arm=r["arms"][name]
                p=arm["match_p1"]
                side=arm["selection"]
                if side is not None:
                    win=(side==0)==bool(y)
                    stakes+=1
                    wins+=win
                    profit+=(prices[side]-1) if win else -1
                if key in points:
                    match_point_scores=[]
                    for rate,s in zip(arm["serve"],points[key]["actual"]):
                        n=s["total"]
                        w=s["won"]
                        ll,bs=scores(rate,w,n)
                        service_ll+=ll
                        service_bs+=bs
                        predicted+=rate*n
                        actual+=w
                        npoints+=n
                        match_point_scores.append(ll/n)
                    average=sum(match_point_scores)/2
                    fixture_ll+=average
                    paired[key].append(average)
            ll,bs=scores(p,y,1)
            match_ll+=ll
            match_brier+=bs
            fav=max(p,1-p)
            bins[min(9,int(fav*10))].append((fav,y if p>=.5 else 1-y))
        value={"match_log_loss":div(match_ll,len(settled)),"match_brier":div(match_brier,len(settled)),
               "favourite_reliability":{str(i*10)+"-"+str((i+1)*10):{"n":len(v),"mean_forecast":sum(x[0] for x in v)/len(v),"won_rate":sum(x[1] for x in v)/len(v)} for i,v in sorted(bins.items())}}
        if name in ARMS:
            value.update(selections=selections,no_bets=len(forecasts)-selections,wins=wins,losses=stakes-wins,settled_units=stakes,profit_units=profit,
                         roi_pct=div(100*profit,stakes),profit_per_settled_opportunity=div(profit,len(settled)),
                         expected_service_points_won=predicted if npoints else None,actual_service_points_won=actual if npoints else None,service_points_played=npoints,
                         bias_pp=div(100*(predicted-actual),npoints),point_brier=div(service_bs,npoints),
                         pooled_point_log_loss=div(service_ll,npoints),mean_fixture_point_log_loss=div(fixture_ll,len(points)))
        output[name]=value
    blocks=defaultdict(list)
    for k,(before,after) in paired.items():
        blocks[forecasts[k]["tour_id"]].append(before-after)
    delta=[d for values in blocks.values() for d in values]
    paired_pnl=output["before"]["profit_units"]-output["after"]["profit_units"]
    output["paired"]={"point_log_loss_before_minus_after":div(sum(delta),len(delta)),"editions_with_points":len(blocks),
                      "profit_before_minus_after_per_priced_settlement":div(paired_pnl,len(settled)),"endpoint_95pct_interval":None}
    if clock>=endpoint+timedelta(days=14) and len(blocks)>=20 and len(delta)>=200:
        clusters=[(sum(v),len(v)) for v in blocks.values()]
        rng=random.Random(20261118)
        draws=[]
        for _ in range(4999):
            sample=rng.choices(clusters,k=len(clusters))
            draws.append(sum(x for x,n in sample)/sum(n for x,n in sample))
        draws.sort()
        output["paired"]["endpoint_95pct_interval"]=[draws[124],draws[-125]]
    return output


def export_ledger(db, folder):
    forecasts,outcomes,points=(records(db,k) for k in ("forecast","result","service"))
    fields=("fixture","edition","surface","best_of","round","player1","player2","issued_at","captured_at","book","quoted_at","scheduled_start",
            "odds1","odds2","arm","p1_serve_win","p2_serve_win","p1_match_win","pick","result","winner",
            "p1_points_won","p1_points_played","p2_points_won","p2_points_played","settled_stake","settled_pl")
    stream=io.StringIO(newline="")
    writer=csv.writer(stream)
    writer.writerow(fields)
    for key,r in forecasts.items():
        out=outcomes.get(key,{})
        actual=points.get(key,{}).get("actual",[{},{}])
        winner=out.get("winner_id")
        for name in ARMS:
            arm=r["arms"][name]
            side=arm["selection"]
            stake=pl=None
            if out.get("status") in ("settled","void"):
                stake=int(winner is not None and side is not None)
                pl=(r["odds"][side]-1 if r["players"][side]==winner else -1) if stake else 0
            writer.writerow((key,r["edition"],r["surface"],r["best_of"],r["round_id"],*r["names"],r["forecast_generated_at"],r["captured_at"],r["quote"]["bookmaker"],
                            r["quote"]["captured_at"],r["quote"]["scheduled_start"],*r["odds"],name,*arm["serve"],arm["match_p1"],
                            r["names"][side] if side is not None else "NO BET",out.get("status","pending"),
                            r["names"][r["players"].index(winner)] if winner is not None else None,
                            actual[0].get("won"),actual[0].get("total"),actual[1].get("won"),actual[1].get("total"),stake,pl))
    target=folder/"paired-forecasts.csv"
    temp=target.with_suffix(".csv.tmp")
    temp.write_bytes(stream.getvalue().encode("utf-8"))
    temp.replace(target)


def refresh(root, *, settlement=False):
    from tennis_hardcourt_scout import atomic, locked
    root=Path(root)
    if str(root) not in sys.path:
        sys.path.insert(0,str(root))
    folder=root/RELATIVE
    if not (folder/"registration.json").exists():
        return "not registered"
    with locked(folder):
        reg=read(folder/"registration.json")
        pins=read(folder/"fingerprints.json")
        require(pins["registration_sha256"]==digest(encoded(reg)), "registration changed")
        db=sqlite3.connect(folder/"research.sqlite3",timeout=8)
        try:
            with db:
                for table in ("forecast","result","service"):
                    db.execute("create table if not exists "+table+" (id text primary key, record blob not null)")
                clock=now()
                require(utc(reg["registered_at"])<=clock,"before registration")
                if settlement:
                    holds=settle(root,db,clock)
                elif clock<utc(reg["last_kickoff_exclusive"]):
                    require(fingerprints(root)==pins["files"],"research inputs or implementation changed")
                    coverage=capture(root,db,reg,pins["files"],clock)
                result=summarize(db,clock,utc(reg["last_kickoff_exclusive"]))
            if settlement:
                atomic(folder/"settlement-status.json",{"at":clock.isoformat(),"holds":holds})
            elif "coverage" in locals():
                atomic(folder/"capture-status.json",coverage)
            atomic(folder/"report.json",result)
            export_ledger(db,folder)
            return {k:result[k] for k in ("priced","settled","pending","settled_with_two_players_points")}
        finally:
            db.close()


def automatic(root, *, settlement=False):
    from tennis_hardcourt_scout import atomic
    root=Path(root)
    folder=root/RELATIVE
    if not (folder/"registration.json").is_file():
        return
    try:
        result=refresh(root,settlement=settlement)
    except Exception as exc:
        # Isolate this diagnostic from the existing price/settlement job.
        where="settlement" if settlement else "capture"
        atomic(folder/(where+"-health.json"),{"state":"CHECK_FAILED","at":now().isoformat(),"error":str(exc)[:200]})
        print("Opponent-return research requires review:",where,type(exc).__name__)
    else:
        where="settlement" if settlement else "capture"
        atomic(folder/(where+"-health.json"),{"state":"OK","at":now().isoformat(),"counts":result})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--settle",action="store_true")
    args=parser.parse_args()
    sys.path[:0]=[str(args.root/"scripts"),str(args.root)]
    print(json.dumps(refresh(args.root,settlement=args.settle)))
