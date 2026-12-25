"""Build the women's Return Atlas files from real results and real prices. No model.

Offline only: explicit input folders, never run from a web request.
Women's files only. Men's results and men's price rows are never read here,
because women's and men's result ids overlap.
"""
import argparse
import csv
import gzip
import hashlib
import itertools
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

SURFACES = ['outdoor-hard', 'clay', 'grass', 'indoor-hard']
COURTS = {'1': 'outdoor-hard', '2': 'clay', '3': 'indoor-hard', '5': 'grass'}
LEVELS = ['slam', 'w1000', 'finals', 'tour', '125']
MAIN_ROUNDS = {4, 5, 6, 7, 8, 9, 10, 12}
FINAL_ROUND = 12
# The price source cuts event names at 45 characters: 'Grand Prix De SAR La Princesse Lalla Meryem -'.
SOURCE_NAME_LIMIT = 45
OUT = re.compile(r'united cup|billie jean king|fed cup|olympic|exhibition|juniors|hopman', re.I)
ITF = re.compile(r'^\s*(W\d+\b|\$?\d+K\b|ITF\b)', re.I)
ARCHIVE_SURFACES = {'dur': 'outdoor-hard', 'terre battue': 'clay', 'gazon': 'grass'}
SOURCES = ['Pinnacle closing price (Valuebetennis)', 'Pinnacle archived price (Tennis-Data, no clock time)']
BOOKS = {
    'pinnacle': {'label': 'Pinnacle', 'kind': 'Closing price: the last price recorded before the match',
                 'source': 'Valuebetennis; gaps filled from Tennis-Data, which has no clock time'},
    'bet365': {'label': 'Bet365', 'kind': 'Closing price, with no clock time on the row', 'source': 'Tennis-Data'},
}
# A Bet365 price comes from the saved Tennis-Data files (up to 2026) or from our own recordings, taken three times a day.
SAVED, RECORDED = 0, 1
RECORDED_WITHIN = timedelta(hours=24)
# Names that must never be published, kept as sha256 of the lower-case word so this file does not spell them.
BANNED = frozenset({'800684ad40e63f2f8bcffb35fc8984d1aa5d9a80d2d13677063628b371fe664a'})


def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value).replace('ø', 'o')).lower() if c.isalnum())


def sets(score):
    """Set scores as (winner games, loser games), or None when the match did not finish."""
    if re.search(r'ret|w/o|walk|def|abn|cancel|\[', score or '', re.I):
        return None
    score = re.sub(r'\(\d+\)', '', score or '').strip()
    if not re.fullmatch(r'\d+-\d+(?:\s+\d+-\d+)*', score):
        return None
    return tuple(tuple(map(int, part.split('-'))) for part in score.split())


def complete(score):
    """A finished best-of-three match. Retirements and walkovers are void."""
    played = sets(score)
    if not played:
        return False
    wins = [0, 0]
    for a, b in played:
        hi, lo = max(a, b), min(a, b)
        if max(wins) >= 2 or not ((hi == 6 and lo <= 4) or (hi == 7 and lo in (5, 6))):
            return False
        wins[a < b] += 1
    return wins[0] == 2 and wins[1] < 2


def tour_kind(tour):
    """'main' for the WTA main tour, '125' for WTA 125, None for everything left out."""
    if OUT.search(tour['name']):
        return None
    if tour['rank'] in ('2', '3', '4'):
        return 'main'
    if tour['rank'] == '1' and not ITF.search(tour['name']):
        return '125'
    return None


def level(tour):
    if tour['rank'] == '4':
        return 'slam'
    if tour['rank'] == '3':
        return 'finals' if re.match(r'WTA (Finals|Elite Trophy)', tour['name']) else 'w1000'
    return 'tour' if tour['rank'] == '2' else '125'


def read_results(games, tours, players, first_day, as_of):
    """Completed women's main-draw singles, keyed by the exact result record."""
    everyone = {p['id']: p for p in players}
    singles = {i: p for i, p in everyone.items() if p['name'] and '/' not in p['name']}
    kinds = {t['id']: (t, tour_kind(t)) for t in tours}
    fixtures, editions = {}, {}
    counts = defaultdict(lambda: defaultdict(Counter))
    by_names, by_day = defaultdict(list), defaultdict(list)
    qualifying = defaultdict(list)
    event_names, event_titles = set(), set()
    for g in games:
        tour, kind = kinds.get(g['tour_id'], (None, None))
        if not kind or not first_day <= g['date'] <= as_of:
            continue
        if int(g['round_id']) not in MAIN_ROUNDS:
            qualifying[frozenset((g['winner_id'], g['loser_id']))].append(g['date'])
            continue
        winner, loser = g['winner_id'], g['loser_id']
        if any('/' in everyone.get(i, {'name': ''})['name'] for i in (winner, loser)):
            continue
        tally = counts[kind][g['date'][:4]]
        surface = COURTS.get(tour['court_id'])
        if winner not in singles or loser not in singles or winner == loser:
            tally['unknown_player'] += 1
            continue
        if not surface:
            tally['unknown_surface'] += 1
            continue
        event_names.add(norm(tour['name']))
        event_titles.add(tour['name'])
        edition = editions.setdefault(g['tour_id'], {
            'id': g['tour_id'], 'event': tour['name'], 'kind': kind, 'level': level(tour), 'surface': surface,
            'year': int(tour['date'][:4]), 'first': g['date'], 'last': g['date'], 'completed': 0, 'void': 0, 'finalPlayed': False})
        edition['first'], edition['last'] = min(edition['first'], g['date']), max(edition['last'], g['date'])
        if int(g['round_id']) == FINAL_ROUND:
            edition['finalPlayed'] = True
        if not complete(g['result']):
            tally['void'] += 1
            edition['void'] += 1
            continue
        key = (g['tour_id'], g['round_id'], winner, loser, g['date'])
        if key in fixtures:
            raise ValueError('The same result appears twice: ' + repr(key))
        fixture = {'key': key, 'tour_id': g['tour_id'], 'round': int(g['round_id']), 'winner': winner, 'loser': loser,
                   'date': g['date'], 'result': g['result'], 'sets': sets(g['result']), 'kind': kind, 'surface': surface}
        fixtures[key] = fixture
        tally['completed'] += 1
        edition['completed'] += 1
        by_names[(norm(tour['name']), g['round_id'], norm(singles[winner]['name']), norm(singles[loser]['name']))].append(fixture)
        by_day[g['date']].append(fixture)
    return SimpleNamespace(fixtures=fixtures, editions=editions, counts=counts, players=singles,
                           by_names=by_names, by_day=by_day, qualifying=qualifying, event_names=event_names, event_titles=event_titles)


def pair(first, second):
    try:
        values = [float(str(first).replace(',', '.')), float(str(second).replace(',', '.'))]
    except (TypeError, ValueError):
        return None
    return values if all(math.isfinite(v) and 1 < v < 1001 for v in values) else None


def suspect_close(opening, closing):
    """A large late move to a near-certain price needs a human check before it is shown."""
    if not opening or not closing:
        return False
    chance = lambda values: values[1] / sum(values)
    return min(closing) < 1.10 and abs(chance(opening) - chance(closing)) > .20


def near(day, other, days=3):
    """The price source dates some rounds up to three days from the results file. Same event, round, players and score decide."""
    return abs((date.fromisoformat(day) - date.fromisoformat(other)).days) <= days


def event_keys(name, found, other_names):
    """The results-file events a price row's event name may stand for. Exact names only, never a near match."""
    names = [name, *other_names.get(name, ())]
    cut = False
    if len(name) == SOURCE_NAME_LIMIT and norm(name) not in found.event_names:
        whole = [title for title in found.event_titles if title.startswith(name)]
        if len(whole) == 1:
            names, cut = whole, True
    return [key for key in dict.fromkeys(norm(n) for n in names) if key in found.event_names], cut


def join_archive(rows, found, other_names=None):
    """Pinnacle prices for women's rows only, joined to one exact result each."""
    rejects, joined = Counter(), []
    source_to_player, player_to_source = defaultdict(set), defaultdict(set)
    known = {}
    for r in rows:
        if r['genre'] != 'wta':
            continue
        if r['tournoi'] not in known:
            known[r['tournoi']] = event_keys(r['tournoi'], found, other_names or {})
        events, cut = known[r['tournoi']]
        if not events:
            continue
        if int(r['tour']) < 4:
            rejects['qualifying'] += 1
            continue
        a, b, win = r['joueur1_id'], r['joueur2_id'], r['vainqueur_id']
        if win not in (a, b) or a == b:
            rejects['no_winner'] += 1
            continue
        first_won = win == a
        winner, loser = (r['joueur1'], r['joueur2']) if first_won else (r['joueur2'], r['joueur1'])
        played = sets(r['score'])
        other_way = tuple((y, x) for x, y in played) if played else None
        day = r['date'][:10]
        hits = [f for event in events for f in found.by_names.get((event, r['tour'], norm(winner), norm(loser)), ())
                if near(f['date'], day) and f['sets'] in (played, other_way)]
        if len(hits) != 1:
            rejects['no_exact_result' if not hits else 'unclear_fixture'] += 1
            continue
        fixture = hits[0]
        if cut:
            rejects['note_event_name_cut_short'] += 1
        surface = 'indoor-hard' if r['surface'].startswith('dur int') else ARCHIVE_SURFACES.get(r['surface'])
        if surface != fixture['surface']:
            # The surface shown is always the results file's. The price row's label is never used.
            rejects['note_surface_label_differs'] += 1
        ids = (fixture['winner'], fixture['loser']) if first_won else (fixture['loser'], fixture['winner'])
        for source_id, player_id in zip((a, b), ids):
            source_to_player[source_id].add(player_id)
            player_to_source[player_id].add(source_id)
        closing = pair(r['cote1_cloture'], r['cote2_cloture'])
        opening = pair(r['cote1_ouverture'], r['cote2_ouverture'])
        if not closing:
            rejects['no_closing_price'] += 1
            continue
        if suspect_close(opening, closing):
            rejects['suspect_closing_price'] += 1
            continue
        joined.append((fixture['key'], (a, b), ids, closing, opening, r['match_id'], r['date']))
    seen = Counter(j[0] for j in joined)
    prices = {}
    for key, source_ids, ids, closing, opening, match_id, stamp in joined:
        if any(len(source_to_player[s]) != 1 for s in source_ids):
            rejects['unclear_player'] += 1
            continue
        if seen[key] != 1:
            rejects['duplicate_fixture'] += 1
            continue
        prices[key] = {'close': dict(zip(ids, closing)), 'sourceId': match_id, 'time': stamp}
        if opening:
            prices[key]['open'] = dict(zip(ids, opening))
    rejects.update({'note_two_source_ids_one_player': sum(len(v) > 1 for v in player_to_source.values())} if any(
        len(v) > 1 for v in player_to_source.values()) else {})
    return prices, rejects


@lru_cache(maxsize=200000)
def short_name_fits(short, full):
    """'Haddad Maia B.' fits 'Beatriz Haddad Maia'. Used only with a second name, date and score."""
    parts = str(short).replace('-', ' ').split()
    if len(parts) < 2:
        return False
    initials, surname = norm(parts[-1]), norm(' '.join(parts[:-1]))
    names = [norm(x) for x in re.findall(r'[^\W\d_]+', unicodedata.normalize('NFKD', full), re.UNICODE) if norm(x)]
    if not initials or len(names) < 2 or initials[0] != names[0][0]:
        return False
    tails = names[1:]
    return any(surname == ''.join(chunk) for n in range(1, len(tails) + 1) for chunk in itertools.combinations(tails, n))


def join_workbook(rows, found):
    """Bet365 and Pinnacle prices from the main-tour workbooks, one exact result each."""
    rejects, joined = Counter(), []
    names = found.players
    for r in rows:
        if r.get('Comment') != 'Completed':
            rejects['not_completed'] += 1
            continue
        day = str(r['Date'])[:10]
        window = [(date.fromisoformat(day) + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
        hits = [f for d in window for f in found.by_day.get(d, ()) if f['kind'] == 'main'
                and short_name_fits(r['Winner'], names[f['winner']]['name']) and short_name_fits(r['Loser'], names[f['loser']]['name'])]
        if len(hits) != 1:
            rejects['no_fixture' if not hits else 'unclear_fixture'] += 1
            continue
        fixture = hits[0]
        try:
            played = tuple((int(r[f'W{i}']), int(r[f'L{i}'])) for i in range(1, 4) if r.get(f'W{i}') is not None and r.get(f'L{i}') is not None)
        except (TypeError, ValueError):
            played = None
        if played != fixture['sets']:
            rejects['score_differs'] += 1
            continue
        found_prices = {}
        for book, w, l in (('bet365', 'B365W', 'B365L'), ('pinnacle', 'PSW', 'PSL')):
            values = pair(r.get(w), r.get(l))
            if values:
                found_prices[book] = {fixture['winner']: values[0], fixture['loser']: values[1]}
        if not found_prices:
            rejects['no_price'] += 1
            continue
        joined.append((fixture['key'], found_prices))
    seen = Counter(j[0] for j in joined)
    prices = {}
    for key, found_prices in joined:
        if seen[key] != 1:
            rejects['duplicate_fixture'] += 1
            continue
        prices[key] = found_prices
    return prices, rejects


def name_orders(name):
    """One name written in either order: 'Iga Swiatek' or 'Swiatek Iga'. Whole names only, never initials."""
    words = [norm(w) for w in re.split(r'[\s-]+', str(name)) if norm(w)]
    return {''.join(words), ''.join(words[1:] + words[:1]), ''.join(words[-1:] + words[:-1])} if len(words) > 1 else set()


def moment(value):
    stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def join_recordings(rows, found):
    """The last Bet365 price we recorded before each main-tour match, joined to one exact result.

    A price saved after any start time the match was ever listed with is not used: it may be a match in progress.
    """
    rejects, joined = Counter(), []
    events = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r['bookmaker'] == 'Bet365' and r['market'] == 'ML' and str(r.get('suspended') or '').lower() != 'true':
            events[r['event_id']][moment(r['captured_at'])].append(r)
    for captures in events.values():
        start, last = None, None
        for taken in sorted(captures):
            quotes = captures[taken]
            listed = min(moment(q['kickoff_utc']) for q in quotes)
            start = min(start, listed) if start else listed
            if taken >= start:
                break
            home, away = quotes[0]['home'], quotes[0]['away']
            sides = {side: {q['price'] for q in quotes if q['side'] == side} for side in (home, away)}
            prices = pair(*(next(iter(values)) for values in sides.values())) if [len(v) for v in sides.values()] == [1, 1] else None
            if prices and 1 <= sum(1 / p for p in prices) <= 1.25:
                last = (taken, home, away, prices)
        if not last:
            rejects['no_price_before_the_start'] += 1
            continue
        taken, home, away, prices = last
        if start - taken > RECORDED_WITHIN:
            rejects['recorded_too_early'] += 1
            continue
        first, second = name_orders(home), name_orders(away)
        window = [(start.date() + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
        hits = []
        for f in (f for d in window for f in found.by_day.get(d, ()) if f['kind'] == 'main'):
            names = {i: norm(found.players[i]['name']) for i in (f['winner'], f['loser'])}
            for one, two in ((f['winner'], f['loser']), (f['loser'], f['winner'])):
                if names[one] in first and names[two] in second:
                    hits.append((f, {one: prices[0], two: prices[1]}))
        if len(hits) != 1:
            rejects['no_fixture' if not hits else 'unclear_fixture'] += 1
            continue
        fixture, priced = hits[0]
        if any(day in window for day in found.qualifying.get(frozenset((fixture['winner'], fixture['loser'])), ())):
            rejects['also_met_in_qualifying'] += 1
            continue
        joined.append((fixture['key'], priced))
    seen = Counter(key for key, _ in joined)
    rejects.update({'duplicate_fixture': sum(n for n in seen.values() if n > 1)} if any(n > 1 for n in seen.values()) else {})
    return {key: priced for key, priced in joined if seen[key] == 1}, rejects


def long_day(value):
    stamp = date.fromisoformat(value)
    return f'{stamp.day} {stamp:%B %Y}'


def bet365_note(days):
    """What the pages say about Bet365 prices. `days` maps SAVED and RECORDED to the match days each one covers."""
    if not days.get(RECORDED):
        return {}
    ours = 'the last odds we recorded before the match'
    if not days.get(SAVED):
        return {'kind': ours[0].upper() + ours[1:], 'source': 'our own recordings'}
    return {'kind': f'To {long_day(max(days[SAVED]))}: closing price, with no clock time on the row. From {long_day(min(days[RECORDED]))}: {ours}',
            'source': 'Tennis-Data, then our own recordings'}


def slug(value):
    text = unicodedata.normalize('NFKD', value).lower().replace('ø', 'o')
    return re.sub(r'[^a-z0-9]+', '-', ''.join(c for c in text if not unicodedata.combining(c))).strip('-')


NEW_MATCH_LIMIT = 400


def match_id(fixture):
    """Event, round and the two players. Not the date: the results file sometimes moves a match by a day."""
    pair_ids = sorted((fixture['winner'], fixture['loser']), key=int)
    return 'w-' + hashlib.sha256(json.dumps([fixture['tour_id'], fixture['round'], *pair_ids]).encode()).hexdigest()[:16]


def published_matches(index):
    """What one public file already says about each match: winner, prices and where each price came from."""
    players = index['players']
    return {row[0]: {'winner': players[row[2] if row[4] == 0 else row[3]]['id'], 'pinnacle': row[8:10] if row[8] is not None else None,
                     'open': row[10:12] if row[10] is not None else None, 'bet365': row[12:14] if row[12] is not None else None,
                     'source': row[14], 'bet365Source': row[15] if len(row) > 15 else SAVED} for row in index['matches']}


def build_index(kind, found, closing, book, players, as_of, families=None, published=None, new_limit=NEW_MATCH_LIMIT,
                recorded=None):
    """One public file for one tour. Only priced matches are listed; every completed match is counted.

    With `published`, a price or a winner that is already public is never rewritten here. A price that
    differs at the source is kept as published and counted for review. A missing price may be added.
    """
    families = families or {}
    waiting = dict(published or {})
    country = {p['id']: p.get('country', '') for p in players}
    edition_rows, edition_index = [], {}
    for edition in sorted((e for e in found.editions.values() if e['kind'] == kind), key=lambda e: (e['first'], e['id'])):
        family, name = families.get(edition['event'], (slug(edition['event']), edition['event']))
        edition_index[edition['id']] = len(edition_rows)
        # The season is the year the event ends in: one that starts on 29 December belongs to January's season.
        edition_rows.append({k: edition[k] for k in ('id', 'event', 'surface', 'level', 'first', 'last', 'completed', 'void', 'finalPlayed')}
                            | {'year': int(edition['last'][:4]), 'family': family + '--' + edition['surface'], 'name': name})
    roster, player_index, scores, matches = [], {}, {}, []
    coverage = defaultdict(Counter)
    spans = defaultdict(list)
    recorded, bet365_days = recorded or {}, defaultdict(list)
    eligible = Counter()
    held = missing = added = 0

    def player(pid):
        if pid not in player_index:
            name = found.players[pid]['name']
            player_index[pid] = len(roster)
            roster.append({'id': 'wta-' + pid, 'name': name, 'country': country.get(pid, ''), 'index': len(roster),
                           'initials': ''.join(part[0] for part in name.split()[:2])})
        return player_index[pid]

    for key, f in sorted(found.fixtures.items(), key=lambda item: (item[1]['date'], item[0])):
        if f['kind'] != kind:
            continue
        year = f['date'][:4]
        coverage[year]['completed'] += 1
        first, second = sorted((f['winner'], f['loser']), key=int)
        take = lambda prices: [prices[first], prices[second]] if prices else None
        archive, sheet = closing.get(key), book.get(key, {})
        pinnacle, source = (take(archive['close']), 0) if archive else (take(sheet.get('pinnacle')), 1)
        opening = take((archive or {}).get('open'))
        bet365_by = {SAVED: take(sheet.get('bet365')), RECORDED: take(recorded.get(key))}
        bet365_source = SAVED if bet365_by[SAVED] else RECORDED
        bet365 = bet365_by[bet365_source]
        source = source if pinnacle else None
        mid = match_id(f)
        old = waiting.pop(mid, None)
        if old:
            if old['winner'] != 'wta-' + f['winner']:
                raise ValueError('A published winner changed in the results file; review before anything is published: ' + mid)
            differs = gone = False
            if old['pinnacle']:
                # Review only a price the source really shows: another price, or a better kind of price. A row that
                # cannot be matched today (an older copy with an unfinished score) says nothing about the price.
                gone = not pinnacle or source > old['source']
                differs = not gone and (pinnacle, source) != (old['pinnacle'], old['source'])
                # An opening price is only ever shown beside the closing price it came with.
                opening = old['open'] or (opening if old['source'] == 0 and pinnacle == old['pinnacle'] else None)
                pinnacle, source = old['pinnacle'], old['source']
            if old['bet365']:
                bet365_source = old['bet365Source']
                differs = differs or (bet365_by[bet365_source] is not None and bet365_by[bet365_source] != old['bet365'])
                bet365 = old['bet365']
            held += differs
            missing += gone
        if not pinnacle and not bet365:
            continue
        added += old is None
        if pinnacle:
            coverage[year]['pinnacle'] += 1
            coverage[year]['pinnacleArchive' if source else 'pinnacleClose'] += 1
            spans['pinnacle'].append(f['date'])
        if bet365:
            coverage[year]['bet365'] += 1
            spans['bet365'].append(f['date'])
            bet365_days[bet365_source].append(f['date'])
        both = lambda prices: prices or [None, None]
        matches.append([mid, f['date'], player(first), player(second), 0 if f['winner'] == first else 1, edition_index[f['tour_id']], f['round'],
                        scores.setdefault(f['result'], len(scores)), *both(pinnacle), *both(opening if pinnacle else None), *both(bet365), source,
                        # Written only for our own recordings: a row without it carries a saved Tennis-Data price or none.
                        *([RECORDED] if bet365 and bet365_source == RECORDED else [])])
    if waiting:
        raise ValueError(f'{len(waiting)} published match(es) are no longer in the results file as finished matches; review before anything is published')
    if published is not None and added > new_limit:
        raise ValueError(f'{added} new matches in one run; review the backfill before it is published')
    for f in found.fixtures.values():
        if f['kind'] == kind:
            for pid in (f['winner'], f['loser']):
                if pid in player_index:
                    eligible[player_index[pid], f['date'][:4], SURFACES.index(f['surface'])] += 1
    if len({m[0] for m in matches}) != len(matches):
        raise ValueError('Duplicate public match id')
    books = {name: {**BOOKS[name], 'first': min(days), 'last': max(days), 'matches': len(days)} for name, days in spans.items()}
    if 'bet365' in books:
        books['bet365'].update(bet365_note(bet365_days))
    if 'pinnacle' in books and not any(c['pinnacleArchive'] for c in coverage.values()):
        books['pinnacle']['source'] = 'Valuebetennis'
    void = {year: found.counts[kind][year]['void'] for year in coverage}
    metadata = {'tour': 'WTA' if kind == 'main' else 'WTA 125', 'matches': len(matches), 'players': len(roster),
                'years': sorted(int(y) for y in coverage), 'through': max((m[1] for m in matches), default=None),
                'resultsThrough': max((f['date'] for f in found.fixtures.values() if f['kind'] == kind), default=None),
                'coverage': {y: {'completed': c['completed'], 'pinnacle': c['pinnacle'], 'pinnacleClose': c['pinnacleClose'],
                                 'pinnacleArchive': c['pinnacleArchive'], 'bet365': c['bet365'], 'void': void[y]} for y, c in sorted(coverage.items())},
                'books': books}
    return {'schema': 1, 'tour': metadata['tour'], 'metadata': metadata, 'players': roster, 'surfaces': SURFACES, 'levels': LEVELS,
            'sources': SOURCES, 'editions': edition_rows, 'scores': list(scores), 'matches': matches,
            'eligible': [[p, int(y), s, n] for (p, y, s), n in sorted(eligible.items())],
            # Facts about this run, not about the data: build_release moves them to the pointer file.
            'run': {'newMatches': added if published is not None else 0, 'heldForReview': held,
                    'notFoundAtSource': missing}}


def check_public_text(text, banned=BANNED):
    for word in set(re.findall(r'[a-z]+', text.lower())):
        if hashlib.sha256(word.encode()).hexdigest() in banned:
            raise ValueError('A name that must not be published is in the output')


def read_csv(path, delimiter=','):
    if 'atp' in path.name.lower():
        raise ValueError('Men\'s file refused: ' + path.name)
    with path.open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream, delimiter=delimiter)


def read_workbook(path):
    import openpyxl
    if 'atp' in path.name.lower():
        raise ValueError('Men\'s file refused: ' + path.name)
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = iter(book.active.values)
    head = next(rows)
    for values in rows:
        row = dict(zip(head, values))
        if row.get('Winner') and row.get('Date'):
            yield row
    book.close()


def read_recording(path):
    if not path.name.endswith('-women.csv.gz'):
        raise ValueError('Not a women\'s recording: ' + path.name)
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as stream:
        yield from csv.DictReader(stream)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


POINTER = Path('src/data/wta-atlas-release.json')
DATA = Path('public/return-atlas/wta/data')
FILES = {'main': 'main.json', '125': 'wta125.json'}
FAMILIES = Path('config/wta-tournament-families.json')


def read_published(site):
    """The release this folder already holds, or None. Read from the files, never guessed."""
    pointer_path = site / POINTER
    if not pointer_path.exists():
        return None
    pointer = json.loads(pointer_path.read_text(encoding='utf-8'))
    indexes = {kind: json.loads((site / 'public' / pointer['tours'][kind]['indexUrl'].lstrip('/')).read_text(encoding='utf-8')) for kind in FILES}
    return pointer, indexes


def build_release(oncourt, archive_files, workbook_files, site, as_of, first_day='2022-01-01', audit_dir=None, rebuild=False,
                  new_limit=NEW_MATCH_LIMIT, recording_files=(), recorded_to=None):
    """Build both tours into `site` and say what changed. Used by hand and by the daily run.

    Without `rebuild`, anything already published in `site` is protected: see build_index.
    """
    oncourt, site = Path(oncourt), Path(site)
    receipt = json.loads((oncourt / 'extraction-status.json').read_text(encoding='utf-8'))
    if receipt.get('state') != 'VERIFIED':
        raise ValueError('Results export is not verified')
    files = [oncourt / name for name in ('games_wta.csv', 'tours_wta.csv', 'players_wta.csv')]
    for path in files:
        if sha(path) != receipt['exports'][path.name]['sha256']:
            raise ValueError('Results export changed since it was verified: ' + path.name)
    previous = None if rebuild else read_published(site)
    players = list(read_csv(files[2]))
    found = read_results(read_csv(files[0]), list(read_csv(files[1])), players, first_day, as_of)
    reviewed = json.loads((site / FAMILIES).read_text(encoding='utf-8')) if (site / FAMILIES).exists() else {'groups': []}
    families = {alias: (group['id'], group['name']) for group in reviewed['groups'] for alias in group['events']}
    closing, archive_rejects = join_archive((r for path in archive_files for r in read_csv(Path(path), ';') if r['date'][:10] <= as_of), found,
                                            reviewed.get('priceSourceNames', {}))
    book, workbook_rejects = join_workbook((r for path in workbook_files for r in read_workbook(Path(path))), found)
    recorded, recording_rejects = join_recordings((r for path in recording_files for r in read_recording(Path(path))), found)
    indexes = {kind: build_index(kind, found, closing, book, players, as_of, families,
                                 published_matches(previous[1][kind]) if previous else None, new_limit, recorded) for kind in FILES}
    runs = {kind: index.pop('run') for kind, index in indexes.items()}
    contents = {kind: compact(index) for kind, index in indexes.items()}
    for content in contents.values():
        check_public_text(content.decode())
    through = max((index['metadata']['through'] for index in indexes.values() if index['metadata']['through']), default=as_of)
    version = through.replace('-', '') + '-' + hashlib.sha256(contents['main'] + contents['125']).hexdigest()[:12]
    base = f'/return-atlas/wta/data/{version}'
    out = site / 'public' / base.lstrip('/')
    out.mkdir(parents=True, exist_ok=True)
    for kind, content in contents.items():
        target = out / FILES[kind]
        if target.exists() and target.read_bytes() != content:
            raise ValueError('A published version folder would change; nothing written')
        target.write_bytes(content)
    pointer = {'version': version, 'checkedAt': as_of, 'resultsVerifiedAt': receipt['completed_at'],
               'heldForReview': sum(r['heldForReview'] for r in runs.values()),
               # The newest Bet365 recording this run could read. The freshness row turns late when it stops moving.
               'bet365RecordedTo': recorded_to or (previous[0].get('bet365RecordedTo') if previous else None),
               'tours': {kind: {'indexUrl': f'{base}/{FILES[kind]}', 'bytes': len(contents[kind]), **indexes[kind]['metadata']} for kind in indexes}}
    (site / POINTER).parent.mkdir(parents=True, exist_ok=True)
    # Bytes, not text: the PC must write the same file as any other machine, with no changed line endings.
    (site / POINTER).write_bytes((json.dumps(pointer, ensure_ascii=False, indent=1) + '\n').encode('utf-8'))
    report = {'version': version, 'previousVersion': previous[0]['version'] if previous else None,
              'changed': not previous or previous[0]['version'] != version, 'checkedAt': as_of, 'through': through,
              'newMatches': sum(r['newMatches'] for r in runs.values()),
              'heldForReview': sum(r['heldForReview'] for r in runs.values()),
              'notFoundAtSource': sum(r['notFoundAtSource'] for r in runs.values()),
              'tours': {kind: {'matches': i['metadata']['matches'], 'players': i['metadata']['players'], 'coverage': i['metadata']['coverage']}
                        for kind, i in indexes.items()},
              'archiveRejects': dict(archive_rejects), 'workbookRejects': dict(workbook_rejects),
              'recordingRejects': dict(recording_rejects)}
    if audit_dir:
        Path(audit_dir).mkdir(parents=True, exist_ok=True)
        audit = {'inputs': {str(path): sha(Path(path)) for path in [*files, *archive_files, *workbook_files, *recording_files]}, **report,
                 'results': {kind: {year: dict(c) for year, c in sorted(found.counts[kind].items())} for kind in found.counts},
                 'outputs': {FILES[kind]: hashlib.sha256(contents[kind]).hexdigest() for kind in contents}}
        (Path(audit_dir) / 'wta-returns-audit.json').write_text(json.dumps(audit, indent=1) + '\n', encoding='utf-8')
    return report


def season_files(folder, name, first_year, last_year, need_all=True):
    """One file per season. A missing past season stops the run; the newest season may not exist yet."""
    paths = []
    for year in range(first_year, last_year + 1):
        path = Path(folder) / name.format(year=year)
        if path.exists():
            paths.append(path)
        elif need_all and year < last_year:
            raise ValueError('Season file missing: ' + path.name)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('oncourt', 'archive', 'workbooks', 'site-root', 'audit-dir', 'as-of'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--first-day', default='2022-01-01')
    parser.add_argument('--archive-name', default='{year}.csv', help='File name of one season in --archive')
    parser.add_argument('--rebuild', action='store_true', help='Reviewed rebuild: do not protect what is already published')
    args = parser.parse_args()
    first, last = int(args.first_day[:4]), int(args.as_of[:4])
    report = build_release(args.oncourt, season_files(args.archive, args.archive_name, first, last),
                           season_files(args.workbooks, 'wta-{year}.xlsx', first, last, need_all=False),
                           args.site_root, args.as_of, args.first_day, args.audit_dir, args.rebuild)
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
