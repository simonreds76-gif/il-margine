"""Private results and report for the prospective Challenger rating-source comparison."""
import collections
import math
import random
import re
from datetime import date, timedelta
from statistics import mean

from challenger_qualifying_source import ARMS, atomic, digest, files, fname, read, rows, utc
from oncourt_nonplayed import verified_nonplayed
from tennis_hardcourt_scout import completed


def outcome(f, d, native, clock):
    start=utc(d['quote']['kickoff_iso'])
    if not utc(f['issued_at'])<=utc(f['observed_at'])<=utc(d['decision_at'])<start:
        return {'status':'quarantined','reason':'timing_chain'}
    if clock<=start or not native: return {'status':'pending'}
    values={(r['date'][:10],str(r['winner_id']),r['result'].strip()) for r in native}
    if len(values)!=1: return {'status':'quarantined','reason':'conflicting_results'}
    day,winner,score=values.pop()
    try: day=date.fromisoformat(day)
    except ValueError: return {'status':'quarantined','reason':'missing_result_date'}
    if day>clock.date() or (day-start.date()).days not in (0,1):
        return {'status':'quarantined','reason':'result_day_or_reschedule'}
    if re.search(r'\b(?:ret|w/o|w\.o\.?|wo|default|def|abd|abn|walkover)\b',score,re.I):
        return {'status':'void','score':score,'date':day.isoformat()}
    if not completed(score): return {'status':'pending','reason':'incomplete_score'}
    return {'status':'settled','winner':winner,'score':score,'date':day.isoformat()}


def score(p,y):
    return ((p-y)**2,-math.log(p if y else 1-p))


def section(items,clock):
    arms={}; calibration={}; fixture_stats=[]; sample=[]
    for arm in (*ARMS,'market'):
        metrics=[]; selections=[]; profit=peak=drawdown=0
        pending=overdue=void=wins=losses=0
        for f,d,o in items:
            y=int(o.get('winner')==str(f['row']['player1_id']))
            p=d['quote']['market_p1'] if arm=='market' else f['arms'][arm]['p1_win_prob']
            if o['status']=='settled':
                metrics.append((*score(p,y),max(p,1-p),int((p>=.5)==bool(y))))
            if arm=='market': continue
            pick=d['choices'][arm]
            if not pick['qualifies']: continue
            start=d['quote']['kickoff_iso']
            if o['status']=='pending':
                pending+=1; overdue+=int(clock-utc(start)>timedelta(hours=48))
            elif o['status']=='void': void+=1
            elif o['status']=='settled':
                side=pick['side']; won=bool(y)==(side==1)
                pnl=d['quote']['odds'+str(side)]-1 if won else -1.
                wins+=int(won); losses+=int(not won); profit+=pnl
                peak=max(peak,profit); drawdown=max(drawdown,peak-profit)
                selections.append(dict(fixture_key=f['key'],date=o['date'],status='settled',pnl_units=pnl))
        n=len(metrics)
        calibration[arm]=dict(matches=n,brier=mean(r[0] for r in metrics) if n else None,
            log_loss=mean(r[1] for r in metrics) if n else None,
            mean_favourite_probability=mean(r[2] for r in metrics) if n else None,
            observed_favourite_rate=mean(r[3] for r in metrics) if n else None)
        if arm!='market':
            bets=wins+losses
            arms[arm]=dict(settled=bets,wins=wins,losses=losses,stake_units=bets,pnl_units=profit,
                roi_pct=100*profit/bets if bets else None,pending=pending,overdue=overdue,void=void,
                max_drawdown_units=drawdown,selections=selections)
    mix=collections.Counter()
    for f,d,o in items:
        if o['status']!='settled': continue
        y=int(o['winner']==str(f['row']['player1_id']))
        picks=d['choices']
        p=[f['arms'][a]['p1_win_prob'] for a in ARMS]
        profit=[]
        for a in ARMS:
            side=picks[a]['side']
            profit.append((d['quote']['odds'+str(side)]-1 if (side==1)==bool(y) else -1) if picks[a]['qualifies'] else 0)
        change=('opposite_sides' if all(picks[a]['qualifies'] for a in ARMS) and picks['native']['side']!=picks['issued']['side']
                else { (False,False):'both_pass',(True,True):'kept',(True,False):'removed',(False,True):'added'}[tuple(picks[a]['qualifies'] for a in ARMS)])
        mix[change]+=1
        sample.append((f['row']['tour_id'],score(p[1],y)[1]-score(p[0],y)[1],profit[1]-profit[0]))
    groups=collections.defaultdict(list)
    for edition,loss,pnl in sample:groups[str(edition)].append((loss,pnl))
    intervals=None
    if len(sample)>=100 and len(groups)>=12 and min(arms[a]['settled'] for a in ARMS)>=30:
        rng=random.Random(20261117); draws=[[],[]]
        sums=[(len(rs),sum(r[0] for r in rs),sum(r[1] for r in rs)) for rs in groups.values()]
        for _ in range(2000):
            selected=rng.choices(sums,k=len(sums)); n=sum(r[0] for r in selected)
            for i,ds in enumerate(draws,1): ds.append(sum(r[i] for r in selected)/n)
        intervals={k:[sorted(v)[49],sorted(v)[1949]] for k,v in zip(('log_loss_delta','profit_delta_per_fixture'),draws)}
    return dict(arms=arms,calibration=calibration,settled_fixtures=len(sample),edition_count=len(groups),
        selection_changes=dict(mix),paired_profit_per_fixture=mean(r[2] for r in sample) if sample else None,
        log_loss_delta=mean(r[1] for r in sample) if sample else None,edition_intervals=intervals,
        by_edition={k:dict(fixtures=len(v),log_loss_delta=mean(r[0] for r in v),profit_delta=sum(r[1] for r in v)) for k,v in groups.items()})


def render_weekly(r):
    head=f"Challenger qualifying Elo · paper | {r['forecasts']} forecast fixtures, {r['priced']} priced, {r['settled_fixtures']} settled."
    lines=[head]
    for name,s in [('Indoor',r['indoor']),('Outdoor',r['outdoor'])]:
        for a in ARMS:
            x=s['arms'][a]; c=s['calibration'][a]
            roi='—' if x['roi_pct'] is None else f"{x['roi_pct']:+.1f}%"
            scores='awaiting outcomes' if c['brier'] is None else f"Brier {c['brier']:.4f}, log loss {c['log_loss']:.4f}"
            lines.append(f"{name} {a}: {x['wins']}W/{x['losses']}L, {x['pnl_units']:+.2f}u/{x['stake_units']}u, ROI {roi}, {x['pending']} open. {scores}.")
    return '\n'.join(lines)


def report(root,folder,forecasts,clock):
    decisions=files(folder/'decisions'); byhash={digest(f):f for f in forecasts}
    results=collections.defaultdict(list); wanted={d['key'] for d in decisions}
    if wanted:
        from itertools import chain
        native=root/'data/oncourt'
        for g in chain(rows(native/'games_atp.csv'),verified_nonplayed(native/'nonplayed-results_atp.csv')):
            if g['round_id'] not in ('1','2','3'):continue
            key='|'.join([g['tour_id'],g['round_id']]+sorted([g['winner_id'],g['loser_id']]))
            if key in wanted:results[key].append(g)
    items=[]; problems=collections.Counter()
    for d in decisions:
        f=byhash.get(d['forecast_sha256'])
        if not f or f['key']!=d['key'] or f['registration_sha256']!=digest(read(folder/'registration.json')):
            problems['forecast_integrity']+=1
            continue
        o=outcome(f,d,results[d['key']],clock)
        target=folder/'settlements'/fname(d['key'])
        if target.exists() and read(target)!=o:
            o={'status':'quarantined','reason':'frozen_result_differs_from_current_export'}
        elif not target.exists() and o['status'] in ('settled','void'):
            atomic(target,o)
        if o['status']=='quarantined':problems[o['reason']]+=1
        items.append((f,d,o))
    items.sort(key=lambda v:(v[2].get('date','9999'),v[1]['quote']['kickoff_iso'],v[0]['key']))
    subsets={k:section([v for v in items if (v[0]['row']['surface']=='I.hard')==indoor],clock)
             for k,indoor in [('indoor',True),('outdoor',False)]}
    report=dict(generated_at=clock.isoformat(),capture=read(folder/'capture.json'),forecasts=len({f['key'] for f in forecasts}),
        priced=len(decisions),unpriced=len({f['key'] for f in forecasts}-wanted),
        settled_fixtures=sum(v['settled_fixtures'] for v in subsets.values()),issues=dict(problems),
        outcome_counts=dict(collections.Counter(o['status'] for f,d,o in items)),**subsets)
    report['weekly_summary']=render_weekly(report)
    return report

