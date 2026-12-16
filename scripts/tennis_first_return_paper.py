"""Frozen first-return keep/remove observer. No network, alerts or live writes.

The guarded bridge uses the just-completed engine's loaded inputs. Private
function/closure copies replay K exactly, then R removes ONE exponent only.
No patch to a live function or model object is made, even temporarily.
"""
from __future__ import annotations
import ast, contextvars, copy, csv, hashlib, inspect, io, json, math, os, platform
import re, sys, threading, time, types
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tennis_hardcourt_scout import utc, read, atomic, immutable, locked, fixture_key, environment, match_quote, normal, tokens
from tennis_indoor_paper import game_index

RELATIVE = Path('data/tennis-ml-research/first-return-keep-remove-v2')
VERSION = 'first-return-keep-remove-v2'
ACTIVE = contextvars.ContextVar('first_return_read_only', default=False)
POLICY = dict(version=VERSION, arms={'keep':.7,'remove':0}, second_return_exponent=.8,
              real_stake=0, paper_stake=1, alerts=False, capture='first valid paired prestart calculation; no replacement',
              price='latest saved Pinnacle quote at first paired capture, max age 2h; never best-EV line selection',
              atp_min_ev=.10, atp_min_edge=.05, challenger='existing v2 4dp gate',
              qualifying=True, indoor=True, handicap='BO3 only, existing calibrated cover path; raw margin score separate',
              settlement='completed exact fixture only; retirement/walkover/default void, ambiguity quarantined',
              descriptive_days=56, endpoint_days=182, minimum_detailed_atp=2000, minimum_atp_editions=40,
              interim_inference=False, automatic_promotion=False, auto_extend=False, settlement_grace_days=7,
              replay_budget='25 + 0.2 seconds per fixture capped180; independent full-capture cap180 seconds; 128MiB audited input cap',
              latency='local observer runs after live forecasts are saved; bounded capture may add up to 180 seconds',
              descriptive_review='one frozen arm comparison without inference at day 56; no interim tuning or stopping',
              raw_visibility='raw predictions and outcomes retained for audit; no running arm comparisons before declared reviews',
              challenger_handicap='research only: same fixed 10% EV / 5pp edge rule as ATP, not Challenger ML gate',
              event_name_normalization='remove frozen sponsor tokens rolex/nitto/mutua/bnp/paribas and descriptor open; match full native title or its core before spaced city suffix; preserve nonempty event identity and exact players; U.S.=US',
              primary='both players have detailed serve and decomposed return; all eligible forecasts, not only bets',
              coverage='saved verified prestart schedule required; unverified times counted, never guessed')
BASE_FILES = ('scripts/oncourt-compute-fair-odds.py','scripts/matchup_model.py','scripts/live_model_v2.py',
 'src/lib/tennis_prob.py','scripts/handicap_probs.py','scripts/compute-handicap-values.py','scripts/spread_v1_model.py',
 'scripts/tennis_ml_evidence.py','scripts/tennis_first_return_paper.py','scripts/tennis_tournament_category.py',
 'scripts/tennis_source_contract.py','scripts/tennis_pricing_context.py','scripts/class_gap.py','scripts/fatigue_model.py',
 'scripts/injury_overlay.py','scripts/tennis_hardcourt_scout.py','scripts/tennis_indoor_paper.py',
 'scripts/tennis_match_shape.py','scripts/tennis_match_shape_kernel.py')

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def nowutc(): return datetime.now(timezone.utc)

def readonly_hook(event,args):
    if not ACTIVE.get(): return
    if event.startswith(('socket.','urllib.','http.client','subprocess.','winreg.')) or event in ('os.system','os.remove','os.rename','os.mkdir','os.rmdir','_thread.start_new_thread','sqlite3.connect','ctypes.dlopen','os.startfile','webbrowser.open'):
        raise RuntimeError('shadow_side_effect_forbidden:'+event)
    if event=='open':
        mode=args[1]; flags=args[2]
        if (isinstance(mode,str) and any(v in mode for v in 'wax+')) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)):
            raise RuntimeError('shadow_file_write_forbidden')
sys.addaudithook(readonly_hook)

def settings(root):
    from tennis_match_shape import handicap_module
    h=handicap_module(root)
    cfg=h.load_handicap_calibration(types.SimpleNamespace(disable_calibration=False,calibration_file=None))
    cal=dict(enabled=cfg.enabled,platt_a=cfg.platt_a,platt_b=cfg.platt_b,source=cfg.source,payload=cfg.payload,
             allow_sign_flip=h._env_bool('SPREAD_V1_ALLOW_CORRECTION_SIGN_FLIP',False))
    return h,cfg,cal

def fingerprints(root):
    from tennis_logging_compatibility import compatible_hashes
    current = {f:sha(root/f) for f in BASE_FILES}
    return compatible_hashes(root, current, 'raw')

def frozen_state(root):
    _,_,cal=settings(root)
    return dict(files=fingerprints(root), model_environment=environment(root), handicap=cal,
                python=platform.python_version())

def frozen_matches(root, reg):
    """Exact reviewed dependency amendment; pricing/settings drift still fails closed."""
    if _input_retention_matches(root, reg):
        return True
    current = frozen_state(root)
    original = reg['frozen']
    receipt = read(root / RELATIVE / 'implementation-repairs/dependency-review-20261111.json')
    if not receipt or receipt.get('schema_version') != 1 or receipt.get('kind') != 'first_return_dependency_compatibility':
        return False
    changed = {k for k in current['files'] if current['files'].get(k) != original['files'].get(k)}
    expected = {'scripts/tennis_first_return_paper.py', 'scripts/tennis_ml_evidence.py',
                'scripts/tennis_hardcourt_scout.py', 'scripts/tennis_indoor_paper.py'}
    if (reg['policy'] != POLICY or receipt.get('registration_sha256') != sha(root / RELATIVE / 'registration.json')
        or receipt.get('policy_sha256') != digest(POLICY)
        or set(current['files']) != set(original['files']) or changed != expected
        or {k:v for k,v in current.items() if k != 'files'} != {k:v for k,v in original.items() if k != 'files'}
        or receipt.get('registered_hashes') != {k:original['files'][k] for k in expected}
        or receipt.get('reviewed_hashes') != {k:current['files'][k] for k in expected}
        or receipt.get('input_trace_helper_sha256') != sha(root / 'scripts/tennis_elo_input_trace.py')
        or receipt.get('same_segment') is not True or receipt.get('consumed_dependency_ast_unchanged') is not True):
        return False
    proof_path = root / RELATIVE / 'implementation-repairs/dependency-parity-20261111.json'
    proof = read(proof_path)
    return bool(proof and receipt.get('parity_sha256') == sha(proof_path)
        and proof.get('every_keep_remove_row_bit_identical') is True
        and proof.get('every_arm_contract_bit_identical') is True
        and proof.get('fixtures',0) > 0 and proof.get('arm_checks',0) == 2 * proof.get('fixtures',0)
        and proof.get('reviewed_observer_sha256') == current['files']['scripts/tennis_first_return_paper.py'])


def _input_retention_matches(root, reg):
    """Accept only the reviewed input-retention pair, then run the original guard."""
    current = frozen_state(root)
    repair = read(root / RELATIVE / 'implementation-repairs/input-lineage-20261111.json')
    if repair and repair.get('kind') == 'loaded_input_retention_only':
        collector = 'scripts/tennis_ml_evidence.py'
        guard = 'scripts/tennis_first_return_paper.py'
        helper = 'scripts/tennis_elo_input_trace.py'
        valid = (repair.get('registration_sha256') == sha(root / RELATIVE / 'registration.json')
            and repair.get('policy_sha256') == digest(POLICY)
            and repair.get('pricing_source_sha256') == current['files'].get('scripts/oncourt-compute-fair-odds.py')
            and repair.get('helper_sha256') == sha(root / helper)
            and repair.get('forecast_rows_unchanged') is True
            and repair.get('before') and set(repair['before']) == {collector, guard}
            and set(repair.get('after', {})) == {collector, guard}
            and all(current['files'].get(k) == v for k, v in repair['after'].items()))
        if valid:
            current = {**current, 'files': {**current['files'], **repair['before']}}
    return _frozen_matches_before_input_retention(root, reg, current)


def _frozen_matches_before_input_retention(root, reg, current):
    """Original frozen checks, including all prior observer-only repair receipts."""
    original = reg['frozen']
    if current == original:
        return True
    observer = 'scripts/tennis_first_return_paper.py'
    if {k: v for k, v in current.items() if k != 'files'} != {k: v for k, v in original.items() if k != 'files'}:
        return False
    if set(current['files']) != set(original['files']):
        return False
    if {k for k in current['files'] if current['files'][k] != original['files'][k]} != {observer}:
        return False
    receipt = read(root / RELATIVE / 'implementation-repairs/ast-cache-20261103.json')
    base_valid=bool(receipt and receipt.get('schema_version') == 1
                and receipt.get('kind') == 'observer_ast_cache_repair'
                and receipt.get('registration_sha256') == sha(root / RELATIVE / 'registration.json')
                and receipt.get('before_sha256') == original['files'][observer]
                and receipt.get('policy_sha256') == digest(POLICY)
                and receipt.get('pricing_and_settlement_ast_unchanged') is True
                and receipt.get('normal_python_replay_verified') is True)
    if not base_valid:return False
    if receipt.get('after_sha256')==current['files'][observer]:return True
    repair=read(root/RELATIVE/'implementation-repairs/identity-coverage-20261103.json')
    return bool(repair and repair.get('schema_version')==1
        and repair.get('kind')=='observer_identity_coverage_repair'
        and repair.get('registration_sha256')==sha(root/RELATIVE/'registration.json')
        and repair.get('before_sha256')==receipt.get('after_sha256')
        and repair.get('after_sha256')==current['files'][observer]
        and repair.get('policy_sha256')==digest(POLICY)
        and repair.get('pricing_and_settlement_ast_unchanged') is True
        and repair.get('matching_tests_passed') is True
        and repair.get('collection_only') is True)



def register(root, clock=None):
    clock=clock or nowutc(); folder=root/RELATIVE
    with locked(folder):
        if (folder/'registration.json').exists(): return read(folder/'registration.json')
        reg=dict(policy=POLICY,registered_at=clock.isoformat(),endpoint=(clock+timedelta(days=182)).isoformat(),
                 descriptive_at=(clock+timedelta(days=56)).isoformat(),frozen=frozen_state(root),historical_replay_included=False)
        immutable(folder/'registration.json',reg)
        atomic(folder/'capture-status.json',dict(state='CONNECTED_AWAITING_FIRST_RUN',checked_at=clock.isoformat(),captured=0))
        return reg

def state_fingerprint(value, seen=None):
    """In-memory mutation check only. Never serialize closures or credentials."""
    seen=set() if seen is None else seen
    if value is None or isinstance(value,(str,int,float,bool)): return value
    if id(value) in seen:return ['ref',id(value)]
    seen.add(id(value))
    if isinstance(value,(date,datetime,Path)):return [type(value).__name__,str(value)]
    if type(value).__module__.startswith('numpy') and hasattr(value,'tobytes'):
        return ['array',str(value.dtype),list(value.shape),hashlib.sha256(value.tobytes()).hexdigest()]
    if isinstance(value,dict):return ['dict',[(repr(k),state_fingerprint(v,seen)) for k,v in sorted(value.items(),key=lambda x:repr(x[0]))]]
    if isinstance(value,(list,tuple,set,frozenset)):
        seq=sorted(value,key=repr) if isinstance(value,(set,frozenset)) else value
        return [type(value).__name__,[state_fingerprint(v,seen) for v in seq]]
    if isinstance(value,types.FunctionType):return ['function',id(value.__code__),[state_fingerprint(c.cell_contents,seen) for c in value.__closure__ or ()]]
    if isinstance(value,(types.ModuleType,type)):return ['code',getattr(value,'__name__','')]
    if hasattr(value,'__dict__'):return [type(value).__module__,type(value).__name__,state_fingerprint(vars(value),seen)]
    return [type(value).__name__,repr(value)]

def closure_audit(value, seen=None):
    seen=set() if seen is None else seen
    if id(value) in seen:return 0
    seen.add(id(value)); size=sys.getsizeof(value)
    if value is None or isinstance(value,(str,int,float,bool,date,datetime,timedelta,Path,type,types.ModuleType)):return size
    if type(value).__module__.startswith('numpy') and hasattr(value,'tobytes'):
        if value.dtype.hasobject:raise ValueError('object_array_not_allowed')
        return size+value.nbytes
    if isinstance(value,types.FunctionType):seq=[c.cell_contents for c in value.__closure__ or ()]
    elif isinstance(value,dict):seq=list(value.keys())+list(value.values())
    elif isinstance(value,(list,tuple,set,frozenset)):seq=value
    else:
        label=(type(value).__module__+'.'+type(value).__name__).lower()
        if any(x in label for x in ('socket','session','connection','cursor','lock','thread','executor','generator','file','io.')):
            raise ValueError('unsupported_closure_resource:'+type(value).__name__)
        if not hasattr(value,'__dict__'):raise ValueError('unsupported_closure_type:'+type(value).__name__)
        seq=list(vars(value).values())
    return size+sum(closure_audit(v,seen) for v in seq)

def make_cell(value): return (lambda: value).__closure__[0]

def private_point_functions(remove):
    import matchup_model as mm
    source=ast.parse(inspect.getsource(mm.compute_matchup_point_probs)); replaced=0
    for n in ast.walk(source):
        if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='fs_win_adj' for t in n.targets):
            # No ast.unparse lazy import or bytecode-cache write inside replay.
            if ast.dump(n.value)==ast.dump(ast.parse('fs_win / first_difficulty ** 0.7',mode='eval').body):
                if remove:n.value=ast.Name(id='fs_win',ctx=ast.Load())
                replaced+=1
    if replaced!=1:raise ValueError('first_return_injection_contract_changed')
    ns=dict(mm.__dict__);exec(compile(ast.fix_missing_locations(source),'<first-return-private>','exec'),ns)
    pair=types.FunctionType(mm.compute_match_point_probs.__code__,{**mm.__dict__,'compute_matchup_point_probs':ns['compute_matchup_point_probs']},argdefs=mm.compute_match_point_probs.__defaults__)
    return pair

def private_engine(fn, remove):
    """Clone own-module functions/closures. Never monkeypatch shared globals."""
    import live_model_v2
    original_globals=fn.__globals__; memo={}; cells={}; globals_copy=dict(original_globals)
    pair=private_point_functions(remove)
    for k,v in original_globals.items():
        if isinstance(v,(dict,list,set)):globals_copy[k]=copy.deepcopy(v)
    def clone(f):
        if id(f) in memo:return memo[id(f)]
        new_cells=[]
        for c in f.__closure__ or ():
            if id(c) not in cells:cells[id(c)]=make_cell(None)
            new_cells.append(cells[id(c)])
        result=types.FunctionType(f.__code__,globals_copy,f.__name__,copy.deepcopy(f.__defaults__),tuple(new_cells) or None)
        memo[id(f)]=result
        for old,new in zip(f.__closure__ or (),new_cells):
            v=old.cell_contents
            new.cell_contents=clone(v) if isinstance(v,types.FunctionType) and v.__globals__ is original_globals else copy.deepcopy(v)
        result.__kwdefaults__=copy.deepcopy(f.__kwdefaults__)
        return result
    # Rebind all own helpers to copied globals, including functions referenced by closures.
    for k,v in original_globals.items():
        if isinstance(v,types.FunctionType) and v.__globals__ is original_globals:globals_copy[k]=clone(v)
    result=clone(fn);globals_copy['compute_match_point_probs']=pair
    globals_copy['print']=lambda *args,**kwargs:None
    vals=dict(zip(result.__code__.co_freevars,[c.cell_contents for c in result.__closure__ or ()]))
    model=vals.get('v2_model')
    if model is None:raise ValueError('live_v2_instance_missing')
    method=live_model_v2.LiveModelV2.point_probs
    private=types.FunctionType(method.__code__,{**method.__globals__,'compute_match_point_probs':pair},method.__name__,method.__defaults__)
    model._paper_point_observations={}
    def observe_point(self,p1,p2,surface,**kwargs):
        result=private(self,p1,p2,surface,**kwargs)
        profiles=[copy.deepcopy(self.v2_stats.get((pid,surface))) for pid in (p1,p2)]
        if result[2]=='matchup':
            import matchup_model as mm
            check=pair(*(mm.MatchupStats.from_db_row(p) for p in profiles),surface)
            if check[:2]!=result[:2]:raise ValueError('profile_point_pair_parity_failed')
        self._paper_point_observations[(p1,p2,surface)]=dict(pair=list(result[:2]),branch=result[2],profiles=profiles)
        return result
    model.point_probs=types.MethodType(observe_point,model)
    result._paper_model=model
    return result

def replay(root, rows, caller):
    if threading.current_thread() is not threading.main_thread():raise ValueError('not_main_thread')
    if caller.f_code is not caller.f_globals.get('main',lambda:None).__code__ or Path(caller.f_code.co_filename).resolve()!= (root/'scripts/oncourt-compute-fair-odds.py').resolve():
        raise ValueError('unrecognised_engine_caller')
    fn=caller.f_locals.get('_compute_fixture_rows')
    if not isinstance(fn,types.FunctionType) or fn.__name__!='_compute_fixture_rows':raise ValueError('engine_callback_missing')
    if caller.f_locals.get('input_day')!=date.today():raise ValueError('stale_engine_day')
    values=dict(zip(fn.__code__.co_freevars,[c.cell_contents for c in fn.__closure__ or ()]))
    import matchup_model,live_model_v2,handicap_probs
    modules=[fn.__globals__,vars(matchup_model),vars(live_model_v2),vars(handicap_probs)]
    mutable=[{k:v for k,v in module.items() if isinstance(v,(dict,list,set)) and k!='__builtins__'} for module in modules]
    if any(isinstance(v,live_model_v2.LiveModelV2) for v in fn.__globals__.values()):raise ValueError('global_live_model_instance')
    size=closure_audit([values,mutable])
    if size>128*1024*1024:raise ValueError('closure_memory_budget:'+str(size))
    before=digest(state_fingerprint([values,mutable])); started=time.monotonic(); day=date.today()
    budget=min(180,25+.2*len(rows))
    profiles={}
    v2=values.get('v2_model')
    if v2 is None:raise ValueError('live_v2_instance_missing')
    for r in rows:
        profiles[fixture_key(r)]=[copy.deepcopy(v2.v2_stats.get((int(r[k]),r['surface']))) for k in ('player1_id','player2_id')]
    token=ACTIVE.set(True)
    try:
        kfn=private_engine(fn,False);k=kfn('category_corrected',deadline=started+budget)[1]
        observations_keep=kfn._paper_model._paper_point_observations
        km={fixture_key(r):r for r in k}; original={fixture_key(r):r for r in rows}
        if len(km)!=len(k) or any(km.get(key)!=r for key,r in original.items()):raise ValueError('keep_replay_parity_failed')
        del kfn
        import gc
        gc.collect()
        rfn=private_engine(fn,True);r=rfn('category_corrected',deadline=started+budget)[1]
        observations_remove=rfn._paper_model._paper_point_observations
        rm={fixture_key(v):v for v in r}
        if set(km)!=set(rm) or len(rm)!=len(r):raise ValueError('alternative_fixture_set_changed')
    finally: ACTIVE.reset(token)
    if date.today()!=day or time.monotonic()-started>budget:raise ValueError('replay_clock_or_wall_budget')
    if digest(state_fingerprint([values,mutable]))!=before:raise ValueError('live_state_mutated')
    paired={};effective=0;identical=0
    for key,row in original.items():
        ident=(int(row['player1_id']),int(row['player2_id']),row['surface'])
        obs={a:v.get(ident) for a,v in [('keep',observations_keep),('remove',observations_remove)]}
        if not all(obs.values()):raise ValueError('point_branch_observation_missing')
        if obs['keep']['branch']!=obs['remove']['branch'] or obs['keep']['profiles']!=obs['remove']['profiles']:raise ValueError('point_inputs_changed')
        if obs['keep']['pair']!=obs['remove']['pair']:effective+=1
        else:identical+=1
        # Independent direct AST-injected point result must equal actual R route.
        if obs['remove']['branch']=='matchup':
            ps=[matchup_model.MatchupStats.from_db_row(p) for p in obs['remove']['profiles']]
            expected=private_point_functions(True)(*ps,row['surface'])[:2]
            if list(expected)!=obs['remove']['pair']:raise ValueError('remove_injection_not_used')
        paired[key]=(row,rm[key],profiles[key],obs)
    return paired,dict(seconds=time.monotonic()-started,budget_seconds=budget,closure_bytes=size,keep_exact_parity=True,live_state_unchanged=True,changed_point_pairs=effective,identical_point_pairs=identical,remove_route_verified=True)

def saved_quotes(root,clock):
    result=[];sources={}
    candidates=[p for day in (clock,clock-timedelta(days=1)) for p in (root/'data/pinnacle-history').glob(f'pinnacle-history-{day:%Y%m%d}-*.csv')]
    for p in sorted(candidates,reverse=True)[:8]:
        raw=p.read_bytes();sources[p.name]=hashlib.sha256(raw).hexdigest()
        for q in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
            stamp,start=utc(q.get('captured_at')),utc(q.get('kickoff_iso'))
            if not stamp or not start or not stamp<=clock<start or clock-stamp>timedelta(hours=2):continue
            if start-clock>timedelta(days=7) or q.get('bookmaker','').lower()!='pinnacle':continue
            if q.get('is_live','').lower() in ('1','true') or q.get('capture_mode','').lower() in ('live','inplay','in-play'):continue
            result.append(q)
    return result,sources

def identity_context(root):
    """Resolve quote names against native identities, never fuzzy surnames."""
    with (root/'data/oncourt/players_atp.csv').open(encoding='utf-8-sig',newline='') as f:
        players={str(r['id']):r for r in csv.DictReader(f) if '/' not in r['name'] and '&' not in r['name']}
    exact=defaultdict(set); edges=defaultdict(set)
    for pid,p in players.items():
        parts=normal(p['name']).split();exact[' '.join(parts)].add(pid)
        if len(parts)>=2 and len(parts[0])>1:edges[(parts[0],parts[-1])].add(pid)
    with (root/'data/oncourt/tours_atp.csv').open(encoding='utf-8-sig',newline='') as f:
        tours={str(r['id']):r for r in csv.DictReader(f)}
    aliases={}
    # Independently verified native/archive birthdate + country, not nicknames guessed from a surname.
    # Luis Guto: ATP m0wy and Sackmann 213036. Wong: Sackmann 208597/209409, same DOB/country/Wikidata ID.
    for label,pid,name,dob,country in [
        ('Luis Guto Miguel','110769','Luis Queiroz Miguel','2009-02-26','BRA'),
        ('Coleman Wong','71166','Chak Lam Coleman Wong','2004-06-06','HKG')]:
        p=players.get(pid,{})
        if normal(p.get('name'))==normal(name) and p.get('birthdate')==dob and p.get('country')==country:
            aliases[normal(label)]=pid
    edition_players=defaultdict(set)
    with (root/'data/oncourt/today_atp.csv').open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            edition_players[str(r['tour_id'])].update(str(r[k]) for k in ('player1_id','player2_id') if str(r[k]) in players)
    return dict(players=players,exact=exact,edges=edges,tours=tours,aliases=aliases,edition_players=edition_players)


def resolved_quote_player(label,ctx,tour_id=None):
    name=normal(label); allowed=ctx['edition_players'].get(str(tour_id),set()) if tour_id is not None else set(ctx['players'])
    exact=ctx['exact'].get(name,set()) & allowed
    if exact:return (next(iter(exact)),'exact_native_name') if len(exact)==1 else (None,'ambiguous_native_name')
    if name in ctx['aliases'] and ctx['aliases'][name] in allowed:return ctx['aliases'][name],'verified_native_alias'
    parts=name.split()
    if len(parts)<2 or len(parts[0])<=1:return None,'insufficient_player_name'
    def subsequence(short,long):
        it=iter(long)
        return all(any(a==b for b in it) for a in short)
    candidates=[]
    for pid in ctx['edges'].get((parts[0],parts[-1]),set()) & allowed:
        other=normal(ctx['players'][pid]['name']).split()
        short,long=sorted((parts,other),key=len)
        if subsequence(short,long):candidates.append(pid)
    return (candidates[0],'unique_full_name_components') if len(candidates)==1 else (None,'unresolved_or_ambiguous_player')


def quote_identity_match(row,q,ctx=None):
    """Exact pair, tournament and (for repaired labels) dated edition; preserve orientation."""
    native=[normal(row['player1']),normal(row['player2'])]
    quoted=[normal(q['player1_name']),normal(q['player2_name'])]
    basis=['exact_name','exact_name']; ids=None
    if ctx is None:
        if set(native)!=set(quoted):return None
        reverse=quoted[0]!=native[0]
    else:
        expected=[str(row['player1_id']),str(row['player2_id'])]
        if any(normal(ctx['players'].get(pid,{}).get('name'))!=native[i] for i,pid in enumerate(expected)):return None
        resolved=[resolved_quote_player(label,ctx,row['tour_id']) for label in (q['player1_name'],q['player2_name'])]
        ids=[x[0] for x in resolved];basis=[x[1] for x in resolved]
        if None in ids or set(ids)!=set(expected):return None
        reverse=ids[0]!=expected[0]
    def event_tokens(value):return tokens(normal(value).replace('u s ','us '))-{'rolex','nitto','mutua','bnp','paribas','open'}
    tour=event_tokens(row['tour_name']);core=event_tokens(row['tour_name'].split(' - ')[0]);other=event_tokens(q['league_name'])
    event_ok=bool((tour and tour<=other) or (core and core<=other));event_basis='exact_event_tokens'
    if not event_ok and ctx is not None:
        ordinal=re.fullmatch(r'(.+?)\s+\d+\s+Challenger',row['tour_name'],flags=re.I)
        if ordinal:
            stripped=event_tokens(ordinal.group(1)+' Challenger')
            event_ok=bool(stripped and stripped<=other);event_basis='dated_challenger_edition_ordinal'
    if not event_ok:return None
    repaired=event_basis!='exact_event_tokens' or set(native)!=set(quoted)
    if repaired:
        if ctx is None:return None
        t=ctx['tours'].get(str(row['tour_id']),{})
        start=utc(q.get('kickoff_iso'))
        try:edition=datetime.strptime(t.get('date',''),'%Y-%m-%d').date()
        except (ValueError,TypeError):return None
        if normal(t.get('name'))!=normal(row['tour_name']) or not start or not 0<=(start.date()-edition).days<=13:return None
    return dict(reverse=reverse,player_resolution=basis,resolved_native_player_ids=ids,event_resolution=event_basis)


def unavailable_quote_reason(row,history,clock,ctx):
    matches=[q for q in history if quote_identity_match(row,q,ctx) and utc(q.get('captured_at')) and utc(q['captured_at'])<=clock]
    if not matches:return 'not_listed_in_saved_pinnacle_feed'
    last=max(matches,key=lambda q:utc(q['captured_at']))
    if utc(last.get('kickoff_iso')) and utc(last['kickoff_iso'])<=clock:return 'scheduled_start_passed'
    if clock-utc(last['captured_at'])>timedelta(hours=2):return 'stale_saved_quote'
    return 'unverified_quote_schedule'


def quote_for(row, available, identity=None):
    matches=[q for q in available if quote_identity_match(row,q,identity)]
    if not matches:raise ValueError('no_verified_fresh_schedule')
    stamp=max(utc(q['captured_at']) for q in matches);matches=[q for q in matches if utc(q['captured_at'])==stamp]
    if len({json.dumps(q,sort_keys=True) for q in matches})!=1:raise ValueError('ambiguous_latest_quote')
    raw=matches[0];matched=quote_identity_match(row,raw,identity);rev=matched['reverse']
    q=dict(bookmaker='Pinnacle',captured_at=raw['captured_at'],scheduled_start=raw['kickoff_iso'],raw=raw,markets={},identity=matched)
    def number(k):
        try:v=float(raw[k]);return v if math.isfinite(v) else None
        except (ValueError,KeyError,TypeError):return None
    for market,fields in [('ml',('odds1','odds2')),('handicap',('spread_odds1','spread_odds2'))]:
        a,b=map(number,fields);line=number('spread_line') if market=='handicap' else 0
        if a is None or b is None or min(a,b)<=1 or line is None:continue
        if market=='handicap' and (abs(line)>15 or line%.5):continue
        if rev:a,b,line=b,a,-line
        q['markets'][market]=dict(odds1=a,odds2=b,line=line)
    return q

def quote_identity(q):
    raw=q['raw']
    return digest([sorted([normal(raw['player1_name']),normal(raw['player2_name'])]),normal(raw['league_name']),raw['kickoff_iso']])

def handicap(row,q,h,cfg,cal):
    # Execute the exact pricing statements from the frozen production source.
    # No hand-maintained duplicate of calibration, normalization or sign guard.
    if abs(h.match_win_probability(row['p_a'],row['p_b'],'bo3')-row['p1_win_prob'])>h.POINT_PROB_MATCH_PROB_GAP_MAX:
        raise ValueError('production_handicap_requires_reverse_solve')
    tree=ast.parse(inspect.getsource(h.main));blocks=[]
    for parent in ast.walk(tree):
        body=getattr(parent,'body',None)
        if not isinstance(body,list):continue
        starts=[i for i,n in enumerate(body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Tuple) and [getattr(v,'id',None) for v in t.elts]==['model_p1_raw','raw_model_p2','push_mass'] for t in n.targets)]
        ends=[i for i,n in enumerate(body) if isinstance(n,ast.If) and isinstance(n.test,ast.Name) and n.test.id=='sign_flip_guarded']
        if starts and ends and len(starts)==len(ends)==1 and starts[0]<ends[0]:blocks.append(body[starts[0]:ends[0]+1])
    if len(blocks)!=1:raise ValueError('production_handicap_block_contract_changed')
    state=dict(p_a=row['p_a'],p_b=row['p_b'],line=q['line'],best_of='bo3',push_masses=[],
        spread_odds1=q['odds1'],spread_odds2=q['odds2'],calibration=cfg,surface=row['surface'],
        p1_win_prob=row['p1_win_prob'],pin={'league':q.get('league')},correction_sign_flip_guarded=0)
    token=ACTIVE.set(True)
    try:exec(compile(ast.fix_missing_locations(ast.Module(body=blocks[0],type_ignores=[])),'<frozen-production-handicap>','exec'),dict(vars(h)),state)
    finally:ACTIVE.reset(token)
    push=state['push_mass']
    return [state['model_p1']*(1-push),push,state['model_p2']*(1-push)]

def select(probs,q,row,market):
    from tennis_match_shape import decision
    if market=='ml' and row['official_category']=='Challenger':
        from tennis_hardcourt_scout import select as ch
        s=ch(round(probs[0],4),q,row);side=s['side'];p=probs[0] if side==1 else probs[2]
        return dict(side=side,selected=s['qualifies'],reason=s['reason'],odds=q['odds'+str(side)],probability=p,ev_pct=s['ev_pct'])
    return decision(probs,q,{'minimum_ev':.10,'minimum_probability_edge':.05})

def arm(row,profiles,remove,h,cfg,cal,q,observation):
    import matchup_model as mm
    from tennis_match_shape_kernel import joint,marginal
    p=float(row['p1_win_prob']);output={'p':p,'serve_pair':[row.get('p_a'),row.get('p_b')],'contracts':{},'first':[]}
    avg=mm.SURFACE_AVG.get(row['surface'],mm.DEFAULT_SURFACE_AVG)
    for i in (0,1):
        s=mm.MatchupStats.from_db_row(profiles[i]) if profiles[i] else None
        r=mm.MatchupStats.from_db_row(profiles[1-i]) if profiles[1-i] else None
        detailed=bool(observation['branch']=='matchup' and s and r and s.has_decomposed and r.has_decomposed_return)
        raw=None if not detailed else s.first_serve_win_pct if remove else s.first_serve_win_pct/(r.ret_vs_first_win_pct/avg['ret_vs_first_win_pct'])**.7
        output['first'].append(dict(detailed=detailed,p=min(.9,max(.4,raw)) if raw is not None else None))
    output['primary_detailed']=all(v['detailed'] for v in output['first'])
    output['raw_matchup_pair']=observation['pair'];output['point_branch']=observation['branch']
    if row.get('best_of')==3:
        d=row['opportunity_diagnostics'];output['raw_margin_pmf']=marginal(joint(d['p_a_unrounded'],d['p_b_unrounded']),1)
    for market,quote in q['markets'].items():
        if market=='handicap' and row.get('best_of')!=3:continue
        try:probs=[p,0,1-p] if market=='ml' else handicap(row,{**quote,'league':q['raw'].get('league')},h,cfg,cal)
        except ValueError as exc:
            if market=='handicap':output.setdefault('excluded_contracts',{})[market]=str(exc);continue
            raise
        if not all(math.isfinite(v) and 0<=v<=1 for v in probs) or abs(sum(probs)-1)>1e-9:raise ValueError('invalid_contract_probability')
        output['contracts'][market]={'probabilities':probs,'selection':select(probs,quote,row,market)}
    return output

def fresh_native(root,clock):
    names=('today_atp.csv','players_atp.csv','tours_atp.csv','games_atp.csv','stat_atp.csv')
    paths=[root/'data/oncourt'/n for n in names]
    if any(not p.exists() or p.stat().st_size==0 for p in paths):raise ValueError('native_exports_missing')
    db=Path('C:/Program Files (x86)/OnCourt/OnCourt.mdb')
    if db.exists() and any(p.stat().st_mtime_ns<db.stat().st_mtime_ns for p in paths):raise ValueError('database_newer_than_exports')
    if any(clock.timestamp()-p.stat().st_mtime>96*3600 for p in paths):raise ValueError('native_exports_stale')
    return {p.name:dict(bytes=p.stat().st_size,mtime_ns=p.stat().st_mtime_ns) for p in paths}

def observe(root,rows,caller,clock=None):
    started=time.monotonic();budget=180;phases={};proof={};counts=Counter();coverage=[]
    clock=clock or nowutc();folder=root/RELATIVE;reg=read(folder/'registration.json')
    if not reg:return 'not registered'
    with locked(folder):
        try:
            if reg['policy']!=POLICY or not frozen_matches(root,reg):raise ValueError('frozen_code_settings_or_environment_changed')
            if not utc(reg['registered_at'])<=clock<utc(reg['endpoint']):raise ValueError('outside_registered_period')
            native=fresh_native(root,clock); available,sources=saved_quotes(root,clock)
            if not available:raise ValueError('no_fresh_saved_schedule_or_quotes')
            identity=identity_context(root)
            history=[q for name in sources for q in csv.DictReader(io.StringIO((root/'data/pinnacle-history'/name).read_text(encoding='utf-8-sig')))]
            phases['preflight_seconds']=time.monotonic()-started
            pairs,proof=replay(root,rows,caller);phases['through_replay_seconds']=time.monotonic()-started
            proof['observer_sha256']=sha(root/'scripts/tennis_first_return_paper.py')
            amendment=folder/'implementation-repairs/dependency-review-20261111.json'
            if amendment.exists():proof['dependency_amendment_sha256']=sha(amendment)
            h,cfg,cal=settings(root);known=game_index(root,set(pairs));pending=[]
            phases['through_result_lookup_seconds']=time.monotonic()-started
            for key,(k,r,profiles,obs) in pairs.items():
                if time.monotonic()-started>budget:raise ValueError('capture_total_wall_budget')
                try:
                    if k.get('official_category') not in ('Challenger','ATP250','ATP500','Masters 1000','Grand Slam'):raise ValueError('unsupported_category')
                    if k.get('best_of') not in (3,5):raise ValueError('unknown_format')
                    if known[key]:raise ValueError('result_already_known')
                    path=folder/'captures'/(digest(key)+'.json')
                    if path.exists():counts['already_recorded']+=1;continue
                    q=quote_for(k,available,identity)
                    ka=arm(k,obs['keep']['profiles'],False,h,cfg,cal,q,obs['keep']);ra=arm(r,obs['remove']['profiles'],True,h,cfg,cal,q,obs['remove'])
                    for market in q['markets']:
                        if (market in ka['contracts']) != (market in ra['contracts']):
                            for name,value in [('keep',ka),('remove',ra)]:
                                if market not in value['contracts']:counts[name+'_excluded_'+market]+=1
                                value['contracts'].pop(market,None)
                                value.setdefault('excluded_contracts',{})[market]=value.get('excluded_contracts',{}).get(market,'paired_other_arm_exclusion')
                    if not any(x['detailed'] for x in ka['first']) and k!=r:raise ValueError('fallback_not_identical')
                    finished=nowutc()
                    if not clock<=finished<utc(q['scheduled_start'])<utc(reg['endpoint']):raise ValueError('start_outside_capture_period')
                    record=dict(version=VERSION,fixture_key=key,captured_at=finished.isoformat(),forecast_generated_at=clock.isoformat(),
                         registration_sha256=sha(folder/'registration.json'),tour_id=str(k['tour_id']),round_id=str(k['round_id']),
                         players=[str(k['player1_id']),str(k['player2_id'])],names=[k['player1'],k['player2']],tournament=k['tour_name'],
                         lane='Challenger' if k['official_category']=='Challenger' else 'ATP',surface=k['surface'],best_of=k['best_of'],
                         qualifying=int(k['round_id']) in (1,2,3),quote=q,arms={'keep':ka,'remove':ra},
                         components={'keep':k,'remove':r},profiles=profiles,source_metadata=native,price_hashes=sources,proof=proof,actual_stake=0)
                    pending.append((path,record));counts['captured']+=1
                    if k['best_of']==5 and 'handicap' in q['markets']:counts['bo5_handicap_unsupported']+=1
                except (ValueError,KeyError,TypeError,ZeroDivisionError) as exc:
                    reason=str(exc)[:100]
                    if reason=='no_verified_fresh_schedule':reason=unavailable_quote_reason(k,history,clock,identity)
                    counts[reason]+=1
                    coverage.append(dict(fixture_key=key,names=[k['player1'],k['player2']],tour_id=k['tour_id'],tournament=k['tour_name'],reason=reason))
            assigned=defaultdict(set)
            for path,record in pending:assigned[quote_identity(record['quote'])].add(record['fixture_key'])
            for path in (folder/'captures').glob('*.json'):
                record=read(path);assigned[quote_identity(record['quote'])].add(record['fixture_key'])
            kept=[]
            for path,record in pending:
                if len(assigned[quote_identity(record['quote'])])!=1:counts['ambiguous_quote_to_native_round']+=1
                else:kept.append((path,record))
            pending=kept;counts['captured']=len(pending)
            if fresh_native(root,nowutc())!=native:raise ValueError('native_inputs_changed_during_capture')
            if not frozen_matches(root,reg) or sha(root/'scripts/tennis_first_return_paper.py')!=proof['observer_sha256']:raise ValueError('frozen_state_changed_during_capture')
            if time.monotonic()-started>budget:raise ValueError('capture_total_wall_budget')
            for path,record in pending:immutable(path,record)
            health=dict(state='CAPTURED' if pending else 'NO_NEW_ELIGIBLE_FIXTURES',checked_at=nowutc().isoformat(),counts=dict(counts),proof=proof,captured=len(pending))
        except Exception as exc:
            health=dict(state='BLOCKED',checked_at=nowutc().isoformat(),reason=str(exc)[:160],captured=0,proof=proof,counts=dict(counts))
            if str(exc)=='frozen_code_settings_or_environment_changed':
                health['changed_dependency_files']=[k for k,v in fingerprints(root).items() if reg['frozen']['files'].get(k)!=v]
        health['coverage']=coverage
        health['phase_timings']=phases
        health['engine_fixtures']=len(rows)
        health['total_seconds']=time.monotonic()-started
        immutable(folder/'status-history'/(digest(health)+'.json'),health)
        atomic(folder/'capture-status.json',health)
    try:summarize(root)
    except Exception as exc:
        try:atomic(folder/'report-health.json',dict(state='FAILED',checked_at=nowutc().isoformat(),reason=str(exc)[:160]))
        except Exception:pass
    return health['state']

def settle(r,games,clock,reg_hash,*,root=None):
    start=utc(r['quote']['scheduled_start']);stamp=utc(r['captured_at'])
    if r['registration_sha256']!=reg_hash or not stamp or not start or not stamp<start or r['actual_stake']!=0:return {'status':'quarantined','reason':'capture_integrity'}
    from tennis_settlement_evidence import preserved, resolve
    root=Path(root) if root is not None else Path(__file__).resolve().parent.parent
    previous=preserved(root,RELATIVE,r)
    if previous is not None:return previous
    if start>clock:return {'status':'pending'}
    found=resolve(root,r,games,clock)
    if found['status']!='ready':return found
    g=found['game'];winner=str(g['winner_id']);loser=str(g['loser_id']);day=g['date'];score=g['result']
    if re.search(r'RET|W/O|WALK|DEF|ABD|ABN|BYE',score.upper()):return {'status':'void','score':score}
    clean=re.sub(r'\(\d+\)','',score.strip());sets=[]
    if not re.fullmatch(r'\d+-\d+(?:\s+\d+-\d+)+',clean):return {'status':'pending','reason':'incomplete_score'}
    wins=losses=0;target=r['best_of']//2+1
    for piece in clean.split():
        a,b=map(int,piece.split('-'))
        if wins==target or losses==target or (max(a,b),min(a,b)) not in {(6,0),(6,1),(6,2),(6,3),(6,4),(7,5),(7,6)}:return {'status':'quarantined','reason':'unsupported_score'}
        wins+=a>b;losses+=b>a;sets.append((a,b))
    if wins!=target or losses>=target:return {'status':'pending','reason':'incomplete_score'}
    y=int(winner==r['players'][0]);margin=sum(a-b for a,b in sets)*(1 if y else -1)
    return dict(status='settled',score=score,day=day,y=y,margin=margin,**found.get('provenance',{}))

def score_samples(samples):
    return dict(n=len(samples),log_loss=sum(-math.log(max(1e-12,p if y else 1-p)) for p,y in samples)/len(samples) if samples else None,
                brier=sum((p-y)**2 for p,y in samples)/len(samples) if samples else None,
                mean_probability=sum(p for p,y in samples)/len(samples) if samples else None,observed_rate=sum(y for p,y in samples)/len(samples) if samples else None)

def add_first_point_results(root, records, outcomes):
    wanted={r['fixture_key']:r for r in records if outcomes[r['fixture_key']]['status']=='settled'}
    if not wanted:return
    path=root/'data/oncourt/stat_atp.csv'
    if not path.exists():return
    found=defaultdict(list)
    with path.open(encoding='utf-8-sig',newline='') as f:
        for g in csv.DictReader(f):
            key='|'.join([g['tour_id'],g['round_id']]+sorted([g['winner_id'],g['loser_id']]))
            if key not in wanted:continue
            try:
                if any(int(g[x+'_w1sof'])!=int(g[x+'_fs']) for x in ('w','l')):continue
                pairs=[(int(g[x+'_w1s']),int(g[x+'_fs'])) for x in ('w','l')]
                if any(n<=0 or not 0<=w<=n for w,n in pairs):continue
                if g['winner_id']!=wanted[key]['players'][0]:pairs.reverse()
                found[key].append(pairs)
            except (KeyError,ValueError,TypeError):continue
    for key,values in found.items():
        unique={tuple(v) for v in values}
        if len(unique)==1:outcomes[key]['first_points']=[dict(wins=w,points=n) for w,n in next(iter(unique))]
        else:outcomes[key]['first_points_status']='conflicting_counts'

def endpoint_inference(folder,records,outcomes,reg,clock):
    path=folder/'endpoint-inference.json'
    if path.exists():return read(path)
    if clock<utc(reg['endpoint'])+timedelta(days=7):return {'state':'NOT_DUE','interim_tests':False}
    chosen=[r for r in records if r['lane']=='ATP' and r['arms']['keep']['primary_detailed'] and outcomes[r['fixture_key']]['status']=='settled']
    editions={r['tour_id'] for r in chosen};result=dict(state='INCONCLUSIVE_SAMPLE',n=len(chosen),editions=len(editions),assessed_at=clock.isoformat())
    if len(chosen)>=2000 and len(editions)>=40:
        import random
        def delta(r,metric):
            o=outcomes[r['fixture_key']]
            if metric=='match':
                return math.log(max(1e-12,r['arms']['remove']['p'] if o['y'] else 1-r['arms']['remove']['p']))-math.log(max(1e-12,r['arms']['keep']['p'] if o['y'] else 1-r['arms']['keep']['p']))
            margin=str(o['margin'])
            return math.log(max(1e-12,r['arms']['remove']['raw_margin_pmf'].get(margin,0)))-math.log(max(1e-12,r['arms']['keep']['raw_margin_pmf'].get(margin,0)))
        def paired(rs,metric):
            groups=defaultdict(list)
            for r in rs:groups[r['tour_id']].append(delta(r,metric))
            g=[(sum(v),len(v)) for v in groups.values()];rng=random.Random(20261102);draws=[]
            if not g:return {'mean':None,'ci95':None,'n':0}
            for _ in range(2000):
                sample=[rng.choice(g) for _ in g];draws.append(sum(x for x,n in sample)/sum(n for x,n in sample))
            draws.sort();return {'mean':sum(x for x,n in g)/sum(n for x,n in g),'ci95':[draws[49],draws[1949]],'n':sum(n for x,n in g)}
        result.update(state='ASSESSED',match_keep_minus_remove=paired(chosen,'match'),margin_keep_minus_remove=paired([r for r in chosen if r['best_of']==3],'margin'))
        m=result['match_keep_minus_remove'];d=result['margin_keep_minus_remove']
        result['research_preferred']='remove' if m['ci95'][0]>0 and d['mean'] is not None and d['mean']>=0 else 'no_change_established'
    result['automatic_promotion']=False
    immutable(path,result);return result

def summarize(root,clock=None):
    if not (root/RELATIVE/'registration.json').exists():return {}
    with locked(root/RELATIVE):return _summarize_unlocked(root,clock)

def _summarize_unlocked(root,clock=None):
    from tennis_settlement_evidence import require_valid
    require_valid(root)
    clock=clock or nowutc();folder=root/RELATIVE;reg=read(folder/'registration.json')
    if not reg:return {}
    records=[read(p) for p in sorted((folder/'captures').glob('*.json'))];games=game_index(root,{r['fixture_key'] for r in records}) if records else {}
    outcomes={r['fixture_key']:settle(r,games.get(r['fixture_key'],[]),clock,sha(folder/'registration.json'),root=root) for r in records}
    add_first_point_results(root,records,outcomes)
    previous=read(folder/'outcomes.json')
    from tennis_settlement_evidence import validate_terminal_update
    validate_terminal_update(folder,previous or {},outcomes)
    if previous and previous!=outcomes:
        p=folder/'outcome-history'/(digest(previous)+'.json')
        if not p.exists():immutable(p,previous)
    from tennis_settlement_evidence import health, archive_previous
    archive_previous(folder)
    atomic(folder/'outcomes.json',outcomes)
    report=dict(version=VERSION,registered_at=reg['registered_at'],endpoint=reg['endpoint'],updated_at=clock.isoformat(),
                capture=read(folder/'capture-status.json'),fixtures=len(records),statuses=dict(Counter(o['status'] for o in outcomes.values())),
                actual_stake=0,historical_replay_included=False,arms={},records=[],inference='not performed; fixed endpoint, no interim significance tests')
    for r in records:
        report['records'].append({k:r[k] for k in ('fixture_key','names','tournament','lane','surface','best_of','qualifying','captured_at','quote','arms')}|{'outcome':outcomes[r['fixture_key']]})
    report['settlement_reconciliation']=health(root)
    report['primary_detailed_fixtures']=sum(r['arms']['keep']['primary_detailed'] for r in records)
    report['descriptive_at']=reg['descriptive_at']
    report['endpoint_inference']=endpoint_inference(folder,records,outcomes,reg,clock)
    descriptive=folder/'descriptive-eight-weeks.json'; endpoint=folder/'endpoint-report.json'
    due_endpoint=clock>=utc(reg['endpoint'])+timedelta(days=7)
    due_descriptive=utc(reg['descriptive_at'])<=clock<utc(reg['endpoint']) and not descriptive.exists()
    if not due_descriptive and (not due_endpoint or endpoint.exists()):
        report['evaluation_state']='ENDPOINT_FROZEN' if endpoint.exists() else 'COLLECTING_NO_INTERIM_COMPARISON'
        report['saved_descriptive']=str(descriptive.relative_to(root)) if descriptive.exists() else None
        report['saved_endpoint']=str(endpoint.relative_to(root)) if endpoint.exists() else None
        atomic(folder/'report.json',report);return report
    for name in ('keep','remove'):
        result={}
        for lane in ('ATP','Challenger'):
            lane_rows=[r for r in records if r['lane']==lane];done=[r for r in lane_rows if outcomes[r['fixture_key']]['status']=='settled']
            def quality(rs):return score_samples([(r['arms'][name]['p'],outcomes[r['fixture_key']]['y']) for r in rs])
            primary=[r for r in done if r['arms']['keep']['primary_detailed']]
            point_rows=[(r['arms'][name]['first'][i]['p'],x['wins'],x['points']) for r in primary for i,x in enumerate(outcomes[r['fixture_key']].get('first_points',[]))]
            total_points=sum(n for p,w,n in point_rows)
            margins=[-math.log(max(1e-12,r['arms'][name]['raw_margin_pmf'].get(str(outcomes[r['fixture_key']]['margin']),0))) for r in primary if 'raw_margin_pmf' in r['arms'][name]]
            value=dict(all=quality(done),primary=quality(primary),raw_margin_log_score=sum(margins)/len(margins) if margins else None,margin_n=len(margins),
                       surfaces={s:quality([r for r in primary if r['surface']==s]) for s in sorted({r['surface'] for r in primary})},
                       formats={str(b):quality([r for r in primary if r['best_of']==b]) for b in (3,5)},
                       draw={d:quality([r for r in primary if r['qualifying']==q]) for d,q in [('qualifying',True),('main',False)]},markets={})
            value['first_points']=dict(covered_sides=len(point_rows),points=total_points,
                observed_minus_predicted=sum(w-p*n for p,w,n in point_rows)/total_points if total_points else None,
                log_loss=sum(-w*math.log(p)-(n-w)*math.log(1-p) for p,w,n in point_rows)/total_points if total_points else None)
            for market in ('ml','handicap'):
                bets=[];covers=[]
                for r in lane_rows:
                    c=r['arms'][name]['contracts'].get(market)
                    if not c:continue
                    o=outcomes[r['fixture_key']];sel=c['selection'];result_y=None
                    if o['status']=='settled':
                        delta=2*o['y']-1 if market=='ml' else o['margin']+r['quote']['markets'][market]['line']
                        result_y=1 if delta>1e-9 else -1 if delta < -1e-9 else 0
                        if result_y:covers.append((c['probabilities'][0]/(1-c['probabilities'][1]),int(result_y==1)))
                    if not sel['selected']:continue
                    profit=None if result_y is None else 0 if result_y==0 else sel['odds']-1 if result_y==(1 if sel['side']==1 else -1) else -1
                    bets.append(dict(status=o['status'],profit=profit,overdue=o['status']=='pending' and clock-utc(r['quote']['scheduled_start'])>timedelta(hours=48)))
                completed=[b for b in bets if b['status']=='settled'];pnl=math.fsum(b['profit'] for b in completed);counts=Counter(b['status'] for b in bets)
                value['markets'][market]=dict(selections=len(bets),settled=len(completed),wins=sum(b['profit']>0 for b in completed),losses=sum(b['profit']<0 for b in completed),
                    pushes=sum(b['profit']==0 for b in completed),stake=len(completed),profit=pnl,roi_pct=100*pnl/len(completed) if completed else None,
                    pending=counts['pending'],void=counts['void'],quarantined=counts['quarantined'],overdue=sum(b['overdue'] for b in bets),calibration=score_samples(covers))
            result[lane]=value
        report['arms'][name]=result
    report['selection_overlap']={}
    for market in ('ml','handicap'):
        decisions=[(r['arms']['keep']['contracts'][market]['selection'],r['arms']['remove']['contracts'][market]['selection']) for r in records if market in r['arms']['keep']['contracts'] and market in r['arms']['remove']['contracts']]
        report['selection_overlap'][market]=dict(both=sum(k['selected'] and v['selected'] for k,v in decisions),keep_only=sum(k['selected'] and not v['selected'] for k,v in decisions),remove_only=sum(v['selected'] and not k['selected'] for k,v in decisions),opposing_selected_sides=sum(k['selected'] and v['selected'] and k['side']!=v['side'] for k,v in decisions))
    report['evaluation_state']='ENDPOINT' if due_endpoint else 'FROZEN_EIGHT_WEEK_DESCRIPTIVE_NO_INFERENCE'
    immutable(endpoint if due_endpoint else descriptive,report)
    atomic(folder/'report.json',report)
    return report

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--register',action='store_true');a=ap.parse_args()
    if a.register:
        from tennis_match_shape import handicap_module
        handicap_module(a.root).load_env()
        register(a.root)
    print(json.dumps({k:v for k,v in summarize(a.root).items() if k not in ('records','arms')}))
