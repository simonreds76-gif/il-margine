"""Frozen ATP context inference and append-only research. No HTTP or real stakes."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import csv,json,math,os,re,time,subprocess,sys,tempfile
import tennis_context_audit as ctx
from tennis_category_shadow import load_quotes, quote_for, utc
from tennis_source_contract import VERSION as INPUT_CONTRACT

ARTIFACT='data/tennis-ml-research/context-20260909/fixed-history/candidate-2026-raw.json'
ARTIFACT_HASH='d2fa88cb767faa7a4a2659e9d415eac239801c246703c2836308c1904af66c9a'
RELATIVE=Path('data/tennis-ml-research/context-forward-v1')
RULES={('Masters 1000','high'):15.,('Masters 1000','medium'):30.,('Grand Slam','high'):5.,('Grand Slam','medium'):5.,('ATP500','high'):10.,('ATP500','medium'):10.}

def selection(row,p,q):
    """Same frozen Volume rule, with no historical scorer's assumed outcome."""
    if row.get('surface')!='Hard':return None
    threshold=RULES.get((row.get('official_category'),row.get('confidence')))
    if threshold is None:return None
    a,b=q['odds1'],q['odds2'];market=(1/a)/(1/a+1/b)
    if abs(max(p,1-p)-max(market,1-market))>.1 or 1/max(p,1-p)<1.25 or min(a,b)<1.25:return None
    v1=(a*p-1)*100;v2=(b*(1-p)-1)*100
    side,value,odds=(0,v1,a) if v1>=v2 else (1,v2,b)
    if value<threshold:return None
    stake=next(v for floor,v in ((20.,2.),(15.,1.5),(10.,1.),(5.,.5)) if value>=floor)
    return {'side':side,'ev_pct':value,'odds':odds,'paper_stake':stake}

def atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,sort_keys=True,indent=2,allow_nan=False),encoding='utf-8');tmp.replace(path)

def valid_row(row,now):
    try:
        p=float(row['p1_win_prob_raw']);control=float(row['p1_win_prob'])
        if not all(math.isfinite(x) and 0<x<1 for x in (p,control)):return 'invalid_probability'
        if row.get('model_policy')!='category_corrected':return 'unsupported_base_policy'
        if row.get('source_contract')!=INPUT_CONTRACT:return 'unsupported_input_contract'
        if row.get('surface')!='Hard' or (row.get('official_category'),row.get('confidence')) not in RULES:return 'outside_frozen_profile'
        if int(row['round_id'])<4:return 'qualifying_excluded'
        if str(row['player1_id'])==str(row['player2_id']):return 'same_player'
        return None
    except (ValueError,TypeError,KeyError):return 'missing_raw_or_identity'

def capture(root,production_rows,*,now=None,tml=None,output=None):
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError('timezone required')
    now=now.astimezone(timezone.utc);folder=output or root/RELATIVE;folder.mkdir(parents=True,exist_ok=True)
    lock=(folder/'capture.lock').open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            if not lock.tell():lock.write(b'0');lock.flush()
            lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close();return {'status':'BUSY','captured':0}
    try:
        return _capture(root,production_rows,now,tml,folder)
    finally:lock.close() # OS releases the lock even if the bounded worker is killed.

def _capture(root,production_rows,now,tml,folder):
    counts=Counter();quotes,qhash=load_quotes(root,now);eligible=[];seen=set()
    for r in production_rows:
        reason=valid_row(r,now)
        if reason:counts[reason]+=1;continue
        q,reason=quote_for(r,quotes)
        if not q:counts[reason]+=1;continue
        identity=[str(r[k]) for k in ('tour_id','round_id','player1_id','player2_id')]
        key='|'.join(identity[:2]+sorted(identity[2:]))
        if key in seen:raise ValueError('duplicate forecast fixture')
        seen.add(key);target=folder/'captures'/(sha256(key.encode()).hexdigest()+'.json')
        if target.exists():counts['already_captured']+=1;continue
        eligible.append((r,q,key,target))
    if not eligible:
        health={'status':'WAITING_FOR_FRESH_ELIGIBLE_FORECAST','checked_at':now.isoformat(),'captured':0,'exclusions':dict(counts),'actual_stake':0}
        health['required_input_contract']=INPUT_CONTRACT
        if counts['unsupported_input_contract']:health.update(status='BLOCKED',reason='Old or missing input contract rejected; refresh corrected forecasts.')
        atomic(folder/'capture-status.json',health);return health
    if len(eligible)>100:raise ValueError('unexpected fixture count')
    model_file=root/ARTIFACT
    if sha256(model_file.read_bytes()).hexdigest()!=ARTIFACT_HASH:raise ValueError('frozen artifact changed')
    model=json.loads(model_file.read_bytes())
    tml=tml or Path(os.environ.get('ASTRA_CONTEXT_TML','D:/IlMargine/archive/il-margine-fair-odds-codex/tml-data'))
    if not (tml/'2025.csv').exists():raise ValueError('frozen handedness archive missing')
    started=time.monotonic();hist,hands,audit,sources=ctx.load_history(root,tml,history_through=now.date()-timedelta(days=1))
    tours={r['id']:r for r in ctx.read(root/'data/oncourt/tours_atp.csv')}
    targets=[];meta={}
    for row,q,key,path in eligible:
        tid=str(row['tour_id']);tour=tours[tid]
        if tour['court_id'] not in ('1','3'):raise ValueError('surface metadata mismatch')
        target={'date':now.date(),'fixture_date':utc(q['kickoff_iso']).date(),'ids':[str(row['player1_id']),str(row['player2_id'])],
            'key':key,'p':[float(row['p1_win_prob_raw'])],'raw':{'surface':row['surface'],'tournament':row['tour_name']}}
        targets.append(target);meta[key]=[{'name':tour['name'],'sf':tour['court_id']}]
    ctx.build_features(targets,hist,hands,root,fixture_metadata=meta)
    probabilities=ctx.predict(model['model'],targets)
    implementations={name:sha256((root/name).read_bytes()).hexdigest() for name in (
        'scripts/oncourt-compute-fair-odds.py','scripts/tennis_context_audit.py',
        'scripts/tennis_context_forward.py','scripts/tennis_tournament_category.py','src/lib/tennis_prob.py',
        'scripts/tennis_source_contract.py','scripts/matchup_model.py')}
    # A concurrent database refresh must not produce a mixed-source packet.
    if any(sha256(Path(s['path']).read_bytes()).hexdigest()!=s['sha256'] for s in sources):raise ValueError('inputs changed during capture')
    if time.monotonic()-started>180:raise ValueError('context computation exceeded 180 seconds')
    for (row,q,key,path),target,p in zip(eligible,targets,probabilities):
        registered=datetime.now(timezone.utc)
        if not utc(q['captured_at'])<=registered<utc(q['kickoff_iso']) or registered-utc(q['captured_at'])>timedelta(hours=2):
            counts['quote_expired_during_computation']+=1;continue
        packet={'schema_version':1,'input_contract':INPUT_CONTRACT,'fixture_key':key,'registered_at':registered.isoformat(),'forecast_asof':now.date().isoformat(),
            'players':[str(row['player1_id']),str(row['player2_id'])],'names':[row['player1'],row['player2']],
            'tour_id':str(row['tour_id']),'round_id':str(row['round_id']),'surface':row['surface'],'category':row['official_category'],
            'model_policy':row['model_policy'],'artifact_sha256':ARTIFACT_HASH,'features':target['x'].tolist(),'feature_names':ctx.NAMES,
            'last_input':target['last_input'],'raw_probability':float(row['p1_win_prob_raw']),'raw_precision':'live export, four decimals',
            'control_probability':float(row['p1_win_prob']),'candidate_probability':float(p),'quote':q,
            'control_selection':selection(row,float(row['p1_win_prob']),q),'candidate_selection':selection(row,float(p),q),
            'source_hashes':sources,'implementation_hashes':implementations,'quote_hashes':qhash,'actual_stake':0,'cohort':'new forward forecasts; distinct from 69 historical replay bets'}
        path.parent.mkdir(exist_ok=True)
        with path.open('x',encoding='utf-8') as f:json.dump(packet,f,sort_keys=True,allow_nan=False)
        counts['saved']+=1
    health={'status':'CAPTURED' if counts['saved'] else 'WAITING_FOR_FRESH_ELIGIBLE_FORECAST','checked_at':datetime.now(timezone.utc).isoformat(),
        'captured':counts['saved'],'exclusions':dict(counts),'elapsed_seconds':round(time.monotonic()-started,2),'actual_stake':0}
    health['required_input_contract']=INPUT_CONTRACT
    if counts['unsupported_input_contract']:health.update(status='BLOCKED',reason='Old or missing input contract rejected; refresh corrected forecasts.')
    atomic(folder/'capture-status.json',health);return health

def result_timing_valid(record, game, now):
    from tennis_settlement_evidence import timing
    return timing(record, game, now)


def summarize(root,output=None):
    from tennis_settlement_evidence import require_valid
    require_valid(root)
    now=datetime.now(timezone.utc)
    folder=output or root/RELATIVE;records=[json.loads(p.read_bytes()) for p in sorted((folder/'captures').glob('*.json'))]
    games={};wanted={(r['tour_id'],r['round_id'],*sorted(r['players'])) for r in records}
    if wanted:
        for row in ctx.read(root/'data/oncourt/games_atp.csv'):
            key=(row['tour_id'],row['round_id'],*sorted([row['winner_id'],row['loser_id']]))
            if key in wanted:games.setdefault(key,[]).append(row)
    outcomes={};excluded=Counter();excluded_outcomes={}
    for r in records:
        kickoff=utc(r['quote']['kickoff_iso']);registered=utc(r.get('registered_at'))
        if not registered or not registered<kickoff<=now or r.get('artifact_sha256')!=ARTIFACT_HASH:
            excluded['not_verified_prematch_or_not_started']+=1;continue
        from tennis_settlement_evidence import preserved, resolve
        previous=preserved(root,RELATIVE,r)
        if previous is not None:
            if previous.get('status')=='preserved_excluded':
                excluded_outcomes[r['fixture_key']]=previous['outcome'];excluded[previous['outcome']['reason']]+=1;continue
            if previous.get('status')=='quarantined':
                excluded[previous['reason']]+=1;continue
            outcomes[r['fixture_key']]=previous;continue
        key=(r['tour_id'],r['round_id'],*sorted(r['players']))
        found=resolve(root,r,games.get(key,[]),now)
        if found['status']=='void':
            excluded['verified_nonplayed']+=1;excluded_outcomes[r['fixture_key']]=found;continue
        if found['status']!='ready':excluded[found.get('reason','missing_or_ambiguous_result')]+=1;continue
        g=found['game'];score=g.get('result','').upper()
        sets=[(int(a),int(b)) for a,b in re.findall(r'(\d+)-(\d+)',re.sub(r'\([^)]*\)','',score))]
        required=3 if r['category']=='Grand Slam' else 2
        if sum(a>b for a,b in sets)!=required or sum(b>a for a,b in sets)>=required or any(x in score for x in ('RET','W/O','DEF','ABD','BYE')):
            excluded['unfinished_or_walkover']+=1;excluded_outcomes[r['fixture_key']]={'reason':'unfinished_or_walkover','score':score,'date':g['date'][:10]};continue
        outcomes[r['fixture_key']]={'winner_id':g['winner_id'],'score':score,'date':g['date'][:10], 'scheduled_kickoff':r['quote']['kickoff_iso'], 'schedule_corrected':g['date'][:10]!=kickoff.date().isoformat(), 'match_identity':'exact_tournament_edition_round_player_ids'}
    def metrics(cohort):
        paired=[r for r in cohort if r['fixture_key'] in outcomes]
        summary={'registered':len(cohort),'independent_fixtures':len(cohort),
            'settled':len(paired),'settled_fixtures':len(paired),'paired_scores':{},
            'excluded_fixtures':sum(r['fixture_key'] in excluded_outcomes for r in cohort)}
        for arm in ('control','candidate'):
            bets=[r for r in cohort if r[arm+'_selection']]
            settled=[r for r in bets if r['fixture_key'] in outcomes]
            pending=[r for r in bets if r['fixture_key'] not in outcomes and r['fixture_key'] not in excluded_outcomes]
            stake=pnl=0.;wins=0
            for r in settled:
                selection=r[arm+'_selection'];won=r['players'][selection['side']]==outcomes[r['fixture_key']]['winner_id']
                wins+=int(won);stake+=selection['paper_stake'];pnl+=selection['paper_stake']*(selection['odds']-1 if won else -1)
            summary[arm]={'settled':len(settled),'wins':wins,'losses':len(settled)-wins,
                'pending':len(pending),'excluded':sum(r['fixture_key'] in excluded_outcomes for r in bets),
                'stake_units':stake,'pnl_units':pnl,'roi_pct':100*pnl/stake if stake else None,
                'overdue':sum(now-utc(r['quote']['kickoff_iso'])>timedelta(hours=48) for r in pending)}
            values=[(r[arm+'_probability'],int(outcomes[r['fixture_key']]['winner_id']==r['players'][0])) for r in paired]
            summary['paired_scores'][arm]={'n':len(values),'brier':sum((p-y)**2 for p,y in values)/len(values) if values else None,
                'log_loss':sum(-(y*math.log(max(p,1e-12))+(1-y)*math.log(max(1-p,1e-12))) for p,y in values)/len(values) if values else None}
        return summary
    contracts={version:metrics([r for r in records if r.get('input_contract','legacy-unversioned')==version])
        for version in sorted({r.get('input_contract','legacy-unversioned') for r in records}|{INPUT_CONTRACT})}
    current=contracts[INPUT_CONTRACT]
    result={'schema_version':2,'generated_at':now.isoformat(),**current,
        'active_input_contract':INPUT_CONTRACT,'reporting_scope':'current corrected inputs only',
        'capture':json.loads((folder/'capture-status.json').read_bytes()) if (folder/'capture-status.json').exists() else {},
        'actual_stake':0,'exclusions':dict(excluded),'historical_replay_bets':69,'historical_replay_included':False,
        'closing_price_status':'NOT_COLLECTED','input_contracts':contracts,
        'archive_totals':{'registered':len(records),'settled':len(outcomes),'excluded':len(excluded_outcomes)},
        'result_source_sha256':sha256((root/'data/oncourt/games_atp.csv').read_bytes()).hexdigest() if wanted else None,
        'next_review_at_settled_fixtures':50 if current['settled']<50 else 100 if current['settled']<100 else None,
        'review_milestones_reached':[n for n in (50,100) if current['settled']>=n],
        'milestone_scope':'active input contract only; older versions do not count'}
    from tennis_settlement_evidence import health, archive_previous
    result['settlement_reconciliation']=health(root)
    archive_previous(folder,('outcomes.json','excluded-outcomes.json'))
    atomic(folder/'excluded-outcomes.json',excluded_outcomes)
    atomic(folder/'outcomes.json',outcomes);atomic(folder/'report.json',result);return result

def capture_current(root,rows):
    """Called immediately after a successful current live forecast publication."""
    folder=root/RELATIVE;folder.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',suffix='.json',dir=folder,encoding='utf-8',delete=False) as f:
        json.dump({'generated_at':datetime.now(timezone.utc).isoformat(),'rows':rows},f);input_path=Path(f.name)
    try:
        done=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--root',str(root),'--input',str(input_path)],capture_output=True,text=True,timeout=190)
        if done.returncode:raise RuntimeError(done.stderr[-300:])
        return done.stdout.strip()
    except Exception as exc:
        atomic(folder/'capture-status.json',{'status':'BLOCKED','checked_at':datetime.now(timezone.utc).isoformat(),'reason':str(exc),'actual_stake':0})
        return 'BLOCKED: see context-forward-v1/capture-status.json'
    finally:input_path.unlink(missing_ok=True)

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--input',type=Path);args=ap.parse_args()
    if args.input:
        packet=json.loads(args.input.read_bytes());stamp=utc(packet.get('generated_at'));now=datetime.now(timezone.utc)
        if not stamp or not timedelta(0)<=now-stamp<=timedelta(minutes=5):raise ValueError('forecast packet is not fresh')
        print(json.dumps(capture(args.root,packet['rows'],now=now)))
    summarize(args.root)
