#!/usr/bin/env python3
"""Daily ATP double-fault forecasts for a forward paper record.

Runs on the PC after each verified OnCourt export. For every ATP main tour singles draw in today's list it asks
the private, hash-pinned research code for each player's expected double faults and saves them as one dated
file, so a price captured later can be compared with a forecast made before the match.
A paper file only: nothing here writes to the database, the site or a channel, no stake or alert is produced,
nothing live reads these files, and this job makes no call outside the PC. The model code and its yearly
file live outside this repo; this file holds no model and reads no bookmaker line.

    python scripts/tennis_df_forecast.py --out <private folder> --code <private code folder>
    python scripts/tennis_df_forecast.py --out <private folder> --verify

Output, under --out:
    YYYY/MM/DD/HHMM-forecasts.csv.gz   one row per pair of players in a draw (never replaced)
    manifest.jsonl                     one line per file, each chained to the one before by its hash
    status.json                        the last run: CURRENT or FAILED, with row counts, peak memory and run time

Each row gives, for player 1 (the lower OnCourt id), player 2 and the match: the mean count and the spread
alpha of a negative binomial count (variance = mean + alpha * mean^2). The chance of going over any half line
can be read from those two numbers later, so no line is needed here. Grand Slam pairs are saved in both match
formats. A result dated D counts as known from D+1 08:00 UTC.
"""
import argparse, csv, gzip, io, json, math, os, shutil, subprocess, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_forecast as sb
from tennis_softbook_forecast import FrozenCodeError, StaleExportError, verify_manifest  # noqa: F401  (re-exported)

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
VERSION = 'tennis-df-forecast-v1'
RUNNER = 'live_df.py'

# The private files this job may run or read, by sha256. A changed or missing file stops the run before any model code.
# The yearly file is made once a year off the PC and pinned here, so the PC never fits anything.
PINS = {
    'ace_engine_lean.py': '27b5b45c28a7c96afdb3600f259a0933c65c754ab937c632ae3b499b8062dd17',
    'ace_model.py': '74657ac5c6e3f293c26bf99f83475eee962da3412fd77f811ffb0a237a11768b',
    RUNNER: '048bdba132023fc8af1936bc29de0e66751782d8842b5fe5b194b79ed0572d56',
    'yearly/ad1-atp-df-fit-2027.json': '98f47df4802757d49d945da33b9b4dc75857ba0b7c260f95c80069b9d1b5e60c',
}

MEN_EXPORTS = ('today_atp.csv', 'players_atp.csv', 'tours_atp.csv', 'games_atp.csv', 'stat_atp.csv')
MAIN_TOUR_RANKS = (2, 3, 4)                # ATP 250 and 500, Masters and Finals, Grand Slams. Challengers and team ties are not forecast.
STALE_WORK_HOURS = 6

NUMBERS = ('p1_df_mean', 'p1_df_alpha', 'p2_df_mean', 'p2_df_alpha', 'match_df_mean', 'match_df_alpha', 'p1_serve_points', 'p2_serve_points')
FIELDS = ('generated_at', 'ratings_day', 'train_through', 'export_completed_at', 'model', 'tour_id', 'tournament', 'court_id', 'best_of',
          'p1_id', 'p2_id', 'listed', 'listed_round') + NUMBERS + ('fit_year', 'code_sha256', 'state_sha256')
BANNED_COLUMNS = ('result', 'score', 'winner', 'price', 'odds', 'stake', 'bookmaker', 'line')
STATUS_BASE = {'version': VERSION, 'live_writes': False, 'alerts': False,
               'role': 'ATP double-fault forecast files for a forward paper record. Paper only; nothing live reads them.'}


class RowError(RuntimeError):
    pass


def main_tour(tours):
    """Only ATP main tour events. The shared key builder then drops the team and short-format events by name."""
    return {tour_id: tour for tour_id, tour in tours.items() if sb._int(tour.get('rank')) in MAIN_TOUR_RANKS}


def check_export(root):
    """The verified export must hold the five men's files, and the files on disk must be the ones it verified."""
    oncourt = Path(root) / 'data/oncourt'
    try:
        exports = json.loads((oncourt / 'extraction-status.json').read_text(encoding='utf-8')).get('exports') or {}
    except (OSError, ValueError) as exc:
        raise StaleExportError('OnCourt export status could not be read') from exc
    for name in MEN_EXPORTS:
        path = oncourt / name
        if name not in exports or not path.is_file():
            raise StaleExportError(f'the OnCourt export does not hold {name}')
        if sb.sha_bytes(path.read_bytes()) != (exports[name] or {}).get('sha256'):
            raise StaleExportError(f'{name} on disk is not the file the export verified')


def clear_stale_work(out, now):
    """Remove work folders a killed run left behind. Recent ones may belong to a run still going."""
    cutoff = now.timestamp() - STALE_WORK_HOURS * 3600
    for folder in Path(out).glob('work-*'):
        if folder.is_dir() and folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def run_models(keys, *, root, code, out, ratings_day):
    """Ask the private runner for its rows on these keys. Returns (rows, the runner's note on its yearly file and its own cost)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='work-', dir=out))
    try:
        with (work / 'keys.csv').open('w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['key', 'tour_id', 'p1_id', 'p2_id', 'best_of', 'listed'])
            for n, k in enumerate(keys):
                writer.writerow([n, k['tour_id'], k['p1_id'], k['p2_id'], k['best_of'], k['listed']])
        done = subprocess.run([sys.executable, str(Path(code) / RUNNER), '--root', str(root), '--work', str(work / 'model'), '--keys', str(work / 'keys.csv'),
                               '--ratings-day', ratings_day.isoformat(), '--rows', str(work / 'rows.csv'), '--state', str(Path(code) / 'yearly')],
                              capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f'the private runner failed: {(done.stderr or done.stdout)[-600:]}')
        return sb._read(work / 'rows.csv'), json.loads((work / 'rows.meta.json').read_text(encoding='utf-8'))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def check_rows(keys, rows):
    """Refuse anything that is not one plain forecast per pair. Returns rows ready to save, in key order."""
    if rows and any(any(word in column.lower() for word in BANNED_COLUMNS) for column in rows[0]):
        raise RowError('the runner returned a result, line or bookmaker column')
    clean = {}
    for row in rows:
        try:
            key, fit_year = int(row['key']), int(float(row['fit_year']))
            numbers = {name: float(row[name]) for name in NUMBERS}
        except (KeyError, TypeError, ValueError) as exc:
            raise RowError('the runner returned a row that cannot be read') from exc
        if not 0 <= key < len(keys) or key in clean:
            raise RowError('the runner returned an unknown pair or the same pair twice')
        if not all(math.isfinite(v) and v > 0 for v in numbers.values()):
            raise RowError('a mean, a spread or a serve-point count is not a positive number')
        if abs(numbers['p1_df_mean'] + numbers['p2_df_mean'] - numbers['match_df_mean']) > 1e-3:
            raise RowError('the match mean is not the two player means added')
        clean[key] = {'key': key, 'fit_year': fit_year, **numbers}
    if set(clean) != set(range(len(keys))):
        raise RowError('the runner did not return a forecast for every pair')
    return [clean[k] for k in sorted(clean)]


def write_forecasts(out, now, keys, rows, meta):
    """Write one forecast file and add it to the hash-chained manifest. An existing file is never replaced."""
    out = Path(out)
    stamp = now.astimezone(UTC)
    path = out / f'{stamp:%Y/%m/%d}' / f'{stamp:%H%M}-forecasts.csv.gz'
    if path.exists():
        return path, False
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=FIELDS, lineterminator='\n')
    writer.writeheader()
    for r in rows:
        k = keys[r['key']]
        line = {'generated_at': sb._stamp(now), 'ratings_day': meta['ratings_day'], 'train_through': meta['train_through'],
                'export_completed_at': meta['export_completed_at'], 'model': meta['model'], 'tour_id': k['tour_id'], 'tournament': k['tournament'],
                'court_id': k['court_id'], 'best_of': k['best_of'], 'p1_id': k['p1_id'], 'p2_id': k['p2_id'], 'listed': k['listed'],
                'listed_round': k['listed_round'], 'fit_year': r['fit_year'], 'code_sha256': meta['code_sha256'], 'state_sha256': meta['state_sha256']}
        line.update({name: f'{r[name]:.2f}' if name.endswith('serve_points') else f'{r[name]:.6f}' for name in NUMBERS})
        writer.writerow(line)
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


def run(root, out, code, now=None, *, pins=None):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    root, out = Path(root), Path(out)
    ratings_day, train_through = sb.clock(now)
    status = {**STATUS_BASE, 'checked_at': sb._stamp(now), 'ratings_day': ratings_day.isoformat(), 'train_through': sb._stamp(train_through)}
    try:
        if out.exists():
            clear_stale_work(out, now)
        export_done = sb._export_time(root, now)
        check_export(root)
        code_sha = sb.verify_frozen(code, PINS if pins is None else pins)
        oncourt = root / 'data/oncourt'
        players = {sb._int(r['id']): r.get('name', '') for r in sb._read(oncourt / 'players_atp.csv')}
        tours = main_tour({sb._int(r['id']): r for r in sb._read(oncourt / 'tours_atp.csv')})
        today = sb._read(oncourt / 'today_atp.csv')
        listed_tours = {sb._int(r.get('tour_id')) for r in today}
        keys = sb.build_keys(today, tours, players)
        status.update({'export_completed_at': sb._stamp(export_done), 'code_sha256': code_sha, 'state_sha256': '', 'rows': 0, 'pairs': len(keys),
                       'listed_matches': sum(k['listed'] for k in keys), 'tournaments': len({k['tour_id'] for k in keys}),
                       'skipped_tournaments': sorted(str(t.get('name', '')) for i, t in tours.items() if i in listed_tours and sb.skipped_by_name(t)),
                       'file': '', 'sha256': '', 'peak_mb': 0, 'seconds': 0})
        if keys:
            raw, state = run_models(keys, root=root, code=code, out=out, ratings_day=ratings_day)
            rows = check_rows(keys, raw)
            frozen = {k: v for k, v in state.items() if k not in ('peak_mb', 'seconds', 'rows')}
            meta = {'ratings_day': ratings_day.isoformat(), 'train_through': sb._stamp(train_through), 'export_completed_at': sb._stamp(export_done),
                    'model': str(state.get('model', '')), 'code_sha256': code_sha, 'state_sha256': sb.digest(frozen)}
            path, _ = write_forecasts(out, now, keys, rows, meta)
            status.update({'state_sha256': meta['state_sha256'], 'rows': len(rows), 'file': path.relative_to(out).as_posix(),
                           'sha256': sb.sha_bytes(path.read_bytes()), 'peak_mb': state.get('peak_mb', 0), 'seconds': state.get('seconds', 0)})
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
    parser.add_argument('--out', type=Path, required=True, help='private folder for the forecast files, outside the repo')
    parser.add_argument('--code', type=Path, default=os.environ.get('TENNIS_DF_CODE'), help='private folder with the pinned files')
    parser.add_argument('--verify', action='store_true', help='only check the saved files against the manifest')
    args = parser.parse_args(argv)
    if args.verify:
        print(f'Double-fault forecasts: {verify_manifest(args.out)} files match the manifest.')
        return 0
    if not args.code:
        parser.error('--code (or TENNIS_DF_CODE) is required')
    status = run(args.root, args.out, Path(args.code))
    print(f"Double-fault forecasts: {status['rows']:,} pairs in {status['tournaments']} draws ({status['listed_matches']} listed matches), "
          f"ratings day {status['ratings_day']}, peak {status['peak_mb']} MB, {status['seconds']} s. Paper only; nothing live reads this.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
