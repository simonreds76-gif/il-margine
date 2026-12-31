"""Calendar evidence for the tennis props history freshness check.

The props history must contain a completed main-tour result from the last
14 days (MAX_RESULT_AGE_DAYS, unchanged). Between seasons the tour does not
play, so the newest result is legitimately older than that. This module
checks the OnCourt export the pipeline already reads (tours_, today_ and
games_ files) and records whether any qualifying match was played or
scheduled between the newest result and the check day.

A qualifying match is the same scope the history uses: a supported main-tour
tournament (build-tennis-props-board.is_supported_main_tour), main draw
(round 4 and later), with a standard scoreline that can enter the history.
Challenger, ITF, team cups and short-set formats cannot enter the history,
so they cannot make it stale.

Off-season is accepted only when all of these hold:
  * no completed qualifying result dated inside the gap,
  * no unfinished main-draw match dated inside the gap,
  * no supported tournament starting inside the gap without any rows
    (an event we know nothing about counts as played),
  * a supported tournament is on the calendar after the check day
    (the export holds next season, so the calendar is not simply empty).
Anything else stays stale and fails exactly as before.

No network, model, price, threshold or record changes.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
# Sister modules live beside this file, however the gate is started.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
MAIN_DRAW_ROUND = 4
OFF_SEASON_MESSAGE = 'off-season: nothing to refresh'
SOURCE_NOTE = 'OnCourt export: tours_, today_ and games_ files (data/oncourt)'
_HELPERS = {}


def _helpers():
    if not _HELPERS:
        board = runpy.run_path(str(Path(__file__).resolve().parent / 'build-tennis-props-board.py'))
        _HELPERS.update(parse_date=board['parse_date'], is_main=board['is_supported_main_tour'])
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from tennis_props_full_refresh import score
        _HELPERS['score'] = score
    return _HELPERS


def _read(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def _round(value):
    try:
        return int(str(value or '').strip())
    except ValueError:
        return None


_CALENDARS = {}


def _calendar(source, tour):
    # One read per export file and run: games files are tens of MB.
    stamp = tuple((source / f'{k}_{tour}.csv').stat().st_mtime_ns for k in ('tours', 'games', 'today'))
    cache_key = (str(source), tour, stamp)
    if cache_key not in _CALENDARS:
        _CALENDARS[cache_key] = _read_calendar(source, tour)
    return _CALENDARS[cache_key]


def _read_calendar(source, tour):
    h = _helpers()
    tours = {r['id']: r for r in _read(source / f'tours_{tour}.csv')}
    supported = {i: t for i, t in tours.items() if h['is_main'](t)}
    games, today = [], []
    for row in _read(source / f'games_{tour}.csv'):
        rnd = _round(row.get('round_id'))
        if row.get('tour_id') in supported and rnd is not None and rnd >= MAIN_DRAW_ROUND:
            games.append(row)
    for row in _read(source / f'today_{tour}.csv'):
        rnd = _round(row.get('round_id'))
        if row.get('tour_id') in supported and rnd is not None and rnd >= MAIN_DRAW_ROUND:
            today.append(row)
    return supported, games, today


def gap_evidence(source, tour, latest, as_of):
    """Is the gap (latest, as_of) free of qualifying matches for this tour?"""
    h = _helpers();parse = h['parse_date']
    supported, games, today = _calendar(source, tour)
    in_gap = lambda d: d is not None and latest < d < as_of
    with_rows = set();played = [];completed_keys = {}
    for g in games:
        with_rows.add(g['tour_id'])
        key = (g['tour_id'], g['round_id'], frozenset((g['winner_id'], g['loser_id'])))
        completed_keys[key] = g
        d = parse(g.get('date'))
        if in_gap(d) and h['score'](g.get('result') or ''):
            played.append(dict(date=d.isoformat(), tournament=supported[g['tour_id']]['name'], kind='completed'))
    for t in today:
        with_rows.add(t['tour_id'])
        key = (t['tour_id'], t['round_id'], frozenset((t['player1_id'], t['player2_id'])))
        if key in completed_keys:
            continue  # judged above by its completed result
        d = parse(t.get('date'))
        if in_gap(d):
            played.append(dict(date=d.isoformat(), tournament=supported[t['tour_id']]['name'], kind='scheduled'))
    unresolved = []
    for tid, t in supported.items():
        start = parse(t.get('date'))
        if in_gap(start) and tid not in with_rows:
            unresolved.append(dict(date=start.isoformat(), tournament=t['name']))
    upcoming = sorted((parse(t.get('date')), t['name']) for t in supported.values()
                      if parse(t.get('date')) and parse(t.get('date')) > as_of)
    next_tournament = dict(date=upcoming[0][0].isoformat(), name=upcoming[0][1]) if upcoming else None
    if played or unresolved:
        state = 'TOUR_ACTIVE'
    elif not next_tournament:
        state = 'CALENDAR_MISSING'
    else:
        state = 'OFF_SEASON'
    return dict(state=state, tour=tour, as_of=as_of.isoformat(), latest_result=latest.isoformat(),
                qualifying_matches_in_gap=len(played), examples=sorted(played, key=lambda x: x['date'])[:5],
                unresolved_tournaments=unresolved[:5], next_tournament=next_tournament, source=SOURCE_NOTE)


def attach_calendar(source, audit, as_of, max_age_days=None):
    """Add calendar evidence to each tour whose newest result is past the limit."""
    if max_age_days is None:
        from tennis_props_current_history import MAX_RESULT_AGE_DAYS as max_age_days
    for tour in ('atp', 'wta'):
        group = audit.get(tour)
        if not group or not group.get('latest_appended'):
            continue
        latest = date.fromisoformat(group['latest_appended'])
        if (as_of - latest).days > max_age_days:
            group['calendar'] = gap_evidence(Path(source), tour, latest, as_of)
    return audit


def offseason_accepted(group, as_of):
    calendar = group.get('calendar') or {}
    return (calendar.get('state') == 'OFF_SEASON' and calendar.get('as_of') == as_of.isoformat()
            and calendar.get('latest_result') == group.get('latest_appended'))


def _latest_qualifying_result(source, tour, as_of):
    h = _helpers();latest = None
    _, games, _ = _calendar(source, tour)
    for g in games:
        d = h['parse_date'](g.get('date'))
        if d and d < as_of and h['score'](g.get('result') or ''):
            latest = d if latest is None or d > latest else latest
    return latest


def result_days(source, tour, as_of, days_back=90):
    """Every day of the last 90 with a completed main-tour result, oldest first. The Return Atlas row is judged by these."""
    parse, score = _helpers()['parse_date'], _helpers()['score'];days = set()
    for g in _calendar(Path(source), tour)[1]:
        d = parse(g.get('date'))
        if d and as_of - timedelta(days=days_back) <= d < as_of and score(g.get('result') or ''):
            days.add(d.isoformat())
    return sorted(days)


def _upcoming(source, tour, as_of, days_ahead):
    """Unfinished main-draw matches or new supported events in the props window."""
    h = _helpers();parse = h['parse_date']
    supported, games, today = _calendar(source, tour)
    done = {(g['tour_id'], g['round_id'], frozenset((g['winner_id'], g['loser_id']))) for g in games}
    end = as_of + timedelta(days=days_ahead);found = []
    for t in today:
        if (t['tour_id'], t['round_id'], frozenset((t['player1_id'], t['player2_id']))) in done or (t.get('result') or '').strip():
            continue
        d = parse(t.get('date'))
        start = parse(supported[t['tour_id']].get('date'))
        if (d and as_of <= d <= end) or (d is None and start and start <= end):
            found.append(supported[t['tour_id']]['name'])
    for t in supported.values():
        start = parse(t.get('date'))
        if start and as_of <= start <= end:
            found.append(t['name'])
    return sorted(set(found))


def props_season(root, as_of, days_ahead=3, max_age_days=None):
    """OFF_SEASON when neither tour has anything to price and the history gap is
    explained by the calendar. The props step then has nothing to refresh."""
    if max_age_days is None:
        from tennis_props_current_history import MAX_RESULT_AGE_DAYS as max_age_days
    source = Path(root) / 'data/oncourt';tours = {}
    for tour in ('atp', 'wta'):
        upcoming = _upcoming(source, tour, as_of, days_ahead)
        latest = _latest_qualifying_result(source, tour, as_of)
        if latest is None:
            gap = dict(state='CALENDAR_MISSING')
        elif (as_of - latest).days <= max_age_days:
            gap = dict(state='FRESH', latest_result=latest.isoformat())
        else:
            gap = gap_evidence(source, tour, latest, as_of)
        tours[tour] = dict(upcoming=upcoming[:5], history_gap=gap)
    idle = all(not v['upcoming'] and v['history_gap']['state'] in ('FRESH', 'OFF_SEASON') for v in tours.values())
    return dict(state='OFF_SEASON' if idle else 'IN_SEASON', as_of=as_of.isoformat(), days_ahead=days_ahead,
                message=OFF_SEASON_MESSAGE if idle else 'matches to price or history to check: run the props step',
                tours=tours, source=SOURCE_NOTE)


def save_season(root, season):
    """Keep the last answer for the health check. The gate never depends on this file."""
    path = Path(root) / 'data/tennis-props/season-status.json'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_text(json.dumps({**season, 'generated_at': datetime.now(timezone.utc).isoformat()}, indent=1), encoding='utf-8')
        temporary.replace(path)
    except OSError as exc:
        print('Season answer not saved: ' + type(exc).__name__, file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Tennis props season gate (off-season: nothing to refresh).')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--as-of', default=date.today().isoformat())
    parser.add_argument('--days-ahead', type=int, default=3)
    parser.add_argument('--no-fixtures', action='store_true', help='Record a verified day with no singles; reads no export.')
    args = parser.parse_args(argv)
    if args.no_fixtures:
        season = dict(state='NO_FIXTURES', as_of=args.as_of, message='verified: no singles to price')
    else:
        season = props_season(args.root, date.fromisoformat(args.as_of), args.days_ahead)
    save_season(args.root, season)
    print(json.dumps(season))
    return 0


if __name__ == '__main__':
    sys.exit(main())
