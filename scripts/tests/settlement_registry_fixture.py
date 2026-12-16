"""Test helper: a minimal valid settlement evidence registry in a temporary root.

The paper lanes refuse to settle when the registry is missing or broken. Tests that
settle in a temporary root call install(root) first. The single record points at a
made-up fixture that no test uses, so it cannot change any outcome under test.
"""
import csv
import hashlib
import json
from pathlib import Path

import tennis_settlement_evidence as evidence


def _ids(path, fallback_header, fallback_rows):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fallback_header + ''.join(row + '\n' for row in fallback_rows), encoding='utf-8')
    with path.open(encoding='utf-8-sig') as handle:
        return [row['id'] for row in csv.DictReader(handle) if row.get('id')]


def install(root):
    root = Path(root)
    native = root / 'data/oncourt'
    tours = _ids(native / 'tours_atp.csv', 'id,name\n', ['990001,Fixture Edition'])
    players = sorted(_ids(native / 'players_atp.csv', 'id,name\n', ['990001,Fixture A', '990002,Fixture B']))[:2]
    folder = root / evidence.RELATIVE
    (folder / 'sources').mkdir(parents=True, exist_ok=True)
    source = folder / 'sources/source.txt'
    source.write_text('fixture evidence for tests', encoding='utf-8')
    (folder / 'baseline.json').write_text('{}', encoding='utf-8')
    (folder / 'baseline-manifest.json').write_text(json.dumps(
        {'sha256': hashlib.sha256((folder / 'baseline.json').read_bytes()).hexdigest()}), encoding='utf-8')
    row = dict(schema_version=1, fixture_key='|'.join([tours[0], '99', *players]), kind='pair_not_played',
               observed_at='2026-01-01T00:00:00+00:00', event_date='2026-01-01',
               sources=[dict(file='sources/source.txt', url='https://example.org/fixture',
                             sha256=hashlib.sha256(source.read_bytes()).hexdigest())], previous_sha256=None)
    row['sha256'] = evidence.digest(row)
    (folder / 'registry.jsonl').write_text(json.dumps(row) + '\n', encoding='utf-8')
    (folder / 'checkpoint.json').write_text(json.dumps({'last_seen_head': row['sha256']}), encoding='utf-8')
    return folder
