"""Save opening odds beside the published Return Atlas. Published prices never change.

A match gets an opening price only when its published price is exactly the source's
closing price for the same two players, so both ends of a move come from one source.
"""
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

import atlas_match_context
from vbt_price_integrity import pair, suspicious_close

POINTER = Path('src/data/return-atlas-opening.json')
FOLDER = Path('public/return-atlas/opening')
FIRST_YEAR = 2022  # 2021 is published at opening odds: there is no later price to compare.


def join(index, rows):
    by_price = defaultdict(list)
    for row in rows:
        first, last = pair(row, 'ouverture'), pair(row, 'cloture')
        if not first or not last or suspicious_close(row):
            continue
        ids = ['vbt-' + row['joueur1_id'], 'vbt-' + row['joueur2_id']]
        day = date.fromisoformat(row['date'][:10])
        by_price[tuple(last)].append((day, ids, first))
        by_price[tuple(last[::-1])].append((day, ids[::-1], first[::-1]))
    players = [p['id'] for p in index['players']]
    joined = []
    for match in index['matches']:
        day = date.fromisoformat(match[1])
        if day.year < FIRST_YEAR:
            continue
        published = [players[match[2]], players[match[3]]]
        found = []
        for source_day, ids, first in by_price.get((float(match[4]), float(match[5])), ()):
            same = [a == b for a, b in zip(published, ids)]
            unknown = [not p.startswith('vbt-') for p in published]
            if abs((source_day - day).days) <= 1 and any(same) and all(s or u for s, u in zip(same, unknown)):
                found.append(first)
        if len(found) == 1:
            joined.append([match[0], *found[0]])
    return joined


def validate(old, new):
    current = {r[0]: r for r in new}
    if len(current) != len(new):
        raise ValueError('Duplicate opening price')
    changed = [r[0] for r in old if current.get(r[0]) != r]
    if changed:
        raise ValueError(f'{len(changed)} saved opening prices changed or disappeared: {changed[:5]}; review required')


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def save_file(root, name, data, previous):
    """Versioned by content. Keeps this copy and the one it replaces."""
    url = f'/return-atlas/opening/{name}-{hashlib.sha256(data).hexdigest()[:14]}.json'
    target = root / 'public' / url[1:]
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(data)
    keep = {target.name, Path(previous['url']).name if previous else target.name}
    for stale in target.parent.glob(f'{name}-*.json'):
        if stale.name not in keep:
            stale.unlink()
    return url


def write(root, tours, checked_at, context=None):
    root = Path(root)
    pointer_path = root / POINTER
    old = json.loads(pointer_path.read_text(encoding='utf-8')) if pointer_path.exists() else {}
    pointer = {}
    for tour, matches in tours.items():
        data = compact({'schema': 1, 'tour': tour, 'matches': matches})
        pointer[tour] = {'url': save_file(root, tour, data, old.get(tour)), 'matches': len(matches)}
    if context:
        pointer['context'] = {tour: {'url': save_file(root, f'context-{tour}', compact(value), old.get('context', {}).get(tour)),
                                     'matches': len(value['matches'])} for tour, value in context.items()}
    elif 'context' in old:
        pointer['context'] = old['context']
    if {k: v for k, v in old.items() if k != 'checkedAt'} == pointer:
        return old
    pointer['checkedAt'] = checked_at
    pointer_path.parent.mkdir(parents=True, exist_ok=True)
    pointer_path.write_bytes(compact(pointer) + b'\n')
    return pointer


def saved(root, tour):
    pointer = Path(root) / POINTER
    if not pointer.exists():
        return []
    url = json.loads(pointer.read_text(encoding='utf-8'))[tour]['url']
    return json.loads((Path(root) / 'public' / url[1:]).read_text(encoding='utf-8'))['matches']


def published_draw(row):
    # The source also holds ITF, women's and qualifying rows: too many for the PC's memory.
    return (row['genre'] == 'atp' and row['categorie'] in ('Main tour', 'Masters', 'Grand Chelem', 'Challenger')
            and int(row['tour']) >= 4)


def source_rows(cache, last_year):
    for year in range(FIRST_YEAR, last_year + 1):
        with (Path(cache) / f'valuebetennis-{year}.csv').open(encoding='utf-8-sig', newline='', errors='replace') as stream:
            yield from (r for r in csv.DictReader(stream, delimiter=';') if published_draw(r))


def build(root, cache, as_of, previous=None, native=None):
    """Read the archive in `root`, compare with `previous` (default: the same folder)."""
    root = Path(root)
    rows = list(source_rows(cache, int(as_of[:4])))
    tours = {}
    for tour, name in (('atp', 'return-atlas-release.json'), ('challenger', 'challenger-atlas-release.json')):
        release = json.loads((root / 'src/data' / name).read_text(encoding='utf-8'))
        index = json.loads((root / 'public' / release['indexUrl'][1:]).read_text(encoding='utf-8'))
        tours[tour] = join(index, rows)
        validate(saved(previous or root, tour), tours[tour])
    # The publisher keeps the results export beside its odds cache.
    native = Path(native) if native else Path(cache).parent / 'candidate/oncourt'
    context = atlas_match_context.build(native, *atlas_match_context.published(root)) if (native / 'games_atp.csv').exists() else None
    return write(root, tours, as_of, context)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache')
    parser.add_argument('as_of')
    parser.add_argument('--root', default=Path(__file__).resolve().parents[1])
    options = parser.parse_args()
    print(json.dumps(build(options.root, options.cache, options.as_of)))
