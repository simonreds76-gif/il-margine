"""Build the women's Return Atlas files from real results and real prices. No model.

Offline only: explicit input folders, never run from a web request.
Women's files only. Men's results and men's price rows are never read here,
because women's and men's result ids overlap.
"""
import argparse
import csv
import hashlib
import itertools
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

SURFACES = ['outdoor-hard', 'clay', 'grass', 'indoor-hard']
COURTS = {'1': 'outdoor-hard', '2': 'clay', '3': 'indoor-hard', '5': 'grass'}
LEVELS = ['slam', 'w1000', 'finals', 'tour', '125']
MAIN_ROUNDS = {4, 5, 6, 7, 8, 9, 10, 12}
FINAL_ROUND = 12
OUT = re.compile(r'united cup|billie jean king|fed cup|olympic|exhibition|juniors|hopman', re.I)
ITF = re.compile(r'^\s*(W\d+\b|\$?\d+K\b|ITF\b)', re.I)
ARCHIVE_SURFACES = {'dur': 'outdoor-hard', 'terre battue': 'clay', 'gazon': 'grass'}
SOURCES = ['Pinnacle closing price (Valuebetennis)', 'Pinnacle archived price (Tennis-Data, no clock time)']
BOOKS = {
    'pinnacle': {'label': 'Pinnacle', 'kind': 'Closing price: the last price recorded before the match',
                 'source': 'Valuebetennis; gaps filled from Tennis-Data, which has no clock time'},
    'bet365': {'label': 'Bet365', 'kind': 'Closing price, with no clock time on the row', 'source': 'Tennis-Data'},
}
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
    event_names = set()
    for g in games:
        tour, kind = kinds.get(g['tour_id'], (None, None))
        if not kind or not first_day <= g['date'] <= as_of or int(g['round_id']) not in MAIN_ROUNDS:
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
                           by_names=by_names, by_day=by_day, event_names=event_names)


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


def join_archive(rows, found):
    """Pinnacle prices for women's rows only, joined to one exact result each."""
    rejects, joined = Counter(), []
    source_to_player, player_to_source = defaultdict(set), defaultdict(set)
    for r in rows:
        if r['genre'] != 'wta' or norm(r['tournoi']) not in found.event_names:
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
        hits = [f for f in found.by_names.get((norm(r['tournoi']), r['tour'], norm(winner), norm(loser)), ())
                if near(f['date'], day) and f['sets'] in (played, other_way)]
        if len(hits) != 1:
            rejects['no_exact_result' if not hits else 'unclear_fixture'] += 1
            continue
        fixture = hits[0]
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


def slug(value):
    text = unicodedata.normalize('NFKD', value).lower().replace('ø', 'o')
    return re.sub(r'[^a-z0-9]+', '-', ''.join(c for c in text if not unicodedata.combining(c))).strip('-')


def build_index(kind, found, closing, book, players, as_of, families=None):
    """One public file for one tour. Only priced matches are listed; every completed match is counted."""
    families = families or {}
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
    eligible = Counter()

    def player(pid):
        if pid not in player_index:
            name = found.players[pid]['name']
            player_index[pid] = len(roster)
            roster.append({'id': 'wta-' + pid, 'name': name, 'country': country.get(pid, ''), 'index': len(roster),
                           'initials': ''.join(part[0] for part in name.split()[:2])})
        return player_index[pid]

    listed = []
    for key, f in sorted(found.fixtures.items(), key=lambda item: (item[1]['date'], item[0])):
        if f['kind'] != kind:
            continue
        year = f['date'][:4]
        coverage[year]['completed'] += 1
        first, second = sorted((f['winner'], f['loser']), key=int)
        archive, sheet = closing.get(key), book.get(key, {})
        pinnacle, source = (archive['close'], 0) if archive else (sheet.get('pinnacle'), 1)
        bet365, opening = sheet.get('bet365'), (archive or {}).get('open')
        if not pinnacle and not bet365:
            continue
        if pinnacle:
            coverage[year]['pinnacle'] += 1
            coverage[year]['pinnacleArchive' if source else 'pinnacleClose'] += 1
            spans['pinnacle'].append(f['date'])
        if bet365:
            coverage[year]['bet365'] += 1
            spans['bet365'].append(f['date'])
        listed.append((f, first, second))
        take = lambda prices: [prices[first], prices[second]] if prices else [None, None]
        matches.append(['w-' + hashlib.sha256(json.dumps(key).encode()).hexdigest()[:16], f['date'], player(first), player(second),
                        0 if f['winner'] == first else 1, edition_index[f['tour_id']], f['round'], scores.setdefault(f['result'], len(scores)),
                        *take(pinnacle), *take(opening), *take(bet365), source if pinnacle else None])
    for f in found.fixtures.values():
        if f['kind'] == kind:
            for pid in (f['winner'], f['loser']):
                if pid in player_index:
                    eligible[player_index[pid], f['date'][:4], SURFACES.index(f['surface'])] += 1
    if len({m[0] for m in matches}) != len(matches):
        raise ValueError('Duplicate public match id')
    books = {name: {**BOOKS[name], 'first': min(days), 'last': max(days), 'matches': len(days)} for name, days in spans.items()}
    if 'pinnacle' in books and not any(c['pinnacleArchive'] for c in coverage.values()):
        books['pinnacle']['source'] = 'Valuebetennis'
    void = {year: found.counts[kind][year]['void'] for year in coverage}
    metadata = {'tour': 'WTA' if kind == 'main' else 'WTA 125', 'matches': len(matches), 'players': len(roster),
                'years': sorted(int(y) for y in coverage), 'through': max((m[1] for m in matches), default=None),
                'resultsThrough': max((f['date'] for f in found.fixtures.values() if f['kind'] == kind), default=None), 'checkedAt': as_of,
                'coverage': {y: {'completed': c['completed'], 'pinnacle': c['pinnacle'], 'pinnacleClose': c['pinnacleClose'],
                                 'pinnacleArchive': c['pinnacleArchive'], 'bet365': c['bet365'], 'void': void[y]} for y, c in sorted(coverage.items())},
                'books': books}
    return {'schema': 1, 'tour': metadata['tour'], 'metadata': metadata, 'players': roster, 'surfaces': SURFACES, 'levels': LEVELS,
            'sources': SOURCES, 'editions': edition_rows, 'scores': list(scores), 'matches': matches,
            'eligible': [[p, int(y), s, n] for (p, y, s), n in sorted(eligible.items())]}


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


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('oncourt', 'archive', 'workbooks', 'site-root', 'audit-dir', 'as-of'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--first-day', default='2022-01-01')
    args = parser.parse_args()
    oncourt, site, audit_dir = Path(args.oncourt), Path(args.site_root), Path(args.audit_dir)
    receipt = json.loads((oncourt / 'extraction-status.json').read_text(encoding='utf-8'))
    if receipt['state'] != 'VERIFIED':
        raise ValueError('Results export is not verified')
    files = [oncourt / name for name in ('games_wta.csv', 'tours_wta.csv', 'players_wta.csv')]
    for path in files:
        if sha(path) != receipt['exports'][path.name]['sha256']:
            raise ValueError('Results export changed since it was verified: ' + path.name)
    players = list(read_csv(files[2]))
    found = read_results(read_csv(files[0]), list(read_csv(files[1])), players, args.first_day, args.as_of)
    years = range(int(args.first_day[:4]), int(args.as_of[:4]) + 1)
    archives = [Path(args.archive) / f'{year}.csv' for year in years]
    closing, archive_rejects = join_archive((r for path in archives for r in read_csv(path, ';') if r['date'][:10] <= args.as_of), found)
    workbooks = [Path(args.workbooks) / f'wta-{year}.xlsx' for year in years]
    book, workbook_rejects = join_workbook((r for path in workbooks if path.exists() for r in read_workbook(path)), found)
    families_path = site / 'config/wta-tournament-families.json'
    families = {alias: (group['id'], group['name']) for group in json.loads(families_path.read_text(encoding='utf-8'))['groups']
                for alias in group['events']} if families_path.exists() else {}
    indexes = {kind: build_index(kind, found, closing, book, players, args.as_of, families) for kind in ('main', '125')}
    contents = {kind: compact(index) for kind, index in indexes.items()}
    for content in contents.values():
        check_public_text(content.decode())
    through = max(index['metadata']['through'] for index in indexes.values())
    version = through.replace('-', '') + '-' + hashlib.sha256(contents['main'] + contents['125']).hexdigest()[:12]
    base = f'/return-atlas/wta/data/{version}'
    out = site / 'public' / base.lstrip('/')
    out.mkdir(parents=True, exist_ok=True)
    names = {'main': 'main.json', '125': 'wta125.json'}
    for kind, content in contents.items():
        (out / names[kind]).write_bytes(content)
    pointer = {'version': version, 'checkedAt': args.as_of, 'resultsVerifiedAt': receipt['completed_at'],
               'tours': {kind: {'indexUrl': f'{base}/{names[kind]}', 'bytes': len(contents[kind]), **indexes[kind]['metadata']} for kind in indexes}}
    (site / 'src/data').mkdir(parents=True, exist_ok=True)
    (site / 'src/data/wta-atlas-release.json').write_text(json.dumps(pointer, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    audit_dir.mkdir(parents=True, exist_ok=True)
    audit = {'inputs': {str(p): sha(p) for p in [*files, *archives, *(w for w in workbooks if w.exists())]}, 'version': version,
             'archiveRejects': dict(archive_rejects), 'workbookRejects': dict(workbook_rejects),
             'results': {kind: {year: dict(c) for year, c in sorted(found.counts[kind].items())} for kind in found.counts},
             'outputs': {names[kind]: hashlib.sha256(contents[kind]).hexdigest() for kind in contents}}
    (audit_dir / 'wta-returns-audit.json').write_text(json.dumps(audit, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({'version': version, **{kind: {'matches': i['metadata']['matches'], 'players': i['metadata']['players'],
                                                   'coverage': i['metadata']['coverage']} for kind, i in indexes.items()},
                      'archiveRejects': dict(archive_rejects), 'workbookRejects': dict(workbook_rejects)}, indent=1))


if __name__ == '__main__':
    main()
