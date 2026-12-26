"""Bench share, minutes and history-depth checks on the walk-forward rows written by scorer_calibration.py."""
import sys,json,collections,math
from pathlib import Path
ROOT=Path(sys.argv[1]); sys.path.insert(0,str(ROOT/'scripts')); sys.path.insert(0,str(Path(__file__).resolve().parent))
import goalscorer_v3 as L, goalscorer_v3_board as B, scorer_calibration as calib
ms,_=calib.load()
rows=json.load(open(sys.argv[2]))
cur=[r for r in rows if r['season']=='2026-2027']
# bench share: model's share left for the bench against the bench's real share of goals scored by named players
teamshare=collections.defaultdict(float)
for r in cur: teamshare[(r['league'],r['fixture'],r['team'])]+=r['share']
model_bench=1-sum(teamshare.values())/len(teamshare)
g_st=g_sub=0
for m in ms:
    if m['season']!='2026-2027': continue
    for s in ('home','away'):
        g_st+=sum(p['goals'] for p in m[s]['starters']); g_sub+=sum(p['goals'] for p in m[s]['subs'])
print('bench share of goals 2026/27: model leaves %.3f, actual %.3f (starters %d, subs %d)'%(model_bench,g_sub/(g_st+g_sub),g_st,g_sub))
# minutes
print('minutes 2026/27: expected %.1f, actual %.1f'%(90*sum(r['m'] for r in cur)/len(cur),sum(r['min'] for r in cur)/len(cur)))
# history depth at pricing time
played=collections.defaultdict(float); bucket=collections.defaultdict(list)
byfix=collections.defaultdict(list)
for r in rows: byfix[(r['league'],str(r['fixture']))].append(r)
ms.sort(key=lambda m:(m['date'],m['league'],str(m['id'])))
i=0
while i<len(ms):
    j=i
    while j<len(ms) and ms[j]['date']==ms[i]['date']: j+=1
    for m in ms[i:j]:
        if m['season']=='2026-2027':
            for r in byfix.get((m['league'],str(m['id'])),[]):
                h=played[r['pid']]; b='a none' if h==0 else 'b 1-449' if h<450 else 'c 450-899' if h<900 else 'd 900+'
                bucket[b].append(r)
    for m in ms[i:j]:
        for s in ('home','away'):
            for p in m[s]['starters']+m[s]['subs']: played[p['pid']]+=p['minutes']
    i=j
print('2026/27 by minutes of history before the match:')
for b in sorted(bucket):
    v=bucket[b]; e=sum(r['p'] for r in v); a=sum(r['y'] for r in v); se=math.sqrt(sum(r['p']*(1-r['p']) for r in v))
    print('  %-10s n=%5d expected=%6.1f actual=%4d E/A=%.3f z=%+.2f logloss=%.4f'%(b,len(v),e,a,e/a if a else float('nan'),(a-e)/se,sum(L.ll(r['p'],r['y']) for r in v)/len(v)))
