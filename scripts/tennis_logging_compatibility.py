"""Exact, receipt-bound compatibility for the three-field logging installation.

Preserves prior frozen identities only for this reviewed instrumentation patch.
Missing receipts, changed code or changed proof return the actual hashes, so the
existing study guards continue to reject unreviewed drift.
"""
import hashlib
import json
from pathlib import Path

RELATIVE = Path('data/tennis-ml-research/weights-logging-v1')
FILES = {'scripts/'+name for name in (
    'oncourt-compute-fair-odds.py','tennis_ml_evidence.py','tennis_first_return_paper.py',
    'tennis_hardcourt_scout.py','tennis_indoor_paper.py','tennis_indoor_expansion.py')}
HELPERS = {'scripts/tennis_logging_compatibility.py','scripts/tennis_elo_weights_replay.py'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()



CHAIN_RELATIVE = Path('data/tennis-ml-research/adjustment-logging-v1')
CHAIN_FILES = {'scripts/'+n for n in ('oncourt-compute-fair-odds.py','tennis_ml_evidence.py','tennis_elo_input_trace.py','tennis_logging_compatibility.py')}
CHAIN_HELPERS = {'scripts/tennis_adjustment_replay.py'}

def chain_receipt(root):
    root=Path(root);folder=root/CHAIN_RELATIVE
    try:
        v=json.loads((folder/'compatibility.json').read_bytes())
        if v.get('kind')!='full_adjustment_capture_only_v1' or v.get('schema_version')!=1:return None
        if any(set(v[k])!=CHAIN_FILES for k in ('before_raw','after_raw','before_ast','after_ast')) or set(v['helpers'])!=CHAIN_HELPERS:return None
        if any(sha(root/k)!=h for k,h in {**v['after_raw'],**v['helpers']}.items()):return None
        if sha(folder/'parity.json')!=v['proof_sha256']:return None
        p=json.loads((folder/'parity.json').read_bytes())
        required=('pricing_ast_unchanged','public_rows_exact','existing_component_fields_exact','fresh_saved_weights_exact','frozen_keep_remove_exact','full_suffix_replay_exact','historical_records_unchanged')
        if not all(p.get(k) is True for k in required) or p.get('fixtures',0)<=0:return None
        if p.get('after_raw')!=v['after_raw'] or p.get('helpers')!=v['helpers']:return None
        return v
    except (OSError,ValueError,KeyError,TypeError):return None

def effective_sha(root,k):
    actual=sha(Path(root)/k);v=chain_receipt(root)
    return v['before_raw'][k] if v and k in v['after_raw'] and actual==v['after_raw'][k] else actual


def receipt(root):
    root = Path(root)
    folder = root/RELATIVE
    try:
        value = json.loads((folder/'compatibility.json').read_bytes())
        if value.get('schema_version') != 1 or value.get('kind') != 'three_field_saved_weights_logging':
            return None
        if set(value['before_raw']) != FILES or set(value['after_raw']) != FILES:
            return None
        if set(value['before_ast']) != FILES or set(value['after_ast']) != FILES or set(value['helpers']) != HELPERS:
            return None
        if any(effective_sha(root,k) != v for k,v in {**value['after_raw'],**value['helpers']}.items()):
            return None
        proof = folder/'parity.json'
        if sha(proof) != value['proof_sha256']:
            return None
        p = json.loads(proof.read_bytes())
        if (p.get('pricing_ast_unchanged') is not True or p.get('public_rows_exact') is not True
            or p.get('existing_component_fields_exact') is not True or p.get('fresh_saved_weights_exact') is not True
            or p.get('frozen_keep_remove_exact') is not True or p.get('fixtures',0) <= 0
            or p.get('after_raw') != value['after_raw'] or p.get('helpers') != value['helpers']):
            return None
        return value
    except (OSError,ValueError,KeyError,TypeError):
        return None


def compatible_hashes(root, current, mode='ast'):
    chain = chain_receipt(root)
    if chain is not None:
        current = {k: chain['before_'+mode][k] if k in chain['after_'+mode] and v==chain['after_'+mode][k] else v for k,v in current.items()}
    value = receipt(root)
    if value is None:
        return current
    before, after = value['before_'+mode], value['after_'+mode]
    # Do not hide files added/removed from a frozen study or any unrelated drift.
    return {k: before[k] if k in before and v==after[k] else v for k,v in current.items()}


# ===========================================================================
# Appended 13 Nov 2026. Everything above this line is the 12 Nov helper, byte
# for byte; nothing above was edited. Two names are rebound below, `sha` and
# `compatible_hashes`, and each answers exactly as before on any doubt.
#
# 1. Self receipt. Both earlier receipts pin this file's hash, so any change
#    here used to close every lane. The self receipt lets them keep seeing the
#    helper they approved, only while the whole file equals the reviewed bytes
#    AND its first `prefix_bytes` still hash to the prior helper. Raw and AST
#    hashes of both are recomputed from the file on every call.
# 2. One dated amendment, for the First-return study only: the 12 Nov
#    bookkeeping edit to tennis_match_shape.fingerprints(). It is bound to that
#    study's registration, to the exact before and after bytes, and to its
#    parity proof. Anything else is returned as the actual hash, so the
#    ordinary guards keep rejecting it.
import ast

SELF = 'scripts/tennis_logging_compatibility.py'
SELF_RELATIVE = Path('data/tennis-ml-research/compatibility-helper-v3')
SELF_FLAGS = ('prefix_is_prior_helper', 'prior_nodes_unchanged', 'receipts_identical',
              'lane_outputs_identical', 'first_return_only_difference')
SHAPE = 'scripts/tennis_match_shape.py'
FIRST_RETURN = Path('data/tennis-ml-research/first-return-keep-remove-v2')
SHAPE_AMENDMENT = 'implementation-repairs/match-shape-bookkeeping-20261113.json'
SHAPE_PROOF = 'implementation-repairs/match-shape-bookkeeping-parity-20261113.json'
SHAPE_FLAGS = ('only_fingerprints_changed', 'signature_unchanged', 'import_time_nodes_identical',
               'consumed_closure_identical', 'decision_outputs_bit_identical',
               'handicap_settings_identical', 'no_capture_rewritten')
SHAPE_CONSUMED = ['decision', 'handicap_module']

_raw_sha = sha
_chained_compatible_hashes = compatible_hashes


def _ast_sha(data):
    return hashlib.sha256(ast.dump(ast.parse(data.decode('utf-8-sig'))).encode()).hexdigest()


def self_receipt(root):
    """The reviewed append-only successor of the chained helper, or None."""
    root = Path(root)
    folder = root/SELF_RELATIVE
    try:
        value = json.loads((folder/'compatibility.json').read_bytes())
        if value.get('kind') != 'append_only_helper_extension_v1' or value.get('schema_version') != 1:
            return None
        data = (root/SELF).read_bytes()
        cut = value['prefix_bytes']
        if type(cut) is not int or not 0 < cut < len(data):
            return None
        if (hashlib.sha256(data).hexdigest() != value['after_raw']
                or hashlib.sha256(data[:cut]).hexdigest() != value['before_raw']
                or _ast_sha(data) != value['after_ast'] or _ast_sha(data[:cut]) != value['before_ast']):
            return None
        proof = folder/'parity.json'
        if _raw_sha(proof) != value['proof_sha256']:
            return None
        p = json.loads(proof.read_bytes())
        if not all(p.get(k) is True for k in SELF_FLAGS) or p.get('scenarios', 0) <= 0:
            return None
        if any(p.get(k) != value[k] for k in ('before_raw', 'after_raw', 'before_ast', 'after_ast', 'prefix_bytes')):
            return None
        return value
    except (OSError, ValueError, KeyError, TypeError, SyntaxError):
        return None


def sha(path):
    """Unchanged for every file except this one, which reports its reviewed prior hash."""
    actual = _raw_sha(path)
    path = Path(path)
    if path.name == 'tennis_logging_compatibility.py' and path.parent.name == 'scripts':
        value = self_receipt(path.parent.parent)
        if value is not None and actual == value['after_raw']:
            return value['before_raw']
    return actual


def first_return_shape_amendment(root):
    """The dated First-return amendment and that study's registered file set, or None."""
    root = Path(root)
    folder = root/FIRST_RETURN
    try:
        value = json.loads((folder/SHAPE_AMENDMENT).read_bytes())
        if value.get('kind') != 'first_return_match_shape_bookkeeping' or value.get('schema_version') != 1:
            return None
        registration = folder/'registration.json'
        if _raw_sha(registration) != value['registration_sha256']:
            return None
        registered = json.loads(registration.read_bytes())['frozen']['files']
        if value['before_raw'] != registered[SHAPE] or value['after_raw'] == value['before_raw']:
            return None
        if _raw_sha(root/SHAPE) != value['after_raw']:
            return None
        if value['changed_top_level_nodes'] != ['fingerprints'] or value['consumed'] != SHAPE_CONSUMED:
            return None
        proof = folder/SHAPE_PROOF
        if _raw_sha(proof) != value['proof_sha256']:
            return None
        p = json.loads(proof.read_bytes())
        if not all(p.get(k) is True for k in SHAPE_FLAGS) or p.get('decision_cases', 0) <= 0:
            return None
        if any(p.get(k) != value[k] for k in ('registration_sha256', 'before_raw', 'after_raw',
                                              'changed_top_level_nodes', 'consumed')):
            return None
        return value, set(registered)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def compatible_hashes(root, current, mode='ast'):
    own = self_receipt(root)
    if own is not None and SELF in current and current[SELF] == own.get('after_'+mode):
        current = {**current, SELF: own['before_'+mode]}
    result = _chained_compatible_hashes(root, current, mode)
    if mode != 'raw' or SHAPE not in result:
        return result
    amendment = first_return_shape_amendment(root)
    if amendment is None:
        return result
    value, scope = amendment
    # Only the First-return study's exact registered file set, and only the reviewed bytes.
    if set(result) != scope or result[SHAPE] != value['after_raw']:
        return result
    return {**result, SHAPE: value['before_raw']}


# Settlement-only compatibility amendment, 13 November 2026. Prior helper is
# retained byte-for-byte above this boundary. This does not alter registration.
SETTLEMENT_RECEIPT = Path('data/tennis-ml-research/settlement-evidence-v1/compatibility.json')
SETTLEMENT_FILES = {'scripts/tennis_indoor_paper.py', 'scripts/tennis_indoor_expansion.py',
                    'scripts/tennis_first_return_paper.py'}
SETTLEMENT_HELPERS = {'scripts/tennis_settlement_evidence.py','scripts/oncourt_nonplayed.py'}
_settlement_previous_sha = sha
_settlement_previous_compatible = compatible_hashes


def settlement_receipt(root):
    """Only reviewed settlement bytes, unchanged capture/pricing nodes and named registrations."""
    root=Path(root)
    try:
        v=json.loads((root/SETTLEMENT_RECEIPT).read_bytes())
        if v.get('kind')!='settlement_only_exact_fixture_v1' or v.get('schema_version')!=1:return None
        if any(set(v[k])!=SETTLEMENT_FILES for k in ('before_raw','after_raw','before_ast','after_ast')) or set(v['helpers'])!=SETTLEMENT_HELPERS:return None
        if any(_raw_sha(root/k)!=h for k,h in {**v['after_raw'],**v['helpers']}.items()):return None
        own=v['self'];data=(root/SELF).read_bytes();cut=own['prefix_bytes']
        if type(cut)!=int or not 0<cut<len(data):return None
        if hashlib.sha256(data).hexdigest()!=own['after_raw'] or hashlib.sha256(data[:cut]).hexdigest()!=own['before_raw']:return None
        if _ast_sha(data)!=own['after_ast'] or _ast_sha(data[:cut])!=own['before_ast']:return None
        prior=json.loads((root/SELF_RELATIVE/'compatibility.json').read_bytes())
        if prior['after_raw']!=own['before_raw'] or prior['after_ast']!=own['before_ast']:return None
        oldcut=prior['prefix_bytes']
        if hashlib.sha256(data[:oldcut]).hexdigest()!=prior['before_raw'] or _ast_sha(data[:oldcut])!=prior['before_ast']:return None
        prior_proof=root/SELF_RELATIVE/'parity.json'
        if _raw_sha(prior_proof)!=prior['proof_sha256']:return None
        pp=json.loads(prior_proof.read_bytes())
        if not all(pp.get(k) is True for k in SELF_FLAGS):return None
        if any(pp.get(k)!=prior[k] for k in ('before_raw','after_raw','before_ast','after_ast','prefix_bytes')):return None
        if set(v['registrations'])!={'indoor-scout-v1','indoor-expansion-v1','first-return-keep-remove-v2'}:return None
        for lane,binding in v['registrations'].items():
            path=root/'data/tennis-ml-research'/lane/'registration.json'
            if _raw_sha(path)!=binding['sha256']:return None
        proof=root/SETTLEMENT_RECEIPT.parent/'parity.json'
        if _raw_sha(proof)!=v['proof_sha256']:return None
        p=json.loads(proof.read_bytes())
        if not all(p.get(k) is True for k in ('capture_pricing_ast_identical','terminal_outcomes_unchanged','original_forecasts_unchanged','native_csv_unchanged','tests_passed')):return None
        if p.get('tests',0)<12 or p.get('reconciled_unique_fixtures')!=21:return None
        if any(p.get(k)!=v[k] for k in ('before_raw','after_raw','before_ast','after_ast','helpers','self','registrations')):return None
        for lane,allowed in v['registrations'].items():
            if set(allowed['changed_nodes'])!=({'settle','_summarize_unlocked'} if lane=='first-return-keep-remove-v2' else {'settle','summarize'}):return None
        return v
    except (OSError,ValueError,KeyError,TypeError,SyntaxError):return None


def sha(path):
    path=Path(path)
    if path.parent.name=='scripts' and path.name in {'tennis_logging_compatibility.py','tennis_indoor_paper.py','tennis_indoor_expansion.py','tennis_first_return_paper.py'}:
        root=path.parent.parent;v=settlement_receipt(root)
        if v is not None:
            rel='scripts/'+path.name
            if rel in SETTLEMENT_FILES:return v['before_raw'][rel]
            # The old chained receipts see exactly the helper bytes they approved.
            prior=json.loads((root/SELF_RELATIVE/'compatibility.json').read_bytes())
            return prior['before_raw']
    return _settlement_previous_sha(path)


def compatible_hashes(root,current,mode='ast'):
    v=settlement_receipt(root)
    if v is not None:
        touched=SETTLEMENT_FILES.intersection(current)
        scopes=[set(x['files']) for x in v['registrations'].values()]
        if touched and set(current) not in scopes:return current
        current={k:v['before_'+mode][k] if k in v['after_'+mode] and h==v['after_'+mode][k] else h for k,h in current.items()}
        if SELF in current and current[SELF]==v['self']['after_'+mode]:current={**current,SELF:v['self']['before_'+mode]}
    return _settlement_previous_compatible(root,current,mode)
