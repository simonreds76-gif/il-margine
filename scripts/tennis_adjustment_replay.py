"""Offline class-stage ablation from immutable actual execution traces.

No network, live engine import, fitting, outcome joins or live forecast mutation.
Calibration/ROI require a separately validated pre-match price and result join.
"""
import ast, builtins, gzip, hashlib, json, math, textwrap, __future__
from pathlib import Path

def digest(b):return hashlib.sha256(b).hexdigest()

def program(source,class_source):
    marker='            # Class gap: push heavy mismatches toward Elo expectation (before normalisation)\n'
    if source.count(marker)!=1:raise ValueError('changed_class_stage_marker')
    suffix=source.split(marker,1)[1].split('            odds1 = ',1)[0]
    tree=ast.parse(textwrap.dedent(suffix))
    class Strip(ast.NodeTransformer):
        def visit_Expr(self,n):
            if isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Attribute) and isinstance(n.value.func.value,ast.Name) and n.value.func.value.id=='_adjustment_chain':return None
            return self.generic_visit(n)
    tree=Strip().visit(tree)
    modules=[ast.parse(source),ast.parse(class_source)]
    functions={n.name:n for t in modules for n in t.body if isinstance(n,ast.FunctionDef)}
    constants={t.id:n.value for mod in modules for n in mod.body if isinstance(n,ast.Assign) for t in n.targets if isinstance(t,ast.Name) and t.id.isupper()}
    needed={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
    done=set();selected={};values={}
    while needed-done:
        k=sorted(needed-done)[0];done.add(k)
        if k in functions:
            selected[k]=functions[k]
            needed.update(n.id for n in ast.walk(functions[k]) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load))
        elif k in constants:values[k]=ast.literal_eval(constants[k])
    for n in [tree,*selected.values()]:
        if any(isinstance(x,(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal)) for x in ast.walk(n)):raise ValueError('impure_saved_code')
        for x in ast.walk(n):
            if isinstance(x,ast.Attribute) and x.attr.startswith('__'):raise ValueError('forbidden_attribute')
            if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id in {'open','exec','eval','compile','__import__','getattr','setattr','globals','locals','input'}:raise ValueError('forbidden_call')
    ns={'__builtins__':{k:getattr(builtins,k) for k in ('int','float','str','bool','min','max','abs','round','len','isinstance','ValueError','TypeError','set','dict','list','tuple','sum','any','all')},'math':math,**values}
    definitions=compile(ast.Module(body=list(selected.values()),type_ignores=[]),'<saved-adjustment-functions>','exec',flags=__future__.annotations.compiler_flag)
    return ns,definitions,compile(tree,'<saved-adjustment-chain>','exec')

def evaluate(source,class_source,chains):
    ns,definitions,block=program(source,class_source);results=[]
    for row in chains:
        stages=row['stages'];by={s['stage']:s for s in stages}
        if len(by)!=len(stages) or len(stages)!=25:raise ValueError('missing_or_duplicate_stages')
        ctx=by['pre_class']['inputs']; variants={}
        for variant in ('issued','tie_repaired','no_class_gap'):
            env=dict(ns,**ctx,surface_points_guarded_matches=0,injury_adjusted_matches=0)
            exec(definitions,env)
            original=env['apply_class_gap']
            if variant=='tie_repaired':env['apply_class_gap']=lambda p,*a,**k: p if p==.5 else original(p,*a,**k)
            if variant=='no_class_gap':env['apply_class_gap']=lambda p,*a,**k:p
            exec(block,env);variants[variant]=env['p1_win']
        if abs(variants['issued']-by['final']['p'])>1e-12:raise ValueError('final_replay_mismatch')
        results.append({k:row.get(k) for k in ('tour_id','player1_id','player2_id','round_id','draw')}|dict(
            series=ctx['series_bucket'],surface=ctx['surface'],is_challenger=ctx['is_challenger'],
            class_stage_changed=by['class_gap']['p']!=by['pre_class']['p'],exact_tie=ctx['p1_win']==.5,
            pre_class=ctx['p1_win'],post_class=by['class_gap']['p'],**variants))
    return results

def validate(path):
    path=Path(path);packet=json.loads(path.read_bytes())
    if digest(json.dumps(packet['rows'],sort_keys=True,separators=(',',':'),allow_nan=False).encode())!=packet['payload_sha256']:raise ValueError('rows_checksum')
    def sidecar(rel):
        p=(path.parent/rel).resolve()
        if p.parent!=(path.parent/'inputs').resolve():raise ValueError('sidecar_path')
        return p.read_bytes()
    raw=gzip.decompress(sidecar(packet['input_trace_file']));src=sidecar(packet['model_source_file'])
    if len(raw)>4_000_000 or len(src)>1_000_000:raise ValueError('size_limit')
    if digest(raw)!=packet['input_trace_sha256'] or digest(src)!=packet['model_file_sha256']:raise ValueError('trace_checksum')
    trace=json.loads(raw)
    if trace.get('adjustment_chain_schema')!=1:return dict(status='NOT_AVAILABLE',reason='older_snapshot_without_chain')
    mod=trace['source_modules']['class_gap'];cg=mod['source'].encode()
    if digest(cg)!=mod['sha256']:raise ValueError('class_source_checksum')
    if trace.get('crossed_calendar_day') or trace['model_sha256']!=digest(src):raise ValueError('source_or_day_mismatch')
    chains=trace['adjustment_chains'];rows=packet['rows']
    identity=lambda r:tuple(r.get(k) for k in ('tour_id','player1_id','player2_id','round_id','draw'))
    if len(chains)!=len(rows) or len({identity(r) for r in rows})!=len(rows) or [identity(r) for r in rows]!=[identity(r) for r in chains]:raise ValueError('fixture_set_mismatch')
    result=evaluate(src.decode('utf-8-sig'),cg.decode(),chains)
    for row,r in zip(rows,result):
        if round(r['issued'],4)!=row['p1_win_prob']:raise ValueError('issued_probability_mismatch')
    return dict(status='PASS',fixtures=len(rows),exact_final_replays=len(result),results=result,
        scope='diagnostic research values only; no verified price/outcome join; not an enrolled tracker',
        source_sha256=digest(src),trace_sha256=digest(raw),validator_sha256=digest(Path(__file__).read_bytes()))

def record_validation(path):
    path=Path(path);r=validate(path)
    if r['status']!='PASS':return r
    body=json.dumps(r,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    folder=path.parent/'adjustment-replays';folder.mkdir(exist_ok=True)
    target=folder/(path.stem+'-'+digest(body)[:16]+'.json')
    try:
        with target.open('xb') as f:f.write(body)
    except FileExistsError:
        if target.read_bytes()!=body:raise ValueError('immutable_replay_conflict')
    return r
