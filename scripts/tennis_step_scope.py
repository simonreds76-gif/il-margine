"""Keep explicitly independent research failures separate from price delivery."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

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
    # Research ratings for the 2027 rebuild; live prices read player_elo. Its own
    # freshness row still alerts if the ratings go stale (19 Dec: a timeout here
    # skipped strict signals and every later morning step).
    ('tennis_elo_fresh.py', 'Fresh Elo ratings (research only, live unchanged)'),
}
RETIRED_UNATTENDED_SOURCES = {
    ('tennis-props-scrape-bet365-direct.py', 'Capture direct Bet365 service-break totals'),
}


# Exact steps whose job ended. Their receipts stay on file; no scheduled script starts them.
RETIRED_STEPS = {
    ('tennis_elo_shadow.py', 'Elo Rebuild paper comparison'): '2026-11-06',
    # The comparison that used the published ratings ended on 6 Nov; nothing else reads them. On 21 Dec the
    # source split its list over 32 pages. Our own fresh ratings (tennis_elo_fresh.py) cover the research.
    ('tennis_elo_source.py', 'Published Elo research inputs'): '2026-12-23',
    ('tennis_elo_source.py', 'Elo source interruption status'): '2026-12-23',
    # Old models stopped by Simone after Fable's model review.
    ('strict-policy-report.py', 'grass_bo3 append'): '2026-12-30',
    ('strict-policy-report.py', 'clay_bo3 append'): '2026-12-30',
    ('strict-policy-report.py', 'cpi_speed_shadow append'): '2026-12-30',
    ('tennis_ace_compass.py', 'Ace Compass native-fixture paper capture'): '2026-12-30',
    ('tennis_ace_compass.py', 'Capture and settle Ace Compass paper research'): '2026-12-30',
    ('tennis_ace_compass.py', 'Refresh existing paper lane: tennis_ace_compass.py'): '2026-12-30',
    ('tennis_most_df.py', 'Refresh current Most DF report before historical settlement'): '2026-12-30',
    ('tennis_most_df.py', 'Capture and settle Most DF paper observations (no alerts)'): '2026-12-30',
    ('tennis_most_df.py', 'Record current Most DF paper comparison (no historical wait or alerts)'): '2026-12-30',
    ('tennis-model-market-gap-audit.py', '4b/6 Extreme model/market gap audit (research only)'): '2026-12-30',
    ('tennis-daily-signal-digest.py', 'v4 daily evidence summary'): '2026-12-30',
    ('tennis-daily-signal-digest.py', 'v4 fresh paper selections'): '2026-12-30',
    ('tennis-daily-signal-digest.py', 'v4 new paper selections'): '2026-12-30',
    ('tennis-daily-signal-digest.py', 'nightly v4 paper selection alerts'): '2026-12-30',
    ('tennis-props-v3-live.py', 'tennis-props-v3-live.py'): '2026-12-30',
    ('tennis-props-compare-bet365.py', 'Compare v3 ATP ace shadow projections with Bet365'): '2026-12-30',
    ('build-tennis-most-aces-board.py', 'build-tennis-most-aces-board.py'): '2026-12-30',
    ('tennis-most-aces-direct-live.py', 'tennis-most-aces-direct-live.py'): '2026-12-30',
    ('tennis_most_aces_current.py', 'Compare current Most Aces 1X2 prices and register paper observations'): '2026-12-30',
    ('tennis_most_aces_current.py', 'Refresh current Most Aces comparison'): '2026-12-30',
    ('tennis-most-aces-forecast.py', 'Register and score A0 plus Direct Most Aces 1X2 forecasts'): '2026-12-30',
    ('tennis-most-aces-shadow.py', 'Update Most Aces 1X2 paper evidence'): '2026-12-30',
    ('tennis_sisal_5050.py', 'Freeze completed tournament evidence before Sisal quotes (paper only)'): '2026-12-30',
    ('tennis_sisal_5050.py', 'Capture and settle Sisal 50/50 paper evidence (no alerts)'): '2026-12-30',
    ('tennis_sisal_5050.py', 'Refresh existing paper lane: tennis_sisal_5050.py'): '2026-12-30',
    ('tennis_v4_current_capture.py', 'Refresh existing paper lane: tennis_v4_current_capture.py'): '2026-12-30',
    ('tennis_v4_current_capture.py', 'Capture current v4 evidence before historical reports'): '2026-12-30',
    ('tennis-props-aces-over-v4.py', 'Register and score ATP ace-over v4 challenger'): '2026-12-30',
    ('tennis-props-shadow-tracker.py', 'Append tennis props shadow signals'): '2026-12-30',
    ('strict-policy-report.py', 'slam_bo5 append'): '2026-12-30',
    ('tennis-props-rate-trend-prospective.py', 'Freeze and settle paired rate-trend prospective research'): '2026-12-30',
    ('tennis-props-shadow-tracker.py', 'Append service-break paper signals'): '2026-12-30',
    ('tennis-props-shadow-tracker.py', 'shadow_registration'): '2026-12-30',
    ('challenger_qualifying_source.py', 'Challenger qualifying source comparison'): '2026-12-30',
    ('challenger_qualifying_source.py', 'Challenger qualifying paired prices'): '2026-12-30',
    # The PC stopped building and comparing the old props board; it only reads prices for the break-point study.
    ('run-tennis-props-daily.py', 'tennis props hosted-price comparison'): '2027-01-02',
    ('run-tennis-props-daily.py', 'tennis props aces/DF board'): '2027-01-02',
    ('ensure-tennis-props-capture.py', 'hosted tennis props freshness recovery'): '2027-01-02',
    ('tennis_props_empty_scope.py', 'tennis props projection board'): '2027-01-02',
    ('tennis-daily-signal-digest.py', 'daily tennis Telegram props delta'): '2027-01-02',
}

# Props steps that the off-season gate skips. Between seasons they cannot run, so an old failure cannot clear itself.
PROPS_SEASON_STEPS = {
    ('run-tennis-props-daily.py', 'nightly tennis props price capture'),
    ('run-tennis-props-daily.py', 'tennis props price capture'),
    # One-off repair of 14 Nov: cleared by the same props steps, which wait for the season.
    ('run-tennis-props-daily.py', 'Bookmaker identity repair: comparisons'),
    ('build-tennis-props-board.py', 'Recover projections from current native pairings'),
}
SEASON_STATUS = Path('data/tennis-props/season-status.json')     # written by tennis_props_calendar.py on every run
SEASON_MAX_HOURS = 36                                            # the gate runs twice a day
# The Atlas publisher writes its own result, also when it is run by hand outside the 10:05 job (23 Dec).
PUBLISHER_STATUS = Path('D:/IlMargine/return-atlas-automation/status.json')
SETTLEMENT_STATUS = Path('data/tennis-props/shadow/settlement-refresh-status.json')   # written only when settlement finishes


def _time(value):
    value = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('time without a zone')
    return value


def off_season_pause(root, row, now):
    """An old props failure is paused while the season gate says there is nothing to run.

    Only for a failure older than the gate's own fresh answer. No answer, an old one or one that cannot be read
    leaves the failure on the list."""
    if (row.get('script'), row.get('label')) not in PROPS_SEASON_STEPS or row.get('status') not in {'FAILED', 'TIMED_OUT'}:
        return None
    try:
        season = json.loads((root / SEASON_STATUS).read_text(encoding='utf-8-sig'))
        checked = _time(season['generated_at'])
        if (season['state'] not in {'OFF_SEASON', 'NO_FIXTURES'} or not timedelta(0) <= now - checked <= timedelta(hours=SEASON_MAX_HOURS)
                or abs((datetime.fromisoformat(season['as_of']).date() - checked.date()).days) > 1 or _time(row['finished_at']) >= checked):
            return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return {'lifecycle': 'PAUSED_OFF_SEASON', 'season_checked_at': season['generated_at']}


def same_job_done_later(root, folder, row, now):
    """The same job finished in a later run that has its own receipt: name that run instead of the old failure."""
    if row.get('status') not in {'FAILED', 'TIMED_OUT'}:
        return None
    step = (row.get('script'), row.get('label'))
    try:
        failed = _time(row['finished_at'])
        if step == ('tennis-settle-model-evidence.py', 'saved model evidence settlement'):
            done = _time(json.loads((root / SETTLEMENT_STATUS).read_text(encoding='utf-8-sig'))['generated_at'])
        elif step == ('tennis-evidence-snapshot.py', 'tennis evidence snapshot after failure'):
            identity = hashlib.sha256('tennis-evidence-snapshot.py\ntennis evidence snapshot'.encode()).hexdigest()[:24]
            regular = json.loads((folder / (identity + '.json')).read_text(encoding='utf-8-sig'))
            if regular['status'] != 'OK' or regular.get('unresolved_failure'):
                return None
            done = _time(regular['finished_at'])
        elif step == ('refresh-return-atlas.py', 'Return Atlas automatic publication'):
            result = json.loads(PUBLISHER_STATUS.read_text(encoding='utf-8-sig'))
            finished = {'published': 'publishedAt', 'saved': 'savedAt', 'unchanged': 'checkedAt'}.get(result['status'])
            if not finished or result['dryRun'] is not False or result.get('error') or _time(result['startedAt']) <= failed:
                return None
            done = _time(result[finished])
        else:
            return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return {'lifecycle': 'DONE_BY_LATER_RUN', 'recovered_at': done.isoformat()} if failed < done <= now else None


def research_only(step):
    return (step.get('script'), step.get('label')) in RESEARCH_STEPS


def retired_research(step):
    # Exact retired captures only; settlement and all other research keep their guards. Returns the date or None.
    return RETIRED_STEPS.get((step.get('script'), step.get('label')))


def retired_source(step):
    return (step.get('script'), step.get('label')) in RETIRED_UNATTENDED_SOURCES
