"""Refresh isolated player context records. No live-table writes or pricing changes."""
from __future__ import annotations
import argparse, bisect, csv, hashlib, json, os, re, sys, tempfile, unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

SURFACES={'1':'Hard','2':'Clay','3':'Hard','4':'Carpet','5':'Grass','6':'Acrylic'}
REVISION='context-records-research-v1'
def read(p):
    with Path(p).open(encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=path.name+'.',suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=None if 'records' in value else 2)
        os.replace(tmp,path)
    finally:
        if Path(tmp).exists():Path(tmp).unlink()
def norm(s):
    return re.sub('[^a-z0-9]+',' ',''.join(c for c in unicodedata.normalize('NFKD',str(s).lower()) if not unicodedata.combining(c))).strip()
def event(t):
    name=norm(t['name'].split(' - ')[-1])
    return 'new york' if name in ('u s open','us open') else name
def elevation(t,tour,day,registry,stored):
    exact=[r for r in registry if str(t['rank']) in ('2','3','4') and
        event(t)==r['event'] and t['country']==r['country'] and str(t['court_id'])==r['court_id']
        and r['valid_from']<=day<=r['valid_to'] and tour in r.get('tours',['atp'])]
    if len(exact)>1:raise ValueError('Ambiguous verified venue mapping')
    if exact:return float(exact[0]['altitude_m']),'reviewed_terrain',exact[0]['venue_id']
    # DB oncourt_tours IDs are ATP IDs. Never join WTA by colliding numeric IDs.
    old=stored.get(str(t['id'])) if tour=='atp' else None
    if old and old.get('altitude') is not None:
        # Identity changes invalidate a cached mapping, instead of silently reusing it.
        if norm(old['name'])!=norm(t['name']) or str(old['court_id'])!=str(t['court_id']):
            return None,'identity_conflict',''
        return float(old['altitude']),'legacy_unverified',f"legacy-atp:{t['id']}"
    return None,'unknown',''
def refresh_metadata(root,cache,days=7):
    if cache.exists() and datetime.now(timezone.utc).timestamp()-cache.stat().st_mtime<days*86400:
        return
    import requests
    for name in ('.env.local','env.local'):
        p=root/name
        if p.exists():
            for line in p.read_text(encoding='utf-8').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    k,v=line.split('=',1);os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))
    base=os.environ['NEXT_PUBLIC_SUPABASE_URL'].rstrip('/')+'/rest/v1/'
    key=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ['NEXT_PUBLIC_SUPABASE_ANON_KEY']
    session=requests.Session();session.headers.update({'apikey':key,'Authorization':'Bearer '+key})
    rows=[]
    for offset in range(0,100000,1000):
        response=session.get(base+'oncourt_tours',params={'select':'id,name,court_id,rank,altitude,date','order':'id.asc','offset':offset,'limit':1000},timeout=15)
        response.raise_for_status();chunk=response.json();rows.extend(chunk)
        if len(chunk)<1000:break
    else:raise RuntimeError('Metadata page bound exceeded')
    if len(rows)!=len({r['id'] for r in rows}):raise RuntimeError('Duplicate metadata IDs')
    atomic_json(cache,{'fetched_at':datetime.now(timezone.utc).isoformat(),'rows':rows})
def unchanged_snapshot(out,as_of,registry,stored):
    status_path=out/'capture-status.json';snapshot_path=out/'player-context-records.json'
    if not status_path.exists() or not snapshot_path.exists():return False
    status=json.loads(status_path.read_text(encoding='utf-8'))
    if status.get('status')!='RESEARCH_REFRESHED' or status.get('revision')!=REVISION or status.get('as_of')!=as_of.isoformat():
        return False
    if status.get('snapshot_sha256')!=sha(snapshot_path):return False
    payload=json.loads(snapshot_path.read_text(encoding='utf-8'))
    hashes=payload.get('source_hashes',{})
    if not hashes or any(str(p) not in hashes for p in (registry,stored,Path(__file__).resolve())):return False
    return all(Path(p).exists() and sha(p)==h for p,h in hashes.items())
def build(root,out,registry_path,stored_path,as_of):
    sys.path.insert(0,str(root/'scripts'))
    from tennis_event_integrity import completed_score,event_phase
    registry=json.loads(registry_path.read_text(encoding='utf-8'))
    boundaries=sorted({d for r in registry for d in (r['valid_from'],(date.fromisoformat(r['valid_to'])+timedelta(days=1)).isoformat())})
    stored={str(r['id']):r for r in json.loads(stored_path.read_text(encoding='utf-8'))['rows']}
    records=[];coverage=[];exceptions=[];audits={};latest={};hashes={str(Path(__file__).resolve()):sha(__file__)}
    for tour in ('atp','wta'):
        source=root/'data/oncourt'
        inputs={k:source/f'{k}_{tour}.csv' for k in ('players','tours','games','categories')}
        for k,p in inputs.items():
            if k!='categories' and not p.exists():raise RuntimeError(f'Missing source {p.name}')
            if p.exists():hashes[str(p)]=sha(p)
        # A current as-of build must never call old extracted histories fresh.
        if as_of==datetime.now(timezone.utc).date() and datetime.now(timezone.utc).timestamp()-inputs['games'].stat().st_mtime>96*3600:
            raise RuntimeError(f'{tour} source file older than 96 hours')
        names={r['id']:r['name'] for r in read(inputs['players']) if '/' not in r['name']}
        tours={r['id']:r for r in read(inputs['tours'])}
        left={r['player_id'] for r in read(inputs['categories']) if r.get('cat1','').lower()=='true'} if inputs['categories'].exists() else set()
        grouped={};conflicts=set();ex=Counter()
        for g in read(inputs['games']):
            k=(g['winner_id'],g['loser_id'],g['tour_id'],g['round_id'])
            if g['date']>=as_of.isoformat():ex['same_day_or_future']+=1;continue
            if k in grouped:
                if (g['date'],g['result'])!=(grouped[k]['date'],grouped[k]['result']):conflicts.add(k)
                else:ex['duplicate_identical']+=1
            else:grouped[k]=g
        stats=defaultdict(Counter);details={};allplayers=defaultdict(Counter);recent=set();location_cache={}
        for k,g in grouped.items():
            w,l,tid,rnd=k
            if k in conflicts:ex['conflicting_result']+=1;continue
            if w not in names or l not in names or w==l:ex['unknown_or_doubles_identity']+=1;continue
            t=tours.get(tid)
            if not t or t['court_id'] not in SURFACES:ex['unknown_tournament_or_surface']+=1;continue
            if event_phase(rnd) is None:ex['unknown_round']+=1;continue
            if not completed_score(g['result']):ex['unfinished_or_invalid_score']+=1;continue
            try:day=date.fromisoformat(g['date'])
            except ValueError:ex['invalid_date']+=1;continue
            sf=SURFACES[t['court_id']]
            location_key=(tid,bisect.bisect_right(boundaries,g['date']))
            if location_key not in location_cache:location_cache[location_key]=elevation(t,tour,g['date'],registry,stored)
            alt,status,venue=location_cache[location_key]
            if alt is not None and not (-500<=alt<=6000):raise RuntimeError('Invalid altitude')
            ex['valid_matches']+=1;ex['matches_'+status]+=1
            latest[tour]=max(latest.get(tour,''),g['date'])
            if day>=as_of-timedelta(days=365):recent.update([w,l])
            for pid,opid,won in ((w,l,1),(l,w,0)):
                s=stats[(pid,sf)];s['matches']+=1;s['wins']+=won
                allplayers[pid]['matches']+=1
                if status in ('unknown','identity_conflict'):
                    s['unknown_elevation_matches']+=1
                elif alt>=200:
                    s['altitude_matches']+=1;s['altitude_wins']+=won
                    if status=='reviewed_terrain':
                        s['reviewed_altitude_matches']+=1;s['reviewed_altitude_wins']+=won
                    else:s['legacy_altitude_matches']+=1
                if opid in left:
                    s['vs_left_matches']+=1;s['vs_left_wins']+=won
                details[(pid,sf)]=max(details.get((pid,sf),''),g['date'])
            if day>=as_of-timedelta(days=365) and status in ('unknown','identity_conflict'):
                exceptions.append((tour,tid,t['name'],sf,t['rank'],status))
        if not latest.get(tour) or (as_of-date.fromisoformat(latest[tour])).days>7:
            raise RuntimeError(f'{tour} completed-result coverage more than seven days old')
        for (pid,sf),s in sorted(stats.items()):
            a=s['altitude_matches'];v=s['reviewed_altitude_matches'];n=s['matches'];leftn=s['vs_left_matches']
            records.append(dict(tour=tour,player_id=pid,player=names[pid],surface=sf,**dict(s),
                losses=n-s['wins'],altitude_losses=a-s['altitude_wins'],win_pct_at_altitude=s['altitude_wins']/a if a else None,
                reviewed_altitude_win_pct=s['reviewed_altitude_wins']/v if v else None,
                vs_left_win_pct=s['vs_left_wins']/leftn if leftn else None,
                data_through=details[(pid,sf)],as_of=as_of.isoformat(),
                coverage='reviewed_evidence' if v else 'legacy_elevation_only' if a else 'no_known_altitude_matches',
                pricing_enabled=False))
        for pid,name in names.items():
            coverage.append(dict(tour=tour,player_id=pid,player=name,completed_matches=allplayers[pid]['matches'],
                active_last_365d=pid in recent,record_status='has_completed_history' if allplayers[pid]['matches'] else 'no_completed_history',
                handedness='verified_left' if pid in left else 'not_verified_left'))
        audits[tour]=dict(ex,players=len(names),players_with_history=sum(s['matches']>0 for s in allplayers.values()),recent_players=len(recent),
            last_completed_result=latest[tour],left_handed_ids=len(left),category_source_present=inputs['categories'].exists())
    hashes[str(registry_path)]=sha(registry_path);hashes[str(stored_path)]=sha(stored_path)
    # Verify sources did not change mid-build (including scheduled extraction).
    if any(sha(p)!=h for p,h in hashes.items()):raise RuntimeError('Source changed during refresh; retained last good snapshot')
    payload=dict(revision=REVISION,as_of=as_of.isoformat(),generated_at=datetime.now(timezone.utc).isoformat(),
        pricing_enabled=False,threshold_m=200,records=records,source_hashes=hashes)
    atomic_json(out/'player-context-records.json',payload)
    for filename,rows in (('player-coverage.csv',coverage),
        ('missing-elevations.csv',[dict(zip(['tour','tour_id','tournament','surface','rank','status'],v)) for v in sorted(set(exceptions))])):
        fd,tmp=tempfile.mkstemp(dir=out,prefix=filename+'.',suffix='.tmp')
        with os.fdopen(fd,'w',encoding='utf-8',newline='') as f:
            if rows:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        os.replace(tmp,out/filename)
    status=dict(status='RESEARCH_REFRESHED',revision=REVISION,as_of=as_of.isoformat(),
        generated_at=datetime.now(timezone.utc).isoformat(),pricing_enabled=False,live_database_written=False,
        record_count=len(records),player_count=len(coverage),tours=audits,
        snapshot_sha256=sha(out/'player-context-records.json'),
        limitations=['Legacy elevations are not independently verified','WTA does not reuse ATP tour IDs',
            'Unknown history is null, not zero ability','Raw win percentages are not opponent-adjusted pricing effects',
            'Big-server aggregate is not rebuilt by this altitude/handedness collector'])
    atomic_json(out/'capture-status.json',status)
    return status
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--output',type=Path)
    p.add_argument('--registry',type=Path)
    p.add_argument('--stored',type=Path)
    p.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(timezone.utc).date())
    p.add_argument('--offline',action='store_true')
    a=p.parse_args();root=a.root.resolve()
    out=(a.output or root/'data/tennis-ml-research/context-records-v1').resolve()
    if not any(x in out.parts for x in ('outputs','tennis-ml-research')):
        raise RuntimeError('Output must be isolated research; refusing live location')
    out.mkdir(parents=True,exist_ok=True)
    registry=a.registry or root/'config/tennis-context-venue-registry.json'
    stored=a.stored or out/'stored-atp-tours.json'
    lock=open(out/'.refresh.lock','a+b')
    try:
        lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
        if os.name=='nt':
            import msvcrt
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:print('Research context refresh already running');return 0
        else:
            import fcntl
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:print('Research context refresh already running');return 0
        if not a.offline:refresh_metadata(root,stored)
        if unchanged_snapshot(out,a.as_of,registry,stored):
            print('Research context inputs unchanged; existing validated snapshot retained')
            return 0
        status=build(root,out,registry,stored,a.as_of)
        print(json.dumps({k:v for k,v in status.items() if k!='tours'}))
        return 0
    except Exception as exc:
        atomic_json(out/'capture-status.json',{'status':'REFRESH_FAILED','checked_at':datetime.now(timezone.utc).isoformat(),
            'error_type':type(exc).__name__,'message':str(exc)[:300],'last_good_snapshot_retained':(out/'player-context-records.json').exists(),
            'pricing_enabled':False,'live_database_written':False})
        print(f'Research context refresh failed: {type(exc).__name__}');return 1
    finally:lock.close()
if __name__=='__main__':raise SystemExit(main())
