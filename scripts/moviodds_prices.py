"""Bounded authenticated Bet365 price reads for existing football and tennis collectors.

Verified 2026-10-28 against the rendered sportsbook. Only named-player full-match
GK saves / aces / double faults, plus verified named-player headed SOT.
Freshness uses the individual market's poll, never its last price change or the
fixture poll. All original quotes remain in the private capture evidence.
"""
from __future__ import annotations

import copy
import gzip
import json
import logging
import math
import re
import time
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from zoneinfo import ZoneInfo

import requests
from moviodds_auth import AccessFailure, check_http_status, request_headers
from goalkeeper_quote_integrity import (MOVIODDS_GK_HOLD, REASON as GK_HOLD_REASON, MATCH_VERSION,
                                       display_quote, verified_quote)

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
URL = 'https://moviodds.com/odds'
GROUPS = {'soccer': {'177703': ('Goalkeeper Saves', 'Player Saves'),
                     '177727': ('Headed Shots on Target', 'Player Headed Shots on Target')},
          'tennis': {'130440': ('Ace Totals', 'Player Aces'),
                     '130443': ('Double Fault Totals', 'Player Double Faults'),
                     '130317': ('Most Aces/Double Faults', 'Most Aces'),
                     '130328': ('Match Total Aces/Double Faults', 'Match Total Counts')}}
LEAGUES = {'England Premier League': 'england-premier-league',
           'Italy Serie A': 'italy-serie-a', 'Spain La Liga': 'spain-la-liga',
           'Germany Bundesliga I': 'germany-bundesliga',
           'Germany Bundesliga': 'germany-bundesliga', 'France Ligue 1': 'france-ligue-1'}
MAX_AGE = timedelta(minutes=10)
# Since 5-7 Dec 2026 the all-matches board answers with main lines only. The
# per-match route still has the full Bet365 player ladders. Read it only for
# target matches close to kickoff: the free plan is 5,000 requests a month,
# shared with the scorer collector (110 a day). Scans run every two hours.
QUOTES_URL = 'https://moviodds.com/quotes'
PER_MATCH_WITHIN = timedelta(minutes=160)
PER_MATCH_RUN_CAP = 8
# Tennis has its own small share of the same allowance. ATP main tour only: that is what the
# double-fault record forecasts. Eight seconds apart stays inside the shared calls-a-minute room.
TENNIS_RUN_CAP = 16
TENNIS_READ_GAP = 8
TENNIS_FEW_MARKETS = .85


class BoardResponseError(ValueError):
    def __init__(self, reason, http_status):
        super().__init__(reason)
        self.reason = reason
        self.http_status = http_status


def record_failure(receipt, stage, reason, http_status=None):
    # Stable codes only: never include exception text, request details or the response body.
    detail = {'stage': stage, 'reason': reason}
    if http_status is not None:
        detail['http_status'] = http_status
    receipt['failure_detail'] = detail
    LOGGER.warning('MoviOdds capture failed: stage=%s reason=%s http_status=%s',
                   stage, reason, http_status if http_status is not None else 'unknown')


def utc(value):
    try:
        d = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return d if d.tzinfo else None
    except (ValueError, TypeError):
        return None


def key(value):
    return re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', str(value)).encode('ascii', 'ignore').decode().lower())


def fresh(value, now, age=MAX_AGE):
    stamp = utc(value)
    return bool(stamp and timedelta(seconds=-30) <= now-stamp <= age)


def enabled(sport):
    cfg = json.loads((ROOT/'config/odds-api-bookmaker-allocation.json').read_text(encoding='utf-8-sig'))
    return cfg.get('direct_moviodds', {}).get(sport, False)


def download(sport, get=None, groups=None, *, site='com'):
    # Requests transparently decompresses gzip; cap decompressed bytes too.
    # One bounded request to the selected regional board.
    params = {'sport': sport, 'groups': ','.join(groups or GROUPS[sport]), 'links': '1'}
    if site is not None:
        if site not in {'com', 'com.au'}:
            raise ValueError('Unsupported Bet365 site')
        params['site'] = site
    return download_response(URL, params, get)


def download_response(url, params, get=None, *, allow_main=False):
    """allow_main: accept a main-lines-only board (used only to look up fixture IDs, never prices)."""
    headers = request_headers(url, params)
    response = (get or requests.get)(url, params=params, headers=headers,
                                    timeout=(5, 20), stream=True, allow_redirects=False)
    try:
        check_http_status(response, 'X-API-Key' in headers)
        response.raise_for_status()
        body = bytearray()
        started = time.monotonic()
        for chunk in response.iter_content(65536):
            body.extend(chunk)
            if len(body) > 8_000_000:
                raise BoardResponseError('RESPONSE_BYTE_LIMIT', response.status_code)
            if time.monotonic()-started > 25:
                raise BoardResponseError('RESPONSE_READ_TIME_LIMIT', response.status_code)
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BoardResponseError('INVALID_JSON', response.status_code) from None
        if not isinstance(data, dict):
            raise BoardResponseError('UNEXPECTED_JSON_TYPE', response.status_code)
        if data.get('markets') == 'main' and not allow_main:
            raise AccessFailure('MOVIODDS_MAIN_LINES_ONLY', 200)
        # The unqualified endpoint is the Australian board. Never silently
        # accept it when a caller explicitly requests Bet365.com prices.
        if params.get('site') == 'com' and data.get('site') != 'com':
            raise BoardResponseError('BET365_COM_NOT_CONFIRMED', response.status_code)
        return data
    finally:
        response.close()


def soccer_target_matches(match, target):
    from football_grosvenor import team_key, target_competition
    # Verified on the 6 Nov Sevilla fixture. Source-specific identity alias;
    # still require both oriented teams, exact competition and kickoff.
    aliases = {'cd alaves': 'alaves', 'schalke 04': 'schalke'}
    def club(value):
        name = team_key(value)
        return aliases.get(name, name)
    league = LEAGUES.get(match.get('league'))
    return bool(league and target_competition(target) == league
                and utc(target.get('date') or target.get('startTime')) == utc(match.get('kickoff_utc'))
                and all(target.get(s) and match.get(s) and club(target[s]) == club(match[s])
                        for s in ('home', 'away')))


def goalkeeper_coverage(data, targets, events, now):
    """Per-fixture coverage, not a successful request mistaken for full coverage."""
    rows = []
    for target in targets:
        matches = [m for m in data['matches'] if isinstance(m, dict) and soccer_target_matches(m, target)]
        item = {'event_id': str(target['id']), 'home': target.get('home'), 'away': target.get('away'),
                'source_site': data.get('site') or 'com.au', 'status': 'FIXTURE_NOT_FOUND', 'quote_count': 0}
        if len(matches) > 1:
            item['status'] = 'AMBIGUOUS_FIXTURE'
        elif matches:
            match = matches[0]
            group = (match.get('group_status') or {}).get('177703') or {}
            markets = [market for event in events if str(event['id']) == str(target['id'])
                       for market in event['bookmakers']['Bet365'] if market['source_group_id'] == '177703']
            item.update(source_event_id=str(match['id']), market_polled_at=group.get('polled_at'),
                        quote_count=sum(len(m['odds']) for m in markets))
            if markets:
                item['status'] = 'CAPTURED'
            elif not group:
                item['status'] = 'NO_GK_MARKET_IN_FEED'
            elif group.get('stale') or not fresh(group.get('polled_at'), now):
                item['status'] = 'STALE_OR_MISSING_GK_POLL'
            else:
                item['status'] = 'NO_VERIFIED_GK_QUOTES'
        rows.append(item)
    return rows


def per_match_board(sport, targets, now, get=None, groups=None):
    """A board built from one listing read plus one /quotes read per near target match.

    Returns the same shape as the old board, so the existing checks apply unchanged.
    A failed match read is recorded and skipped; it never stops the others.
    """
    wanted = set(groups or GROUPS[sport])
    listing = download_response(URL, {'sport': sport, 'site': 'com', 'links': '1'}, get, allow_main=True)
    report = {'requests': 1, 'read': 0, 'deferred_outside_window': 0, 'deferred_by_cap': 0,
              'wrong_fixture': 0, 'errors': {}}
    near = []
    for m in listing.get('matches') or []:
        if not isinstance(m, dict) or m.get('sport') != sport or m.get('in_play') is not False:
            continue
        if sum(soccer_target_matches(m, t) for t in targets) != 1:
            continue
        start = utc(m.get('kickoff_utc'))
        if not start or start <= now:
            continue
        if start > now+PER_MATCH_WITHIN:
            report['deferred_outside_window'] += 1
            continue
        near.append(m)
    near.sort(key=lambda m: utc(m['kickoff_utc']))
    report['deferred_by_cap'] = max(0, len(near)-PER_MATCH_RUN_CAP)
    matches = []
    for m in near[:PER_MATCH_RUN_CAP]:
        fixture = str(m['id'])
        try:
            live = download_response(QUOTES_URL, {'fi': fixture, 'site': 'com'}, get)
        except AccessFailure as error:
            report['errors'][error.reason] = report['errors'].get(error.reason, 0)+1
            continue
        except (requests.RequestException, ValueError, TypeError) as error:
            error_type = 'ValueError' if isinstance(error, BoardResponseError) else type(error).__name__
            report['errors'][error_type] = report['errors'].get(error_type, 0)+1
            if isinstance(error, BoardResponseError):
                reasons = report.setdefault('response_failure_reasons', {})
                reasons[error.reason] = reasons.get(error.reason, 0)+1
                LOGGER.warning('MoviOdds match read failed: reason=%s http_status=%s',
                               error.reason, error.http_status)
            continue
        finally:
            report['requests'] += 1
        if live.get('site') != 'com' or str(live.get('fixture')) != fixture:
            report['wrong_fixture'] += 1
            continue
        report['read'] += 1
        match = {k: v for k, v in m.items() if k not in ('quotes', 'group_status')}
        match.update(group_status={g: s for g, s in (live.get('group_status') or {}).items() if g in wanted},
                     quotes=[q for q in live.get('quotes') or [] if isinstance(q, dict) and str(q.get('group_id')) in wanted],
                     read_at=now.isoformat())
        matches.append(match)
    return {'site': 'com', 'markets': 'per_match', 'server_time': listing.get('server_time'), 'matches': matches}, report


def main_tour_singles(match, tours='ATP|WTA'):
    league = str(match.get('league') or '')
    return bool(re.match(rf'^({tours})\s', league) and not re.search(r'Challenger|ITF|125|Doubles|Qualif', league, re.I)
                and all(match.get(s) and '/' not in match[s] and ' & ' not in match[s] for s in ('home', 'away'))
                and key(match['home']) != key(match['away']))


# Our double-fault forecasts cover every pair of a draw and are saved by about 10:45 and 22:45 UK.
FORECASTS_OUT = (11, 23)
UK = ZoneInfo('Europe/London')
# Brisbane's forecasts were saved on 1 January, before its first read on 2 January at 10:21.
FORECAST_RULE_FROM = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)


def forecast_for(first_seen):
    """The forecast run a tournament first read at this time is covered by: one finished in the last hour, or the next."""
    local = first_seen.astimezone(UK)
    slots = [(local+timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0) for day in (0, 1) for hour in FORECASTS_OUT]
    return next(slot for slot in slots if local < slot+timedelta(hours=1))


def saved_matches(rows, now):
    """(pair of player keys, start date) of matches that need no more early reads.

    A price taken before a tournament's first forecast cannot be a bet, so a read made before the first
    forecast run after that tournament was first seen does not count.
    """
    seen = []
    for row in rows:
        start, taken = utc(row.get('match_start_utc')), utc(row.get('capture_ts'))
        if row.get('bookmaker') == 'Bet365' and row.get('market') == 'double_faults' and start and taken and abs(start-now) <= timedelta(days=14):
            place = key(re.sub(r'^ATP[\s-]*', '', str(row.get('tournament') or '')).split(',')[0])
            seen.append((place, taken, frozenset({key(row.get('player')), key(row.get('opponent'))}), start))
    first = {}
    for place, taken, _, _ in seen:
        first[place] = min(taken, first.get(place, taken))
    return {(pair, start.date()) for place, taken, pair, start in seen
            if abs(start-now) <= timedelta(days=7) and (first[place] < FORECAST_RULE_FROM or taken >= forecast_for(first[place]))}


def tennis_match_board(targets, now, get=None, *, listing=None, late=None, early=True, done=(), days_ahead=3, cap=TENNIS_RUN_CAP, pause=None, clock=None):
    """One board read for the fixtures, then one read per ATP singles match that has no saved prices yet.

    done: (pair of player keys, start date) of matches already saved; a start moved by up to three days is the same match.
    Same shape as the old board, so normalize() applies unchanged. Nothing read is lost when a later read fails.
    listing: a board already read in this job, so no second call. late: a test of (pair, start) for matches to read
    again shortly before the start.
    """
    clock, pause = clock or (lambda: datetime.now(timezone.utc)), pause or time.sleep
    asked = listing is None
    if asked:
        listing = download_response(URL, {'sport': 'tennis', 'site': 'com', 'links': '1'}, get, allow_main=True)
    if not fresh(listing.get('server_time'), clock(), timedelta(minutes=2 if asked else 15)) or not isinstance(listing.get('matches'), list):
        raise ValueError('Missing or stale MoviOdds fixture list')
    report = {'requests': int(asked), 'read': 0, 'late': 0, 'already_saved': 0, 'few_markets': 0, 'deferred_by_cap': 0, 'held_by_allowance': 0, 'wrong_fixture': 0, 'errors': {}}
    todo, most = [], {}
    for m in listing['matches']:
        if not isinstance(m, dict) or m.get('sport') != 'tennis' or m.get('in_play') is not False or not main_tour_singles(m, 'ATP'):
            continue
        start = utc(m.get('kickoff_utc'))
        if not start or not now < start <= now+timedelta(days=days_ahead):
            continue
        most[m['league']] = max(most.get(m['league'], 0), m.get('market_count') or 0)
        pair = frozenset({key(m['home']), key(m['away'])})
        if late and late(pair, start):
            report['late'] += 1
        elif any(pair == saved and abs((start.date()-day).days) <= 3 for saved, day in done):
            report['already_saved'] += 1
            continue
        elif early is False:
            continue
        todo.append(m)
    # Qualifiers are in the same league name with about 31 markets against 43, and no player counts.
    worth = [m for m in todo if not m.get('market_count') or m['market_count'] >= TENNIS_FEW_MARKETS*most[m['league']]]
    report['few_markets'], todo = len(todo)-len(worth), sorted(worth, key=lambda m: utc(m['kickoff_utc']))
    report['deferred_by_cap'] = max(0, len(todo)-cap)
    matches = []
    for m in todo[:cap]:
        fixture = str(m['id'])
        pause(TENNIS_READ_GAP)
        try:
            live = download_response(QUOTES_URL, {'fi': fixture, 'site': 'com'}, get)
        except AccessFailure as error:
            report['errors'][error.reason] = report['errors'].get(error.reason, 0)+1
        except (requests.RequestException, ValueError, TypeError) as error:
            report['errors'][type(error).__name__] = report['errors'].get(type(error).__name__, 0)+1
        except RuntimeError as error:
            if not hasattr(error, 'deferred_by_budget'):
                raise
            report['held_by_allowance'] = len(todo[:cap])-report['read']-report['wrong_fixture']-sum(report['errors'].values())
            break
        else:
            if live.get('site') != 'com' or str(live.get('fixture')) != fixture:
                report['wrong_fixture'] += 1
            else:
                report['read'] += 1
                match = {k: v for k, v in m.items() if k not in ('quotes', 'group_status')}
                match.update(group_status={g: s for g, s in (live.get('group_status') or {}).items() if g in GROUPS['tennis']},
                             quotes=[q for q in live.get('quotes') or [] if isinstance(q, dict) and str(q.get('group_id')) in GROUPS['tennis']],
                             read_at=clock().isoformat())
                matches.append(match)
        report['requests'] += 1
    # The list was checked above. Spaced reads take minutes, and each market still has its own poll time.
    return {'site': 'com', 'markets': 'per_match', 'server_time': clock().isoformat(), 'matches': matches}, report


def attach_match_proofs(data, targets, now):
    """Bind each keeper ladder read on the per-match route to its own proof.

    The whole ladder must hold together: every label N+ on handicap N-0.5, the
    fraction and decimal prices agreeing, one price per rung, and prices rising
    with each rung. A shifted ladder (28 Nov: a 4+ price on the 3+ label) breaks
    that order and the keeper is left out, never relabelled.
    """
    from moviodds_gk_verification import identity
    issues = Counter()
    for m in data.get('matches') or []:
        fixture = str(m.get('id'))
        found = [t for t in targets if soccer_target_matches(m, t)]
        status = (m.get('group_status') or {}).get('177703') or {}
        keep, ladders, broken = [], {}, set()
        for q in m.get('quotes') or []:
            if str(q.get('group_id')) != '177703':
                keep.append(q)
                continue
            ident = identity(q, fixture)
            if not ident:
                # One bad rung sinks that keeper's whole ladder.
                issues['invalid_contract'] += 1
                broken.add(str(q.get('line') or '').strip())
                continue
            ladders.setdefault(ident[2], []).append((ident, q))
        for player in broken & set(ladders):
            issues['ladder_with_invalid_rung'] += len(ladders.pop(player))
        if len(found) != 1 or not fresh(status.get('polled_at'), now) or status.get('stale'):
            issues['unbound_or_stale_fixture'] += sum(len(v) for v in ladders.values())
            m['quotes'] = keep
            continue
        for player, ladder in ladders.items():
            ordered = sorted(ladder, key=lambda item: item[0][3])
            steps = list(zip(ordered, ordered[1:]))
            if any(a[0][3] == b[0][3] or a[0][4] >= b[0][4] for a, b in steps):
                issues['inconsistent_ladder'] += len(ladder)
                continue
            for ident, q in ordered:
                proof = {'version': MATCH_VERSION, 'site': 'com', 'fixture_id': fixture, 'event_id': str(found[0]['id']),
                         'market_id': ident[0], 'sel_id': ident[1], 'player': player, 'line': ident[3],
                         'odds_decimal': round(ident[4], 4), 'polled_at': status['polled_at'],
                         'read_at': m.get('read_at') or now.isoformat()}
                keep.append({**q, 'quote_verification': json.dumps(proof, separators=(',', ':'))})
        m['quotes'] = keep
    return dict(issues)


def normalize(data, sport, now, *, targets=(), days_ahead=3, groups=None, match_ladder=False):
    skipped = Counter()
    if (not isinstance(data, dict) or data.get('warming') or data.get('warming_up')
            or not fresh(data.get('server_time'), now, timedelta(minutes=2))
            or not isinstance(data.get('matches'), list)):
        raise ValueError('Missing, stale or warming MoviOdds snapshot')
    output = []
    fixture_counts = Counter(str(m.get('id')) for m in data['matches'] if isinstance(m, dict))
    for m in data['matches']:
        if not isinstance(m, dict):
            continue
        start = utc(m.get('kickoff_utc'))
        if (m.get('sport') != sport or m.get('in_play') is not False or m.get('suspended')
                or m.get('removed') or not start or not now < start <= now+timedelta(days=days_ahead)
                or fixture_counts[str(m.get('id'))] != 1):
            skipped['fixture_not_eligible'] += 1
            continue
        if sport == 'soccer':
            from football_grosvenor import team_key
            matched = [t for t in targets if soccer_target_matches(m, t)]
            if len(matched) != 1:
                skipped['unmatched_or_unsupported_fixture'] += 1
                continue
            event = copy.deepcopy(matched[0])
        else:
            league = str(m.get('league') or '')
            if not main_tour_singles(m):
                skipped['unsupported_tennis_fixture'] += 1
                continue
            # Prefer the existing discovery's fixture ID and tournament metadata.
            # The source calls some WTA125 events simply "WTA <city>"; that alone
            # must never promote a lower-tier event into a main-tour model.
            matched = [t for t in targets if utc(t.get('date')) == start
                       and {key(t.get('home')), key(t.get('away'))} == {key(m['home']), key(m['away'])}]
            if len(matched) > 1:
                skipped['ambiguous_tennis_fixture'] += 1
                continue
            if matched:
                event = copy.deepcopy(matched[0])
            else:
                from tennis_tournament_category import resolve_category
                category = resolve_category(league, m['kickoff_utc']) if league.startswith('ATP ') else {}
                if category.get('official_category') not in {'ATP250','ATP500','Masters 1000','Grand Slam','Masters Cup'}:
                    skipped['unverified_tennis_edition'] += 1
                    continue
                tour, tournament = league.split(' ', 1)
                event = {'id': 'bet365:'+str(m['id']), 'home': m['home'], 'away': m['away'],
                         'date': m['kickoff_utc'], 'league': {'name': tour+' - '+tournament}}
        markets = []
        for gid, (original_name, name) in (groups or GROUPS[sport]).items():
            status = (m.get('group_status') or {}).get(gid) or {}
            polled = status.get('polled_at')
            if (status.get('stale') or status.get('suspended') or status.get('removed')
                    or not fresh(polled, now)):
                skipped['stale_or_missing_market_poll'] += 1
                continue
            props, conflicts = {}, set()
            for q in m.get('quotes') or []:
                if str(q.get('group_id')) != gid:
                    continue
                price = q.get('odds_dec')
                if (str(q.get('fixture_id')) != str(m['id']) or q.get('group_name') != original_name
                        or q.get('suspended') or q.get('removed') or q.get('stale')
                        or str(q.get('sel_id', '0')) in {'', '0'}
                        or not isinstance(price, (float, int)) or isinstance(price, bool)
                        or not math.isfinite(price) or price <= 1
                        or not utc(q.get('ts')) or utc(q['ts']) > utc(polled)+timedelta(seconds=30)):
                    skipped['invalid_or_suspended_quote'] += 1
                    continue
                # Exact verified market IDs: no set/period/combined contracts.
                allowed_ids = {'177703', '177769'} if gid == '177703' else {gid}
                if str(q.get('market_id')) not in allowed_ids:
                    skipped['unverified_market_id'] += 1
                    continue
                if sport == 'tennis' and gid in {'130317', '130328'}:
                    fraction = re.fullmatch(r'(\d+)/(\d+)', str(q.get('odds_frac') or ''))
                    if (not fraction or int(fraction[2]) == 0
                            or abs(price-(1+int(fraction[1])/int(fraction[2]))) > 1e-7):
                        skipped['fraction_decimal_disagreement'] += 1
                        continue
                    stat, side = q.get('line'), str(q.get('side') or '')
                    if gid == '130317':
                        # Both statistics share a provider group; retain separate contract keys.
                        if stat not in {'Aces', 'Double Faults'} or key(side) not in {key(m['home']), key(m['away']), 'tie'}:
                            skipped['unsupported_most_count_outcome'] += 1
                            continue
                        k = (stat, key(side))
                        value = {'stat': stat, 'label': side, 'odds': price, 'raw_quote': q}
                    else:
                        try:
                            line = float(q['handicap'])
                            valid = math.isfinite(line) and line >= 0 and line % .5 == 0 and float(q['label']) == line
                        except (KeyError, ValueError, TypeError):
                            valid = False
                        if not valid or stat not in {'Aces', 'Double Faults'} or side not in {'Over', 'Under'}:
                            skipped['invalid_match_count_contract'] += 1
                            continue
                        k = (stat, line, side.lower())
                        value = {'stat': stat, 'hdp': line, 'side': side.lower(), 'odds': price, 'raw_quote': q}
                    if k in props and props[k]['odds'] != price:
                        conflicts.add(k)
                    props[k] = value
                    continue
                if gid in {'50532', '10235'}:
                    # Exact full-match two-way contracts, never SOT, team corners,
                    # first-half totals or three-way corner markets.
                    fraction = re.fullmatch(r'(\d+)/(\d+)', str(q.get('odds_frac') or ''))
                    label = re.fullmatch(r'(Over|Under) (\d+(?:\.\d+)?)', str(q.get('label') or ''))
                    side = label[1].lower() if gid == '50532' and label else str(q.get('side') or '').lower()
                    try:
                        line = float(q['line'])
                        valid_line = (math.isfinite(line) and line > 0 and line % 1 == .5
                                      and float(q['handicap']) == line)
                    except (KeyError, TypeError, ValueError):
                        valid_line = False
                    club = ''
                    if gid == '50532':
                        sides = [s for s in ('home','away') if q.get('side') and team_key(q['side']) == team_key(m[s])]
                        if len(sides) == 1: club = sides[0]
                    if (not valid_line or side not in {'over','under'}
                            or (gid == '50532' and (not label or not club or float(label[2]) != line))
                            or not fraction or int(fraction[2]) == 0
                            or abs(price-(1+int(fraction[1])/int(fraction[2]))) > 1e-7):
                        skipped['invalid_count_contract'] += 1
                        continue
                    k = (club, line, side)
                    if k in props and props[k]['price'] != price: conflicts.add(k)
                    props[k] = {'club':club,'hdp':line,'side':side,'price':price,'raw_quote':q}
                    continue
                player = str(q.get('line' if sport == 'soccer' else 'side') or '').strip()
                milestone = re.fullmatch(r'([1-9]\d*)\+', str(q.get('side' if sport == 'soccer' else 'line') or ''))
                # "Match": both players' double faults together. Only the double-fault paper record asks for it.
                both = match_ladder and sport == 'tennis' and gid == '130443' and player == 'Match'
                if not player or not milestone or (sport == 'tennis' and not both and key(player) not in {key(m['home']), key(m['away'])}):
                    skipped['non_named_player_or_non_milestone'] += 1
                    continue
                line = int(milestone[1])-.5
                if sport == 'soccer' and gid == '177703' and MOVIODDS_GK_HOLD:
                    contract = {'event_id':event['id'],'player':player,'line':line,'side':'over','bookmaker':'Bet365',
                                'odds_decimal':price,'captured_at':polled,'quote_verification':q.get('quote_verification')}
                    if not verified_quote(contract):
                        if not display_quote(contract):
                            skipped[GK_HOLD_REASON] += 1
                            continue
                        # Kept for display: every tracker still holds it (current_quote_issue).
                        skipped['goalkeeper_display_only'] += 1
                if sport == 'soccer' and (gid != '177727' or q.get('handicap') is not None):
                    try:
                        if float(q.get('handicap')) != line:
                            raise ValueError()
                    except (TypeError, ValueError):
                        skipped['line_disagreement'] += 1
                        continue
                if gid == '177727':
                    # The source explicitly supplies the player's club in n2.
                    # Never guess the side from player ordering or name alone.
                    sides = [i+1 for i, s in enumerate(('home', 'away'))
                             if q.get('n2') and team_key(q['n2']) == team_key(m[s])]
                    if len(sides) != 1:
                        skipped['unmapped_player_team'] += 1
                        continue
                    player = f'{player} ({sides[0]})'
                fraction = re.fullmatch(r'(\d+)/(\d+)', str(q.get('odds_frac') or ''))
                if not fraction or int(fraction[2]) == 0 or abs(price-(1+int(fraction[1])/int(fraction[2]))) > 1e-7:
                    skipped['fraction_decimal_disagreement'] += 1
                    continue
                k = (key(player), line)
                if k in props and props[k]['over'] != price:
                    conflicts.add(k)
                props[k] = {'label': player, 'hdp': line, 'over': price, 'raw_quote': q,
                            **({'quote_verification':q['quote_verification']} if q.get('quote_verification') else {})}
            odds = [v for k, v in props.items() if k not in conflicts]
            skipped['conflicting_quotes'] += len(conflicts)
            if sport == 'tennis' and gid in {'130317', '130328'}:
                meta = {'source': 'moviodds_bet365', 'source_event_id': str(m['id']),
                        'source_group_id': gid, 'source_url': URL+'?sport=tennis&groups='+gid,
                        'captured_at': polled, 'raw_group_status': status,
                        'settlement_policy': 'full_match; retirement_void_unless_determined'}
                if gid == '130317':
                    for stat in ('Aces', 'Double Faults'):
                        selected = [p for p in odds if p['stat'] == stat]
                        if not selected: continue
                        if {key(p['label']) for p in selected} != {key(m['home']), key(m['away']), 'tie'}:
                            skipped['incomplete_most_count_1x2'] += 1
                            continue
                        markets.append({**meta, 'name': 'Most '+stat, 'odds': selected,
                                        'updatedAt': max(p['raw_quote']['ts'] for p in selected)})
                else:
                    paired = {}
                    for p in odds:
                        paired.setdefault((p['stat'], p['hdp']), {})[p['side']] = p
                    for (stat, line), sides in paired.items():
                        if set(sides) != {'over', 'under'}:
                            skipped['unpaired_match_count_market'] += 1
                            continue
                        markets.append({**meta, 'name': 'Totals ('+stat+')',
                            'odds': [{'hdp': line, 'over': sides['over']['odds'], 'under': sides['under']['odds']}],
                            'raw_quotes': [p['raw_quote'] for p in sides.values()],
                            'updatedAt': max(p['raw_quote']['ts'] for p in sides.values())})
                continue
            if gid in {'50532','10235'}:
                paired = {}
                for p in odds: paired.setdefault((p['club'],p['hdp']),{})[p['side']] = p
                for (club, line), sides in paired.items():
                    if set(sides) != {'over','under'}:
                        skipped['unpaired_count_market'] += 1
                        continue
                    markets.append({'name': f'Total Shots {club.title()}' if club else 'Corners Totals',
                        'odds':[{'hdp':line,'over':sides['over']['price'],'under':sides['under']['price']}],
                        'source':'moviodds_bet365','source_event_id':str(m['id']),'source_group_id':gid,
                        'source_url':URL+'?sport=soccer&groups='+gid,'captured_at':polled,
                        'updatedAt':max(p['raw_quote']['ts'] for p in sides.values()),
                        'raw_group_status':status,'raw_quotes':[p['raw_quote'] for p in sides.values()],
                        'settlement_policy':'full_match_90_minutes_plus_stoppage_no_extra_time'})
                continue
            ladder = [p for p in odds if sport == 'tennis' and p['label'] == 'Match']
            for name, odds in ((name, [p for p in odds if p not in ladder]), ('Match Double Faults', ladder)):
                if not odds:
                    continue
                markets.append({'name': name, 'odds': odds, 'source': 'moviodds_bet365',
                                'source_event_id': str(m['id']), 'source_group_id': gid,
                                'source_url': URL+'?sport='+sport+'&groups='+gid,
                                'captured_at': polled, 'updatedAt': max(p['raw_quote']['ts'] for p in odds),
                                'settlement_policy': 'bet365_named_nonstarter_void_v1; standard_no_promotional_replacement'
                                if sport == 'soccer' else 'bet365_named_full_match; retirement_void_unless_determined',
                                'raw_group_status': status})
        if markets:
            if data.get('site'):
                for market in markets:
                    market['source_site'] = data['site']
                    market['source_url'] += '&site=' + data['site']
            link = (m.get('links') or {}).get('match', '')
            event['urls'] = {'Bet365': link if link.startswith('https://www.bet365.com/') else ''}
            event['bookmakers'] = {'Bet365': markets}
            output.append(event)
    return output, dict(skipped)


def capture(sport, *, targets=(), days_ahead=3, get=None, raw_path=None, force=False, site='com', verify_goalkeepers=False, done=()):
    receipt = {'source': 'moviodds_bet365', 'source_site': site or 'com.au',
               'status': 'DISABLED', 'requests': 0, 'market_count': 0, 'errors': []}
    if not force and not enabled(sport):
        return [], receipt
    stage = 'board_read'
    try:
        receipt['requests'] = 1
        try:
            if sport == 'tennis' and site == 'com':
                stage = 'per_match_read'
                data, report = tennis_match_board(targets, datetime.now(timezone.utc), get, done=done, days_ahead=days_ahead)
                receipt.update(route='per_match', per_match=report, requests=report['requests'])
                if not data['matches'] and not any(report[k] for k in ('read', 'wrong_fixture', 'errors')):
                    receipt.update(status='HELD_BY_ALLOWANCE' if report['held_by_allowance'] else 'NO_MATCH_TO_READ',
                                   errors=['MOVIODDS_ALLOWANCE'] if report['held_by_allowance'] else [],
                                   received_at=datetime.now(timezone.utc).isoformat())
                    return [], receipt
                if report['errors'] and not report['read']:
                    raise AccessFailure(sorted(report['errors'])[0], None)
            else:
                data = download(sport, get, site=site)
        except AccessFailure as error:
            if error.reason != 'MOVIODDS_MAIN_LINES_ONLY' or sport != 'soccer' or site != 'com' or not targets:
                raise
            stage = 'per_match_read'
            data, report = per_match_board(sport, targets, datetime.now(timezone.utc), get)
            receipt.update(route='per_match', per_match=report)
            receipt['requests'] += report['requests']
            if report['errors'] and not data['matches'] and not report['read']:
                raise AccessFailure(sorted(report['errors'])[0], None)
        stage = 'verification'
        raw_data=data
        verification=None
        live_responses={}
        if data.get('markets') == 'per_match' and sport == 'soccer':
            receipt['goalkeeper_match_checks'] = attach_match_proofs(data, targets, datetime.now(timezone.utc))
        elif sport == 'soccer' and MOVIODDS_GK_HOLD and verify_goalkeepers:
            from moviodds_gk_verification import verify_board
            data,verification,live_responses=verify_board(data,targets,get=get,days_ahead=days_ahead)
            receipt['requests'] += verification['requests']
            receipt['goalkeeper_verification'] = verification
        now = datetime.now(timezone.utc)
        receipt['received_at'] = now.isoformat()
        stage = 'normalization'
        events, skipped = normalize(data, sport, now, targets=targets, days_ahead=days_ahead)
        stage = 'coverage'
        receipt['goalkeeper_display_only'] = skipped.pop('goalkeeper_display_only', 0)
        receipt.update(status='OK' if events else 'NO_VERIFIED_MARKETS', excluded=skipped,
                       market_count=sum(len(e['bookmakers']['Bet365']) for e in events),
                       quote_count=sum(len(m['odds']) for e in events for m in e['bookmakers']['Bet365']))
        if sport == 'soccer':
            coverage = goalkeeper_coverage(data, targets, events, now)
            verified_fixtures={r['event_id']:r for r in (verification or {}).get('fixtures',[])}
            for item in coverage:
                checked=verified_fixtures.get(str(item.get('event_id')))
                if checked:
                    item['verification_exclusions']=checked.get('excluded',{})
                    if item.get('status')=='CAPTURED' and checked.get('excluded'):
                        item['status']='PARTIALLY_VERIFIED'
                    if checked.get('error'):
                        item.update(status='VERIFICATION_FAILED', reason=checked['error'])
                    elif checked.get('excluded', {}).get('same_provider_cache_no_independent_check'):
                        item.update(status='INDEPENDENT_CHECK_UNAVAILABLE', reason='same_provider_cache_no_independent_check')
            failures = [r for r in verified_fixtures.values() if r.get('error')]
            if failures:
                receipt['errors'] = sorted({r['error'] for r in failures})
                receipt['status'] = 'PARTIAL_SOURCE_FAILURE' if events or len(failures) < len(verified_fixtures) else 'SOURCE_FAILED'
            per_match_errors = (receipt.get('per_match') or {}).get('errors') or {}
            if per_match_errors:
                receipt['errors'] = sorted(set(receipt.get('errors') or []) | set(per_match_errors))
                receipt['status'] = 'PARTIAL_SOURCE_FAILURE'
            if MOVIODDS_GK_HOLD and not (verification or {}).get('verified_quotes'):
                receipt['goalkeeper_source_hold'] = GK_HOLD_REASON
            receipt['goalkeeper_fixture_coverage'] = coverage
            receipt['goalkeeper_coverage_status'] = ('NO_TARGETS' if not coverage else
                'COMPLETE' if all(r['status'] == 'CAPTURED' for r in coverage) else 'INCOMPLETE')
        if raw_path:
            stage = 'archive_write'
            raw_path = Path(raw_path)
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            temp = raw_path.with_suffix(raw_path.suffix+'.tmp')
            temp.write_bytes(gzip.compress(json.dumps({'receipt': receipt, 'raw': raw_data,
                **({'goalkeeper_live_responses':live_responses} if verification else {})}).encode()))
            temp.replace(raw_path)
        return events, receipt
    except AccessFailure as error:
        receipt.update(status='SOURCE_FAILED', errors=[error.reason], http_status=error.status,
                       received_at=datetime.now(timezone.utc).isoformat())
        record_failure(receipt, stage, error.reason, error.status)
        return [], receipt
    except BoardResponseError as error:
        receipt.update(status='SOURCE_FAILED', errors=['ValueError'])
        record_failure(receipt, stage, error.reason, error.http_status)
        return [], receipt
    except RuntimeError as error:
        # The shared allowance refused the fixture read. Football keeps its own handling.
        if sport != 'tennis' or not hasattr(error, 'deferred_by_budget'):
            raise
        receipt.update(status='HELD_BY_ALLOWANCE', errors=['MOVIODDS_ALLOWANCE'], requests=0, received_at=datetime.now(timezone.utc).isoformat())
        return [], receipt
    except (requests.RequestException, OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        reason = type(error).__name__
        receipt.update(status='SOURCE_FAILED', errors=[reason])
        record_failure(receipt, stage, reason)
        return [], receipt


def merge_football(payload, targets, *, days_ahead=7, **kwargs):
    # Pin the GK route as well as the shared default. The Australian board can
    # omit markets already priced on Bet365.com; never mix regions or relax
    # the market-specific freshness guard.
    if not targets and (kwargs.get('force') or enabled('soccer')):
        # Nothing to price. The board alone only answers MAIN_LINES_ONLY, which would read as an outage.
        return copy.deepcopy(payload), {'source': 'moviodds_bet365', 'source_site': 'com', 'status': 'NO_TARGETS',
                                        'requests': 0, 'market_count': 0, 'errors': []}
    events, receipt = capture('soccer', targets=targets, days_ahead=days_ahead, site='com', verify_goalkeepers=True, **kwargs)
    # Retain existing books. If another route supplies Bet365 for the same event,
    # retain that whole book instead of mixing timestamps/contracts or duplicating.
    result = copy.deepcopy(payload)
    for e in events:
        existing = [x for x in result if str(x.get('id')) == str(e['id'])]
        if not existing:
            result.append(e)
        elif len(existing) == 1 and not any(b.casefold() == 'bet365' for b in existing[0].get('bookmakers', {})):
            existing[0].setdefault('bookmakers', {}).update(e['bookmakers'])
            existing[0].setdefault('urls', {}).update(e['urls'])
    return result, receipt


def refresh_headed(root, payload, now=None):
    """One bounded price read on the existing Skyline publication cycle.

    The independent hourly GK job can precede lineup publication by more than
    the price lifetime. Refresh here rather than relaxing the freshness rule.
    This writes only a separate price snapshot, never forecasts or results.
    """
    from aerial_market_capture import retain_headed_markets
    now = now or datetime.now(timezone.utc)
    leagues = {'Premier League':'england-premier-league','Serie A':'italy-serie-a',
               'Bundesliga':'germany-bundesliga','La Liga':'spain-la-liga','Ligue 1':'france-ligue-1'}
    targets = []
    for f in payload.get('fixtures', []):
        teams=f.get('teams', []);start=utc(f.get('kickoff'))
        if (f.get('competition') not in leagues or f.get('state') not in ('expected','confirmed')
                or len(teams)!=2 or not start or not now+timedelta(minutes=5)<start<=now+timedelta(hours=30)):
            continue
        targets.append({'id':'aerial:'+str(f['id']),'home':teams[0]['name'],'away':teams[1]['name'],
                        'date':f['kickoff'],'league':{'slug':leagues[f['competition']]}})
    folder=Path(root)/'data/aerial/moviodds';folder.mkdir(parents=True,exist_ok=True)
    if targets:
        events, receipt=capture('soccer',targets=targets,days_ahead=2,raw_path=folder/'latest.json.gz')
    else:
        events, receipt=[], {'source':'moviodds_bet365','status':'NO_ELIGIBLE_FIXTURES','requests':0,'errors':[]}
    retain_headed_markets(folder/'prices.json',events,{},now.isoformat())
    receipt['generated_at']=now.isoformat()
    receipt['headed_quotes']=sum(len(m['odds']) for e in events for m in e['bookmakers']['Bet365']
                                  if m['name']=='Player Headed Shots on Target')
    temp=folder/'status.tmp';temp.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    temp.replace(folder/'status.json')
    return receipt

