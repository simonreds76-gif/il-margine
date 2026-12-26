"""Verified missing-stat supplement for J1 paper inputs only. Never edits OnCourt.

Official Davis Cup second-serve attempts include double faults; their displayed
second-serve points-won denominator does not. Preserve exact integers, not the
displayed percentage. Recovery is available only after its observation day.
"""
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from frozen_paper_common import atomic, read, utc
from tennis_source_contract import stat_problem

BASE = Path('data/tennis-ml-research/match-shape-v1/input-supplements-v1')
OP = Path('data/tennis-ml-research/match-shape-v1/operational')
AMENDMENT = 'input-recovery-20261112.json'
FIELDS = ['player_id','name','aces','double_faults','first_in','service_points',
          'first_won','second_in','second_attempts','second_won','breaks_won',
          'break_chances','total_points_won']
IMPLEMENTATION = {'scripts/tennis_j1_rates.py', 'scripts/tennis_j1_input_recovery.py',
                  'scripts/tennis_match_shape_logging.py'}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def key(row):
    return tuple(int(row[k]) for k in ('winner_id','loser_id','tour_id','round_id'))


def signature(root):
    return {p.name: sha(p) for p in sorted((Path(root)/BASE/'verified').glob('*.json'))}


def normalize(observation):
    """Exact source counts to the existing OnCourt point-count contract."""
    row = {k:int(observation[k]) for k in ('winner_id','loser_id','tour_id','round_id')}
    sides = [dict(zip(FIELDS, s, strict=True)) for s in observation['sides']]
    ids = [s['player_id'] for s in sides]
    if len(sides)!=2 or len(set(ids))!=2 or set(ids)!={row['winner_id'],row['loser_id']}:
        raise ValueError('participant_identity_mismatch')
    for s in sides:
        if any(type(s[k]) is not int or s[k]<0 for k in FIELDS if k!='name'):
            raise ValueError('integer_counts_required')
        if not (s['first_in']+s['second_attempts']==s['service_points'] and
                s['second_in']+s['double_faults']==s['second_attempts'] and
                s['first_won']<=s['first_in'] and s['second_won']<=s['second_in'] and
                s['aces']<=s['first_won']+s['second_won'] and
                s['breaks_won']<=s['break_chances']):
            raise ValueError('official_denominator_mismatch')
    for s,other in ((sides[0],sides[1]),(sides[1],sides[0])):
        won=s['first_won']+s['second_won']
        returned=other['service_points']-other['first_won']-other['second_won']
        if s['total_points_won']!=won+returned:
            raise ValueError('official_total_points_mismatch')
        prefix='w_' if s['player_id']==row['winner_id'] else 'l_'
        values=dict(ace=s['aces'],df=s['double_faults'],fs=s['first_in'],
                    fsof=s['service_points'],svpt=s['service_points'],w1s=s['first_won'],
                    w1sof=s['first_in'],w2s=s['second_won'],w2sof=s['second_attempts'],
                    rpw=returned,rpwof=other['service_points'])
        row.update({prefix+k:v for k,v in values.items()})
    problem=stat_problem(row)
    if problem:raise ValueError(problem)
    return row


def merge(root, day, games, native_stats, native_present, tours, courts):
    """Fill absent rows only; conflicts, invalid rows and future evidence stay out."""
    root=Path(root); counts=Counter(); additions={}; conflicts=set(); evidence=[]
    native_by_key={key(r):r for r in native_stats}
    for path in sorted((root/BASE/'verified').glob('*.json')):
        try:
            if path.stat().st_size>1_000_000:raise ValueError('oversize_evidence')
            packet=read(path)
            if packet['schema_version']!=1 or packet['side_field_order']!=FIELDS:
                raise ValueError('unsupported_evidence_schema')
            observed=utc(packet['first_observed_at'])
            if observed is None:raise ValueError('missing_observation_time')
            # A historical match date is not historical evidence availability.
            if observed.date().isoformat()>=day:
                counts['not_available_before_quote_day']+=len(packet['matches']);continue
            for item in packet['matches']:
                try:
                    k=key(item)
                    if k not in games:counts['outside_window_or_unresolved_fixture']+=1;continue
                    game=games[k];tour=tours[str(k[2])]
                    if (item['date']!=game['date'] or item['result']!=game['result'] or
                            item['surface']!=courts.get(tour['court_id']) or
                            'DAVIS CUP' not in tour['name'].upper()):
                        raise ValueError('exact_fixture_or_surface_mismatch')
                    for field,prefix in (('source_url','/en/match/'),('surface_url','/en/tie/')):
                        url=urlparse(item[field])
                        if url.scheme!='https' or url.netloc!='www.daviscup.com' or not url.path.startswith(prefix):
                            raise ValueError('unverified_official_source')
                    candidate=normalize(item)
                    if k in native_present:
                        native=native_by_key.get(k)
                        if native is not None and any(float(native.get(f) or 0)!=v for f,v in candidate.items()):
                            counts['native_supplement_disagreement']+=1
                        counts['native_row_retained']+=1;continue
                    if k in additions and additions[k]!=candidate:
                        conflicts.add(k);counts['conflicting_supplements']+=1;continue
                    additions[k]=candidate
                except (ValueError,KeyError,TypeError) as exc:counts[str(exc)]+=1
            evidence.append({'file':path.name,'sha256':sha(path),'first_observed_at':packet['first_observed_at']})
        except (ValueError,KeyError,TypeError,OSError) as exc:counts['invalid_packet:'+type(exc).__name__]+=1
    for k in conflicts:additions.pop(k,None)
    counts['recovered_matches']=len(additions)
    result=list(native_stats)+list(additions.values())
    valid={key(r) for r in result}
    queue_path=root/BASE/'coverage.json';previous=read(queue_path).get('davis_cup_queue',{})
    queue=dict(previous);now=datetime.now(timezone.utc).isoformat()
    for k,g in games.items():
        t=tours.get(str(k[2]),{})
        if 'DAVIS CUP' not in t.get('name','').upper():continue
        identity='|'.join(map(str,k));old=queue.get(identity,{})
        queue[identity]=dict(fixture_key=list(k),date=g['date'],tournament=t['name'],
            surface=courts.get(t.get('court_id'),'N/A'),first_observed_at=old.get('first_observed_at',now),
            status='recovered' if k in additions else 'native' if k in valid else 'missing_detailed_stats')
    window_keys={'|'.join(map(str,k)) for k in games}
    for k,item in queue.items():
        if k not in window_keys:item={**item,'status':'outside_current_window'};queue[k]=item
    counts['native_results_without_valid_stats']=len(set(games)-valid)
    status=dict(schema_version=1,checked_at=now,cutoff_exclusive=day,paper_only=True,
                counts=dict(counts),evidence=evidence,davis_cup_queue=queue)
    atomic(queue_path,status)
    return result,dict(counts),evidence


def reviewed_compatibility(root,current,mode):
    """Exact dated operational amendment; no automatic acceptance of code drift.

    Compose with the existing three-field logging approval, retaining its original
    receipt, proof and registrations byte-for-byte. Only this reviewed input loader
    and its compatibility wiring may differ. A missing/tampered receipt fails closed.
    """
    root=Path(root)
    try:
        a=read(root/OP/AMENDMENT)
        if a.get('kind')!='j1_verified_missing_stats' or a.get('schema_version')!=1:return current,{}
        scope=a['scopes'][mode]
        if scope['after']!=current or set(scope['before'])!=set(current):return current,{}
        changed={k for k in current if current[k]!=scope['before'][k]}
        if changed!=({'scripts/tennis_j1_rates.py'} if mode=='text' else set()):return current,{}
        if set(a['implementation_after'])!=IMPLEMENTATION:return current,{}
        if any(sha(root/p)!=h for p,h in a['implementation_after'].items()):return current,{}
        if set(a['implementation_before'])!={'scripts/tennis_j1_rates.py','scripts/tennis_match_shape_logging.py'}:
            return current,{}
        if sha(root/OP/'logging-compatibility-20261112.json')!=a['previous_amendment_sha256']:return current,{}
        if sha(root/OP/'logging-proof-20261112.json')!=a['previous_proof_sha256']:return current,{}
        proof=read(root/OP/'input-recovery-proof-20261112.json')
        if sha(root/OP/'input-recovery-proof-20261112.json')!=a['proof_sha256']:return current,{}
        if not all(proof.get(k) is True for k in ('fit_and_rates_exact','eligibility_weights_exact',
            'live_inputs_unchanged','historical_records_unchanged','source_normalization_tested',
            'causal_cutoff_tested','duplicate_and_conflict_tested')):return current,{}
        if proof.get('implementation_after')!=a['implementation_after']:return current,{}
        return scope['before'],a['implementation_before']
    except (OSError,ValueError,KeyError,TypeError):return current,{}
