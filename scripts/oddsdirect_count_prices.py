"""Bet365 corners and team shots for the league scan, from the counts file the Bet365 price capture job saves.

The capture job reads Bet365's whole price list for a match and keeps, in one small file, only the match and
team count markets of its latest read of each coming match. This module makes no request: it reads that file
(its path is in ODDSDIRECT_COUNTS_FILE) and adds, for the exact fixture only, the contracts the models use:

- match corners as two-way half lines. Bet365's Corners and Alternative Corners are three-way (Over 9,
  Exactly 9, Under 9): "Over 9" wins on 10 or more, so it is written as over 9.5, and "Under 9" wins on 8 or
  fewer, so it is written as under 8.5. A whole-number line is never written, because the models push on it.
- each team's main two-way total shots line, only when both teams' lines add up to the match line.

Anything that is not understood is left out and counted, never guessed.
"""
import copy
import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from football_grosvenor import target_competition, team_key

SOURCE = 'oddsdirect_bet365'
MAX_AGE = timedelta(hours=6)            # team shots, from 30 Dec 2026 (Simone checks the odds himself before a bet)
CORNERS_MAX_AGE = timedelta(hours=3)    # corners as before
LEAGUES = {'England Premier League': 'england-premier-league', 'Italy Serie A': 'italy-serie-a',
           'Spain La Liga': 'spain-la-liga', 'Germany Bundesliga I': 'germany-bundesliga',
           'France Ligue 1': 'france-ligue-1'}
ALIASES = {'cd alaves': 'alaves', 'schalke 04': 'schalke'}      # Bet365's own names, verified on the earlier feed
NAMES = ('Corners Totals', 'Total Shots Home', 'Total Shots Away')
POLICY = 'full_match_90_minutes_plus_stoppage_no_extra_time'


def utc(value):
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (ValueError, TypeError):
        return None
    return moment if moment.tzinfo else None


def club(value):
    name = team_key(value)
    return ALIASES.get(name, name)


def _usable(row, key):
    """A full-match, non-player, live price of this market type, as (side, line, price); or None."""
    if (not isinstance(row, dict) or row.get('market_key') != key or row.get('player') or row.get('suspended')
            or row.get('period') not in (None, '', 'ft')):
        return None
    words = str(row.get('name') or '').strip().lower().split()
    try:
        line, odds = float(row.get('line')), float(row.get('odds'))
    except (TypeError, ValueError):
        return None
    if not words or words[0] not in ('over', 'under', 'exactly') or isinstance(row.get('odds'), bool) or not odds > 1 or line < 0:
        return None
    return words[0], line, odds


def corner_lines(rows, skipped):
    """{half line: {'over': price, 'under': price}} from the match Corners market, then Alternative Corners."""
    lines = {}
    for market in ('Corners', 'Alternative Corners'):
        prices = [found for found in (_usable(row, 'total_corners') for row in rows
                                      if isinstance(row, dict) and row.get('market') == market and not row.get('team')) if found]
        exact = {line for side, line, _ in prices if side == 'exactly'}
        for side, line, odds in prices:
            if side == 'exactly':
                continue
            if line % 1 == .5:
                half = line
            elif line % 1 == 0 and line in exact:
                half = line + .5 if side == 'over' else line - .5      # three-way: the exact total is its own price
            else:
                skipped['corner_line_not_understood'] += 1
                continue
            if half > 0:
                lines.setdefault(half, {}).setdefault(side, odds)      # the main market's price stands where both have one
    for side, rising in (('over', True), ('under', False)):
        ladder = [lines[line][side] for line in sorted(lines) if side in lines[line]]
        if any((b <= a) if rising else (b >= a) for a, b in zip(ladder, ladder[1:])):
            skipped['corner_ladder_out_of_order'] += 1
            return {}
    for line in sorted(lines):
        pair = lines[line]
        if len(pair) == 2 and not 1 < 1 / pair['over'] + 1 / pair['under'] <= 1.25:
            skipped['corner_pair_margin_out_of_range'] += 1
            del lines[line]
    return lines


def _shots_pair(rows, team):
    """(line, over, under) of the main two-way total shots market of one team (or of the match), or None."""
    def wanted(row):
        name = str(row.get('market') or '')
        if 'alternative' in name.lower():
            return False
        return (row.get('team') == team and name.endswith('Total Shots')) if team else (not row.get('team') and name == 'Total Shots')
    live = [row for row in rows if isinstance(row, dict) and row.get('market_key') == 'total_shots' and wanted(row)
            and row.get('period') in (None, '', 'ft') and not row.get('player')]
    prices = [_usable(row, 'total_shots') for row in live]
    if len(live) != 2 or not all(prices) or {side for side, _, _ in prices} != {'over', 'under'}:
        return None
    by_side = {side: (line, odds) for side, line, odds in prices}
    line = by_side['over'][0]
    if line != by_side['under'][0] or line % 1 != .5 or not 1 < 1 / by_side['over'][1] + 1 / by_side['under'][1] <= 1.15:
        return None
    return line, by_side['over'][1], by_side['under'][1]


def team_shot_lines(rows, skipped):
    """{'Home': (line, over, under), 'Away': ...} when both teams' lines are clean and agree with the match line."""
    if not any(isinstance(row, dict) and row.get('market_key') == 'total_shots' and row.get('team') in ('home', 'away') for row in rows):
        return {}
    pairs = {side: _shots_pair(rows, side) for side in ('home', 'away')}
    if not all(pairs.values()):
        skipped['team_shots_not_a_clean_pair'] += sum(1 for pair in pairs.values() if not pair)
        return {}
    match = _shots_pair(rows, None)
    if not match:
        skipped['team_shots_without_match_line'] += 1
        return {}
    if abs(pairs['home'][0] + pairs['away'][0] - match[0]) > 2:
        skipped['team_shots_disagree_with_match_line'] += 1
        return {}
    return {side.title(): pair for side, pair in pairs.items()}


def normalize(data, now, targets):
    """Scan events carrying Bet365 markets for the exact fresh pre-match fixtures. Returns (events, reasons left out)."""
    skipped, events = Counter(), []
    for entry in (data or {}).get('fixtures') or []:
        if not isinstance(entry, dict):
            continue
        kickoff, read = utc(entry.get('kickoff')), utc(entry.get('captured_at'))
        if not kickoff or kickoff <= now:
            continue
        if not read or read > now or read >= kickoff:
            skipped['not_a_pre_match_read'] += 1
            continue
        if now - read > MAX_AGE:
            skipped['stale_read'] += 1
            continue
        league = LEAGUES.get(entry.get('competition'))
        if not league:
            skipped['competition_not_modelled'] += 1
            continue
        matched = [target for target in targets if target_competition(target) == league
                   and utc(target.get('date') or target.get('startTime')) == kickoff
                   and all(target.get(side) and entry.get(side) and club(target[side]) == club(entry[side]) for side in ('home', 'away'))]
        if len(matched) != 1:
            skipped['fixture_not_matched'] += 1
            continue
        rows = entry.get('rows') or []
        base = {'source': SOURCE, 'source_event_id': str(entry.get('fixture_id')), 'captured_at': entry['captured_at'],
                'updatedAt': entry['captured_at'], 'settlement_policy': POLICY}
        markets = []
        corners = corner_lines(rows, skipped) if now - read <= CORNERS_MAX_AGE else {}
        if corners:
            markets.append({**base, 'name': 'Corners Totals', 'odds': [{'hdp': line, **corners[line]} for line in sorted(corners)]})
        for side, (line, over, under) in team_shot_lines(rows, skipped).items():
            markets.append({**base, 'name': f'Total Shots {side}', 'odds': [{'hdp': line, 'over': over, 'under': under}]})
        if markets:
            events.append({**copy.deepcopy(matched[0]), 'bookmakers': {'Bet365': markets}})
    return events, skipped


def capture_and_merge(payload, targets, *, now=None, path=None):
    receipt = dict(source=SOURCE, requests=0, errors=[], team_shots_quotes=0, corners_quotes=0)
    path = path or os.environ.get('ODDSDIRECT_COUNTS_FILE')
    if not targets or not path:
        receipt['status'] = 'NO_TARGETS' if not targets else 'DISABLED'
        return payload, receipt
    if not Path(path).is_file():
        receipt['status'] = 'NO_FILE'
        return payload, receipt
    try:
        data = json.loads(Path(path).read_text('utf-8'))
        events, skipped = normalize(data, now or datetime.now(timezone.utc), targets)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        receipt.update(status='SOURCE_FAILED', errors=['oddsdirect_counts_file_unreadable'])
        return payload, receipt
    merged = {str(event['id']): copy.deepcopy(event) for event in payload}
    for event in events:
        current = merged.setdefault(str(event['id']), {**event, 'bookmakers': {}})
        verified = event['bookmakers']['Bet365']
        replaced = {market['name'] for market in verified}
        # Replace only these exact Bet365 contracts; keeper, scorer and other markets stay.
        existing = current.setdefault('bookmakers', {}).get('Bet365', [])
        current['bookmakers']['Bet365'] = [market for market in existing if market.get('name') not in replaced] + verified
        for market in verified:
            key = 'corners_quotes' if market['name'] == 'Corners Totals' else 'team_shots_quotes'
            receipt[key] += sum(1 for item in market['odds'] for side in ('over', 'under') if side in item)
    receipt.update(status='OK' if events else 'NO_FRESH_MARKETS', skipped=dict(skipped))
    return (list(merged.values()) if events else payload), receipt
