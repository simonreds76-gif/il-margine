"""Refresh unchanged ATP profile calculations before pricing, with exact readback.

Only mutable player_surface_stats[_v2] tables and current input receipts are
written. Issued forecasts, model parameters, prices and historical ledgers are
never edited. Date-only results retain the existing strict-before-today rule.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

from tennis_source_contract import VERSION, validate_profiles, write_profile_contract


DEFAULT_BUILD_TIMEOUT_SECONDS=300


def build_timeout_seconds(env)->int:
    # The build took 63-125 s in Dec 2026; a cold start after a restart needs headroom.
    try:value=int(str(env.get('TENNIS_PROFILE_BUILD_TIMEOUT_SECONDS','')).strip())
    except ValueError:return DEFAULT_BUILD_TIMEOUT_SECONDS
    return value if value>0 else DEFAULT_BUILD_TIMEOUT_SECONDS


BASE_COLS = ('player_id','surface','hold_pct','return_pct','match_count',
             'service_pts','return_pts','hold_pct_long','return_pct_long','match_count_long')
INPUT_FILES = ('games_atp.csv','stat_atp.csv','tours_atp.csv','courts.csv',
               'today_atp.csv','players_atp.csv')

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temp.replace(path)

def load(path):
    try:value=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
    return value if isinstance(value,dict) else {}

def safe_reason(exc):
    import re
    text=str(exc)
    return text if re.fullmatch(r'[a-z0-9_]+(?::[a-z0-9_.]+)?',text) else type(exc).__name__

def row_key(r):return int(r['player_id']),r['surface']

def fixture_key(r):
    return tuple(int(r[k]) for k in ('winner_id','loser_id','tour_id','round_id'))

def changed_rows(expected,observed):
    index={row_key(r):r for r in observed}
    return [r for r in expected if any(index.get(row_key(r),{}).get(k)!=v for k,v in r.items())]

def build_coverage(games,accepted_stats,window,profiles,today,players,surfaces,as_of):
    """Observe native singles independently; no eligibility or rate changes.

    Membership comes from the *same validated rows and exact window map* fed to
    the unchanged aggregation loop. Missing stats never become zero counts.
    """
    names={int(r['id']):(r.get('name') or '') for r in players if str(r.get('id','')).isdigit()}
    targets=set();ignored=Counter()
    for r in today:
        if str(r.get('result') or '').strip():continue
        try:
            a,b,t,rd=(int(r[k]) for k in ('player1_id','player2_id','tour_id','round_id'))
        except (ValueError,TypeError,KeyError):ignored['invalid_identity']+=1;continue
        labels=[names.get(a,''),names.get(b,'')]
        if a<=0 or b<=0 or a==b or any('/' in n or n.lower() in ('bye','qualifier','unknown player','tbd','tba','lucky loser') for n in labels):
            ignored['doubles_or_placeholder']+=1;continue
        targets.add((t,rd,*sorted((a,b))))
    active={(pid,t) for t,rd,a,b in targets for pid in (a,b)}
    valid={fixture_key(r) for r in accepted_stats}
    members=valid & set(window)
    profile_keys={row_key(r) for r in profiles}
    by_player=defaultdict(list);latest={}
    for key in members:
        dt,surface,_=window[key]
        for pid in key[:2]:
            latest[(pid,surface)]=max(latest.get((pid,surface),date.min),dt)
    recent=[];active_players={pid for pid,t in active}
    for key in sorted(members):
        dt,surface,_=window[key]
        if dt < as_of-timedelta(days=14):continue
        for pid in key[:2]:
            if pid in active_players:
                recent.append({'player_id':pid,'name':names.get(pid),'tour_id':key[2],
                    'round_id':key[3],'winner_id':key[0],'loser_id':key[1],
                    'date':dt.isoformat(),'surface':surface,'state':'INCLUDED'})
    seen=set();items=[]
    for r in games:
        try:key=fixture_key(r)
        except (KeyError,TypeError,ValueError):continue
        if key in seen:continue
        seen.add(key)
        for pid in key[:2]:
            if (pid,key[2]) not in active:continue
            rawdate=str(r.get('date') or '')[:10]
            try:dt=date.fromisoformat(rawdate)
            except ValueError:dt=None
            surface=surfaces.get(key[2],'N/A')
            if dt is None:state='DATE_UNVERIFIED'
            elif dt>=as_of:state='SAME_DAY_OR_LATER_EXCLUDED'
            elif key not in window:state='OUTSIDE_PROFILE_WINDOW_OR_SURFACE'
            elif key not in valid:state='MISSING_OR_INVALID_STATS'
            elif (pid,surface) not in profile_keys:state='PROFILE_MISSING'
            else:state='INCLUDED'
            entry={'player_id':pid,'name':names.get(pid),'tour_id':key[2],
                   'round_id':key[3],'winner_id':key[0],'loser_id':key[1],
                   'date':rawdate,'surface':surface,'state':state}
            by_player[(pid,key[2])].append(entry);items.append(entry)
    counts=Counter(r['state'] for r in items)
    return {'as_of':as_of.isoformat(),'cutoff_policy':'match_date < as_of; unchanged date-only chronology',
            'native_unplayed_singles':len(targets),'ignored':dict(ignored),
            'current_edition_player_round_counts':dict(counts),
            'recent_14_day_included_player_rounds':recent,
            'profile_latest_valid_stat_date':[
                {'player_id':pid,'name':names.get(pid),'tour_id':t,'surface':surfaces.get(t,'N/A'),
                 'latest':latest.get((pid,surfaces.get(t,'N/A'))).isoformat() if latest.get((pid,surfaces.get(t,'N/A'))) else None}
                for pid,t in sorted(active)],
            'current_edition_player_rounds':sorted(items,key=lambda r:(r['tour_id'],r['player_id'],r['date'],r['round_id'])),
            'interpretation':'Native unplayed rows are coverage candidates, not verified kickoff times or betting eligibility. Counts are player-rounds, not independent matches.'}

class Store:
    def __init__(self,root):
        import requests
        env=dict(os.environ)
        for name in ('env.local','.env.local'):
            p=root/name
            if p.exists():
                for line in p.read_text(encoding='utf-8-sig').splitlines():
                    if '=' in line and not line.lstrip().startswith('#'):
                        k,v=line.split('=',1)
                        if k.strip() in ('NEXT_PUBLIC_SUPABASE_URL','SUPABASE_SERVICE_ROLE_KEY'):
                            env[k.strip()]=v.strip().strip('"').strip("'")
        self.base=env['NEXT_PUBLIC_SUPABASE_URL'].rstrip('/')+'/rest/v1/'
        self.session=requests.Session()
        self.session.headers.update({'apikey':env['SUPABASE_SERVICE_ROLE_KEY'],
            'Authorization':'Bearer '+env['SUPABASE_SERVICE_ROLE_KEY']})

    def request(self,method,table,**kwargs):
        if table not in ('player_surface_stats','player_surface_stats_v2'):
            raise ValueError('profile_table_not_allowed')
        # Never print a response, request object, headers or credential exception.
        for attempt in range(2):
            try:
                r=self.session.request(method,self.base+table,timeout=60 if method=='POST' else 15,**kwargs)
                if r.status_code < 400:return r
                if r.status_code not in (429,500,502,503,504):break
            except Exception:pass
            if attempt==0:time.sleep(1)
        raise RuntimeError('profile_store_request_failed:'+table)

    def read(self,table,cols):
        out=[]
        for offset in range(0,50000,1000):
            rows=self.request('GET',table,params={'select':','.join(cols),'order':'player_id.asc,surface.asc','limit':1000,'offset':offset}).json()
            if not isinstance(rows,list):raise ValueError('invalid_profile_readback')
            out.extend(rows)
            if len(rows)<1000:return out
        raise ValueError('profile_read_bound_exceeded')

    def write(self,table,rows):
        for i in range(0,len(rows),500):
            self.request('POST',table,headers={'Prefer':'return=minimal,resolution=merge-duplicates'},json=rows[i:i+500])

def source_signature(root,as_of):
    files={name:file_hash(root/'data/oncourt'/name) for name in INPUT_FILES}
    files['builder']=file_hash(Path(__file__).with_name('oncourt-compute-player-stats-extended.py'))
    files['contract']=file_hash(Path(__file__).with_name('tennis_source_contract.py'))
    files['refresh']=file_hash(Path(__file__))
    return files,digest({'as_of':as_of.isoformat(),'files':files})

def verify_rows(expected,store,write=False):
    result={}
    for table,rows in (
        ('player_surface_stats_v2',expected),
        ('player_surface_stats',[{k:r.get(k) for k in BASE_COLS} for r in expected])):
        cols=sorted(rows[0]);before=store.read(table,cols);changed=changed_rows(rows,before)
        expected_keys={row_key(r) for r in rows};observed_keys={row_key(r) for r in before}
        result[table]={'expected':len(rows),'different_before':len(changed),'written':0,
                       'missing_before':len(expected_keys-observed_keys),
                       'changed_existing_before':sum(row_key(r) in observed_keys for r in changed),
                       'extra_in_store_retained':len(observed_keys-expected_keys)}
        if write and changed:
            store.write(table,changed)
            result[table]['written']=len(changed)
            if changed_rows(rows,store.read(table,cols)):
                raise ValueError('profile_readback_mismatch:'+table)
        elif changed and not write:continue
        result[table]['verified']=True
    return result

def _ensure_profiles(root,*,audit_only=False,receipt_path=None):
    root=Path(root);started=time.monotonic();as_of=date.today()
    path=receipt_path or root/('data/tennis-input-health/player-profile-audit.json' if audit_only else 'data/tennis-input-health/player-profile-refresh.json')
    previous=load(path)
    files,signature=source_signature(root,as_of)
    # Cache avoids repeated local full scans within the same input generation;
    # database readback still occurs every invocation, including direct pricing.
    cache=root/'data/tennis-input-health/profile-build-cache.json'
    payload=load(cache) if not audit_only else {}
    cache_valid=(payload.get('input_signature')==signature and payload.get('rows')
                 and payload.get('profile_digest')==digest(sorted(payload['rows'],key=row_key)))
    if not cache_valid:
        scratch=Path(os.environ.get('ILMARGINE_SCRATCH','D:/IlMargine/tmp'))
        scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='profile-refresh-',dir=scratch) as temp:
            output=Path(temp)/'profiles.json'
            try:
                proc=subprocess.run([sys.executable,str(Path(__file__).with_name('oncourt-compute-player-stats-extended.py')),
                    '--dry-run','--as-of',as_of.isoformat(),'--data-dir',str(root/'data/oncourt'),'--output-json',str(output)],
                    capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=build_timeout_seconds(os.environ),
                    env={**os.environ,'PYTHONIOENCODING':'utf-8'})
            except subprocess.TimeoutExpired:raise RuntimeError('profile_build_timeout') from None
            if proc.returncode:raise RuntimeError('profile_build_failed')
            payload=load(output)
        payload['input_signature']=signature
        payload['profile_digest']=digest(sorted(payload.get('rows',[]),key=row_key))
    rows=payload.get('rows',[])
    if payload.get('source_contract')!=VERSION or len(rows)<100 or len({row_key(r) for r in rows})!=len(rows):
        raise ValueError('incomplete_profile_build')
    validate_profiles(rows)
    if source_signature(root,as_of)[1]!=signature or date.today()!=as_of:
        raise ValueError('profile_inputs_changed_during_build')
    store=Store(root)
    try:
        result=verify_rows(rows,store,write=not audit_only)
        if source_signature(root,as_of)[1]!=signature or date.today()!=as_of:
            raise ValueError('profile_inputs_changed_during_readback')
        receipt={'state':'AUDIT_ONLY' if audit_only else 'VERIFIED','checked_at':datetime.now(timezone.utc).isoformat(),
            'run_id':os.environ.get('TENNIS_RUNTIME_RUN_ID'),'as_of':as_of.isoformat(),
            'input_signature':signature,'source_hashes':files,'profile_count':len(rows),
            'profile_digest':digest(sorted(rows,key=row_key)), 'tables':result,
            'coverage':payload.get('coverage',{'state':'COVERAGE_UNAVAILABLE'}),
            'build_source':'cache' if cache_valid else 'fresh',
            'elapsed_seconds':round(time.monotonic()-started,2),
            'scope':'Current ATP profile inputs only. Formulas, original forecasts, prices and historical records unchanged.'}
        if not audit_only:
            write_profile_contract(rows,root/'data/oncourt/player-profile-contract.json')
            atomic(cache,payload)
        atomic(path,receipt)
        return receipt
    finally:store.session.close()

def ensure_profiles(root,*,audit_only=False,receipt_path=None):
    path=receipt_path or Path(root)/('data/tennis-input-health/player-profile-audit.json' if audit_only else 'data/tennis-input-health/player-profile-refresh.json')
    previous=load(path)
    last=previous if previous.get('state')=='VERIFIED' else previous.get('last_verified') or {}
    last={k:last.get(k) for k in ('checked_at','as_of','input_signature','profile_digest')}
    try:
        if not audit_only:
            atomic(path,{'state':'IN_PROGRESS','checked_at':datetime.now(timezone.utc).isoformat(),
                'as_of':date.today().isoformat(),'run_id':os.environ.get('TENNIS_RUNTIME_RUN_ID'),'last_verified':last})
        return _ensure_profiles(root,audit_only=audit_only,receipt_path=path)
    except Exception as exc:
        # Build, source and credential-access failures precede Store/readback.
        # They must invalidate an old green receipt as well.
        if not audit_only:
            try:atomic(path,{'state':'FAILED','checked_at':datetime.now(timezone.utc).isoformat(),
                'as_of':date.today().isoformat(),'reason':safe_reason(exc),'last_verified':last})
            except OSError:pass
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--audit-only',action='store_true')
    parser.add_argument('--receipt',type=Path)
    args=parser.parse_args()
    try:
        result=ensure_profiles(args.root,audit_only=args.audit_only,receipt_path=args.receipt)
        print(json.dumps({k:result[k] for k in ('state','as_of','profile_count','tables','elapsed_seconds')}))
        print(json.dumps(result.get('coverage',{}).get('current_edition_player_round_counts',{})))
        return 0
    except Exception as exc:
        print('Daily profiles not verified: '+type(exc).__name__+'; pricing must not proceed.')
        return 1

if __name__=='__main__':raise SystemExit(main())
