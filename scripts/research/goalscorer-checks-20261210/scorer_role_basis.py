"""Registered role-basis test (docs/research/goalscorer-role-basis-20261210.md). Prints totals only."""
import sys,json,copy,collections,datetime as dt
from pathlib import Path
ROOT=Path(sys.argv[1]); sys.path.insert(0,str(ROOT/'scripts')); sys.path.insert(0,str(Path(__file__).resolve().parent))
import goalscorer_v3 as L, goalscorer_v3_board as B
import scorer_calibration as calib
ms,found=calib.load()
for m in ms: m['id']=str(m['id'])
ms.sort(key=lambda m:(m['date'],m['league'],m['id']))
starts=collections.defaultdict(list)   # pid -> [(ordinal, role)]
extra=[]; meta={}
i=0
HALF=120
def usual(pid,day):
    w=collections.Counter()
    for then,role in starts[pid]: w[role]+=0.5**((day-then)/HALF)
    return max(sorted(w),key=w.get) if w else None
while i<len(ms):
    j=i
    while j<len(ms) and ms[j]['date']==ms[i]['date']: j+=1
    day=dt.date.fromisoformat(ms[i]['date']).toordinal()
    for m in ms[i:j]:
        if m['season']!='2026-2027' or not m.get('lines'): continue
        for arm in ('U','C'):
            f=copy.deepcopy(m); f['id']=arm+'|'+m['id']; f['future']=True
            for s in ('home','away'):
                for p in f[s]['starters']:
                    if p['role']=='GK': continue
                    have=starts[p['pid']]
                    if have:
                        new=usual(p['pid'],day) if arm=='U' else max(have)[1]
                        meta[(arm,m['league'],m['id'],p['pid'])]=(new,p['role'],True)
                    else:
                        new=B.BASE_ROLE[B.LINE_OF[p['role']]]
                        meta[(arm,m['league'],m['id'],p['pid'])]=(new,p['role'],False)
                    p['role']=new
            extra.append(f)
    for m in ms[i:j]:
        for s in ('home','away'):
            for p in m[s]['starters']:
                if p['role']!='GK': starts[p['pid']].append((day,p['role']))
    i=j
rows=L.run(ms+extra,L.BOARD_VERSION)
y=calib.outcomes(ms)
arm=collections.defaultdict(dict)
for r in rows:
    a,_,fid=r['fixture'].partition('|') if '|' in r['fixture'] else ('A','',r['fixture'])
    key=(r['league'],fid,r['pid'])
    arm[a][key]=dict(r,fixture=fid,y=y[key][0])
keys=[k for k in arm['U'] if meta[('U',)+k][2]]
print('scored rows (2026/27 outfield starters with an earlier start):',len(keys),'fixtures',len({k[:2] for k in keys}))
acc=lambda a:sum(meta[(a,)+k][0]==meta[(a,)+k][1] for k in keys)/len(keys)
print('names the true role: usual %.4f  last start %.4f'%(acc('U'),acc('C')))
diff=[k for k in keys if meta[('U',)+k][0]!=meta[('C',)+k][0]]
print('rows where the two arms differ:',len(diff),'fixtures',len({k[:2] for k in diff}))
print('  on those: true role named by usual %.4f, by last start %.4f'%(sum(meta[('U',)+k][0]==meta[('U',)+k][1] for k in diff)/len(diff),sum(meta[('C',)+k][0]==meta[('C',)+k][1] for k in diff)/len(diff)))
def show(label,ks):
    for a,name in (('U','usual'),('C','last start'),('A','team sheet (reference)')):
        s=L.summary([arm[a][k] for k in ks]); print('  %-24s %-24s n=%d expected=%.1f actual=%d E/A=%.3f logloss=%.5f brier=%.5f'%(label,name,s['n'],s['expected'],s['actual'],s['ea'],s['logloss'],s['brier']))
    pt,lo,hi=L.paired_boot([arm['U'][k] for k in ks],[arm['C'][k] for k in ks])
    print('  %-24s log loss usual minus last start: %+.5f  95%% interval %+.5f to %+.5f (positive favours last start)'%(label,pt,lo,hi))
show('differing rows',sorted(diff)); show('all scored rows',sorted(keys))
json.dump(dict(scored=len(keys),differ=len(diff)),open(sys.argv[2],'w'))
# direction of the role changes on differing rows
c=collections.Counter((meta[('U',)+k][0],meta[('C',)+k][0]) for k in diff)
print('most common usual -> last start:',c.most_common(8))
