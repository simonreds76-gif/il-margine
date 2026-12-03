"""Frozen composition adjustment, market controls and fixture-level paper evaluation."""
import math
import random
from collections import Counter, defaultdict
from datetime import date
from statistics import mean


def prob(mu, line, alpha=0):
    if not (math.isfinite(mu) and .01 < mu < 100 and 0 <= alpha < 2 and 0 < line < 100 and line % 1 == .5):
        raise ValueError("unsupported count distribution")
    mass = math.exp(-mu) if alpha < 1e-9 else math.exp(-math.log1p(alpha*mu)/alpha)
    cumulative = mass
    for i in range(1, math.floor(line)+1):
        mass *= mu/i if alpha < 1e-9 else mu*(1+alpha*(i-1))/(i*(1+alpha*mu))
        cumulative += mass
    return max(1e-10, min(1-1e-10, 1-cumulative))


def blended(p, market, w):
    if not 0 < market < 1:
        raise ValueError("invalid original market reference")
    return 1/(1+math.exp(-(w*math.log(p/(1-p))+(1-w)*math.log(market/(1-market)))))


def composition(games, starters, stat, stage):
    """Compare two XIs with identical player rates. Each prior appearance includes its actual minutes."""
    eligible = [r["starters"] for r in games if r.get(stat) is not None
                and len(r["starters"]) == 11 and all(p.get(stat) is not None for p in r["starters"])][:8]
    if len(eligible) < 2:
        return None
    players, positions = defaultdict(list), defaultdict(list)
    for xi in eligible:
        for p in xi:
            players[p["id"]].append(p[stat])
            positions[p["position"]].append(p[stat])
    known = sum(p["id"] in players for p in starters)
    if len(starters) != 11 or known < 8 or any(p["position"] not in positions for p in starters):
        return None
    def total(xi):
        value = 0
        for p in xi:
            prior = players.get(p["id"], ())
            value += (sum(prior)+3*mean(positions[p["position"]]))/(len(prior)+3)
        return value
    expected, usual = total(starters), mean(total(x) for x in eligible)
    if usual <= 0:
        return None
    ratio = max(.75, min(1.25,expected/usual))
    return dict(factor=ratio**(.5 if stage=="confirmed" else .25), known=known,
                history=len(eligible), xi_rate=expected, usual_rate=usual)


def sot_mean(config, history, home, away, venue, league, day):
    labels={ "la-liga":"La Liga", "ligue-1":"Ligue 1", "epl":"Premier League", "serie-a":"Serie A"}
    if league not in labels:
        return None
    rows = [r for r in history if r["league"]==league and r["date"]<day]
    if len({(r["date"],r["home_team"],r["away_team"],r["venue"]) for r in rows})<100:
        return None
    team, opponent = (home,away) if venue=="home" else (away,home)
    features = {"home":int(venue=="home"), **{l:int(l==labels[league]) for l in config["leagues"][1:]}}
    for club,prefix,side in ((team,"attack","for"),(opponent,"allowed","against")):
        recent=sorted([r for r in rows if r["club"]==club],key=lambda r:r["date"])[-20:]
        if len(recent)<5 or len({r["date"] for r in recent})!=len(recent):
            return None
        w=[.93**(len(recent)-i-1) for i in range(len(recent))]
        for field in ("shots","sot"):
            vals=[r[field+"_"+side] for r in recent]
            if any(v=="" for v in vals):
                return None
            features[prefix+"_"+field]=math.log(max(.05,sum(float(x)*y for x,y in zip(vals,w))/sum(w)))
    return math.exp(config["intercept"]+sum(features[k]*v for k,v in zip(config["columns"],config["coefficients"])))


def ranking(row, p):
    ev=p*row["odds"]-1
    if row["market"]=="saves":
        return (abs(row["odds"]-2),-p,-ev,row["key"])
    return (-ev,row["key"])


def uncertainty(scored, priced, picks):
    """Resample whole ISO matchweeks across leagues, preserving both forecasts and no-bets."""
    blocks={}
    def bucket(r):
        week=date.fromisoformat(r["kick"][:10]).isocalendar()[:2]
        return blocks.setdefault(week,[0,0.,0.,0,0.])
    for rr in scored.values():
        b=bucket(rr[0])
        b[0]+=1
        b[1]+=mean((r["candidate"]-int(r["actual"]>r["line"]))**2 -
                   (r["base"]-int(r["actual"]>r["line"]))**2 for r in rr)
        b[2]+=mean(math.log((r["base"] if r["actual"]>r["line"] else 1-r["base"]) /
                           (r["candidate"] if r["actual"]>r["line"] else 1-r["candidate"])) for r in rr)
    enough=len(scored)>=100 and len(blocks)>=12
    if not enough:
        return {"ready":False,"reason":"requires 100 settled fixtures across 12 ISO weeks"}
    completed={r["id"] for r in priced.values() if r.get("actual") is not None or r.get("void")}
    unresolved={r["id"] for arm in picks.values() for r in arm.values()
                if r.get("actual") is None and not r.get("void")}
    completed-=unresolved
    for r in priced.values():
        if r["id"] in completed:
            bucket(r)[3]+=1
    for version,sign in (("base",-1),("candidate",1)):
        for r in picks[version].values():
            if r["id"] in completed and not r.get("void"):
                won=(r["actual"]>r["line"])==(r["side"]=="over")
                bucket(r)[4]+=sign*(r["odds"]-1 if won else -1)
    rng=random.Random(20261203)
    samples=[[],[],[]]
    groups=[blocks[k] for k in sorted(blocks)]
    for _ in range(2000):
        n,b,l,op,net=map(sum,zip(*rng.choices(groups,k=len(groups))))
        if n:
            samples[0].append(b/n)
            samples[1].append(l/n)
        if op:
            samples[2].append(net/op)
    def interval(xs):
        vals=sorted(xs)
        if len(vals)<1900:
            return None
        return [vals[int((len(vals)-1)*q)] for q in (.025,.975)]
    return dict(ready=True,brier_delta=interval(samples[0]),log_loss_delta=interval(samples[1]),
                net_delta_per_common_opportunity=interval(samples[2]),replicates=2000)


def report(rows, stages=("first","predicted","confirmed")):
    """First common capture per contract. Probability scoring uses one direction and equal fixture weights."""
    result={}
    for market in ("shots","sot","saves"):
        all_rows=[r for r in rows if r["market"]==market]
        for stage in stages:
            scope=sorted((r for r in all_rows if stage=="first" or r["stage"]==stage),key=lambda r:(r["at"],r["key"]))
            seen=set()
            scored=defaultdict(list)
            priced={}
            for r in scope:
                cid=(r["id"],r["kick"],r["venue"],r["scope"],r["who"],r["line"])
                if cid not in seen:
                    seen.add(cid)
                    if isinstance(r.get("actual"),int):
                        scored[r["id"]].append(r)
                if r["fresh"] and r["contract"] not in priced:
                    priced[r["contract"]]=r
            record=dict(paired_contracts=len(seen),scored_matches=len(scored),price_opportunities=len(priced),
                        pending_contracts=len(seen)-sum(map(len,scored.values())))
            picks={}
            for version in ("base","candidate"):
                bins=[[] for _ in range(5)]
                brier=[]; ll=[]; bias=[]; mae=[]
                for rr in scored.values():
                    preds=[r[version] for r in rr]
                    wins=[int(r["actual"]>r["line"]) for r in rr]
                    for p,w in zip(preds,wins):
                        bins[min(4,int(p*5))].append((p,w))
                    brier.append(mean((p-w)**2 for p,w in zip(preds,wins)))
                    ll.append(mean(-math.log(p if w else 1-p) for p,w in zip(preds,wins)))
                    bias.append(mean(r[version+"_mean"]-r["actual"] for r in rr))
                    mae.append(mean(abs(r[version+"_mean"]-r["actual"]) for r in rr))
                best={}
                for r in priced.values():
                    k=(r["at"],r["id"],r["venue"],r["scope"],r["who"],r["line"],r["side"])
                    if r.get("blockers"):
                        continue
                    if k not in best or r["odds"]>best[k]["odds"]:
                        best[k]=r
                ordered=sorted(best.values(),key=lambda r:(r["at"],ranking(r,r[version] if r["side"]=="over" else 1-r[version])))
                picks[version]={}
                for r in ordered:
                    if r[version+"_bet"] and r["id"] not in picks[version]:
                        picks[version][r["id"]]=r
                w=l=void=pending=0; pnl=0.; curve=[]
                daily=defaultdict(list)
                for r in sorted(picks[version].values(),key=lambda r:(r.get("settled_at") or "z",r["key"])):
                    if r.get("void"):
                        void+=1
                    elif r.get("actual") is None:
                        pending+=1
                    else:
                        won=(r["actual"]>r["line"])==(r["side"]=="over")
                        profit=r["odds"]-1 if won else -1
                        w+=int(won); l+=int(not won); pnl+=profit; curve.append(pnl)
                        daily[r["kick"][:10]].append(profit)
                days=[]
                cumulative=0.
                for day, returns in sorted(daily.items()):
                    daily_profit=math.fsum(returns)
                    cumulative+=daily_profit
                    days.append(dict(date=day,profit=daily_profit,cumulative=cumulative,settled=len(returns)))
                peak=dd=0
                for net in curve:
                    peak=max(peak,net);dd=max(dd,peak-net)
                record[version]=dict(brier=mean(brier) if brier else None,log_loss=mean(ll) if ll else None,
                    count_bias=mean(bias) if bias else None,mae=mean(mae) if mae else None,
                    reliability=[dict(n=len(b),forecast=mean(x[0] for x in b),actual=mean(x[1] for x in b)) if b else {"n":0} for b in bins],
                    wins=w,losses=l,voids=void,pending=pending,selected=len(picks[version]),no_bets=len(priced)-len(picks[version]),
                    net_units=pnl,settled_units=w+l,roi=pnl/(w+l) if w+l else None,drawdown=dd,
                    profit_history=dict(days=days,profit=pnl,settled=w+l,omitted=0))
            common=lambda arm:{r["contract"] for r in picks[arm].values()}
            record.update(added=len(common("candidate")-common("base")),removed=len(common("base")-common("candidate")),
                          net_delta_per_opportunity=(record["candidate"]["net_units"]-record["base"]["net_units"])/len(priced)
                          if priced and not any(record[a]["pending"] for a in picks) else None)
            weeks={date.fromisoformat(rr[0]["kick"][:10]).isocalendar()[:2] for rr in scored.values()}
            record["settled_matchweeks"]=len(weeks)
            record["paired_95pct"]=uncertainty(scored,priced,picks)
            result[market+"_"+stage]=record
    return result
