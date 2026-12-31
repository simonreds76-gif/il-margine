"""Tennis input freshness: one row per input that a tennis tool reads.

Read-only. Never prices, selects, settles or changes a model. It answers, for
every input: where it comes from, which job writes it, when it last updated,
and whether that is late. A late, failed or writer-less input is reported loudly.

Two halves:
  --local   on the Windows PC, after the morning run. Reads the writers' own
            status files and saves data/tennis-input-health/input-freshness.json.
            tennis-evidence-snapshot.py carries that file to the hosted snapshot.
  --hosted  on GitHub, once a day. Reads the PC section from the hosted
            snapshot, checks the hosted tennis jobs, notes the newest row date
            of each live pricing table, saves the combined result for the
            Monitor and sends one Telegram ops message when anything is late.
            It exits 1 only when it could not deliver (Monitor save or Telegram
            failed), so known stale inputs do not wake the failure triage daily.

Database row timestamps are shown as information only: most writers upsert
without stamping updated_at, so an old date does not prove a table is stale and
a new one does not prove it is fresh. Freshness comes from writer receipts.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = 'tennis-input-freshness-v1'
LOCAL_STATUS = Path('data/tennis-input-health/input-freshness.json')
SNAPSHOT_KEY = 'tennis_input_freshness_v1'
EVIDENCE_KEY = 'tennis_evidence_v1'
GOOD = 'CURRENT'
PROBLEMS = ('STALE', 'FAILED', 'MISSING', 'NO_WRITER', 'GAP', 'INVALID')

ALL = ('Match odds', 'Handicaps', 'Totals', 'Challenger')
DAILY = 'Twice daily (IlMargine-Daily-AM 10:05, IlMargine-Daily 22:30)'
WEEKLY = 'Weekly (IlMargine-Weekly, Sunday 03:00)'


@dataclass(frozen=True)
class Input:
    id: str
    label: str
    tools: tuple[str, ...]
    source: str
    writer: str | None
    cadence: str
    max_age_hours: float
    kind: str                       # json_time | file_mtime | glob_latest | sackmann | none
    path: str = ''
    time_field: str = ''
    state_field: str = ''
    ok_states: tuple[str, ...] = ()
    tables: tuple[str, ...] = ()
    note: str = ''
    seasonal: bool = False          # main-tour only: paused when the props season gate says OFF_SEASON
    frozen_since: str = ''          # known and accepted on purpose: shown as FROZEN with this date, no alert
    frozen_reason: str = ''


# Files outside the repo, named here so the registry stays readable. The TENNIS_*_STATUS variables override.
EXTERNAL_PATHS = {
    'sb1_forecasts': os.environ.get(
        'TENNIS_SB1_STATUS', r'D:\IlMargine\benchmark\tennis-2027\fable\forward\softbook-forecasts\status.json'),
    'paper_prices': os.environ.get(
        'TENNIS_PAPER_PRICES_STATUS', r'D:\IlMargine\benchmark\tennis-2027\fable\forward\paper-prices\status.json'),
    'women_forecasts': os.environ.get(
        'TENNIS_WOMEN_STATUS', r'D:\IlMargine\benchmark\tennis-2027\wta\forward\forecasts\status.json'),
    'df_forecasts': os.environ.get(
        'TENNIS_DF_STATUS', r'D:\IlMargine\benchmark\tennis-2027\aces\forward\forecasts\status.json'),
}


def resolve_path(root, rel):
    if rel.startswith('external:'):
        p = Path(EXTERNAL_PATHS[rel.split(':', 1)[1]])
        return p if p.is_absolute() else root / p
    return root / rel


INPUTS: tuple[Input, ...] = (
    Input('oncourt_exports', 'OnCourt exports (fixtures, results, stats)', ALL + ('Matchup', 'Props'),
          'OnCourt local database', 'oncourt-extract-all.py', DAILY, 30, 'json_time',
          'data/oncourt/extraction-status.json', 'completed_at', 'state', ('VERIFIED',)),
    Input('oncourt_import', 'OnCourt tables in Supabase', ALL + ('Matchup',),
          'OnCourt exports', 'oncourt-load-supabase.py', DAILY, 30, 'json_time',
          'data/tennis-input-health/forecast-freshness.json', 'imported_at', 'state', ('VERIFIED',),
          tables=('oncourt_games', 'oncourt_today', 'oncourt_players', 'oncourt_tours', 'oncourt_courts')),
    Input('player_profiles', 'Serve and return points won', ALL + ('Props',),
          'OnCourt stats', 'tennis_profile_refresh.py', DAILY, 30, 'json_time',
          'data/tennis-input-health/refresh-freshness.json', 'player_profiles.verified_at',
          'player_profiles.state', ('VERIFIED',), tables=('player_surface_stats_v2', 'player_surface_stats')),
    Input('pricing_context', 'Pricing context (lefties, big servers, altitude, venue)', ALL,
          'OnCourt history', 'refresh-tennis-context-research.py', DAILY, 30, 'json_time',
          'data/tennis-context-live/status.json', 'generated_at', 'status', ('READY',)),
    Input('recent_activity', 'Recent form and fatigue', ALL,
          'OnCourt results', 'oncourt-compute-recent-activity.py', DAILY, 30, 'json_time',
          'data/oncourt/recent-activity-status.json', 'generated_at', tables=('player_recent_activity',)),
    Input('advanced_h2h', 'Advanced stats and head to head', ALL + ('Matchup',),
          'OnCourt stats (Sackmann retired 14 Dec)', 'oncourt-compute-advanced-h2h.py', WEEKLY, 8 * 24, 'json_time',
          'data/tennis-input-health/player-stats-source.json', 'checked_on', 'state', ('ok',),
          tables=('player_advanced_stats', 'player_h2h')),
    Input('live_elo', 'Live Elo ratings', ALL + ('Hardcourt Scout',),
          'Supabase player_elo (last loaded Feb 2026)', None, 'None: no job writes this table', 8 * 24, 'json_time',
          'data/tennis-input-health/status.json', 'elo_newest_row_timestamp', tables=('player_elo',),
          frozen_since='2026-02-27',
          frozen_reason=('the old live models keep this February table until Simone promotes a 2027 model; '
                         'the 2027 models (paper from 4 Jan) use fresh daily Elo instead'),
          note=('Live prices still read this February table, also through player_recent_activity opponent strength. '
               'Fresh daily ratings exist as research only (tennis_elo_fresh.py, data/tennis-elo-fresh). They go live '
               'only with the chosen 2027 model, in Fable\'s live wiring before the first January event.')),
    Input('venue_stats', 'Venue serve averages', ('Match odds',),
          'Supabase player_venue_stats', None, 'None: no job writes this table', 8 * 24, 'none',
          tables=('player_venue_stats',), frozen_since='2026-02-27',
          frozen_reason='one-off load in February, no writer exists; the 2027 models do not read it'),
    Input('league_averages', 'Surface league averages', ('Match odds', 'Handicaps'),
          'Supabase surface_league_averages', None, 'None: oncourt-compute-league-avg.py is empty', 8 * 24, 'none',
          tables=('surface_league_averages',), frozen_since='2026-02-27',
          frozen_reason='one-off load in February, the writer script is empty; the 2027 models do not read it'),
    Input('tournament_pace', 'Tournament games and serve averages', ('Match odds', 'Totals', 'Handicaps'),
          'Supabase tournament_game_averages, tournament_serve_profile', None,
          'None: oncourt-compute-tournament-avg-games.py exists but is not scheduled', 8 * 24, 'none',
          tables=('tournament_game_averages', 'tournament_serve_profile'), frozen_since='2026-03-29',
          frozen_reason='last run by hand 29 Mar; oncourt-compute-tournament-avg-games.py works but is not scheduled'),
    Input('surface_speed', 'Court speed (CPI)', ALL + ('Props',),
          'Tennis Abstract', 'scrape-tennisabstract-surface-speed.py', WEEKLY, 8 * 24, 'file_mtime',
          'data/backtest/tennisabstract-atp-surface-speed.csv', tables=('tournament_surface_speed',)),
    Input('sackmann_matches', 'Sackmann ATP and Challenger matches', ('Research', 'Props backtests'),
          'Sackmann (GitHub repo gone; frozen HuggingFace mirror)', 'sackmann-refresh-data.py', WEEKLY, 45 * 24,
          'sackmann', 'data/sackmann', note='Age is the newest tournament start date in the files.',
          frozen_since='2026-06-01',
          frozen_reason=('upstream stopped: newest tournament 1 Jun 2026 (main tour 25 May). OnCourt covers ATP and '
                         'Challenger main draws since then, 99.4% with serve stats')),
    Input('tennis_data_closes', 'Tennis-Data Pinnacle closing odds', ('Research', 'Backtests'),
          'Tennis-Data', None, 'Stopped', 8 * 24, 'none', frozen_since='2026-12-25',
          frozen_reason=('the site asks for no automated downloads, and it stopped publishing Pinnacle closes on 13 Jan 2026. '
                         'Saved files stay. Our own Pinnacle captures cover from 1 Mar 2026')),
    Input('pinnacle_close', 'Pinnacle close capture', ALL + ('CLV',),
          'Pinnacle', 'pinnacle-close-capture.ps1', 'Every few minutes', 2, 'json_time',
          'data/pinnacle-close-capture-heartbeat.json', 'utc_time', 'state', ('ok', 'skipped_locked'),
          # skipped_locked: a morning or evening run held the tennis lock, so this one capture
          # waited for the next. A lock held for hours is the runtime watchdog's job.
          ),
    Input('sb1_forecasts', 'Soft-book forward test forecasts (SB1)', ('Research',),
          'Frozen F1 model, OnCourt exports', 'tennis_softbook_forecast.py',
          'Twice daily after the 10:05 and 22:30 OnCourt exports', 30, 'json_time',
          'external:sb1_forecasts', 'checked_at', 'state', ('CURRENT',),
          note='Research tier: paper forecasts only, nothing live reads them'),
    Input('paper_prices', 'Paper records F1 and H2 (2027 rebuild)', ('Research',),
          'Frozen F1 and H2 models, OnCourt exports', 'tennis_rebuild_prices.py',
          'Twice daily after the 10:05 and 22:30 OnCourt exports', 30, 'json_time',
          'external:paper_prices', 'checked_at', 'state', ('CURRENT',),
          note=('Research tier: paper price records from 4 Jan 2027 (F1 match winner, H2 totals, handicaps as a record '
                'only). Nothing live reads them; Matchup Lab and Tennis Matchday keep the old prices.')),
    Input('women_forecasts', "Women's forecasts W1 and T1 (2027 rebuild)", ('Research',),
          'Frozen W1 and T1 models, OnCourt exports', 'tennis_women_forecast.py',
          'Twice daily after the 10:05 and 22:30 OnCourt exports', 30, 'json_time',
          'external:women_forecasts', 'checked_at', 'state', ('CURRENT',),
          note='Research tier: paper forecasts for WTA main tour and WTA 125 singles, nothing live reads them'),
    Input('df_forecasts', "Men's double-fault forecasts (2027 paper record)", ('Research',),
          'Frozen double-fault model, OnCourt exports', 'tennis_df_forecast.py',
          'Twice daily after the 10:05 and 22:30 OnCourt exports', 30, 'json_time',
          'external:df_forecasts', 'checked_at', 'state', ('CURRENT',),
          note='Research tier: paper forecasts for ATP main tour singles, nothing live reads them'),
    Input('pinnacle_daily', 'Pinnacle daily odds file', ALL,
          'Pinnacle', 'pinnacle-scrape-odds.py', DAILY, 30, 'glob_latest', 'data/pinnacle-odds-*.csv'),
    Input('injuries', 'Injured players list', ALL,
          'TennisExplorer', 'scrape-tennisexplorer-injured.py', 'Nightly and weekly', 8 * 24, 'file_mtime',
          'data/injured-players-tennisexplorer.csv'),
    Input('props_history', 'Props player count history', ('Props', 'Aces/DF'),
          'OnCourt results', 'run-tennis-props-daily.py', 'Daily', 48, 'json_time',
          'data/tennis-props/player-history-status.json', 'generated_at', 'state', ('CURRENT',), seasonal=True),
    Input('props_pipeline', 'Props daily run', ('Props', 'Aces/DF'),
          'Bet365 and other books', 'run-tennis-props-daily.py', 'Daily', 30, 'json_time',
          'data/tennis-props/pipeline-health.json', 'generated_at', 'state', ('HEALTHY', 'OK', 'CURRENT'), seasonal=True),
    Input('fresh_elo', 'Fresh Elo ratings (research)', ('Research', '2027 rebuild'),
          'OnCourt + Sackmann', 'tennis_elo_fresh.py', 'Daily', 30, 'json_time',
          'data/tennis-elo-fresh/status.json', 'checked_at', 'state', ('CURRENT',),
          note='Not read by live prices.'),
    Input('input_observer', 'Input health observer', ALL,
          'Supabase reads', 'tennis_input_health.py', DAILY, 30, 'json_time',
          'data/tennis-input-health/status.json', 'checked_at'),
)


@dataclass(frozen=True)
class Hosted:
    id: str
    label: str
    tools: tuple[str, ...]
    workflow: str
    max_age_hours: float
    cadence: str
    saved_in: str = ''              # 'owner/repo:path': judge by the last commit there, not the last run


HOSTED: tuple[Hosted, ...] = (
    Hosted('sharp_feed', 'Tennis sharp feed', ('Drop Shot Desk',), 'tennis-sharp-feed.yml', 1, 'Every 15 minutes'),
    Hosted('bet365_props', 'Bet365 tennis props capture', ('Props', 'Aces/DF'), 'tennis-props-bet365-refresh.yml', 26,
           'Three times daily'),
    Hosted('softbook_capture', 'Soft-book prices (Bet365, Paddy Power, Ladbrokes)', ('Research', '2027 rebuild'),
           'tennis-softbook-capture.yml', 7, '08:15, 14:15 and 20:15 UK',
           saved_in='simonreds76-gif/il-margine-match-archive:prices/tennis-softbook'),
)

# Public tennis tools, read from the published release files on golden-with-speed-insights.
PUBLIC = (
    # id, label, file, time field, max age hours, ATP main tour only (paused off-season)
    ('return_atlas', 'Return Atlas (ATP)', 'src/data/return-atlas-release.json', 'through', 7 * 24, True),
    ('challenger_atlas', 'Return Atlas (Challenger)', 'src/data/challenger-atlas-release.json', 'checkedAt', 30, False),
    ('matchup_lab', 'Matchup Lab', 'src/data/tennis-matchup-release.json', 'checkedAt', 30, False),
    ('tennis_matchday', 'Tennis Matchday', 'public/tennis-matchday/context.json', 'sourceUpdatedAt', 30, False),
    # Women's pages: the same morning run stamps checkedAt each day, new matches or not. The freshness workflow on
    # main must list this file in its sparse checkout, or the row reads MISSING.
    ('wta_atlas', 'Return Atlas (WTA)', 'src/data/wta-atlas-release.json', 'checkedAt', 30, False),
)
# Recordings are taken three times a day and read by the morning run.
BET365_RECORDING_HOURS = 48
# The Challenger file is saved only when a match is added, so its date stands still in weeks with no Challenger. The
# morning run rebuilds and checks it just before Matchup Lab and stops on any error, so a fresh Matchup Lab proves it was
# checked. The Christmas gap is about two weeks; with no result for longer than this the row is late again.
CHALLENGER_QUIET_DAYS = 21
PUBLIC_FILES = tuple(item[2] for item in PUBLIC)

# The PC morning run starts at 10:05 UK and usually publishes these by 10:30 to 10:55. On a slow
# morning the 10:47 check beat it and sent a false alarm (18 Dec). A late row the morning run
# writes waits, and the check runs again every 15 minutes, until this UK time; then it is late.
MORNING_RUN_ROWS = ('pc_pipeline',) + tuple(item[0] for item in PUBLIC)
MORNING_RUN_DEADLINE = '12:30'

DB_TABLES = ('player_elo', 'player_surface_stats_v2', 'player_surface_stats', 'player_recent_activity',
             'player_advanced_stats', 'player_venue_stats', 'surface_league_averages', 'tournament_game_averages',
             'tournament_serve_profile', 'tournament_surface_speed', 'daily_fair_odds')


# ---------- small helpers ----------

def parse_time(value):
    if value in (None, ''):
        return None
    text = str(value).strip()
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        if re.fullmatch(r'\d{8}', text):
            return datetime.strptime(text, '%Y%m%d').replace(tzinfo=timezone.utc)
        stamp = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def pick(value, dotted):
    for part in dotted.split('.'):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def mtime(path):
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)


def row(item, state, last=None, now=None, detail=''):
    age = round((now - last).total_seconds() / 3600, 1) if last and now else None
    return {'id': item.id, 'label': item.label, 'tools': list(item.tools), 'source': item.source,
            'writer': item.writer, 'cadence': item.cadence, 'max_age_hours': item.max_age_hours,
            'tables': list(getattr(item, 'tables', ()) or ()), 'last_update': last.isoformat() if last else None,
            'age_hours': age, 'state': state, 'detail': detail or getattr(item, 'note', '')}


def frozen(item, now):
    return row(item, 'FROZEN', parse_time(item.frozen_since), now,
               f'Frozen on purpose since {item.frozen_since}: {item.frozen_reason}')


def judge(item, last, now, detail=''):
    if last is None:
        return row(item, 'MISSING', None, now, detail or 'No timestamp found')
    if last > now + timedelta(minutes=10):
        return row(item, 'INVALID', last, now, 'Timestamp is in the future')
    if item.writer is None:
        return row(item, 'NO_WRITER', last, now, detail or 'No scheduled job writes this input')
    if now - last > timedelta(hours=item.max_age_hours):
        return row(item, 'STALE', last, now, detail)
    return row(item, GOOD, last, now, detail)


# ---------- local (PC) checks ----------

def newest_sackmann(folder):
    newest = None
    for path in sorted(folder.glob('atp_matches_*.csv')):
        try:
            with path.open(encoding='utf-8-sig', newline='') as handle:
                for record in csv.DictReader(handle):
                    stamp = parse_time(record.get('tourney_date'))
                    if stamp and (newest is None or stamp > newest):
                        newest = stamp
        except OSError:
            continue
    return newest


EMPTY_SLATE_RECEIPT = 'data/backtest/masters-qualifying-coverage.json'
IMPORT_RECEIPT = 'data/oncourt/recent-history-sync-status.json'


def empty_slate(root, item, now):
    """A run that verified there is no ATP or Challenger tennis writes no odds file and skips pricing, which
    stamps the import. Then judge these two rows by that run's own receipts, not by the last match day."""
    receipt = read_json(root / EMPTY_SLATE_RECEIPT) or {}
    seen = parse_time(receipt.get('generated_at'))
    notes = {'verified_no_fixtures': 'No ATP or Challenger singles scheduled: nothing to price',
             'team_events_only': 'Only team events scheduled: nothing the live models price'}
    note = notes.get(receipt.get('status'))
    if note is None or receipt.get('scheduled_singles') != 0 or seen is None:
        return None
    result = judge(item, seen, now, note)
    if item.id == 'oncourt_import' and result['state'] == GOOD:
        sync = read_json(root / IMPORT_RECEIPT) or {}
        if not str(sync.get('status') or '').startswith(('VERIFIED', 'NO_RECENT_RESULTS_IN_VERIFIED_EXPORT')):
            return None
        result = judge(item, parse_time(sync.get('checked_at')), now, note)
    return result if result['state'] == GOOD else None


def check_input(root, item, now):
    result = _check_input(root, item, now)
    if item.id in ('oncourt_import', 'pinnacle_daily') and result['state'] in ('STALE', 'MISSING'):
        result = empty_slate(root, item, now) or result
    # The import row reads the last pricing record. A failed pricing run followed by a run with nothing to price
    # leaves that record behind, so go by the later run, if both it and its verified import are newer.
    elif item.id == 'oncourt_import' and result['state'] == 'FAILED':
        failed = parse_time(result['last_update'])
        run = parse_time((read_json(root / EMPTY_SLATE_RECEIPT) or {}).get('generated_at'))
        later = empty_slate(root, item, now)
        if later and failed and run > failed and parse_time(later['last_update']) > failed:
            result = later
    # A table no job writes, accepted on purpose (live Elo): keep its real newest row date, but no daily alert.
    if item.frozen_since and item.writer is None and result['state'] == 'NO_WRITER':
        result = {**result, 'state': 'FROZEN',
                  'detail': f'Frozen on purpose since {item.frozen_since}: {item.frozen_reason}'}
    return result


def _check_input(root, item, now):
    path = resolve_path(root, item.path) if item.path else None
    if item.kind == 'none':
        if item.frozen_since:
            return frozen(item, now)
        return row(item, 'NO_WRITER', None, now, 'No scheduled job writes this input; see newest row date on the Monitor')
    if item.kind == 'json_time':
        data = read_json(path)
        if data is None:
            return row(item, 'MISSING', None, now, 'Status file missing or unreadable')
        last = parse_time(pick(data, item.time_field))
        result = judge(item, last, now)
        if item.state_field and result['state'] in (GOOD, 'STALE'):
            state = pick(data, item.state_field)
            if str(state) not in item.ok_states:
                late = ' and the report is late' if result['state'] == 'STALE' else ''
                result.update(state='FAILED', detail=f'Writer reports {state}{late}')
        return result
    if item.kind == 'file_mtime':
        if not path.is_file():
            return row(item, 'MISSING', None, now, 'File missing')
        return judge(item, mtime(path), now)
    if item.kind == 'glob_latest':
        files = sorted(root.glob(item.path))
        if not files:
            return row(item, 'MISSING', None, now, 'No files found')
        return judge(item, max(mtime(p) for p in files), now, f'Newest file {max(files).name}')
    if item.kind == 'sackmann':
        newest = newest_sackmann(path)
        result = judge(item, newest, now, item.note)
        if item.frozen_since and result['state'] == 'STALE' and newest and newest <= parse_time(item.frozen_since):
            result.update(state='FROZEN', detail=f'Frozen on purpose since {item.frozen_since}: {item.frozen_reason}')
        return result
    raise ValueError('unknown_check_kind')


def season_state(root, now):
    """Props season gate (main tour). None when it cannot be read: then nothing is paused."""
    try:
        from tennis_props_calendar import props_season
        state = props_season(root, now.date()).get('state')
    except Exception:
        return None
    return 'NO_FIXTURES' if state == 'IN_SEASON' and no_singles_today(root, now) else state


def atp_result_days(root, now):
    """Days with a completed ATP main-tour result in this PC's export. None when it cannot be read."""
    try:
        from tennis_props_calendar import result_days
        return result_days(root / 'data/oncourt', 'atp', now.date())
    except Exception:
        return None


def no_singles_today(root, now):
    """The daily job verified that no singles are on sale yet, so the props step had nothing to run."""
    answer = read_json(root / 'data/tennis-props/season-status.json') or {}
    try:
        age = now - parse_time(answer.get('generated_at'))
        return answer.get('state') == 'NO_FIXTURES' and timedelta(0) <= age <= timedelta(hours=36)
    except (TypeError, ValueError, AttributeError):
        return False


def pause_off_season(inputs, season):
    if season == 'NO_FIXTURES':                             # only the props step waits for matches on sale
        for r in inputs:
            if r['id'] in {'props_history', 'props_pipeline'} and r['state'] in PROBLEMS:
                r['detail'] = f"No singles to price yet (last state {r['state']}). " + r['detail']
                r['state'] = 'PAUSED'
        return inputs
    if season != 'OFF_SEASON':
        return inputs
    seasonal = {i.id for i in INPUTS if i.seasonal}
    for r in inputs:
        if r['id'] in seasonal and r['state'] in PROBLEMS:
            r['detail'] = f"Off-season: no main-tour matches to price (last state {r['state']}). " + r['detail']
            r['state'] = 'PAUSED'
    return inputs


def summarise(inputs, now):
    return {'version': VERSION, 'checked_at': now.isoformat(), 'inputs': inputs,
            'stale': [r['id'] for r in inputs if r['state'] in PROBLEMS],
            'meaning': 'Freshness from writer receipts. Read-only; no model, price or alert changed.'}


def evaluate_local(root, now=None):
    now = now or datetime.now(timezone.utc)
    inputs = []
    for item in INPUTS:
        try:
            inputs.append(check_input(root, item, now))
        except Exception as exc:  # a broken check is a loud check
            inputs.append(row(item, 'INVALID', None, now, f'Check failed: {type(exc).__name__}'))
    season = season_state(root, now)
    report = summarise(pause_off_season(inputs, season), now)
    report['props_season'] = season
    report['atp_result_days'] = atp_result_days(root, now)
    return report


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_text(json.dumps(value, indent=2, sort_keys=True), encoding='utf-8')
    temp.replace(path)


def write_local(root, now=None):
    report = evaluate_local(root, now)
    atomic(root / LOCAL_STATUS, report)
    return report


def load_local(root):
    """Compact section for tennis-evidence-snapshot.py."""
    return read_json(root / LOCAL_STATUS) or {'version': VERSION, 'state': 'MISSING'}


# ---------- hosted (GitHub) checks ----------

def judge_atp_atlas(result, through, days, season, now, hours):
    """A STALE Return Atlas (ATP) row: is a result really missing, or was nothing new played?

    With the PC's result days: late only when a result newer than the pages has waited longer than the limit.
    Without them: paused while the tour is off or no singles are on sale yet, as before."""
    try:
        days = sorted(parse_time(d) for d in days) if isinstance(days, list) else []
        waiting = [d for d in days if d > parse_time(through)]
    except TypeError:                                       # an unreadable date proves nothing
        days, waiting = [], []
    if days:
        if not waiting:
            result.update(state='PAUSED', detail=f'No ATP main-tour result since {through}: nothing to add.')
        elif now - waiting[0] <= timedelta(hours=hours):
            result.update(state=GOOD, detail=f'Results through {through}; the first newer one is from {waiting[0].date()}, within the limit.')
    elif season in ('OFF_SEASON', 'NO_FIXTURES'):
        result.update(state='PAUSED', detail=f"Off-season: no ATP main-tour results (results through {through}).")


def evaluate_hosted(local, runs, db_newest, now=None, releases=None):
    """local: PC section or None. runs: workflow file -> last successful run time. db_newest: table -> newest row."""
    now = now or datetime.now(timezone.utc)
    pc = Input('pc_pipeline', 'PC tennis pipeline report', ALL, 'Windows PC', 'tennis-evidence-snapshot.py',
               DAILY, 30, 'none')
    inputs = []
    if not local or not isinstance(local.get('inputs'), list):
        inputs.append(row(pc, 'MISSING', None, now, 'No PC freshness section in the hosted snapshot'))
    else:
        inputs.append(judge(pc, parse_time(local.get('checked_at')), now,
                            'If late, the PC was off or the morning run did not finish'))
        inputs.extend(r for r in local['inputs'] if isinstance(r, dict) and r.get('id'))
    for item in HOSTED:
        holder = Input(item.id, item.label, item.tools, 'GitHub Actions', item.workflow, item.cadence,
                       item.max_age_hours, 'none')
        inputs.append(judge(holder, parse_time(runs.get(item.workflow)), now, 'Last save to the private archive' if item.saved_in else 'Last successful run'))
    season = (local or {}).get('props_season')
    for key, label, path, field, hours, atp_only in PUBLIC:
        holder = Input(key, label, ('Public site',), 'Published release file', 'refresh-return-atlas.py (PC, after the morning run)',
                       'Daily', hours, 'none')
        data = (releases or {}).get(path)
        if not isinstance(data, dict):
            inputs.append(row(holder, 'MISSING', None, now, f'{path} not read'))
            continue
        result = judge(holder, parse_time(data.get(field)), now, f'{field} {data.get(field)}')
        if atp_only and result['state'] == 'STALE':
            judge_atp_atlas(result, data.get(field), (local or {}).get('atp_result_days'), season, now, hours)
        if key == 'challenger_atlas' and result['state'] == 'STALE':
            matchup = next(r for r in PUBLIC if r[0] == 'matchup_lab')
            checked = parse_time(((releases or {}).get(matchup[2]) or {}).get(matchup[3]))
            results = parse_time(data.get('resultsThrough'))
            if (checked and results and timedelta(0) <= now - checked <= timedelta(hours=matchup[4])
                    and now - results <= timedelta(days=CHALLENGER_QUIET_DAYS)):
                result = row(holder, GOOD, checked, now, f"Checked by the morning run; no Challenger match since {data['resultsThrough']}")
        if key == 'wta_atlas' and result['state'] == GOOD and 'bet365RecordedTo' in data:
            newest = parse_time(data['bet365RecordedTo'])
            if newest is None or now - newest > timedelta(hours=BET365_RECORDING_HOURS):
                result.update(state='STALE', detail=f"Pages checked, but the newest Bet365 recording they could read is {data['bet365RecordedTo'] or 'none'}")
        inputs.append(result)
    report = summarise(inputs, now)
    report['db_newest_rows'] = {t: db_newest.get(t) for t in DB_TABLES if t in db_newest}
    report['db_note'] = 'Newest row date per table. Information only: most writers do not stamp updated_at.'
    return report


def hold_for_morning_run(report, now, deadline=MORNING_RUN_DEADLINE):
    """Before the UK deadline, a STALE row the morning run writes becomes WAITING (no alert).
    MISSING, FAILED and other states never wait: they are not a slow run."""
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo('Europe/London'))
    hour, minute = (int(x) for x in deadline.split(':'))
    before = (local.hour, local.minute) < (hour, minute)
    waiting = []
    for r in report['inputs']:
        if before and r.get('id') in MORNING_RUN_ROWS and r.get('state') == 'STALE':
            r['state'] = 'WAITING'
            r['detail'] = (f'Morning run not published yet; checked again every 15 minutes until {deadline} UK. '
                           + (r.get('detail') or ''))
            waiting.append(r['id'])
    report['waiting'] = waiting
    report['stale'] = [r['id'] for r in report['inputs'] if r.get('state') in PROBLEMS]
    return report


def uk_time(value):
    """'15 Dec 10:07 UK' in London time (GMT or BST); None when there is no usable time."""
    from zoneinfo import ZoneInfo
    stamp = parse_time(value)
    if stamp is None:
        return None
    local = stamp.astimezone(ZoneInfo('Europe/London'))
    return f"{local.day} {local.strftime('%b %H:%M')} UK"


def alert_text(report):
    bad = [r for r in report['inputs'] if r['state'] in PROBLEMS]
    if not bad:
        return None
    lines = [f'Tennis input freshness: {len(bad)} input(s) need attention']
    for r in bad:
        when = uk_time(r.get('last_update'))
        when = f'last {when}' if when else 'not uploaded yet'
        writer = r.get('writer') or 'no writer'
        lines.append(f"- {r['label']}: {r['state']} ({when}, writer {writer})")
    lines.append('Read-only check. Live prices unchanged. Details on the admin Monitor.')
    return '\n'.join(lines)


def alert_rows(report):
    return sorted(f"{r['id']}:{r['state']}" for r in report['inputs'] if r['state'] in PROBLEMS)


def uk_day(now):
    from zoneinfo import ZoneInfo
    return now.astimezone(ZoneInfo('Europe/London')).date().isoformat()


def alert_is_new(report, alerted, now):
    """True unless every problem was already sent today. Rechecks (every 15 minutes while rows wait) stay quiet."""
    alerted = alerted or {}
    return alerted.get('day') != uk_day(now) or not set(alert_rows(report)) <= set(alerted.get('rows') or [])


def alerted_record(report, alerted, now, sent=True):
    day = uk_day(now)
    rows = set((alerted or {}).get('rows') or []) if (alerted or {}).get('day') == day else set()
    return {'day': day, 'rows': sorted(rows | set(alert_rows(report) if sent else ()))}


def _rest(base, key):
    import requests

    def get(table, params):
        response = requests.get(f'{base}/rest/v1/{table}', params=params, timeout=20,
                                headers={'apikey': key, 'Authorization': 'Bearer ' + key})
        return response
    return get


def db_newest_rows(get):
    newest = {}
    for table in DB_TABLES:
        newest[table] = None
        for column in ('updated_at', 'computed_at', 'created_at'):
            response = get(table, {'select': column, 'order': f'{column}.desc.nullslast', 'limit': 1})
            if response.status_code == 200:
                data = response.json()
                newest[table] = data[0].get(column) if data else None
                break
    return newest


def last_successes(repo, token, archive_token=None):
    import requests
    runs = {}
    for item in HOSTED:
        if item.saved_in:
            # The job is started every 15 minutes and most runs stop at the slot gate, so a
            # successful run proves nothing. The last commit to the private folder is the last save.
            runs[item.workflow] = None
            if archive_token:
                where, path = item.saved_in.split(':', 1)
                response = requests.get(f'https://api.github.com/repos/{where}/commits',
                                        params={'path': path, 'per_page': 1}, timeout=20,
                                        headers={'Authorization': f'Bearer {archive_token}',
                                                 'Accept': 'application/vnd.github+json'})
                found = response.json() if response.status_code == 200 else []
                if found:
                    runs[item.workflow] = found[0]['commit']['committer']['date']
            continue
        response = requests.get(f'https://api.github.com/repos/{repo}/actions/workflows/{item.workflow}/runs',
                                params={'status': 'success', 'per_page': 1}, timeout=20,
                                headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'})
        found = response.json().get('workflow_runs', []) if response.status_code == 200 else []
        runs[item.workflow] = found[0].get('updated_at') if found else None
    return runs


def _utcnow():
    return datetime.now(timezone.utc)


def check_due(now, slot, last_saved, last_waiting=None):
    """Backup clock: the daily check is due once its UK slot has passed and nothing was saved since,
    or again while today's last save still had rows waiting for the morning run."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import daily_slots
    if daily_slots.due_slot(now, (slot,), [parse_time(last_saved)], grace_hours=13) is not None:
        return True
    saved = parse_time(last_saved)
    if not last_waiting or saved is None:
        return False
    today_slot = daily_slots._slot_times(now.astimezone(daily_slots.UK).date(), (slot,))[0]
    return today_slot <= saved <= now


def run_hosted(due_after=None):
    base = os.environ['NEXT_PUBLIC_SUPABASE_URL'].rstrip('/')
    key = os.environ['SUPABASE_SERVICE_ROLE_KEY']
    get = _rest(base, key)
    prior = get('goalscorer_live_snapshot', {'select': 'updated_at,waiting:payload->waiting,alerted:payload->alerted',
                                             'snapshot_key': f'eq.{SNAPSHOT_KEY}', 'limit': 1})
    found = prior.json()[0] if prior.status_code == 200 and prior.json() else {}
    if due_after:
        if not check_due(_utcnow(), due_after, found.get('updated_at'), found.get('waiting')):
            print(f'Tennis input freshness: already checked after {due_after} UK today, or not yet time. Nothing to do.')
            return 0
    snap = get('goalscorer_live_snapshot', {'select': 'payload->sections->tennis_input_freshness',
                                            'snapshot_key': f'eq.{EVIDENCE_KEY}', 'limit': 1})
    local = None
    if snap.status_code == 200 and snap.json():
        local = snap.json()[0].get('tennis_input_freshness')
    root = Path(__file__).resolve().parents[1]
    releases = {p: read_json(root / p) for p in PUBLIC_FILES}
    report = evaluate_hosted(local, last_successes(os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_TOKEN'],
                                                  os.environ.get('MATCH_ARCHIVE_TOKEN')),
                             db_newest_rows(get), releases=releases)
    report = hold_for_morning_run(report, _utcnow())
    import requests
    text = alert_text(report)
    alerted = found.get('alerted')
    repeat = bool(text and due_after and not alert_is_new(report, alerted, _utcnow()))
    telegram_sent = repeat
    if text and not repeat:
        token, chat = os.environ.get('OPS_ALERT_TELEGRAM_BOT_TOKEN', ''), os.environ.get('OPS_ALERT_TELEGRAM_CHAT_ID', '')
        if token and chat:
            sent = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                                 json={'chat_id': chat, 'text': text, 'disable_web_page_preview': True}, timeout=20)
            telegram_sent = sent.ok
            print('Telegram ops alert sent' if sent.ok else 'WARNING: Telegram ops alert failed')
    report['alerted'] = alerted_record(report, alerted, _utcnow(), sent=telegram_sent)
    saved = requests.post(f'{base}/rest/v1/goalscorer_live_snapshot', params={'on_conflict': 'snapshot_key'},
                          json=[{'snapshot_key': SNAPSHOT_KEY, 'updated_at': report['checked_at'], 'payload': report}],
                          timeout=20,
                          headers={'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
                                   'Prefer': 'resolution=merge-duplicates,return=minimal'})
    monitor_saved = saved.status_code < 300
    print('Monitor snapshot saved' if monitor_saved else f'WARNING: Monitor snapshot not saved ({saved.status_code})')
    for r in report['inputs']:
        print(f"{r['state']:<9} {r['label']} | {uk_time(r.get('last_update')) or 'not uploaded yet'} | writer {r.get('writer') or 'none'}")
    for table, newest in report['db_newest_rows'].items():
        print(f'DB newest row  {table}: {uk_time(newest) or "no date"}')
    if text:
        print('Already sent today, not repeated.' if repeat else '', text, sep='\n')
    elif report['waiting']:
        print(f"Waiting for the PC morning run: {', '.join(report['waiting'])}. Checked again until {MORNING_RUN_DEADLINE} UK.")
    else:
        print('All tennis inputs current.')
    return exit_code(problems=bool(text), monitor_saved=monitor_saved, telegram_sent=telegram_sent)


def exit_code(*, problems, monitor_saved, telegram_sent):
    """Fail only when the check could not deliver. A delivered alert about known stale
    inputs is the job working: it goes to Telegram and the Monitor, not to the failure triage."""
    if not monitor_saved:
        return 1
    return 1 if problems and not telegram_sent else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--local', action='store_true')
    mode.add_argument('--hosted', action='store_true')
    parser.add_argument('--due-after', help='Backup clock: run the hosted check only once a day after this UK time (HH:MM)')
    args = parser.parse_args(argv)
    if args.hosted:
        return run_hosted(due_after=args.due_after)
    report = write_local(args.root)
    for r in report['inputs']:
        print(f"{r['state']:<9} {r['label']} | {uk_time(r.get('last_update')) or 'not uploaded yet'}")
    # Local half never blocks the pricing run; the hosted half raises the alarm.
    return 0


if __name__ == '__main__':
    sys.exit(main())
