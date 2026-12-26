"""Run-linked input evidence; never changes a model, selection or issued record."""
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid

DATABASE=Path('C:/Program Files (x86)/OnCourt/OnCourt.mdb')
EXPORTS=tuple(f'{kind}_{tour}.csv' for tour in ('atp','wta')
              for kind in ('today','players','tours','games','stat'))+('courts.csv',)

def now():return datetime.now(timezone.utc)
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+str(os.getpid())+'.tmp')
    temp.write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8');temp.replace(path)
def load(path):
    try:
        value=json.loads(path.read_text(encoding='utf-8-sig'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}
def timestamp(value):
    result=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if result.tzinfo is None:raise ValueError('timestamp_without_timezone')
    return result
def source_version(path):
    s=path.stat()
    return {'size':s.st_size,'mtime_ns':s.st_mtime_ns,
            'updated_at':datetime.fromtimestamp(s.st_mtime,timezone.utc).isoformat()}

def begin_extraction(data_dir,database=DATABASE,clock=None):
    clock=clock or now()
    receipt={'schema_version':1,'run_id':os.environ.get('TENNIS_RUNTIME_RUN_ID') or str(uuid.uuid4()),
             'state':'EXTRACTING','started_at':clock.isoformat(),'database':source_version(database)}
    atomic(data_dir/'extraction-status.json',receipt)
    return receipt

def finish_extraction(data_dir,receipt,database=DATABASE,clock=None):
    clock=clock or now()
    if source_version(database)!=receipt['database']:raise ValueError('database_changed_during_extraction')
    start=timestamp(receipt['started_at']).timestamp()
    exports={}
    for name in EXPORTS:
        path=data_dir/name;s=path.stat()
        if s.st_size==0 or s.st_mtime<start:raise ValueError('export_not_replaced:'+name)
        with path.open(encoding='utf-8-sig',newline='') as handle:
            if not next(csv.reader(handle),None):raise ValueError('export_header_missing:'+name)
        exports[name]={'sha256':sha(path),'size':s.st_size,'mtime_ns':s.st_mtime_ns}
    result={**receipt,'state':'VERIFIED','completed_at':clock.isoformat(),'exports':exports,
            'meaning':'Verified extraction of the saved local database; not proof of complete provider coverage.'}
    atomic(data_dir/'extraction-status.json',result)
    return result

def verify_extraction(data_dir,database=DATABASE,clock=None,run_id=None,allow_source_advance=False):
    clock=clock or now();r=load(data_dir/'extraction-status.json')
    if r.get('state')!='VERIFIED':raise ValueError('extraction_not_verified')
    age=(clock-timestamp(r['completed_at'])).total_seconds()
    if age< -60 or age>26*3600:raise ValueError('extraction_receipt_stale')
    expected=run_id if run_id is not None else os.environ.get('TENNIS_RUNTIME_RUN_ID')
    if expected and r.get('run_id')!=expected:raise ValueError('extraction_run_mismatch')
    advanced=source_version(database)!=r['database']
    if advanced and not allow_source_advance:raise ValueError('database_newer_than_verified_export')
    for name in EXPORTS:
        if name not in r.get('exports',{}) or sha(data_dir/name)!=r['exports'][name]['sha256']:
            raise ValueError('export_changed_since_verification:'+name)
    return {**r,'source_advanced_after_extraction':advanced}

def verified_pricing_inputs(data_dir,database=DATABASE,clock=None):
    r=verify_extraction(data_dir,database,clock,allow_source_advance=True)
    sync=load(data_dir/'recent-history-sync-status.json')
    if sync.get('run_id')!=r['run_id'] or timestamp(sync.get('checked_at'))<timestamp(r['completed_at']):
        raise ValueError('history_import_not_from_current_extraction')
    for name,digest in sync.get('source_hashes',{}).items():
        if r['exports'].get(name,{}).get('sha256')!=digest:raise ValueError('import_source_hash_mismatch')
    if not all(name in sync.get('source_hashes',{}) for name in ('games_atp.csv','stat_atp.csv','players_atp.csv')):
        raise ValueError('import_source_hashes_missing')
    if not sync.get('status','').startswith(('VERIFIED','NO_RECENT_RESULTS_IN_VERIFIED_EXPORT')):
        raise ValueError('history_import_unverified')
    return {'run_id':r['run_id'],'source_updated_at':r['database']['updated_at'],
            'extracted_at':r['completed_at'],'imported_at':sync['checked_at'],
            'results_through':sync.get('through'),'import_state':sync['status'],
            'source_hashes':sync['source_hashes'],
            'source_advanced_after_extraction':r['source_advanced_after_extraction'],
            'result_stat_gaps':len(sync.get('results_without_usable_stats',[])),
            'quarantined_rows':len(sync.get('quarantine',[])),
            'source_age_hours':round(((clock or now())-timestamp(r['database']['updated_at'])).total_seconds()/3600,2)}

def nonplayed_coverage(data_dir):
    """Health evidence only; do not add non-played rows to training/stat tables."""
    from oncourt_nonplayed import verified_nonplayed
    source=data_dir/'nonplayed-results_atp.csv'
    accepted={};conflicts=set()
    for raw in verified_nonplayed(source):
        try:
            ids=tuple(int(raw[k]) for k in ('winner_id','loser_id','tour_id','round_id'))
            if min(ids)<=0 or ids[0]==ids[1]:continue
            day=datetime.fromisoformat(raw['date']).date().isoformat()
        except (ValueError,TypeError,KeyError):continue
        ident=':'.join(map(str,(*sorted(ids[:2]),*ids[2:])))
        value={'result_date':day,'nonplayed_status':'walkover',
               'result_source':'nonplayed-results_atp.csv','source_winner_id':ids[0]}
        if ident in accepted and accepted[ident]!=value:conflicts.add(ident)
        accepted[ident]=value
    digest=sha(source) if source.exists() else None
    for value in accepted.values():value['result_source_sha256']=digest
    return accepted,conflicts


def expectations(data_dir,games,stats,clock=None):
    """Retain observed dated fixtures; unresolved is not a claimed result/postponement."""
    clock=clock or now();path=data_dir/'observed-result-coverage.json';prior=load(path)
    entries={};bad_entries=0
    for r in prior.get('fixtures',[]):
        if isinstance(r,dict) and all(r.get(k) for k in ('identity','scheduled_date','first_seen_at')) and isinstance(r.get('observed_dates'),list):
            entries[r['identity']]=r
        else:bad_entries+=1
    identity=lambda k:':'.join(map(str,(*sorted(k[:2]),*k[2:])))
    game_map={identity(k):r for k,r in games.items()};stat_keys={identity(k) for k in stats}
    nonplayed,conflicts=nonplayed_coverage(data_dir)
    undated=0
    # Same tour, named-placeholder and doubles exclusions as current input health.
    from tennis_input_health import scheduled_candidates
    candidates,excluded=scheduled_candidates(data_dir.parent.parent)
    if excluded.get('export_missing'):raise ValueError('schedule_exports_missing')
    for row in candidates:
            try:
                k=tuple(int(row[f]) for f in ('player1_id','player2_id','tour_id','round_id'))
                day=datetime.fromisoformat(row['date']).date()
                if min(k)<=0 or k[0]==k[1]:continue
            except (ValueError,TypeError):undated+=1;continue
            if not clock.date()-timedelta(days=21)<=day<=clock.date()+timedelta(days=14):continue
            ident=identity(k)
            old=entries.get(ident,{'identity':ident,'first_seen_at':clock.isoformat(),'observed_dates':[]})
            if day.isoformat() not in old['observed_dates']:old['observed_dates'].append(day.isoformat())
            old.update(scheduled_date=day.isoformat(),last_seen_at=clock.isoformat())
            entries[ident]=old
    aged=[];archived=[]
    for ident,row in list(entries.items()):
        g=game_map.get(ident)
        if ident in conflicts or (ident in nonplayed and (g or ident in stat_keys or row.get('state') in ('RESULT_AND_STATS_AVAILABLE','RESULT_AVAILABLE_STATS_UNAVAILABLE'))):
            row.update(state='RESULT_EVIDENCE_CONFLICT')
        elif ident in nonplayed:
            row.update(state='NONPLAYED_RESULT_AVAILABLE',**nonplayed[ident])
        elif g:
            row.update(state='RESULT_AND_STATS_AVAILABLE' if ident in stat_keys else 'RESULT_AVAILABLE_STATS_UNAVAILABLE',result_date=g['date'])
        elif row.get('state') not in ('RESULT_AND_STATS_AVAILABLE','RESULT_AVAILABLE_STATS_UNAVAILABLE','NONPLAYED_RESULT_AVAILABLE'):
            age=(clock.date()-datetime.fromisoformat(row['scheduled_date']).date()).days
            row['state']='RESULT_UNCONFIRMED' if 0<age<=7 else 'AGED_UNCONFIRMED' if age>7 else 'SCHEDULED'
        if row.get('state')=='AGED_UNCONFIRMED':aged.append(ident)
        if row['scheduled_date']<(clock.date()-timedelta(days=35)).isoformat():
            archived.append({**row,'archived_at':clock.isoformat()});del entries[ident]
        # Keep previously observed final states; never fabricate a void or postponed result.
    result={'checked_at':clock.isoformat(),'run_id':os.environ.get('TENNIS_RUNTIME_RUN_ID'),
            'excluded':excluded,'unreadable_registry_entries':bad_entries,'aged_unconfirmed':len(aged),
            'undated_or_unresolved_rows':undated,'fixtures':list(entries.values()),
            'meaning':'Only dated, exactly identified fixtures observed by this collector. Unconfirmed does not prove completed or postponed.'}
    if archived:
        with (data_dir/'observed-result-coverage-archive.jsonl').open('a',encoding='utf-8') as handle:
            for row in archived:handle.write(json.dumps(row)+'\n')
    atomic(path,result);return result

def summary(root,clock=None,include_delivery=True):
    try:
        result=_summary(root,clock)
        if not include_delivery:
            # Hosted snapshot metadata already certifies its upload time. Including
            # our previous upload timestamp in its own payload creates endless writes.
            result.pop('monitor_last_verified_upload',None)
            if 'meaning' in result:
                result['meaning']=result['meaning'].replace('The upload time is the previous verified delivery, not this payload.','Hosted snapshot metadata identifies the delivery time; it is separate from source freshness.')
        return result
    except (OSError,ValueError,KeyError,TypeError):
        return {'state':'CHECK_REQUIRED','checked_at':None,
                'issues':['Freshness evidence is missing or malformed; other Monitor records remain available.']}

def _summary(root,clock=None):
    clock=clock or now();data=root/'data/oncourt'
    extraction=load(data/'extraction-status.json');sync=load(data/'recent-history-sync-status.json')
    forecast=load(root/'data/tennis-input-health/forecast-freshness.json')
    upload=load(root/'data/tennis-props/tennis-evidence-upload-status.json')
    publication=load(Path('D:/IlMargine/return-atlas-automation/status.json'))
    expected=load(data/'observed-result-coverage.json')
    lock_skip=load(root/'data/tennis-input-health/lock-skip.json')
    profiles=load(root/'data/tennis-input-health/player-profile-refresh.json')
    profile_status=profiles.get('state','NOT_YET_VERIFIED')
    if profile_status=='VERIFIED' and profiles.get('as_of')!=clock.date().isoformat():
        profile_status='AWAITING_DAILY_REFRESH'
    issues=[]
    if profiles and profile_status=='FAILED':
        issues.append('Daily player profile readback failed; inspect profile input receipt')
    if lock_skip.get('checked_at') and (not extraction.get('started_at') or timestamp(lock_skip['checked_at'])>timestamp(extraction['started_at'])):
        issues.append('Latest refresh attempt did not acquire the input lock; it did not produce new inputs')
    if extraction.get('state') not in ('VERIFIED','EXTRACTING'):issues.append('Saved extraction is not verified')
    elif extraction.get('state')=='EXTRACTING':issues.append('Extraction is in progress')
    else:
        if (clock-timestamp(extraction['completed_at'])).total_seconds()>26*3600:issues.append('Extraction is older than 26 hours')
        if not DATABASE.exists() or source_version(DATABASE)!=extraction.get('database'):
            issues.append('Saved OnCourt source differs from the verified extraction, or is unavailable')
        for name,record in extraction.get('exports',{}).items():
            path=data/name
            if not path.exists() or path.stat().st_size!=record.get('size') or path.stat().st_mtime_ns!=record.get('mtime_ns'):
                issues.append('Exports have changed since verification');break
        if sync.get('run_id')!=extraction.get('run_id'):issues.append('Import belongs to an earlier extraction')
        if forecast.get('run_id')!=extraction.get('run_id') or forecast.get('state')!='VERIFIED':issues.append('Forecast does not have a completed current-input receipt')
        if (clock-timestamp(extraction['database']['updated_at'])).total_seconds()>36*3600:
            issues.append('Saved OnCourt database is older than 36 hours; re-extracting does not update the provider source')
    if sync.get('review_queue_unreadable_lines') or sync.get('quarantine') or any(sync.get(k) for k in ('game_conflicts','stat_conflicts')) or any(sync.get(k,{}).get('existing_conflicts') for k in ('games','stats')):
        issues.append('Some source rows are held for review; independent valid rows were retained')
    if sync.get('coverage_registry')=='UNAVAILABLE' or sync.get('review_queue')=='UNAVAILABLE':
        issues.append('Coverage observer is unavailable; import verification is separate')
    if any(sync.get(k,{}).get('remote_invalid_rows') for k in ('games','stats')):
        issues.append('Legacy remote identities held for review; valid rows continue independently')
    conflicts=sum(r.get('state')=='RESULT_EVIDENCE_CONFLICT' for r in expected.get('fixtures',[]))
    if conflicts:issues.append(f'{conflicts} observed fixtures have conflicting played/non-played result evidence')
    unresolved=sum(r.get('state')=='RESULT_UNCONFIRMED' for r in expected.get('fixtures',[]))
    if unresolved:issues.append(f'{unresolved} observed past fixtures still have no verified result')
    through=sync.get('through')
    verification=publication.get('publicVerification',{})
    public_current=bool(through and publication.get('through','')>=through and verification.get('verifiedAt')
                        and verification.get('expected') and verification.get('expected')==verification.get('observed')
                        and publication.get('status')=='published')
    in_progress=False
    for label,active,started in (
        ('Extraction',extraction.get('state')=='EXTRACTING',extraction.get('started_at')),
        ('Calculation',forecast.get('state')=='CALCULATING',forecast.get('calculation_started_at') or forecast.get('imported_at'))):
        if active:
            if started and -60<=(clock-timestamp(started)).total_seconds()<=2*3600:in_progress=True
            else:issues.append(label+' appears stalled; no completed receipt within two hours')
    return {'checked_at':forecast.get('completed_at') or sync.get('checked_at') or extraction.get('completed_at'),
            'run_id':extraction.get('run_id'),'state':'IN_PROGRESS' if in_progress else 'CHECK_REQUIRED' if issues else 'VERIFIED_LOCAL_CHAIN',
            'last_lock_skip':lock_skip.get('checked_at'),
            'issues':issues,'source_updated_at':extraction.get('database',{}).get('updated_at'),
            'extracted_at':extraction.get('completed_at'),'imported_at':sync.get('checked_at'),
            'player_profiles':{'state':profile_status,'verified_at':profiles.get('checked_at'),
                'as_of':profiles.get('as_of'),'profile_count':profiles.get('profile_count'),
                'profile_digest':profiles.get('profile_digest'),
                'latest_valid_stat_date':max((r.get('latest') or '' for r in profiles.get('coverage',{}).get('profile_latest_valid_stat_date',[])),default=None),
                'earlier_rounds':profiles.get('coverage',{}).get('current_edition_player_round_counts',{}),
                'meaning':'Exact profile-table readback. Date-only same-day matches enter on the next calendar day; missing stats are separate.'},
            'results_through':through,'forecast_completed_at':forecast.get('completed_at') or (forecast.get('last_verified') or {}).get('completed_at'),
            'forecast_attempt_state':forecast.get('state'),'forecast_failure_reason':forecast.get('reason_code'),
            'unconfirmed_observed_results':unresolved,'aged_unconfirmed_results':expected.get('aged_unconfirmed',0),
            'results_without_stats':len(sync['results_without_usable_stats']) if 'results_without_usable_stats' in sync else None,
            'results_without_stats_scope':'All results in the 21-day ATP source export, including lower tours and walkovers; not a count of missing active-model inputs.',
            'monitor_last_verified_upload':upload.get('last_verified_at') or (upload.get('checked_at') if upload.get('phase')=='verified' else None),
            'public_results_through':publication.get('through'),'public_state':'COVERAGE_DATE_VERIFIED' if public_current else 'PUBLICATION_PENDING_OR_UNVERIFIED',
            'public_verified_at':publication.get('publicVerification',{}).get('verifiedAt'),
            'meaning':'Calculation time and source coverage are separate. Source time is the local database last-write time, not a verified provider refresh. The upload time is the previous verified delivery, not this payload. Public date coverage does not prove all per-player statistics.'}

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['lock-skip','status']);parser.add_argument('--pipeline')
    args=parser.parse_args();root=Path(__file__).resolve().parents[1]
    if args.action=='lock-skip':
        atomic(root/'data/tennis-input-health/lock-skip.json',{'checked_at':now().isoformat(),
               'pipeline':args.pipeline,'state':'INPUT_LOCK_UNAVAILABLE','meaning':'No new extraction or pricing completed in this attempt.'})
    else:
        value=summary(root);atomic(root/'data/tennis-input-health/refresh-freshness.json',value)
        print(json.dumps(value))
