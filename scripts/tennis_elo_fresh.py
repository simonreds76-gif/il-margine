"""Fresh daily Elo ratings for the 2027 tennis rebuild. Research input only.

Reuses the tested Elo Rebuild v1 method (tennis_elo_rebuild.py: K 22, OnCourt
results with Sackmann reconciliation, same-day results held back) and writes a
plain ratings file the model builders can read:

  data/tennis-elo-fresh/ratings.csv   player_id, surface, elo, match_count, latest_result
  data/tennis-elo-fresh/status.json   when it ran, results through, row count

It never writes Supabase player_elo, so live prices do not change. It uses its
own folder, so the retired Elo Rebuild research lane stays frozen. On failure
the last good ratings stay in place and status.json says FAILED.

Run:  python scripts/tennis_elo_fresh.py
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tennis_elo_rebuild import VERSION as METHOD, rebuild  # noqa: E402

OUTPUT = Path('data/tennis-elo-fresh')
FIELDS = ('player_id', 'surface', 'elo', 'match_count', 'latest_result')


def _atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_text(text, encoding='utf-8', newline='')
    temp.replace(path)


def _write_status(folder, status):
    _atomic_text(folder / 'status.json', json.dumps(status, indent=2, sort_keys=True))


def refresh(root, now=None):
    now = now or datetime.now(timezone.utc)
    folder = root / OUTPUT
    cutoff = now.date().isoformat()  # results dated today are not yet known pre-match
    base = {'version': 'tennis-elo-fresh-v1', 'method': METHOD, 'checked_at': now.isoformat(),
            'as_of_exclusive': cutoff, 'live_writes': False,
            'role': 'Research input for the 2027 rebuild. Live prices still read player_elo.'}
    try:
        candidate, _ = rebuild(root, folder, cutoff)
    except Exception as exc:
        _write_status(folder, {**base, 'state': 'FAILED', 'error_type': type(exc).__name__})
        raise
    rows = candidate['ratings']
    buffer = []
    writer = csv.writer(_Collector(buffer), lineterminator='\n')
    writer.writerow(FIELDS)
    for r in rows:
        writer.writerow([r[k] for k in FIELDS])
    _atomic_text(folder / 'ratings.csv', ''.join(buffer))
    status = {**base, 'state': 'CURRENT', 'latest_available_result': candidate['latest_available_result'],
              'history_matches': candidate['history_matches'], 'rating_rows': len(rows),
              'rating_hash': candidate.get('rating_hash'), 'build_mode': candidate.get('build_mode')}
    _write_status(folder, status)
    return status


class _Collector:
    def __init__(self, sink):
        self.sink = sink

    def write(self, text):
        self.sink.append(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    status = refresh(args.root)
    print(f"Fresh Elo: {status['rating_rows']:,} ratings, results through {status['latest_available_result']}. "
          'Research only; live player_elo unchanged.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
