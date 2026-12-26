"""Bounded, append-only daily ATP result/stat transfer before fair-odds pricing."""
import csv
from datetime import date, datetime, timedelta, timezone
import json
import hashlib
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
import requests

KEY = ('winner_id','loser_id','tour_id','round_id')
STAT = tuple(side+'_'+field for side in ('w','l') for field in ('fs','fsof','w1s','w1sof','w2s','w2sof','rpw','rpwof'))

def rows(path, required=()):
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not set(required).issubset(reader.fieldnames or []):
            raise ValueError('Incomplete CSV schema: '+path.name)
        yield from reader

def key(row):
    k=tuple(integer(row.get(f)) for f in KEY)
    if min(k)<=0 or k[0]==k[1]:raise ValueError('invalid_identity')
    return k

def integer(value):
    if value is None or not str(value).strip():raise ValueError('missing_value')
    try:v=Decimal(str(value).strip())
    except InvalidOperation:raise ValueError('invalid_integer') from None
    if not v.is_finite() or v<0 or v!=v.to_integral_value():raise ValueError('invalid_integer')
    return int(v)

def fixture(k):
    return (*sorted(k[:2]),*k[2:])

def issue(table,row,reason,fields=()):
    return {'table':table,'identity':{f:str(row.get(f,'')) for f in KEY},
            'reason':reason,'fields':list(fields),
            'source_row_sha256':hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()}

def unique(rows):
    accepted, conflicts, orientations = {}, set(), {}
    for row in rows:
        k=key(row)
        if k in accepted and accepted[k] != row:
            conflicts.add(k)
        identity=fixture(k)
        if identity in orientations and orientations[identity]!=k:
            conflicts.update((k,orientations[identity]))
        orientations[identity]=k
        accepted[k]=row
    return {k:r for k,r in accepted.items() if k not in conflicts}, sorted(conflicts)

def prepare(data_dir, today=None, days=21):
    today=today or date.today();cutoff=(today-timedelta(days=days)).isoformat()
    games=[];issues=[]
    for r in rows(data_dir/'games_atp.csv',(*KEY,'date','result')):
        raw_date=r.get('date','')
        try:day=date.fromisoformat(raw_date)
        except (ValueError,TypeError):
            issues.append(issue('games',r,'invalid_date'));continue
        if not cutoff <= day.isoformat() <= today.isoformat():continue
        try:k=key(r)
        except ValueError:
            issues.append(issue('games',r,'invalid_identity'));continue
        if not str(r.get('result') or '').strip():
            issues.append(issue('games',r,'result_pending'));continue
        games.append({**dict(zip(KEY,k)), 'result':r['result'], 'date':day.isoformat()})
    games,game_conflicts=unique(games)
    stats=[]
    for r in rows(data_dir/'stat_atp.csv',(*KEY,*STAT)):
        try:k=key(r)
        except ValueError:
            issues.append(issue('stats',r,'invalid_identity_unscoped'));continue
        if k not in games:continue
        missing=[f for f in STAT if not str(r.get(f) or '').strip()]
        if missing:
            issues.append(issue('stats',r,'unknown_statistics',missing));continue
        try:values={f:integer(r[f]) for f in STAT}
        except ValueError:
            issues.append(issue('stats',r,'invalid_statistic'));continue
        # Zero is valid. A numerator above its opportunities is not.
        bad=[side+'_'+field for side in ('w','l') for field in ('fs','w1s','w2s','rpw')
             if values[side+'_'+field]>values[side+'_'+field+'of']]
        if bad:
            issues.append(issue('stats',r,'numerator_exceeds_opportunities',bad));continue
        stats.append({**dict(zip(KEY,k)),**values})
    stats,stat_conflicts=unique(stats)
    if len(games)>15000:raise RuntimeError('Recent history scope is unexpectedly large')
    return games,stats,{'cutoff':cutoff,'through':max((r['date'] for r in games.values()),default=None),
        'game_conflicts':game_conflicts,'stat_conflicts':stat_conflicts,'quarantine':issues,
        'results_without_usable_stats':[list(k) for k in games if k not in stats],
        'source_hashes':{name:hashlib.sha256((data_dir/name).read_bytes()).hexdigest()
                         for name in ('games_atp.csv','stat_atp.csv','players_atp.csv')}}

class Store:
    def __init__(self,base,headers):self.base=base.rstrip('/')+'/rest/v1';self.headers=headers
    def read(self,table,params):
        result=[]
        for offset in range(0,100000,1000):
            try:
                r=requests.get(self.base+'/'+table,headers=self.headers,params={**params,'offset':offset,'limit':1000},timeout=30)
            except requests.RequestException:raise RuntimeError(f'{table} history verification request failed') from None
            if not r.ok:raise RuntimeError(f'{table} history verification HTTP {r.status_code}')
            page=r.json();result.extend(page)
            if len(page)<1000:return result
        raise RuntimeError('History verification exceeded bounded pagination')
    def append(self,table,data,on_conflict):
        for offset in range(0,len(data),500):
            try:
                r=requests.post(self.base+'/'+table,params={'on_conflict':on_conflict},headers={**self.headers,'Prefer':'resolution=ignore-duplicates,return=minimal'},json=data[offset:offset+500],timeout=45)
            except requests.RequestException:raise RuntimeError(f'{table} history append request failed') from None
            if not r.ok:raise RuntimeError(f'{table} history append HTTP {r.status_code}; existing records retained')

class ContractMap(dict):
    def __init__(self):super().__init__();self.invalid_rows=[]

def fetch_contracts(store,table,expected):
    tours=sorted({k[2] for k in expected});found=ContractMap()
    columns=','.join(KEY+ (('result','date') if table=='oncourt_games' else STAT))
    for i in range(0,len(tours),40):
        for row in store.read(table,{'select':columns,'tour_id':'in.('+','.join(map(str,tours[i:i+40]))+')','order':','.join(KEY)}):
            try:k=key(row)
            except (ValueError,TypeError):
                found.invalid_rows.append(issue(table,row,'invalid_remote_identity'));continue
            found[k]=row
    return found

def append_contracts(store,table,expected):
    prior=fetch_contracts(store,table,expected)
    orientations={fixture(k):k for k in prior}
    conflicts=[k for k,row in expected.items() if
        (k in prior and any(prior[k].get(f)!=v for f,v in row.items())) or
        (fixture(k) in orientations and orientations[fixture(k)]!=k)]
    conflict_fields={k:[f for f,v in expected[k].items() if prior.get(k,{}).get(f)!=v] for k in conflicts}
    identity_conflicts=[k for k in conflicts if set(conflict_fields[k])!={'date'}]
    missing=[row for k,row in expected.items() if k not in prior and k not in conflicts]
    store.append(table,missing,','.join(KEY))
    after=fetch_contracts(store,table,expected) if missing else prior
    if any(key(row) not in after or any(after[key(row)].get(f)!=v for f,v in row.items()) for row in missing):
        raise RuntimeError(f'{table} recent history readback failed')
    return {'expected':len(expected),'appended':len(missing),'verified':len(expected)-len(conflicts),'existing_conflicts':conflicts,
            'identity_or_result_conflicts':identity_conflicts,'date_only_conflicts':[k for k in conflicts if k not in identity_conflicts],
            'remote_invalid_rows':prior.invalid_rows,
            'conflict_fields':[{'key':k,'fields':conflict_fields[k]} for k in conflicts]}

def sync_recent_history(data_dir,base,headers,*,today=None,store=None):
    data_dir=Path(data_dir)
    extraction=None
    if store is None:
        from tennis_refresh_freshness import verify_extraction
        extraction=verify_extraction(data_dir)
    store=store or Store(base,headers)
    games,stats,report=prepare(data_dir,today)
    if extraction:
        if any(extraction['exports'][name]['sha256']!=digest for name,digest in report['source_hashes'].items()):
            raise ValueError('History exports changed while preparing import')
        report['extraction_verified']=True
    # Retain existing player records. Add only missing FK parents, including
    # yesterday's opponents who are no longer on today's schedule.
    ids=sorted({pid for k in games for pid in k[:2]});existing=set()
    for i in range(0,len(ids),150):
        existing.update(int(r['id']) for r in store.read('oncourt_players',{'select':'id','id':'in.('+','.join(map(str,ids[i:i+150]))+')','order':'id'}))
    need=set(ids)-existing
    parents={};ambiguous=set()
    for p in rows(data_dir/'players_atp.csv',('id','name')):
        try:pid=integer(p['id'])
        except ValueError:continue
        if pid not in need:continue
        if not str(p.get('name') or '').strip():continue
        parent={'id':pid,'name':p['name'],'birthdate':p.get('birthdate') or None,'country':p.get('country','')}
        if pid in parents and parents[pid]!=parent:ambiguous.add(pid)
        parents[pid]=parent
    parents=[p for pid,p in parents.items() if pid not in ambiguous]
    unresolved=need-{p['id'] for p in parents}
    for k in list(games):
        if unresolved.intersection(k[:2]):
            report['quarantine'].append(issue('games',games[k],'player_identity_missing_or_ambiguous'))
            del games[k];stats.pop(k,None)
    store.append('oncourt_players',parents,'id')
    game_sync=append_contracts(store,'oncourt_games',games)
    # A conflicting result cannot acquire statistics under an unverified identity.
    for k in game_sync['identity_or_result_conflicts']:stats.pop(k,None)
    report.update(checked_at=datetime.now(timezone.utc).isoformat(),players_added=len(parents),
                  run_id=extraction['run_id'] if extraction else os.environ.get('TENNIS_RUNTIME_RUN_ID'),
                  games=game_sync,stats=append_contracts(store,'oncourt_stat',stats),
                  historical_rows_overwritten=0,mode='append_only_recent_21_days')
    report['status']='VERIFIED' if not any((report['quarantine'],report['game_conflicts'],report['stat_conflicts'],report['games']['existing_conflicts'],report['stats']['existing_conflicts'])) else 'VERIFIED_ADDITIONS_WITH_COVERAGE_GAPS'
    if not games and not report['quarantine'] and not report['game_conflicts']:
        report['status']='NO_RECENT_RESULTS_IN_VERIFIED_EXPORT' if report.get('extraction_verified') else 'EMPTY_EXPORT_FRESHNESS_UNVERIFIED'
    invalid_stats=[r for r in report['quarantine'] if r['table']=='stats' and r['reason']!='invalid_identity_unscoped']
    if invalid_stats and not stats:
        report['status']='NO_USABLE_RECENT_SOURCE_STATS'
    report['results_without_usable_stats']=[list(k) for k in games if k not in stats]
    from tennis_refresh_freshness import atomic
    target=data_dir/'recent-history-sync-status.json'
    # Commit the verified import independently of auxiliary coverage/reporting.
    atomic(target,report)
    if extraction:
        from tennis_refresh_freshness import expectations
        verified_games={k:r for k,r in games.items() if k not in game_sync['identity_or_result_conflicts']}
        verified_stats={k:r for k,r in stats.items() if k not in report['stats']['existing_conflicts']}
        try:
            coverage=expectations(data_dir,verified_games,verified_stats)
            report['coverage_registry']='AVAILABLE'
            report['observed_unconfirmed_results']=sum(r['state']=='RESULT_UNCONFIRMED' for r in coverage['fixtures'])
        except Exception as exc:
            report['coverage_registry']='UNAVAILABLE'
            report['coverage_registry_error_type']=type(exc).__name__
    try:
        write_review_queue(data_dir,report)
        report['review_queue']='AVAILABLE_WITH_UNREADABLE_LINES' if report.get('review_queue_unreadable_lines') else 'AVAILABLE'
    except Exception as exc:
        report['review_queue']='UNAVAILABLE'
        report['review_queue_error_type']=type(exc).__name__
    atomic(target,report)
    print('Daily history sync: '+json.dumps({k:report[k] for k in ('status','cutoff','through','players_added','historical_rows_overwritten')}))
    for table in ('games','stats'):print(f"  {table}: {report[table]['appended']} added; {report[table]['verified']}/{report[table]['expected']} exact; {len(report[table]['existing_conflicts'])} existing conflicts preserved")
    return report

def write_review_queue(data_dir,report):
    # A durable, append-only amendment queue. Repeated runs do not reset first seen.
    queue=data_dir/'recent-history-review.jsonl'
    known=set()
    if queue.exists():
        for line in queue.read_text(encoding='utf-8').splitlines():
            try:known.add(json.loads(line)['issue_id'])
            except (ValueError,KeyError,TypeError):
                report['review_queue_unreadable_lines']=report.get('review_queue_unreadable_lines',0)+1
    items=list(report['quarantine'])
    for scope in ('game_conflicts','stat_conflicts'):
        items.extend({'table':scope,'key':k,'reason':'conflicting_source_records'} for k in report[scope])
    for scope in ('games','stats'):
        items.extend({'table':scope,'key':k,'reason':'existing_record_retained'} for k in report[scope]['existing_conflicts'])
        items.extend(report[scope].get('remote_invalid_rows',[]))
    with queue.open('a',encoding='utf-8') as handle:
        for item in items:
            digest=hashlib.sha256(json.dumps(item,sort_keys=True).encode()).hexdigest()
            if digest not in known:
                handle.write(json.dumps({**item,'issue_id':digest,'first_seen_at':report['checked_at']})+'\n');known.add(digest)
