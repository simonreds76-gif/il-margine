"""Level, round and tournament for every published Atlas match.

The results archive settles each match, so its tournament and round come from there:
ATP by winner, loser, tournament, score and date; Challenger by the fingerprint that
already is the published match ID. Every published match must resolve exactly once.
"""
import csv
import json
import re
import unicodedata
from collections import defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path

LEVELS = ['slam', 'masters', 'finals', 'tour']
CHALLENGER_ID = 13  # 'ch-' and 10 characters: unique, and half the file size


def plain(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value.casefold().replace('ø', 'o')) if c.isalnum())


def rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


def level(tour):
    if tour['rank'] == '4':
        return 'slam'
    if 'ATP Finals' in tour['name'] and 'Next Gen' not in tour['name']:
        return 'finals'
    return 'masters' if tour['rank'] == '3' else 'tour'


def label(name, slam=False):
    event, _, city = name.partition(' - ')
    return event if slam or not city else f'{city} · {event}'


def challenger_event(name):
    city = re.sub(r'\s*\d*\s*Challenger$', '', name).strip()
    return plain(city), city


class Table:
    def __init__(self):
        self.index, self.values = {}, []

    def add(self, key, text):
        if key not in self.index:
            self.index[key] = len(self.values)
            self.values.append([key, text])
        return self.index[key]


def build(native, atp, challenger, families):
    """atp: dicts with id, date, winner, loser, event, score. challenger: published IDs."""
    native = Path(native)
    tours = {r['id']: r for r in rows(native / 'tours_atp.csv') if r['date'] >= '2020-12-15' and r['rank'] in ('1', '2', '3', '4')}
    names = {r['id']: plain(r['name']) for r in rows(native / 'players_atp.csv')}
    wanted = set(challenger)
    by_result, by_id = defaultdict(list), {}
    for g in rows(native / 'games_atp.csv'):
        tour = tours.get(g['tour_id'])
        if not tour or g['date'] < '2020-12-31' or g['winner_id'] not in names or g['loser_id'] not in names:
            continue
        if tour['rank'] == '1':
            key = json.dumps([g['tour_id'], g['round_id'], g['winner_id'], g['loser_id'], g['date']], ensure_ascii=False, separators=(',', ':'))
            match_id = 'ch-' + sha256(key.encode()).hexdigest()[:20]
            if match_id in wanted:
                by_id[match_id] = (tour, int(g['round_id']))
        else:
            by_result[names[g['winner_id']], names[g['loser_id']], tour['name'], g['result']].append((g['date'], tour, int(g['round_id'])))
    family = {alias: f for f in families for alias in f['aliases']}
    events, matches = Table(), []
    for m in atp:
        found = [(tour, number) for day, tour, number in by_result[plain(m['winner']), plain(m['loser']), m['event'], m['score']]
                 if abs((date.fromisoformat(day) - date.fromisoformat(m['date'])).days) <= 1]
        if len(found) != 1:
            raise ValueError(f"{m['id']} has {len(found)} results in the archive; tournaments and rounds not updated")
        tour, number = found[0]
        kind, known = level(tour), family.get(m['event'])
        key = known['familyId'] if known else plain(m['event'])
        matches.append([m['id'], LEVELS.index(kind), number, events.add(key, label(known['name'] if known else m['event'], kind == 'slam'))])
    lower, lower_events = [], Table()
    for match_id in challenger:
        if match_id not in by_id:
            raise ValueError(f'{match_id} is not in the results archive; tournaments and rounds not updated')
        tour, number = by_id[match_id]
        lower.append([match_id[:CHALLENGER_ID], 0, number, lower_events.add(*challenger_event(tour['name']))])
    if len({m[0] for m in lower}) != len(lower):
        raise ValueError('Two Challenger matches share a short ID')
    return {'atp': dict(schema=1, tour='atp', idLength=0, levels=LEVELS, events=events.values, matches=matches),
            'challenger': dict(schema=1, tour='challenger', idLength=CHALLENGER_ID, levels=['challenger'], events=lower_events.values, matches=lower)}


def published(root):
    """The published ATP matches with event and score, and the Challenger IDs."""
    root = Path(root)
    read = lambda path: json.loads((root / path).read_text(encoding='utf-8'))
    release = read('src/data/return-atlas-release.json')
    index = read('public/' + release['indexUrl'][1:])
    detail = {}
    for player in index['players']:
        for match_id, event, score in read(f"public/{release['detailsBase'][1:]}/{player['id']}.json")['matches']:
            detail[match_id] = (event, score)
    atp = [dict(id=m[0], date=m[1], winner=index['players'][m[2 + m[6]]]['name'], loser=index['players'][m[3 - m[6]]]['name'],
                event=detail[m[0]][0], score=detail[m[0]][1]) for m in index['matches']]
    lower = read('public/' + read('src/data/challenger-atlas-release.json')['indexUrl'][1:])
    families = read('src/data/tennis-tournament-returns.json')['families']
    return atp, [m[0] for m in lower['matches']], families
