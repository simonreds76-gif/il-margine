"""Replay the 80 held old-model forecasts of 4 Dec 2026 with the current board model, as of 4 Dec 17:25 GMT."""
import sys,json,csv,datetime as dt,collections
from pathlib import Path
ROOT=Path(sys.argv[1]); OLD=Path(sys.argv[2]); OUT=Path(sys.argv[3])
sys.path.insert(0,str(ROOT/'scripts')); sys.path.insert(0,str(Path(__file__).resolve().parent))
import goalscorer_v3 as L, goalscorer_v3_board as B, fair_odds_board as BOARD
from goalscorer_penalty_utils import best_name_match
import scorer_calibration as calib
NOW=dt.datetime(2026,12,4,17,25,tzinfo=dt.timezone.utc); DAY='2026-12-04'
ms,_=calib.load()                       # history with football-data lines attached
LG={'serie-a':'','la-liga':'la-liga','bundesliga':'bundesliga','ligue-1':'ligue-1'}
fixtures=[]; old={}; quotes=collections.defaultdict(list); takers={}
for lg,sub in LG.items():
    pre='' if lg=='serie-a' else lg+'-'
    fx=[f for f in json.load(open(OLD/f'{pre}confirmed-lineups.json'))['fixtures'] if str(f.get('match_date'))[:10]==DAY]
    assert len(fx)==1,(lg,len(fx)); f=fx[0]; fixtures.append((lg,f))
    for r in json.load(open(OLD/sub/'fair-odds-player-forecasts.json'))['players']:
        if r['match_date']==DAY and BOARD.norm(r['home_team'])==BOARD.norm(f['home_team']):
            old[(lg,BOARD.norm(r['player_name']))]=r
    for r in csv.DictReader(open(OLD/sub/'goalscorer-live-comparison.csv',encoding='utf-8-sig')):
        if str(r.get('match_date'))[:10]==DAY and r.get('odds_decimal'):
            try: o=float(r['odds_decimal'])
            except ValueError: continue
            if o>1 and r['captured_at']<f['kickoff_utc'].replace('+00:00','Z'): quotes[lg].append((r.get('canonical_player_name') or r['player_name'],r['bookmaker'],o,r['captured_at']))
    t=json.load(open(OLD/f'{lg}-penalty-takers.json')); takers[lg]={BOARD.norm(k):v for k,v in t.items() if isinstance(v,dict)}
names=B.club_names(ms)
lines={}; played={}
for lg,f in fixtures:
    h,a=B.LINES.team_id(f['home_team'],names[lg]),B.LINES.team_id(f['away_team'],names[lg])
    m=[m for m in ms if m['league']==lg and m['date'] in (DAY,'2026-12-05') and m['home']['tid']==h and m['away']['tid']==a]
    assert len(m)==1,(lg,f['home_team'],f['away_team'],h,a,len(m)); m=m[0]; played[lg]=m
    lines[(lg,h,a)]=(m['lines'][0],m['lines'][1],'football-data '+str(m.get('book')))
hist=[m for m in ms]
rows,skipped=B.forecast_many(fixtures,hist,lines,NOW,takers,None,None)
assert not skipped,skipped
# each player's league appearances in the match data before the day
last_app=collections.defaultdict(list)
for m in ms:
    if m['date']>=DAY: continue
    for s in ('home','away'):
        for p in m[s]['starters']+m[s]['subs']:
            if p['minutes']>0: last_app[p['pid']].append(m['date'])
out=[]
for i,(lg,f) in enumerate(fixtures):
    m=played[lg]; res={}
    for s in ('home','away'):
        for p in m[s]['starters']: res[p['pid']]=('started',p['goals'])
        for p in m[s]['subs']: res[p['pid']]=('sub',p['goals'])
    for r in rows[i]:
        o=old.get((lg,BOARD.norm(r['player_name'])))
        if o is None:
            hit=best_name_match(r['player_name'],[v['player_name'] for (l,_),v in old.items() if l==lg and v['player_team'] and BOARD.norm(v['player_team'])[:4]==BOARD.norm(r['player_team'])[:4]],minimum_score=82)
            o=next((v for (l,_),v in old.items() if l==lg and v['player_name']==hit),None) if hit else None
        qs=[q for q in quotes[lg] if best_name_match(r['player_name'],[q[0]],minimum_score=82)]
        latest={}
        for nm,book,odds,cap in qs:
            if book not in latest or cap>latest[book][1]: latest[book]=(odds,cap)
        best=max(((v[0],b,v[1]) for b,v in latest.items()),default=None)
        pid=r['source_player_id']; apps=sorted(last_app.get(pid,[]))
        through=(o or {}).get('input_through') or ''
        newer=[d for d in apps if d>through] if through else []
        out.append(dict(league=lg,match=f"{f['home_team']} v {f['away_team']}",team=r['player_team'],player=r['player_name'],
            old_p=(o or {}).get('probability'),old_fair=round(1/o['probability'],2) if o and o.get('probability') else None,
            old_through=through,old_limited=bool((o or {}).get('limited_data')),old_status=(o or {}).get('allocation_status'),old_minutes=(o or {}).get('expected_minutes'),
            old_pen=(o or {}).get('penalty_lambda'),
            last_league_appearance=apps[-1] if apps else None,newer_appearances=len(newer),
            new_p=r['probability'],new_fair=round(1/r['probability'],2),new_role=r['role'],new_basis=r['position_basis'],new_minutes=r['expected_minutes'],
            new_limited=r['limited_data'],new_through=r['input_through'],new_pen=r['penalty_basis'],team_goals=r['team_expected_goals'],
            best_odds=best[0] if best else None,best_book=best[1] if best else None,best_at=best[2] if best else None,books={b:v[0] for b,v in latest.items()},
            result=res.get(pid,('not in squad',0))[0] if pid else 'unknown',goals=res.get(pid,('',0))[1] if pid else None))
json.dump(out,open(OUT,'w'),ensure_ascii=False,indent=1)
print('rows',len(out),'old found',sum(r['old_fair'] is not None for r in out),'with a price',sum(r['best_odds'] is not None for r in out))
c=collections.Counter()
for r in out:
    c['limited' if r['old_limited'] else 'stale' if r['newer_appearances']>0 else 'other']+=1
print('old hold reason (rebuilt):',dict(c)); print('old input_through values:',collections.Counter(r['old_through'] for r in out).most_common(6))
print('lines',{k:(round(v[0],2),round(v[1],2),v[2]) for k,v in lines.items()})
