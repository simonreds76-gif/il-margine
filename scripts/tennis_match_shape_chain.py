"""One exact engine step for the Match Shape and J1 guards. Dated 13 Nov 2026.

The 12 Nov adjustment-chain logging changed the pricing script once more after
both Match Shape amendments were recorded. Those amendments still expect the
script as it stood between the two logging changes. This module takes the
script's hash back exactly one step, through the adjustment-chain receipt that
the shared helper already verifies, and then applies the 12 Nov input-recovery
checks as they were.

Nothing here accepts a hash it was not given by a receipt. Every failure
returns the actual hashes, so the ordinary guards stay closed.
"""
import hashlib
import json
from pathlib import Path

OP = Path('data/tennis-ml-research/match-shape-v1/operational')
AMENDMENT = 'adjustment-chain-step-20261113.json'
PROOF = 'adjustment-chain-step-proof-20261113.json'
RECOVERY = 'input-recovery-20261112.json'
CHAIN = Path('data/tennis-ml-research/adjustment-logging-v1')
ENGINE = 'scripts/oncourt-compute-fair-odds.py'
ADAPTER = 'scripts/tennis_match_shape_logging.py'
THIS = 'scripts/tennis_match_shape_chain.py'
PREVIOUS = {'logging-compatibility-20261112.json', 'logging-proof-20261112.json',
            'input-recovery-20261112.json', 'input-recovery-proof-20261112.json'}
REGISTRATIONS = {'data/tennis-ml-research/match-shape-v1/registration.json',
                 'data/tennis-ml-research/match-shape-v1/j1-exploratory-v1/registration.json'}
FLAGS = ('adapter_one_import_changed', 'input_recovery_checks_equivalent',
         'engine_step_matches_chain_receipt', 'registered_fingerprints_reproduced_raw',
         'registered_fingerprints_reproduced_text', 'registrations_unchanged', 'no_capture_rewritten')
RECOVERY_FLAGS = ('fit_and_rates_exact', 'eligibility_weights_exact', 'live_inputs_unchanged',
                  'historical_records_unchanged', 'source_normalization_tested',
                  'causal_cutoff_tested', 'duplicate_and_conflict_tested')
RECOVERY_IMPLEMENTATION = {'scripts/tennis_j1_rates.py', 'scripts/tennis_j1_input_recovery.py', ADAPTER}
MAX_BYTES = 100_000


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text_sha(path):
    """The newline-normalised hash the J1 guard uses (frozen_paper_common.hashes)."""
    return hashlib.sha256(Path(path).read_text(encoding='utf-8-sig').encode()).hexdigest()


def read(path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('operational_file_too_large')
    return json.loads(path.read_bytes())


def amendment(root):
    """The 13 Nov amendment with everything it binds verified, or None."""
    root = Path(root)
    try:
        a = read(root / OP / AMENDMENT)
        if a.get('kind') != 'match_shape_adjustment_chain_step' or a.get('schema_version') != 1:
            return None
        after, before = a['implementation_after'], a['implementation_before']
        if set(after) != {ADAPTER, THIS} or set(before) != {ADAPTER}:
            return None
        if any(sha(root / p) != h for p, h in after.items()):
            return None
        if set(a['previous_sha256']) != PREVIOUS or any(sha(root / OP / n) != h for n, h in a['previous_sha256'].items()):
            return None
        if set(a['registrations_sha256']) != REGISTRATIONS or any(sha(root / p) != h for p, h in a['registrations_sha256'].items()):
            return None
        if sha(root / OP / PROOF) != a['proof_sha256']:
            return None
        proof = read(root / OP / PROOF)
        if not all(proof.get(k) is True for k in FLAGS):
            return None
        if proof.get('implementation_after') != after or proof.get('engine') != a['engine']:
            return None
        # The step itself comes from the adjustment-chain receipt, which the shared
        # helper validates against the files on disk. Read only; the helper is not edited.
        if sha(root / CHAIN / 'compatibility.json') != a['chain_receipt_sha256'] or \
                sha(root / CHAIN / 'parity.json') != a['chain_proof_sha256']:
            return None
        from tennis_logging_compatibility import chain_receipt
        chain = chain_receipt(root)
        if chain is None:
            return None
        step = a['engine']
        if set(step) != {'file', 'before', 'after'} or step['file'] != ENGINE or step['before'] == step['after']:
            return None
        if chain['after_raw'][ENGINE] != step['after'] or chain['before_raw'][ENGINE] != step['before']:
            return None
        return a
    except (OSError, ValueError, KeyError, TypeError):
        return None


def one_engine_step_back(root, current, mode, a):
    """Only the pricing script, only one step, only when the bytes on disk are the reviewed ones."""
    step = a['engine']
    if mode not in ('raw', 'text') or current.get(ENGINE) != step['after']:
        return None
    # chain_receipt has already matched the raw bytes on disk to step['after'].
    # In text mode the same claim needs the normalised hash to equal the raw one,
    # which holds only while the file has no carriage returns and no BOM.
    if mode == 'text' and text_sha(Path(root) / ENGINE) != step['after']:
        return None
    return {**current, ENGINE: step['before']}


def input_recovery(root, current, mode, adapter_reviewed=None):
    """The 12 Nov checks of tennis_j1_input_recovery.reviewed_compatibility, unchanged.

    The one difference: when `adapter_reviewed` is given, the adapter on disk has
    already been verified as its reviewed successor, so that earlier hash stands in for it.
    """
    root = Path(root)
    try:
        a = read(root / OP / RECOVERY)
        if a.get('kind') != 'j1_verified_missing_stats' or a.get('schema_version') != 1:
            return current, {}
        scope = a['scopes'][mode]
        if scope['after'] != current or set(scope['before']) != set(current):
            return current, {}
        changed = {k for k in current if current[k] != scope['before'][k]}
        if changed != ({'scripts/tennis_j1_rates.py'} if mode == 'text' else set()):
            return current, {}
        if set(a['implementation_after']) != RECOVERY_IMPLEMENTATION:
            return current, {}
        for p, h in a['implementation_after'].items():
            actual = adapter_reviewed if p == ADAPTER and adapter_reviewed is not None else sha(root / p)
            if actual != h:
                return current, {}
        if set(a['implementation_before']) != {'scripts/tennis_j1_rates.py', ADAPTER}:
            return current, {}
        if sha(root / OP / 'logging-compatibility-20261112.json') != a['previous_amendment_sha256']:
            return current, {}
        if sha(root / OP / 'logging-proof-20261112.json') != a['previous_proof_sha256']:
            return current, {}
        proof = read(root / OP / 'input-recovery-proof-20261112.json')
        if sha(root / OP / 'input-recovery-proof-20261112.json') != a['proof_sha256']:
            return current, {}
        if not all(proof.get(k) is True for k in RECOVERY_FLAGS):
            return current, {}
        if proof.get('implementation_after') != a['implementation_after']:
            return current, {}
        return scope['before'], a['implementation_before']
    except (OSError, ValueError, KeyError, TypeError):
        return current, {}


def reviewed_compatibility(root, current, mode):
    """Drop-in for the adapter: one engine step back, then the 12 Nov input-recovery approval."""
    a = amendment(root)
    if a is None:
        return current, {}
    stepped = one_engine_step_back(root, current, mode, a)
    if stepped is None:
        return current, {}
    result, reviewed_before = input_recovery(root, stepped, mode, a['implementation_before'][ADAPTER])
    if not reviewed_before:
        return current, {}
    return result, reviewed_before
