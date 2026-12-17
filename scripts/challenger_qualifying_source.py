"""Prospective Challenger qualifier research. No live writes or alert transport."""
import ast
import csv
import gzip
import hashlib
import json
import math
import re
import sys
import time
import types
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from frozen_paper_common import digest
from tennis_hardcourt_scout import atomic, fixture_key, locked, read, select, utc
from tennis_paper_quote_identity import match_quote, normal
from tennis_elo_input_trace import primitive

REL = Path('data/tennis-ml-research/challenger-qualifying-source-v1')
SOURCE = Path('data/tennis-elo-source/native-adult-v1')
ARMS = ('issued', 'native')
SURFACES = {'I.hard', 'Hard', 'Clay', 'Grass'}
COMPARE = ('p1_win_prob','p1_win_prob_raw','p_elo','p_rank','p_serve_return_unrounded',
           'component_weights','confidence','data_coverage_tag','model_policy')
PIN = ('oncourt-compute-fair-odds.py','live_model_v2.py','matchup_model.py','class_gap.py',
       'tennis_elo_shadow.py','tennis_elo_rebuild.py','tennis_elo_native_source.py','oncourt-compute-recent-activity.py',
       'tennis_hardcourt_scout.py','tennis_paper_quote_identity.py','tennis_price_identity.py','tennis_pricing_context.py',
       'challenger_qualifying_source.py','challenger_qualifying_scores.py')


# Recorded changes to pinned files, applied in this order. The first moved this script (name spacing, 17 Nov);
# the second moves tennis_pricing_context.py (live altitude only from reviewed venues, PR #848, on the PC 15 Dec)
# and this script again (this list of amendments).
AMENDMENTS = ('exact-name-spacing-amendment.json', 'pricing-altitude-amendment.json')


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


def now():
    return datetime.now(timezone.utc)


def register(root, clock):
    folder = root / REL
    expected = {n: sha(root/'scripts'/n) for n in PIN}
    expected['registration.md'] = sha(folder/'registration.md')
    path = folder/'registration.json'
    if not path.exists():
        atomic(path, dict(registered_at=clock.isoformat(), dependencies=expected))
    reg = read(path)
    if reg['dependencies'] != expected:
        # Each recorded amendment moves pinned files from their current hash to one new hash, in order.
        # Any other difference still stops the run.
        deps = dict(reg['dependencies'])
        for name in AMENDMENTS:
            if not (folder/name).exists():
                continue
            change = read(folder/name)
            moves = change.get('changes') or [{'file': 'challenger_qualifying_source.py',
                                               'before': change.get('before'), 'after': change.get('after')}]
            if change.get('baseline') != digest(reg):
                raise ValueError('registered_source_changed')
            for move in moves:
                key = move.get('file')
                if key not in deps or move.get('before') != deps[key]:
                    raise ValueError('registered_source_changed')
                deps[key] = move.get('after')
        if deps != expected:
            raise ValueError('registered_source_changed')
    return reg


def identities(root):
    folder = root/'data/oncourt'
    tours = {v['id']:v for v in rows(folder/'tours_atp.csv')}
    active = defaultdict(list)
    for row in rows(folder/'today_atp.csv'):
        try:
            active[fixture_key(row)].append(row)
        except (ValueError, TypeError):
            continue
    return tours, active


def upcoming(active, key):
    candidates = active.get(key, [])
    return (len(candidates) == 1 and not candidates[0].get('result','').strip()
            and all(str(candidates[0].get(f,'')).strip().lower() in ('','0','false')
                    for f in ('complete','live')))


def issued_rows(root, at, reg, active, tours, health, diagnostic=False):
    chosen = {}
    folder = root/'data/tennis-ml-research/components'
    # Later packets supersede older inputs for a yet unpriced opportunity.
    packets = []
    for d in (at.date(), at.date()-timedelta(days=1)):
        for path in (folder/d.isoformat()).glob('*.json'):
            packet = read(path)
            stamp = utc(packet.get('captured_at'))
            if stamp and timedelta(0) <= at-stamp <= timedelta(hours=12):
                packets.append((stamp, path, packet))
    for stamp,path,p in sorted(packets, key=lambda item:item[0]):
        for row in p['rows']:
            if row.get('official_category') != 'Challenger' or row.get('surface') not in SURFACES:
                continue
            if not diagnostic and str(row.get('round_id')) not in ('1','2','3'):
                continue
            key = fixture_key(row)
            edition = tours.get(str(row['tour_id']),{}).get('date','')[:10]
            if not diagnostic and (edition<'2026-11-21' or stamp<utc(reg['registered_at'])):
                health['pre_registration_or_seen_edition'] += 1
                continue
            if not upcoming(active,key):
                health['fixture_not_uniquely_upcoming'] += 1
                continue
            if key in chosen and stamp == chosen[key][0] and digest(row) != digest(chosen[key][3]):
                raise ValueError('conflicting_issued_packet')
            chosen[key] = stamp,path,p,row
    return chosen


def rating_evidence(root, clock):
    folder = root/SOURCE
    st = read(folder/'status.json')
    raw = (folder/'candidate.json').read_bytes()
    if (st.get('state') != 'VALIDATED_RESEARCH_SOURCE' or hashlib.sha256(raw).hexdigest()!=st.get('candidate_sha256')
            or st['as_of_exclusive'] != clock.date().isoformat() or utc(st['generated_at'])>clock
            or not st['latest_available_result'] < st['as_of_exclusive']
            or st['source_hashes']['data/oncourt/games_atp.csv'] != sha(root/'data/oncourt/games_atp.csv')):
        raise ValueError('rating_source_not_current_and_verified')
    src = json.loads(raw)
    if any(src[k]!=st[k] for k in ('method','rating_hash','history_hash','as_of_exclusive','version','generated_at')):
        raise ValueError('rating_manifest_mismatch')
    meta = {k:st[k] for k in ('candidate_sha256','rating_hash','history_hash','history_file_sha256',
                               'as_of_exclusive','latest_available_result','version','generated_at','method')}
    return meta, {(int(x['player_id']),x['surface']):x for x in src['ratings']}


def traces(path, packet):
    raw = gzip.decompress((path.parent/packet['input_trace_file']).read_bytes())
    if hashlib.sha256(raw).hexdigest()!=packet['input_trace_sha256'] or digest(packet['rows'])!=packet['payload_sha256']:
        raise ValueError('issued_trace_or_forecast_hash')
    t=json.loads(raw)
    if t['crossed_calendar_day'] or t['model_sha256']!=packet['model_file_sha256']:
        raise ValueError('issued_trace_day_or_model')
    return t, {fixture_key(r):r for r in t['adjustment_chains']}


def replay(root, wanted, ratings, averages, issued_at):
    """Reuse the isolated GET-only runner. Scope its private fixture list and detach baseline evidence."""
    from tennis_elo_shadow import instrument, run_engine
    import tennis_pricing_context
    import requests
    cutoff=time.monotonic()+110
    calls=0
    session=requests.Session()
    players=','.join(sorted({str(r[k]) for r in wanted for k in ('player1_id','player2_id')}))
    def limited(method, url, **kwargs):
        nonlocal calls
        calls+=1
        if method!='GET' or calls>250 or time.monotonic()>=cutoff:
            raise RuntimeError('read_only_replay_budget')
        if url.rstrip('/').endswith('/oncourt_today'):
            ids=','.join(sorted({str(r['tour_id']) for r in wanted}))
            kwargs['params']={**kwargs.get('params',{}),'tour_id':'in.('+ids+')','player1_id':'in.('+players+')'}
        if url.rstrip('/').endswith('/player_elo'):
            kwargs['params']={**kwargs.get('params',{}),'player_id':'in.('+players+')'}
        kwargs['timeout']=min(float(kwargs.get('timeout') or 15),15)
        return session.request(method,url,**kwargs)
    def scoped(source):
        tree=instrument(source)
        main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
        markers=[i for i,n in enumerate(main.body) if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='baseline']
        if len(markers)!=1: raise ValueError('isolated_runner_contract_changed')
        i=markers[0]
        keep=sorted((int(r['tour_id']),int(r['round_id']),int(r['player1_id']),int(r['player2_id'])) for r in wanted)
        main.body[i:i]=ast.parse("fixtures = [f for f in fixtures if tuple(int(f.get(k) or 0) for k in ('tour_id','round_id','player1_id','player2_id')) in "+repr(set(keep))+"]").body
        main.body[i+2:i+2]=ast.parse("baseline = __import__('copy').deepcopy(baseline)").body
        return ast.fix_missing_locations(tree)
    worker=types.FunctionType(run_engine.__code__,dict(run_engine.__globals__,instrument=scoped),
                              run_engine.__name__,run_engine.__defaults__)
    worker.__kwdefaults__=run_engine.__kwdefaults__
    # This separate process replays the sealed context consumed before issuance.
    # Post-publication source files may already reflect a later update.
    folder=root/'data/tennis-context-live'
    status=read(folder/'status.json')
    if (status.get('status')!='READY' or utc(status['generated_at'])>issued_at
            or status.get('as_of')!=issued_at.date().isoformat()
            or not re.fullmatch('snapshot-[0-9a-f]{16}\\.json',status['snapshot'])):
        raise ValueError('issued_context_version_unavailable')
    path=folder/status['snapshot']
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=status['snapshot_sha256']:raise ValueError('issued_context_hash_mismatch')
    data=json.loads(raw)
    if (data['as_of']!=status['as_of'] or data['builder_sha256']!=sha(Path(tennis_pricing_context.__file__))
            or data['edition_sha256']!=sha(root/'config/tennis-context-challenger-editions.json')
            or not 0<=(issued_at.date()-date.fromisoformat(data['profile_freshness']['newest'])).days<=9):
        raise ValueError('issued_context_provenance')
    lookups={k:{(r['player_id'],r['surface']):r[k+'_pct'] for r in data['records'] if r[k+'_pct'] is not None} for k in ('left','big','alt')}
    original=tennis_pricing_context.load_inputs
    tennis_pricing_context.load_inputs=lambda *_args,**_kwargs:(data,set(data['left_ids']),{tuple(x) for x in data['big_server_keys']},lookups)
    try:
        result,_,_=worker(root,ratings,averages,request=limited,ml_only=True)
    finally:
        session.close()
        tennis_pricing_context.load_inputs=original
    return {arm:{fixture_key(r):r for r in result[k][1]} for arm,k in zip(ARMS,('baseline','candidate'))},status['snapshot_sha256']


def prepare(root, chosen, at, health):
    from tennis_elo_shadow import module
    meta, index = rating_evidence(root,at)
    activity_mod = module(root/'scripts/oncourt-compute-recent-activity.py')
    ids={int(r[k]) for _,_,_,r in chosen.values() for k in ('player1_id','player2_id')}
    activity,_=activity_mod.aggregate_activity([root/'data/oncourt/games_atp.csv'],ids,at.date())
    overall={p:v['elo'] for (p,s),v in index.items() if s=='Overall'}
    activity_rows={r['player_id']:r for r in activity_mod.build_rows(activity,overall)}
    context_stamp=utc(read(root/'data/tennis-context-live/status.json').get('generated_at'))
    cached={}; ready={}; ratings={}; averages={}
    for key,(stamp,path,packet,r) in chosen.items():
        try:
            if not context_stamp or context_stamp>stamp:raise ValueError('issued_context_version_unavailable')
            if path not in cached: cached[path]=traces(path,packet)
            trace, chains=cached[path]
            if trace['input_day']!=at.date().isoformat() or packet['model_file_sha256']!=sha(root/'scripts/oncourt-compute-fair-odds.py'):
                raise ValueError('issued_model_or_day')
            players=[int(r[k]) for k in ('player1_id','player2_id')]
            details=[]; opponent_inputs={}
            for p in players:
                for s in (r['surface'],'Overall'):
                    item=index.get((p,s))
                    if not item or not item['match_count'] or not item['latest_result']<meta['as_of_exclusive']:
                        raise ValueError('missing_verified_native_rating')
                    details.append(item)
                    ratings[p,s]=item['elo']
                native=activity_rows[p]
                issued=trace['loaded_inputs']['recent_activity_by_player'].get(str(p))
                if not issued or any(native[k]!=issued.get(k) for k in ('matches_last_21d','wins_last_21d','last_match_date')):
                    raise ValueError('opponent_population_mismatch')
                opponents=activity[p]['recent_opponents']
                if any(i not in overall for i in opponents):
                    raise ValueError('opponent_rating_missing')
                averages[p]=native['avg_opponent_elo']
                opponent_inputs[str(p)]=dict(matches=[dict(id=i,overall_elo=overall[i]) for i in opponents],
                                              issued=issued['avg_opponent_elo'],native=averages[p])
            ready[key]=(r,stamp,packet,chains[key],details,opponent_inputs)
        except (KeyError, ValueError) as exc:
            health['input_gap_'+str(exc).strip("'")]+=1
    if not ready: return []
    # The source replaces its million-match archive on refresh. Retain only the
    # contributing histories for these exact players, once per player and vintage.
    members={int(row['player_id']) for rec in ready.values() for row in rec[4]}
    history_path=root/SOURCE/'history.json.gz'
    if sha(history_path)!=meta['history_file_sha256']: raise ValueError('history_fingerprint_changed')
    histories={p:[] for p in members}
    decoder=json.JSONDecoder()
    with gzip.open(history_path,'rt',encoding='utf8') as stream:
        buf=''
        while True:
            chunk=stream.read(262144)
            buf+=chunk
            pos=0
            while pos<len(buf):
                if buf[pos] in '[], \t\n\r':
                    pos+=1
                    continue
                try: record,end=decoder.raw_decode(buf,pos)
                except json.JSONDecodeError:
                    if not chunk: raise
                    break
                for pid in (record['winner'],record['loser']):
                    if pid in members: histories[pid].append(record)
                pos=end
            buf=buf[pos:]
            if not chunk:break
    for p,rs in histories.items():
        if len(rs)!=index[p,'Overall']['match_count']:raise ValueError('player_history_count_mismatch')
    arms,context_hash=replay(root,[v[0] for v in ready.values()],ratings,averages,min(v[1] for v in ready.values()))
    finished=now()
    out=[]
    for key,(r,stamp,pkt,chain,details,opps) in ready.items():
        old,new=arms['issued'].get(key),arms['native'].get(key)
        if not old or not new or any(old.get(k)!=r.get(k) for k in COMPARE) or primitive(old['adjustment_chain'])!=chain['stages']:
            health['issued_full_chain_replay_mismatch']+=1
            continue
        if any(int(old[k])!=int(r[k]) or int(new[k])!=int(r[k]) for k in ('player1_id','player2_id')):
            health['orientation_mismatch']+=1
            continue
        if any(not 0 < row['p1_win_prob'] < 1 for row in (old,new)):
            health['invalid_probability']+=1
            continue
        arm_rows={a:{k:row[k] for k in COMPARE} for a,row in zip(ARMS,(old,new))}
        out.append(dict(key=key,issued_at=stamp.isoformat(),observed_at=finished.isoformat(),
            native_source=meta,ratings=details,opponent_strength=opps,context_sha256=context_hash,
            contributing_matches={str(p):histories[p] for p in (int(r['player1_id']),int(r['player2_id']))},
            issued_trace_sha256=pkt['input_trace_sha256'],
            model_sha256=pkt['model_file_sha256'],row={k:r[k] for k in ('tour_id','tour_name','round_id','player1_id',
            'player2_id','player1','player2','surface','official_category')}, arms=arm_rows,
            chains={a:primitive(row['adjustment_chain']) for a,row in zip(ARMS,(old,new))}))
    return out


def files(folder):
    return [read(path) for path in sorted(folder.glob('*.json'))]


def fname(key):
    return key.replace('|','-')+'.json'


def qualify_prices(root, at):
    from tennis_hardcourt_scout import quotes
    available,_=quotes(root,at)
    return [q for q in available if at-utc(q['captured_at'])<=timedelta(minutes=10)
            and re.search(r'\b(?:qualifiers?|qualification|qualifying|q[123])\b',q['league_name'],re.I)]


def player_index(path):
    unique=defaultdict(set)
    for r in rows(path):
        unique[normal(r['name']).replace(' ','')].add(str(r['id']))
    return unique


def paired_quote(root,row,pool,unique,require_current_fixture=True):
    names={str(row['player'+n+'_id']):row['player'+n] for n in ('1','2')}
    compact=lambda label:normal(label).replace(' ','')
    if any(unique.get(compact(label))!={pid} for pid,label in names.items()):
        return None,'unresolved_price_identity'
    aligned=[]
    for item in pool:
        ids=[unique.get(compact(item.get('player'+n+'_name')),set()) for n in ('1','2')]
        if any(len(v)!=1 for v in ids):continue
        a,b=(next(iter(v)) for v in ids)
        if {a,b}!=set(names):continue
        aligned.append({**item,'player1_name':names[a],'player2_name':names[b],
                        'original_names':[item['player1_name'],item['player2_name']]})
    if not aligned:return None,'no_fresh_exact_pair'
    q,reason=match_quote(root,row,aligned,require_current_fixture)
    if q:
        q['bookmaker_names']=[v['original_names'] for v in aligned
            if v['captured_at']==q['captured_at'] and v['league_name']==q['league_name'] and v['kickoff_iso']==q['kickoff_iso']]
        q['identity_method']='unique_native_ids_full_name_spacing_and_existing_edition_round_join'
    return q,reason


def decide(root, folder, forecasts, active, at, health):
    pool=qualify_prices(root,at)
    unique=defaultdict(set)
    if forecasts and pool:unique=player_index(root/'data/oncourt/players_atp.csv')
    for f in sorted(forecasts,key=lambda x:x['observed_at']):
        key=f['key']; row=f['row']; target=folder/'decisions'/fname(key)
        if target.exists() or not upcoming(active,key): continue
        age=at-utc(f['issued_at'])
        if not timedelta(0)<=age<=timedelta(hours=12) or not utc(f['observed_at'])<=at: continue
        if not pool:
            health['awaiting_fresh_qualifying_quote']+=1
            continue
        quote,reason=paired_quote(root,row,pool,unique)
        if not quote:
            health[reason]+=1
            continue
        decision=now()
        if not utc(quote['captured_at']) <= decision < utc(quote['kickoff_iso']) or decision-utc(quote['captured_at'])>timedelta(minutes=10) or decision-utc(f['issued_at'])>timedelta(hours=12):
            health['price_expired_before_lock']+=1
            continue
        choices={a:select(f['arms'][a]['p1_win_prob'],quote,{**row,**f['arms'][a]}) for a in ARMS}
        atomic(target,dict(key=key,forecast_sha256=digest(f),decision_at=decision.isoformat(),
                           quote=quote,choices=choices,actual_stake=0))


def run(root, prices_only=False):
    folder=root/REL
    with locked(folder):
        at=now(); health=Counter(); failure=None
        try: reg=register(root,at)
        except ValueError as exc:
            failure=str(exc)
            reg=read(folder/'registration.json')
        tours,active=identities(root)
        before=files(folder/'forecasts')
        if prices_only:
            # The existing half-hour poll attaches prices only. Results and
            # calibration refresh in the daily reporting window.
            fresh=[f for f in before if at-utc(f['issued_at'])<=timedelta(hours=12)
                   and not (folder/'decisions'/fname(f['key'])).exists()]
            if not failure and fresh: decide(root,folder,fresh,active,at,health)
            state=read(folder/'capture.json')
            state.update(price_checked_at=at.isoformat(),price_health=dict(health))
            if failure:state.update(state='REGISTERED_SOURCE_CHANGED',error=failure)
            elif state.get('error')=='registered_source_changed':
                # A recorded amendment resolved it; the next full capture writes the real state.
                state.update(state='AWAITING_FULL_CAPTURE',error=None)
            atomic(folder/'capture.json',state)
            return dict(capture=state,forecasts=len({f['key'] for f in before}),priced=sum(1 for _ in (folder/'decisions').glob('*.json')),
                        settled_fixtures=read(folder/'report.json').get('settled_fixtures',0))
        saved={(f['key'],f['issued_trace_sha256']) for f in before}
        chosen=issued_rows(root,at,reg,active,tours,health)
        from tennis_tournament_category import resolve_category
        expected=set()
        for k,fixtures in active.items():
            row=fixtures[0]; t=tours.get(row['tour_id'],{})
            if (upcoming(active,k) and row['round_id'] in ('1','2','3') and t.get('date','')[:10]>='2026-11-21'
                    and resolve_category(t['name'],t['date'],t.get('rank'),row['round_id']).get('official_category')=='Challenger'):
                expected.add(k)
        missing=sorted(expected-set(chosen))
        if missing:health['native_match_missing_fresh_issued_forecast']=len(missing)
        needed={k:v for k,v in chosen.items() if (k,v[2].get('input_trace_sha256')) not in saved
                and not (folder/'decisions'/fname(k)).exists()}
        if needed and not prices_only and not failure:
            try:
                for f in prepare(root,needed,at,health):
                    target=folder/'forecasts'/(fname(f['key'])[:-5]+'-'+f['issued_trace_sha256']+'.json')
                    if not target.exists():
                        histories=f.pop('contributing_matches')
                        f['history_by_player']={}
                        for pid,records in histories.items():
                            h=digest(records)
                            dest=folder/'player-history'/(h+'.json')
                            if not dest.exists(): atomic(dest,records)
                            f['history_by_player'][pid]=h
                        f['registration_sha256']=digest(reg)
                        f['observer_sha256']=sha(Path(__file__))
                        atomic(target,f)
            except Exception as exc:
                failure=type(exc).__name__
                if isinstance(exc,ValueError) and re.fullmatch('[a-z_]+',str(exc)): failure=str(exc)
        forecasts=files(folder/'forecasts')
        if not failure:
            decide(root,folder,forecasts,active,now(),health)
        from challenger_qualifying_scores import report
        atomic(folder/'capture.json',dict(checked_at=now().isoformat(),eligible_issued=len(chosen),
                   expected_native=len(expected),missing_issued_keys=missing,
                   needed_replays=len(needed),reasons=dict(health),error=failure,
                   state=('REPLAY_FAILED' if failure else 'INPUTS_NEED_REVIEW' if missing or any(k.startswith('input_gap_') or 'mismatch' in k for k in health)
                          else 'CAPTURING' if forecasts else 'AWAITING_FIRST_NEW_EDITION')))
        result=report(root,folder,forecasts,now())
        atomic(folder/'report.json',result)
        return result


if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    summary=run(root,'--prices-only' in sys.argv)
    print(json.dumps({k:summary[k] for k in ('capture','forecasts','priced','settled_fixtures')}))
    sys.exit(int(bool(summary['capture'].get('error'))))

