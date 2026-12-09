"""Chronological style records for isolated research. Never writes live inputs."""
from __future__ import annotations
import argparse, bisect, csv, hashlib, importlib.util, itertools, json, math, os, re, shutil, sys, tempfile
from collections import Counter, defaultdict, deque
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import numpy as np

sys.dont_write_bytecode=True
VERSION='matchup-context-history-v1'
SURFACES={'1':1,'2':2,'3':3,'4':4,'5':5,'6':6}
NAMES={1:'Hard',2:'Clay',3:'I.hard',4:'Carpet',5:'Grass',6:'Acrylic'}
DTYPE=np.dtype([('pid','i4'),('day','i4'),('sf','u1'),('y','u1'),('flags','u1'),
                ('expected','f8'),('won','i4'),('total','i4')])
LEFT=1;BIG=2;ALT=4;UNKNOWN_SERVER=8;REVIEWED_ALT=16

def read(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def atomic(path,obj):
    fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf8') as f:json.dump(obj,f,allow_nan=False,ensure_ascii=False,indent=2)
        os.replace(tmp,path)
    finally:
        if Path(tmp).exists():Path(tmp).unlink()
def load_geo(root):
    path=root/'scripts/refresh-tennis-context-research.py'
    spec=importlib.util.spec_from_file_location('context_geo',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod
def fixture(row):
    w,l,t,r=(int(row[k]) for k in ('winner_id','loser_id','tour_id','round_id'))
    return (t,r,min(w,l),max(w,l))
def service(row):
    vals=[]
    for p,o in [('w_','l_'),('l_','w_')]:
        fs,tot,w1,w2,second,rpw,rpt,opp_tot,opp_won=(
            int(row[p+'fs']),int(row[p+'fsof']),int(row[p+'w1s']),int(row[p+'w2s']),
            int(row[p+'w2sof']),int(row[p+'rpw']),int(row[p+'rpwof']),
            int(row[o+'fsof']),int(row[o+'w1s'])+int(row[o+'w2s']))
        if not (tot>0 and 0<=fs<=tot and second==tot-fs and
                0<=w1<=fs and 0<=w2<=second and rpt==opp_tot and rpw==opp_tot-opp_won):
            raise ValueError('Inconsistent service/return counts')
        vals.extend((w1+w2,tot))
    return tuple(vals)
def server_class(won,total):
    return total>=500 and won/total>=.68
def residual(rows,flag,day):
    mask=(rows['day']<day)&(rows['day']>=day-1095)&((rows['flags']&flag)>0)
    subset=rows[mask];n=len(subset)
    return float((subset['y'].sum()-subset['expected'].sum())/(n+20)),n
def build_tour(root,tour,asof,geo,registry,stored):
    data=root/'data/oncourt';audit=Counter()
    names={int(r['id']):r['name'] for r in read(data/f'players_{tour}.csv') if '/' not in r['name']}
    left={int(r['player_id']) for r in read(data/f'categories_{tour}.csv') if r.get('cat1','').lower()=='true'}
    tours={int(r['id']):r for r in read(data/f'tours_{tour}.csv')}
    sys.path.insert(0,str(root/'scripts'))
    from tennis_event_integrity import completed_score,event_phase
    games={};conflicts=set()
    for r in read(data/f'games_{tour}.csv'):
        try:
            key=fixture(r);w=int(r['winner_id']);l=int(r['loser_id']);tid=key[0];dt=date.fromisoformat(r['date']).toordinal()
            if dt>=asof.toordinal():audit['same_day_or_future']+=1;continue
            if w==l or w not in names or l not in names or tid not in tours:continue
            sf=SURFACES.get(str(tours[tid]['court_id']))
            if not sf or event_phase(r['round_id']) is None or not completed_score(r['result']):
                audit['invalid_or_unfinished']+=1;continue
            value=(dt,w,l,tid,sf,r['result'])
            if key in games:
                if games[key]!=value:conflicts.add(key)
                else:audit['duplicate_identical']+=1
            else:games[key]=value
        except (ValueError,KeyError,TypeError):audit['invalid_identity_or_date']+=1
    for k in conflicts:games.pop(k,None)
    audit['conflicting_results']=len(conflicts)
    counts={};bad=set()
    for r in read(data/f'stat_{tour}.csv'):
        key=None
        try:
            key=fixture(r)
            if key not in games:continue
            if int(r['winner_id'])!=games[key][1]:bad.add(key);continue
            values=service(r)
            if key in counts and counts[key]!=values:bad.add(key)
            else:counts[key]=values
        except (ValueError,TypeError,KeyError):
            audit['invalid_point_counts']+=1
            if key is not None:bad.add(key)
    for k in bad:counts.pop(k,None)
    audit['conflicting_or_invalid_stat_keys']=len(bad)
    ordered=sorted((v[0],k,v) for k,v in games.items());del games
    array=np.empty(2*len(ordered),dtype=DTYPE);pos=0
    rolling=defaultdict(deque);totals=defaultdict(lambda:[0,0]);elo=defaultdict(lambda:1500.)
    locations={};last=None
    boundaries=sorted({d for r in registry for d in (r['valid_from'],(date.fromisoformat(r['valid_to'])+timedelta(days=1)).isoformat())})
    for day,group in itertools.groupby(ordered,key=lambda r:r[0]):
        daystr=date.fromordinal(day).isoformat();dayupdates=defaultdict(float);pointupdates=[]
        def prior(pid,sf):
            key=(pid,sf);q=rolling[key];tot=totals[key]
            while q and q[0][0]<day-365:
                _,w,n=q.popleft();tot[0]-=w;tot[1]-=n
            return tot
        for _,key,g in group:
            _,w,l,tid,sf,_=g;t=tours[tid]
            loc_key=(tid,bisect.bisect_right(boundaries,daystr))
            if loc_key not in locations:locations[loc_key]=geo.elevation(t,tour,daystr,registry,stored)
            altitude,status,_=locations[loc_key]
            if altitude is not None and not -500<=altitude<=6000:raise ValueError('Invalid elevation')
            expected=1/(1+10**((elo[l,sf]-elo[w,sf])/400))
            sw,sl=prior(w,sf),prior(l,sf)
            bw,bl=server_class(*sw),server_class(*sl)
            point=counts.get(key,(0,0,0,0))
            for pid,opponent,y,p,oppbig,oppn,won,total in (
                (w,l,1,expected,bl,sl[1],point[0],point[1]),
                (l,w,0,1-expected,bw,sw[1],point[2],point[3])):
                flags=(LEFT if opponent in left else 0)|(BIG if oppbig else 0)|(UNKNOWN_SERVER if oppn<500 else 0)
                if altitude is not None and altitude>=200:flags|=ALT
                if altitude is not None and altitude>=200 and status=='reviewed_terrain':flags|=REVIEWED_ALT
                array[pos]=(pid,day,sf,y,flags,p,won,total);pos+=1
                audit['vs_big_server_appearances']+=int(oppbig)
                audit['server_class_unknown_appearances']+=int(oppn<500)
                if total:pointupdates.append((pid,sf,won,total))
            dayupdates[w,sf]+=24*(1-expected);dayupdates[l,sf]-=24*(1-expected)
            audit['valid_matches']+=1;audit['matches_'+status]+=1;audit['matches_with_point_stats']+=int(key in counts)
        for k,delta in dayupdates.items():elo[k]+=delta
        for pid,sf,won,total in pointupdates:
            rolling[pid,sf].append((day,won,total));totals[pid,sf][0]+=won;totals[pid,sf][1]+=total
        last=day
    if last is None or asof.toordinal()-last>7:raise ValueError(tour+' history is stale')
    order=np.lexsort((array['day'],array['sf'],array['pid']));array=array[order]
    summary=[];asord=asof.toordinal()
    starts=np.flatnonzero(np.r_[True,(array['pid'][1:]!=array['pid'][:-1])|(array['sf'][1:]!=array['sf'][:-1])])
    ends=np.r_[starts[1:],len(array)]
    for start,end in zip(starts,ends):
        rows=array[start:end];pid=int(rows['pid'][0]);sf=int(rows['sf'][0])
        n=int(((rows['flags']&BIG)>0).sum());wins=int(rows['y'][(rows['flags']&BIG)>0].sum())
        recent=rows[rows['day']>=asord-365];w=int(recent['won'].sum());s=int(recent['total'].sum())
        res,n3=residual(rows,BIG,asord)
        summary.append(dict(tour=tour,player_id=pid,player=names[pid],surface=NAMES[sf],
            current_big_server=server_class(w,s),classification_available=s>=500,
            prior_365_service_points=s,service_points_won_pct=w/s if s else None,
            vs_big_matches=n,vs_big_wins=wins,vs_big_losses=n-wins,vs_big_win_pct=wins/n if n else None,
            residual_3y=res,residual_3y_matches=n3,pricing_enabled=False))
    audit=dict(audit)
    audit.update(players=len(names),player_surface_records=len(summary),last_result=date.fromordinal(last).isoformat(),
        active_big_server_records=sum(r['current_big_server'] for r in summary),
        records_with_big_server_history=sum(r['vs_big_matches']>0 for r in summary))
    return array,summary,dict(audit)

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path)
    p.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(timezone.utc).date());a=p.parse_args()
    root=a.root.resolve();out=(a.output or root/'data/tennis-ml-research/matchup-context-v1').resolve()
    if not any(x in out.parts for x in ('outputs','tennis-ml-research')):raise ValueError('Research output only')
    out.mkdir(parents=True,exist_ok=True)
    lock=open(out/'.refresh.lock','a+b')
    try:
        lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:print('Matchup history already refreshing');return 0
        geo=load_geo(root);registry_path=root/'config/tennis-context-venue-registry.json'
        metadata=root/'data/tennis-ml-research/context-records-v1/stored-atp-tours.json'
        sources=[Path(__file__).resolve(),root/'scripts/refresh-tennis-context-research.py',root/'scripts/tennis_event_integrity.py',registry_path,metadata]
        sources += [root/f'data/oncourt/{kind}_{tour}.csv' for tour in ('atp','wta') for kind in ('players','tours','games','categories','stat')]
        hashes={str(p):sha(p) for p in sources}
        for tour in ('atp','wta'):
            for kind in ('games','stat'):
                src=root/f'data/oncourt/{kind}_{tour}.csv'
                if a.as_of==datetime.now(timezone.utc).date() and datetime.now(timezone.utc).timestamp()-src.stat().st_mtime>96*3600:raise ValueError('Stale '+src.name)
        statuspath=out/'capture-status.json';old={}
        if statuspath.exists():
            old=json.loads(statuspath.read_text())
            if old.get('status')=='RESEARCH_REFRESHED' and old.get('version')==VERSION and old.get('as_of')==a.as_of.isoformat() and old.get('source_hashes')==hashes and all((out/k).exists() and sha(out/k)==v for k,v in old.get('output_hashes',{}).items()) and len(old.get('output_hashes',{}))==3:
                print('Validated matchup history unchanged; skipping');return 0
        registry=json.loads(registry_path.read_text());stored={str(r['id']):r for r in json.loads(metadata.read_text())['rows']}
        fingerprint=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:16]
        generation=out/f'{a.as_of.isoformat()}-{fingerprint}'
        generation.mkdir(exist_ok=True)
        audits={};summaries=[];temporary=[]
        for tour in ('atp','wta'):
            rows,summary,audit=build_tour(root,tour,a.as_of,geo,registry,stored)
            fd,tmp=tempfile.mkstemp(dir=generation,suffix='.npz');os.close(fd)
            np.savez_compressed(tmp,rows=rows);temporary.append((Path(tmp),generation/f'{tour}-history.npz'))
            audits[tour]=audit;summaries.extend(summary);del rows
            print(tour,json.dumps(audit),flush=True)
        if any(sha(p)!=v for p,v in hashes.items()):raise ValueError('Sources changed mid-build; retaining last good history')
        for tmp,path in temporary:os.replace(tmp,path)
        atomic(generation/'player-big-server-records.json',dict(as_of=a.as_of.isoformat(),version=VERSION,pricing_enabled=False,records=summaries))
        status=dict(status='RESEARCH_REFRESHED',version=VERSION,as_of=a.as_of.isoformat(),generated_at=datetime.now(timezone.utc).isoformat(),
            pricing_enabled=False,live_database_written=False,tours=audits,source_hashes=hashes,generation=generation.name,
            output_hashes={str(p.relative_to(out)):sha(p) for p in [generation/'atp-history.npz',generation/'wta-history.npz',generation/'player-big-server-records.json']})
        # Only the atomic manifest switch publishes a generation. An interrupted
        # rebuild cannot replace part of the previously validated snapshot.
        atomic(statuspath,status)
        prior=old.get('generation') or old.get('last_good',{}).get('generation')
        for folder in out.iterdir():
            if not folder.is_dir() or not re.fullmatch(r'\d{4}-\d{2}-\d{2}-[0-9a-f]{16}',folder.name):continue
            if folder.name in {generation.name,prior}:continue
            target=folder.resolve()
            if target.parent!=out or not target.is_relative_to(out):raise ValueError('Unsafe generated-history cleanup')
            shutil.rmtree(target)
        return 0
    except Exception as exc:
        last_good=old if 'old' in locals() and old.get('status')=='RESEARCH_REFRESHED' else old.get('last_good',{}) if 'old' in locals() else {}
        atomic(out/'capture-status.json',dict(status='REFRESH_FAILED',error=str(exc)[:300],checked_at=datetime.now(timezone.utc).isoformat(),pricing_enabled=False,last_good=last_good))
        raise
    finally:lock.close()
if __name__=='__main__':raise SystemExit(main())
