"""Bounded local-only all-candidate component snapshots, without live routing changes.

No network or database access. Snapshots are immutable and retained for research.
Capture time is NOT proof of pre-match timing; join verified schedules/prices later.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import gzip
import sys

MAX_DAILY_FILES = 8
MAX_SNAPSHOT_BYTES = 500_000

def capture_components(root: Path, rows: list[dict], captured_at: datetime | None = None) -> str:
    if not rows: return 'empty'
    chain_rows = rows
    now = captured_at or datetime.now(timezone.utc)
    if now.tzinfo is None: raise ValueError('capture timestamp must be timezone aware')
    now = now.astimezone(timezone.utc)
    # Paper-only observer; no live forecasting or delivery changes.
    try:
        from tennis_indoor_paper import observe
        observe(root, rows, now=now, forecast_generated_at=now.isoformat())
    except Exception as exc:
        print("Indoor Scout observer unavailable:", type(exc).__name__)
    # Frozen Keep/Remove observer; local paper evidence only, never live writes.
    try:
        import sys
        from tennis_first_return_paper import observe as observe_first_return
        state = observe_first_return(root, rows, sys._getframe(1), clock=now)
        if state != 'not registered': print("First-return paper observer:", state)
    except Exception as exc:
        print("First-return paper observer unavailable:", type(exc).__name__)
    # Separately registered scope; never changes live routing or alerts.
    try:
        from tennis_indoor_expansion import observe as observe_indoor_expansion
        observe_indoor_expansion(root, rows, now=now, forecast_generated_at=now.isoformat())
    except Exception as exc:
        print('Indoor expansion observer unavailable:', type(exc).__name__)
    rows = [{k:v for k,v in r.items() if k != 'adjustment_chain'} for r in rows]
    # Only caller-supplied forecast fields are serialized; never environment/secrets.
    body = json.dumps(rows, sort_keys=True, separators=(',', ':'), allow_nan=False)
    digest = hashlib.sha256(body.encode()).hexdigest()
    trace = None
    trace_status = 'unavailable_caller'
    try:
        from tennis_elo_input_trace import build_trace
        trace = build_trace(root, rows, sys._getframe(1), now)
        if trace is not None and all(r.get('adjustment_chain') for r in chain_rows):
            from tennis_elo_input_trace import primitive
            value = json.loads(trace)
            class_bytes = (Path(root)/'scripts/class_gap.py').read_bytes()
            value['source_modules'] = {'class_gap': {'sha256':hashlib.sha256(class_bytes).hexdigest(), 'source':class_bytes.decode('utf-8')}}
            value['source_modules']['live_model_v2'] = {'sha256':hashlib.sha256((Path(root)/'scripts/live_model_v2.py').read_bytes()).hexdigest()}
            value['adjustment_chain_schema'] = 1
            value['adjustment_chains'] = [dict(tour_id=r['tour_id'],player1_id=r['player1_id'],player2_id=r['player2_id'],round_id=r.get('round_id'),draw=r.get('draw'),stages=primitive(r['adjustment_chain'])) for r in chain_rows]
            value['chain_scope'] = 'Executed hybrid/overlay/calibration/guard stages; opaque component outputs retained, not a full reconstruction of underlying histories. Requires verified schedule/price/outcome joins.'
            value['not_captured'] = ['atomic source snapshot','underlying histories inside opaque fatigue/current-tournament components','verified pre-match prices and completed outcomes']
            augmented = json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
            if len(augmented) > 4_000_000: raise ValueError('adjustment_trace_size_limit')
            trace = augmented
        if trace is not None: trace_status = 'loaded_inputs_retained'
    except Exception as exc:
        # Diagnostic failure must never prevent the existing forecast evidence.
        trace_status = 'unavailable:' + type(exc).__name__
        print('Elo input trace unavailable:', type(exc).__name__)
    trace_hash = hashlib.sha256(trace).hexdigest() if trace is not None else None
    folder = root / 'data/tennis-ml-research/components' / now.strftime('%Y-%m-%d')
    target = folder / (f'{digest}-{trace_hash[:16]}.json' if trace_hash else f'{digest}.json')
    if target.exists():
        _verify_saved_weights(target)
        return 'unchanged'
    if folder.exists() and len(list(folder.glob('*.json'))) >= MAX_DAILY_FILES: return 'daily_limit'
    model_file = root / 'scripts/oncourt-compute-fair-odds.py'
    model_bytes = model_file.read_bytes()
    model_hash = hashlib.sha256(model_bytes).hexdigest()
    content = json.dumps({'schema_version':2 if trace_hash else 1,'captured_at':now.isoformat(),
        'model_file_sha256':model_hash,'payload_sha256':digest,'rows':rows,
        'input_trace_status':trace_status, 'input_trace_sha256':trace_hash,
        'input_trace_file':f'inputs/{trace_hash}.json.gz' if trace_hash else None,
        'model_source_file':f'inputs/{model_hash}.py' if trace_hash else None,
        'timing_status':'capture_only_requires_verified_pre_match_price_join',
        'scope':'all computed eligible fixtures, including non-signals; no staking'},separators=(',', ':'),allow_nan=False)
    if len(content.encode()) > MAX_SNAPSHOT_BYTES: return 'size_limit'
    folder.mkdir(parents=True,exist_ok=True)
    if trace is not None:
        inputs = folder / 'inputs'
        try:
            inputs.mkdir(exist_ok=True)
            for path, blob in ((inputs/f'{trace_hash}.json.gz', gzip.compress(trace,mtime=0)),
                               (inputs/f'{model_hash}.py', model_bytes)):
                try:
                    with path.open('xb') as handle: handle.write(blob)
                except FileExistsError:
                    if path.read_bytes() != blob: raise ValueError('immutable input trace conflict')
        except Exception as exc:
            # Never claim that a missing sidecar was saved successfully.
            value=json.loads(content)
            value.update(input_trace_status='write_failed:'+type(exc).__name__,
                         input_trace_sha256=None,input_trace_file=None,model_source_file=None)
            content=json.dumps(value,separators=(',', ':'),allow_nan=False)
            target=folder/f'{digest}.json'
            print('Elo input trace write failed:', type(exc).__name__)
    try:
        with target.open('x',encoding='utf-8') as f: f.write(content)
    except FileExistsError: return 'unchanged'
    _verify_saved_weights(target)
    return f'saved:{len(rows)}'


def _verify_saved_weights(target):
    try:
        from tennis_elo_weights_replay import record_validation
        result = record_validation(target)
        print('Saved-input weights replay:', result['status'], 'fixtures=', result.get('fixtures', 0))
        from tennis_adjustment_replay import record_validation as record_chain
        chain = record_chain(target)
        print('Saved adjustment-chain replay:', chain['status'], 'fixtures=', chain.get('fixtures',0))
        if chain['status'] not in ('PASS','NOT_AVAILABLE'):
            print('WARNING: saved adjustment-chain replay requires review')
        if result['status'] != 'PASS':
            print('WARNING: saved-input replay requires review:', result.get('reason', 'weights mismatch'))
    except Exception as exc:
        # A diagnostic failure cannot stop ordinary forecasting/publication.
        print('WARNING: saved-input replay unavailable:', type(exc).__name__)
