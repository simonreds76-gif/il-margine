#!/usr/bin/env python3
"""Paper price records for the 2027 tennis rebuild: match winner, total games, games handicap.

Runs on the PC after each verified OnCourt export. For every ATP and Challenger draw in today's list it asks
the private, hash-pinned research code for its chances and saves them as one dated file. A paper record only:
nothing here writes to the database, the site or a channel, no stake or alert is produced, and the live
models do not read these files. The model code lives outside this repo; this file holds no model.

    python scripts/tennis_rebuild_prices.py --out <private folder> --code <private code folder> [--f1-state <folder>]
    python scripts/tennis_rebuild_prices.py --out <private folder> --verify

Output, under --out:
    YYYY/MM/DD/HHMM-prices.csv.gz   one row per record, market, pair and line (never replaced)
    manifest.jsonl                  one line per file, each chained to the one before by its hash
    status.json                     the last run: CURRENT or FAILED, with row counts
    frozen/                         yearly fit inputs and the year's reference matches, saved once with their hashes
"""
import argparse, csv, gzip, io, json, math, os, shutil, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_forecast as sb
from tennis_softbook_forecast import FrozenCodeError, StaleExportError, verify_manifest  # noqa: F401  (re-exported)

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
VERSION = 'tennis-rebuild-prices-v1'
RUNNER = 'live_prices_v5.py'   # v5: each H2 row also carries the pair's starting log-odds and serve levels as notes, and the year's reference matches are frozen once; every v4 chance unchanged

# The private files this job may run, by sha256. A changed or missing file stops the run before any model code.
PINS = {
    **sb.FROZEN,
    'engine_h2.py': 'ef9f60f8987dec37ced338681a636b5736450de229849c740ac3a955049a780d',
    'h2_core.py': 'f74e584d643746ed9f0710dd6985c655229ce53f60abcdf5c7fafafaf8c4ae32',
    'h2_model.py': '89efc91b982ca39d34713a323dd2d84bf62310cd0bbf08768e3723d23f86fac9',
    'h2lib.py': 'b76e136f56077164c7fb509311a2e1010649a1f6f3a094b6d66ad23d7a426fa3',
    RUNNER: '1a50de0f55975d76dd10625041138af4cfd91ae8088772cc351abb397baf4316',
}

# One entry per record. A new record is a new entry here plus rows from the runner; the file layout does not change.
RECORDS = {'F1': {'match_winner': 'p1'}, 'H2': {'total_games': 'over', 'games_handicap': 'p1'}}
# A chance further from even than this, on either side, is saved but marked low-trust.
LOW_TRUST = {('H2', 'total_games'): 0.58}
# Saved for the record only: never a paper bet, never a signal. None now: from runner v4 the handicaps are paper bets on the private
# page, like the other markets. Still no stake, no alert and nothing live.
RECORD_ONLY = set()
# These stay with the old models: team events, and the Laver Cup (match-tiebreak third set) and Next Gen Finals (short sets).
SKIP_TOURNAMENTS = ('united cup', 'laver cup', 'next gen')

FIELDS = ('generated_at', 'ratings_day', 'train_through', 'export_completed_at', 'record', 'market', 'tour_id', 'tournament', 'level',
          'court_id', 'best_of', 'p1_id', 'p2_id', 'listed', 'listed_round', 'line', 'side', 'chance', 'fair_odds', 'low_trust', 'use',
          'notes', 'code_sha256', 'state_sha256')
RUNNER_FIELDS = ('key', 'record', 'market', 'line', 'side', 'chance')
BANNED_COLUMNS = ('result', 'score', 'winner', 'price', 'odds', 'stake', 'bookmaker')
STATUS_BASE = {'version': VERSION, 'live_writes': False, 'alerts': False,
               'role': 'Paper price records for the 2027 tennis rebuild. Nothing live reads them.'}


class RowError(RuntimeError):
    pass


def low_trust(record, market, chance):
    limit = LOW_TRUST.get((record, market))
    return int(limit is not None and max(chance, 1 - chance) > limit + 1e-9)


def split_skipped(tours):
    """(tours to price, names of the tournaments left to the old models)."""
    keep, skipped = {}, []
    for tour_id, tour in tours.items():
        if any(word in str(tour.get('name', '')).lower() for word in SKIP_TOURNAMENTS):
            skipped.append((tour_id, tour.get('name', '')))
        else:
            keep[tour_id] = tour
    return keep, skipped


STALE_WORK_HOURS = 6     # a run takes minutes; an older work folder was left by a run that was killed


def clear_stale_work(out, now):
    """Remove work folders a killed run left behind (they hold about 1 GB). Recent ones may belong to a run still going."""
    cutoff = now.timestamp() - STALE_WORK_HOURS * 3600
    for folder in Path(out).glob('work-*'):
        if folder.is_dir() and folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def run_models(keys, *, root, code, out, ratings_day, f1_state):
    """Ask the private runner for its rows on these keys. Returns (rows, the runner's note on its frozen state)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='work-', dir=out))
    try:
        with (work / 'keys.csv').open('w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['date', 'tour_id', 'round_id', 'winner_id', 'loser_id', 'best_of', 'listed'])
            for k in keys:      # lower id first; the round only tells the model code the match format
                writer.writerow([ratings_day.isoformat(), k['tour_id'], {3: 1, 5: 4}[k['best_of']], k['p1_id'], k['p2_id'], k['best_of'], k['listed']])
        done = subprocess.run([sys.executable, str(Path(code) / RUNNER), '--root', str(root), '--work', str(work), '--keys', str(work / 'keys.csv'),
                               '--ratings-day', ratings_day.isoformat(), '--rows', str(work / 'rows.csv'), '--state', str(out / 'frozen'),
                               '--f1-state', str(f1_state)], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f'the private runner failed: {(done.stderr or done.stdout)[-600:]}')
        return sb._read(work / 'rows.csv'), json.loads((work / 'rows.meta.json').read_text(encoding='utf-8'))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_rows(keys, rows):
    """Refuse anything that is not a plain chance for a known key, record and market. Returns rows ready to save."""
    if rows and any(any(word in column.lower() for word in BANNED_COLUMNS) for column in rows[0]):
        raise RowError('the runner returned a result or bookmaker column')
    seen, clean = set(), []
    for row in rows:
        try:
            key, chance = int(row['key']), float(row['chance'])
            record, market, side = row['record'], row['market'], row['side']
            line = None if str(row['line']).strip() == '' else float(row['line'])
        except (KeyError, TypeError, ValueError) as exc:
            raise RowError('the runner returned a row that cannot be read') from exc
        if not 0 <= key < len(keys):
            raise RowError('the runner returned a row for an unknown key')
        if RECORDS.get(record, {}).get(market) != side:
            raise RowError(f'unknown record, market or side: {record} {market} {side}')
        if not (math.isfinite(chance) and 0 < chance < 1):
            raise RowError('a chance is not between 0 and 1')
        if (line is None) != (market == 'match_winner') or (line is not None and abs(line * 2 % 2) != 1):
            raise RowError('a line is missing, not wanted or not a half line')
        mark = (key, record, market, line)
        if mark in seen:
            raise RowError('the runner returned the same row twice')
        seen.add(mark)
        notes = {}
        for column, value in row.items():
            if column not in RUNNER_FIELDS and str(value).strip() != '':
                try:
                    notes[column] = float(value)
                except ValueError:
                    notes[column] = value
        clean.append({'key': key, 'record': record, 'market': market, 'line': line, 'side': side, 'chance': chance, 'notes': notes})
    if {k for k, r, m, _ in seen if (r, m) == ('F1', 'match_winner')} != set(range(len(keys))):
        raise RowError('the runner did not return a match price for every pair')
    return sorted(clean, key=lambda r: (r['key'], r['record'], r['market'], -1e9 if r['line'] is None else r['line']))


def write_prices(out, now, keys, rows, meta):
    """Write one price file and add it to the hash-chained manifest. An existing file is never replaced."""
    out = Path(out)
    stamp = now.astimezone(UTC)
    path = out / f'{stamp:%Y/%m/%d}' / f'{stamp:%H%M}-prices.csv.gz'
    if path.exists():
        return path, False
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=FIELDS, lineterminator='\n')
    writer.writeheader()
    for r in rows:
        k = keys[r['key']]
        writer.writerow({'generated_at': sb._stamp(now), 'ratings_day': meta['ratings_day'], 'train_through': meta['train_through'],
                         'export_completed_at': meta['export_completed_at'], 'record': r['record'], 'market': r['market'],
                         'tour_id': k['tour_id'], 'tournament': k['tournament'], 'level': k['level'], 'court_id': k['court_id'],
                         'best_of': k['best_of'], 'p1_id': k['p1_id'], 'p2_id': k['p2_id'], 'listed': k['listed'], 'listed_round': k['listed_round'],
                         'line': '' if r['line'] is None else f"{r['line']:.1f}", 'side': r['side'], 'chance': f"{r['chance']:.6f}",
                         'fair_odds': f"{1 / r['chance']:.3f}", 'low_trust': low_trust(r['record'], r['market'], r['chance']),
                         'use': 'record_only' if (r['record'], r['market']) in RECORD_ONLY else 'paper',
                         'notes': json.dumps(r['notes'], sort_keys=True, separators=(',', ':')) if r['notes'] else '',
                         'code_sha256': meta['code_sha256'], 'state_sha256': meta['state_sha256']})
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode='wb', mtime=0, filename='') as handle:
        handle.write(text.getvalue().encode('utf-8'))
    sb._atomic(path, packed.getvalue())
    lines = sb._manifest_lines(out)
    entry = {'file': path.relative_to(out).as_posix(), 'sha256': sb.sha_bytes(packed.getvalue()), 'rows': len(rows),
             'generated_at': sb._stamp(now), 'train_through': meta['train_through'], 'prev': sb.digest(lines[-1]) if lines else ''}
    with (out / 'manifest.jsonl').open('a', encoding='utf-8', newline='') as handle:
        handle.write(json.dumps(entry, sort_keys=True, separators=(',', ':')) + '\n')
    return path, True


def run(root, out, code, now=None, *, pins=None, f1_state=None):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    root, out = Path(root), Path(out)
    ratings_day, train_through = sb.clock(now)
    status = {**STATUS_BASE, 'checked_at': sb._stamp(now), 'ratings_day': ratings_day.isoformat(), 'train_through': sb._stamp(train_through)}
    try:
        if out.exists():
            clear_stale_work(out, now)
        export_done = sb._export_time(root, now)
        code_sha = sb.verify_frozen(code, PINS if pins is None else pins)
        oncourt = root / 'data/oncourt'
        players = {sb._int(r['id']): r.get('name', '') for r in sb._read(oncourt / 'players_atp.csv')}
        tours, skipped = split_skipped({sb._int(r['id']): r for r in sb._read(oncourt / 'tours_atp.csv')})
        today = sb._read(oncourt / 'today_atp.csv')
        listed_tours = {sb._int(r.get('tour_id')) for r in today}
        keys = sb.build_keys(today, tours, players)
        status.update({'export_completed_at': sb._stamp(export_done), 'code_sha256': code_sha, 'state_sha256': '', 'rows': 0, 'by_record': {},
                       'by_market': {}, 'pairs': len(keys), 'listed_matches': sum(k['listed'] for k in keys),
                       'tournaments': len({k['tour_id'] for k in keys}), 'low_trust_rows': 0, 'record_only_rows': 0,
                       'skipped_tournaments': sorted(name for tour_id, name in skipped if tour_id in listed_tours), 'file': '', 'sha256': ''})
        if keys:
            raw, state = run_models(keys, root=root, code=code, out=out, ratings_day=ratings_day,
                                    f1_state=Path(f1_state) if f1_state else out / 'frozen')
            rows = check_rows(keys, raw)
            meta = {'ratings_day': ratings_day.isoformat(), 'train_through': sb._stamp(train_through),
                    'export_completed_at': sb._stamp(export_done), 'code_sha256': code_sha, 'state_sha256': sb.digest(state)}
            path, _ = write_prices(out, now, keys, rows, meta)
            count = lambda field: {v: sum(r[field] == v for r in rows) for v in sorted({r[field] for r in rows})}
            status.update({'state_sha256': meta['state_sha256'], 'rows': len(rows), 'by_record': count('record'), 'by_market': count('market'),
                           'low_trust_rows': sum(low_trust(r['record'], r['market'], r['chance']) for r in rows),
                           'record_only_rows': sum((r['record'], r['market']) in RECORD_ONLY for r in rows),
                           'file': path.relative_to(out).as_posix(), 'sha256': sb.sha_bytes(path.read_bytes())})
        status['state'] = 'CURRENT'
    except Exception as exc:
        status.update({'state': 'FAILED', 'error_type': type(exc).__name__})
        sb._atomic(out / 'status.json', json.dumps(status, indent=2, sort_keys=True).encode())
        raise
    sb._atomic(out / 'status.json', json.dumps(status, indent=2, sort_keys=True).encode())
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--out', type=Path, required=True, help='private folder for the price files, outside the repo')
    parser.add_argument('--code', type=Path, default=os.environ.get('TENNIS_REBUILD_CODE'), help='private folder with the pinned files')
    parser.add_argument('--f1-state', type=Path, default=None, help='folder that already holds the frozen match-odds fit rows, to share them')
    parser.add_argument('--verify', action='store_true', help='only check the saved files against the manifest')
    args = parser.parse_args(argv)
    if args.verify:
        print(f'Paper prices: {verify_manifest(args.out)} files match the manifest.')
        return 0
    if not args.code:
        parser.error('--code (or TENNIS_REBUILD_CODE) is required')
    status = run(args.root, args.out, Path(args.code), f1_state=args.f1_state)
    print(f"Paper prices: {status['rows']:,} rows for {status['pairs']:,} pairs in {status['tournaments']} draws "
          f"({status['listed_matches']} listed matches, {status['low_trust_rows']} low-trust rows), ratings day {status['ratings_day']}. "
          'Paper only; nothing live reads this.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
