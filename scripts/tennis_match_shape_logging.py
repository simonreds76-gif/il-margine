"""Exact reviewed logging compatibility; no automatic acceptance of source drift.

The dated amendment retains both original registrations. It accepts only the
complete reviewed implementation and its unchanged-pricing proof. Missing or
changed evidence returns actual hashes, leaving the ordinary guards closed.
"""
import hashlib
import json
from pathlib import Path

RELATIVE = Path('data/tennis-ml-research/match-shape-v1/operational')
AMENDMENT = 'logging-compatibility-20261112.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def approved_hashes(root, current, mode='raw'):
    root = Path(root)
    from tennis_match_shape_chain import reviewed_compatibility
    current, reviewed_before = reviewed_compatibility(root, current, mode)
    try:
        path = root / RELATIVE / AMENDMENT
        if path.stat().st_size > 100_000:
            return current
        value = json.loads(path.read_bytes())
        if value.get('kind') != 'match_shape_three_field_logging' or value.get('schema_version') != 1:
            return current
        scope = value['scopes'][mode]
        if scope['after'] != current or set(scope['before']) != set(current):
            return current
        allowed = {'scripts/oncourt-compute-fair-odds.py', 'scripts/tennis_match_shape.py'}
        if mode == 'text':
            allowed.add('scripts/tennis_match_shape_j1.py')
        if {k for k in current if current[k] != scope['before'][k]} != allowed:
            return current
        for rel, wanted in value['implementation_sha256'].items():
            if rel not in {
                'scripts/tennis_match_shape_logging.py',
                'scripts/tennis_match_shape_integrity.py',
                'scripts/tennis_match_shape.py',
                'scripts/tennis_match_shape_j1.py',
            } or reviewed_before.get(rel, sha(root / rel)) != wanted:
                return current
        if len(value['implementation_sha256']) != 4:
            return current
        for rel, wanted in value['registrations_sha256'].items():
            if rel not in {
                'data/tennis-ml-research/match-shape-v1/registration.json',
                'data/tennis-ml-research/match-shape-v1/j1-exploratory-v1/registration.json',
            } or sha(root / rel) != wanted:
                return current
        if len(value['registrations_sha256']) != 2:
            return current
        proof_path = root / RELATIVE / 'logging-proof-20261112.json'
        if sha(proof_path) != value['proof_sha256']:
            return current
        proof = json.loads(proof_path.read_bytes())
        if not all(proof.get(k) is True for k in (
            'pricing_functions_exact', 'selection_functions_exact',
            'settlement_functions_exact', 'registrations_unchanged',
            'existing_capture_bytes_unchanged', 'fresh_weights_replay_pass',
        )) or proof.get('replayed_fixtures', 0) <= 0:
            return current
        if proof.get('implementation_sha256') != value['implementation_sha256']:
            return current
        from tennis_logging_compatibility import receipt
        logging = root / 'data/tennis-ml-research/weights-logging-v1/compatibility.json'
        if sha(logging) != value['logging_receipt_sha256'] or receipt(root) is None:
            return current
        return scope['before']
    except (OSError, ValueError, KeyError, TypeError):
        return current
