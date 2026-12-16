"""Offline replay of hybrid weights from immutable saved inputs and saved source.

No imports of the live engine, credentials, network, fitting, or forecast writes.
This verifies weights, Elo and rank; it does not replay later probability overlays.
"""
import ast
import builtins
from datetime import date
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import textwrap

FIELDS = ('p_serve_return_unrounded', 'recent_rematch_winner_id', 'recent_rematch_days')
WEIGHTS = ('serve_return', 'elo', 'rank')
SEGMENTS = (
    ('            e1_s = elo_lookup', '            # Determine confidence'),
    ('            mc1_12 =', '            if min_matches_12 >= 25:'),
    ('            def _recent_reliability', '            h2h_row = _get_h2h_row'),
    ('            # Blend in logit space', '            p2_win = 1.0 - p1_win'),
)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def program(source, day):
    """Extract the exact pure model slices, with date frozen to the saved input day."""
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    functions['_is_form_crisis'] = next(n for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == '_is_form_crisis')
    constants = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign)
        for t in n.targets if isinstance(t, ast.Name) and t.id.isupper()}
    blocks = []
    for start, end in SEGMENTS:
        if source.count(start) != 1:
            raise ValueError('replay_source_marker_changed')
        pos = source.index(start)
        blocks.append(ast.parse(textwrap.dedent(source[pos:source.index(end, pos)])))
    needed = {'_tour_class_score'}
    for block in blocks:
        needed.update(n.id for n in ast.walk(block) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
    selected = {}
    values = {}
    examined = set()
    while needed - examined:
        name = sorted(needed - examined)[0]
        examined.add(name)
        if name in functions:
            selected[name] = functions[name]
            needed.update(n.id for n in ast.walk(functions[name]) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
        elif name in constants:
            # Only literal configuration is allowed. Dynamic environment reads fail.
            values[name] = ast.literal_eval(constants[name])
    for node in [*selected.values(), *blocks]:
        if any(isinstance(n, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)) for n in ast.walk(node)):
            raise ValueError('replay_not_pure')
        for call in (n for n in ast.walk(node) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Name) and call.func.id in {'open','exec','eval','compile','__import__','getattr','setattr','globals','locals','input'}:
                raise ValueError('replay_forbidden_call')
    class InputDate(date):
        @classmethod
        def today(cls):
            return cls.fromisoformat(day)
    safe_builtins = {k: getattr(builtins, k) for k in (
        'int','float','str','bool','min','max','abs','round','len','isinstance',
        'ValueError','TypeError','IndexError','ZeroDivisionError','set','dict','list','tuple','sum','any','all')}
    ns = {'__builtins__': safe_builtins, 'math': math, 're': re, 'date': InputDate, **values}
    return ns, compile(ast.Module(body=list(selected.values()), type_ignores=[]), '<saved-weight-functions>', 'exec'), [compile(b, '<saved-weight-block>', 'exec') for b in blocks]


def validate(snapshot_path):
    """Read back persisted bytes; no caller locals or execution supplement allowed."""
    path = Path(snapshot_path)
    packet = json.loads(path.read_bytes())
    rows = packet['rows']
    if not rows or len(rows) > 2000:
        raise ValueError('empty_or_unbounded_replay')
    payload = json.dumps(rows, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if digest(payload) != packet['payload_sha256']:
        raise ValueError('component_checksum_mismatch')
    def sidecar(rel):
        p = (path.parent / rel).resolve()
        if p.parent != (path.parent / 'inputs').resolve():
            raise ValueError('invalid_sidecar_path')
        return p
    raw = gzip.decompress(sidecar(packet['input_trace_file']).read_bytes())
    source = sidecar(packet['model_source_file']).read_bytes()
    if len(raw) > 4_000_000 or len(source) > 1_000_000:
        raise ValueError('replay_size_limit')
    if digest(raw) != packet['input_trace_sha256'] or digest(source) != packet['model_file_sha256']:
        raise ValueError('saved_input_checksum_mismatch')
    trace = json.loads(raw)
    if trace['model_sha256'] != digest(source) or trace.get('crossed_calendar_day'):
        raise ValueError('ambiguous_source_or_calendar_day')
    ns, definitions, blocks = program(source.decode('utf-8-sig'), trace['input_day'])
    maps = trace['loaded_inputs']
    for name, value in maps.items():
        if isinstance(value, dict):
            ns[name] = {int(k): v for k, v in value.items()}
    ns['elo_lookup'] = {(r['player_id'], r['surface']): r['value'] for r in trace['elo_lookup'] if r['present']}
    ns['stats'] = {(r['player_id'], r['surface']): {'match_count': r['match_count']}
        for r in maps['stats_match_counts'] if r['present']}
    seen = set()
    errors = []
    results = []
    for row in rows:
        identity = tuple(row[k] for k in ('tour_id','round_id','player1_id','player2_id','surface'))
        fixture = (identity[0], identity[1], *sorted(identity[2:4]), identity[4])
        if fixture in seen:
            raise ValueError('duplicate_replay_fixture')
        seen.add(fixture)
        if any(k not in row for k in FIELDS):
            raise ValueError('missing_full_precision_replay_fields')
        p1, p2, tid, surface = int(row['player1_id']), int(row['player2_id']), int(row['tour_id']), row['surface']
        p_sr, winner, days = (row[k] for k in FIELDS)
        if not isinstance(p_sr, (int,float)) or not math.isfinite(p_sr) or not 0 < p_sr < 1:
            raise ValueError('invalid_serve_return_probability')
        if (winner is None) != (days is None) or (winner is not None and (winner not in (p1,p2) or not isinstance(days,int) or days <= 0)):
            raise ValueError('invalid_recent_rematch_identity')
        if row.get('model_policy') != 'category_corrected':
            raise ValueError('unsupported_replay_policy')
        env = dict(ns)
        exec(definitions, env)
        env.update(p1=p1, p2=p2, surface=surface, series_bucket=row['series'],
            is_challenger=row['official_category']=='Challenger',
            current_class_score=env['_tour_class_score'](ns['tour_rank_by_id'].get(tid),ns['tour_name_by_id'][tid]),
            s1=ns['stats'].get((p1,surface)),s2=ns['stats'].get((p2,surface)),
            has_s1=(p1,surface) in ns['stats'],has_s2=(p2,surface) in ns['stats'])
        for block in blocks[:3]:
            exec(block, env)
        env.update(mc1_eff=env['mc1_12']*env['class_sample_mult_1'],mc2_eff=env['mc2_12']*env['class_sample_mult_2'],
            p_serve_return=p_sr,recent_rematch_winner_id=winner,recent_rematch_days=days)
        exec(blocks[3], env)
        weights = dict(zip(WEIGHTS, (env['sr_weight'],env['elo_weight'],env['rank_weight'])))
        same = weights == row['component_weights']
        same_components = round(env['p_elo'],4)==row['p_elo'] and (round(env['p_rank'],6) if env['p_rank'] is not None else None)==row['p_rank']
        if not same or not same_components:
            errors.append({'fixture':identity, 'weights_exact':same, 'components_at_saved_precision':same_components})
        results.append({'fixture':identity,'weights':weights,'p_elo':env['p_elo'],'p_rank':env['p_rank'],
            'blend_before_overlays':env['p1_win'],'recent_rematch_damp':env['recent_rematch_rank_elo_release'],
            'weights_exact':same,'components_at_saved_precision':same_components})
    return dict(schema_version=1,status='PASS' if not errors else 'FAIL',fixtures=len(rows),
        exact_weights=sum(r['weights_exact'] for r in results), errors=errors, results=results,
        snapshot_sha256=digest(path.read_bytes()),payload_sha256=digest(payload),input_trace_sha256=digest(raw),
        model_sha256=digest(source),validator_sha256=digest(Path(__file__).read_bytes()),
        source='serialized_saved_inputs_only',no_execution_supplement=True,
        scope='full hybrid weights and Elo/rank; later probability overlays excluded',
        prospective_capture_claim=False)


def record_validation(snapshot_path):
    """Keep ordinary evidence on diagnostic failure, but never report success."""
    path = Path(snapshot_path)
    try:
        receipt = validate(path)
    except Exception as exc:
        receipt = dict(schema_version=1,status='FAIL',reason=type(exc).__name__+':'+str(exc)[:160],
            snapshot_sha256=digest(path.read_bytes()),validator_sha256=digest(Path(__file__).read_bytes()))
    folder = path.parent/'replays'
    folder.mkdir(exist_ok=True)
    body = json.dumps(receipt,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    target = folder/(path.stem+'-'+digest(body)[:16]+'.json')
    try:
        with target.open('xb') as handle:
            handle.write(body)
    except FileExistsError:
        if target.read_bytes()!=body:
            raise ValueError('immutable_replay_receipt_conflict')
    return receipt
