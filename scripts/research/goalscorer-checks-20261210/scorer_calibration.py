"""Walk-forward calibration of goalscorer_v3.BOARD_VERSION on played matches. Totals only.

    python scorer_calibration.py <repo root> <rows.json>
"""
import sys,json,math,collections
from pathlib import Path
ROOT=Path(sys.argv[1]); sys.path.insert(0,str(ROOT/'scripts'))
import goalscorer_v3 as L, pitchapi_store as STORE
def load():
    ms=[]; found={}
    for lg in L.LEAGUES:
        for name,season in ((f"{lg}-2025-2026.json.gz","2025-2026"),(f"{lg}.json.gz","2026-2027")):
            p=ROOT/'data/goalscorer/pitchapi'/name
            if not STORE.exists(p): continue
            part=L.load_season(p,lg)
            for m in part: m['season']=season
            fd=ROOT/'data/team-shots/historical'/f"{lg}-{season}.csv"
            if fd.exists(): found[(lg,season)]=L.attach_lines(part,fd)+(sum(1 for m in part if m.get('lines')),len(part))
            ms+=part
    return ms,found
def outcomes(ms):
    y={}
    for m in ms:
        for s in ('home','away'):
            for p in m[s]['starters']:
                y[(m['league'],m['id'],p['pid'])]=(1 if p['goals']>0 else 0, p['minutes'], p.get('npxg',0))
    return y
def table(rows,key,label):
    g=collections.defaultdict(list)
    for r in rows: g[key(r)].append(r)
    print(f'-- {label}')
    for k in sorted(g,key=str):
        v=g[k]; e=sum(r['p'] for r in v); a=sum(r['y'] for r in v)
        se=math.sqrt(sum(r['p']*(1-r['p']) for r in v))
        print(f'  {str(k):14s} n={len(v):6d} expected={e:7.1f} actual={a:5d} E/A={e/a if a else float("nan"):.3f} z={(a-e)/se:+.2f} mean_fair={len(v)/e:6.2f}')
if __name__=='__main__':
    ms,found=load()
    print('lines attached (rows matched, rows, matches with lines, matches):',found)
    cfg=dict(L.BOARD_VERSION)
    rows=L.run(ms,cfg); y=outcomes(ms); season={(m['league'],m['id']):m['season'] for m in ms}
    for r in rows:
        r['y'],r['min'],r['x']=y[(r['league'],r['fixture'],r['pid'])]; r['season']=season[(r['league'],r['fixture'])]
    json.dump(rows,open(sys.argv[2],'w'))
    for label,sel in (('2026-27 all',lambda r:r['season']=='2026-2027'),('2025-26 from Nov (after warm-up)',lambda r:r['season']=='2025-2026' and r['date']>='2025-11-01')):
        sub=[r for r in rows if sel(r)]
        print('=====',label,L.summary(sub))
        table(sub,lambda r:r['role'],'by role')
        band=lambda r:(lambda f:'a <3' if f<3 else 'b 3-5' if f<5 else 'c 5-10' if f<10 else 'd 10-20' if f<20 else 'e 20-40' if f<40 else 'f 40+')(1/r['p'])
        table(sub,band,'by fair odds band')
        table(sub,lambda r:r['league'],'by league')
        table(sub,lambda r:'pen1' if r['pen_rank']==0 else 'pen2' if r['pen_rank']==1 else 'none','by penalty rank')
