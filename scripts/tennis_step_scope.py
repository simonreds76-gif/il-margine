"""Keep explicitly independent research failures separate from price delivery."""
import hashlib
import json
from datetime import datetime

# A one-off diagnostic is recovered only by its reviewed replacement steps.
# Never expire failures by age or accept an unrelated green job as recovery.
DIAGNOSTIC_RECOVERY = {
    ('run-tennis-props-daily.py', 'Bookmaker identity repair: comparisons'): (
        'bookmaker-identity-',
        (
            (
                ('tennis-props-compare-bet365.py', 'Bookmaker identity verification: compare-existing-forecasts'),
                ('tennis_most_aces_current.py', 'Bookmaker identity verification: most-aces-current'),
                ('tennis_sisal_5050.py', 'Bookmaker identity verification: sisal-capture'),
                ('tennis-props-pipeline-health.py', 'Bookmaker identity verification: source-health'),
            ),
            (
                ('tennis-props-compare-bet365.py', 'Compare Bet365 lines with projections'),
                ('tennis_most_aces_current.py', 'Compare current Most Aces 1X2 prices and register paper observations'),
                ('tennis_sisal_5050.py', 'Refresh existing paper lane: tennis_sisal_5050.py'),
                ('tennis-props-pipeline-health.py', 'Write tennis props pipeline health'),
            ),
        ),
    ),
}


def diagnostic_recovery(folder, row, now):
    """Return dated recovery evidence without rewriting the original failure."""
    rule = DIAGNOSTIC_RECOVERY.get((row.get('script'), row.get('label')))
    if not rule or row.get('status') not in {'FAILED', 'TIMED_OUT'}:
        return None
    prefix, alternatives = rule
    if not str(row.get('run_id', '')).startswith(prefix):
        return None
    def stamp(value):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if value.tzinfo is None:
            raise ValueError('Undated recovery evidence')
        return value
    try:
        failed_at = stamp(row['finished_at'])
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
    for required in alternatives:
        evidence = []
        try:
            for script, label in required:
                identity = hashlib.sha256((script + '\n' + label).encode()).hexdigest()[:24]
                raw = (folder / (identity + '.json')).read_bytes()
                proof = json.loads(raw.decode('utf-8-sig'))
                if ((proof.get('script'), proof.get('label')) != (script, label)
                    or proof.get('step_id') != identity or not proof.get('attempt_id')
                    or proof.get('status') != 'OK' or proof.get('exit_code') != 0
                    or proof.get('unresolved_failure') or not proof.get('run_id')
                    or not failed_at < stamp(proof['started_at']) <= stamp(proof['finished_at']) <= now):
                    raise ValueError('Unverified recovery')
                evidence.append({k: proof[k] for k in ('step_id', 'attempt_id', 'run_id', 'finished_at')})
                evidence[-1]['receipt_sha256'] = hashlib.sha256(raw).hexdigest()
            if len({e['run_id'] for e in evidence}) != 1:
                raise ValueError('Recovery steps belong to different runs')
            return {'lifecycle': 'RECOVERED_DIAGNOSTIC', 'recovery_evidence': evidence,
                    'recovered_at': max(e['finished_at'] for e in evidence)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return None

# Default is operational/fail-closed. Do not classify by substring or fatal=False:
# real price, projection and settlement failures must still fail their parent.
RESEARCH_STEPS = {
    # Frozen candidate guard failures stay visible without failing live delivery.
    ('tennis_elo_shadow.py', 'Elo Rebuild paper comparison'),
    # Historical evidence collectors only. The separate live context rebuild,
    # current prices, projections and settlements remain operational/fail-closed.
    ('refresh-tennis-context-research.py', '0/6 Player context history (research only; live inputs unchanged)'),
    ('refresh-tennis-matchup-history.py', '0/6 Big-server and matchup histories (research only)'),
    ('tennis_sisal_5050.py', 'Freeze completed tournament evidence before Sisal quotes (paper only)'),
    ('tennis-most-aces-direct-live.py', 'tennis-most-aces-direct-live.py'),
    # Research ratings for the 2027 rebuild; live prices read player_elo. Its own
    # freshness row still alerts if the ratings go stale (19 Dec: a timeout here
    # skipped strict signals and every later morning step).
    ('tennis_elo_fresh.py', 'Fresh Elo ratings (research only, live unchanged)'),
}
RETIRED_UNATTENDED_SOURCES = {
    ('tennis-props-scrape-bet365-direct.py', 'Capture direct Bet365 service-break totals'),
}


def research_only(step):
    return (step.get('script'), step.get('label')) in RESEARCH_STEPS


def retired_research(step):
    # Exact retired capture only; settlement and all other research keep their guards.
    return (step.get('script'), step.get('label')) == ('tennis_elo_shadow.py', 'Elo Rebuild paper comparison')


def retired_source(step):
    return (step.get('script'), step.get('label')) in RETIRED_UNATTENDED_SOURCES
