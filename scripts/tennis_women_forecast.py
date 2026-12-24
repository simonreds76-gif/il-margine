#!/usr/bin/env python3
"""Daily women's forecasts for the 2027 tennis rebuild: match winner, total games, games handicap.

Runs on the PC after each verified OnCourt export, apart from the men's jobs. For every WTA main tour and
WTA 125 singles draw in today's list it asks the private, hash-pinned research code for its chances and
saves them as one dated file, so prices captured later can be compared with a forecast made before the match.
A paper file only: nothing here writes to the database, the site or a channel, no stake or alert is
produced, nothing live reads these files, and this job makes no call outside the PC. The model code and
its yearly files live outside this repo; this file holds no model.

    python scripts/tennis_women_forecast.py --out <private folder> --code <private code folder>
    python scripts/tennis_women_forecast.py --out <private folder> --verify

Output, under --out (its own folder: women's and men's OnCourt ids overlap, so the files are never mixed):
    YYYY/MM/DD/HHMM-forecasts.csv.gz   one row per pair of players in a draw (never replaced)
    manifest.jsonl                     one line per file, each chained to the one before by its hash
    status.json                        the last run: CURRENT or FAILED, with row counts, peak memory and run time

Each row: the chance that player 1 (the lower OnCourt id) wins, the serve level, and the mean total games and
mean game margin. Matches on today's list (no result yet) also carry the full spread of total games and of
player 1's game margin as whole numbers per million, from t1_total_from and t1_margin_from upwards, so the
chance at any bookmaker line can be read later. For the other pairs the spread columns are blank to keep the
files small: the spread is a fixed function of the saved chance, the saved serve level, the tour and the pinned
yearly file, so it can be rebuilt from the row. --all-spreads saves it for every pair.
A result dated D counts as known from D+1 08:00 UTC.
"""
import argparse, csv, gzip, io, json, math, os, shutil, subprocess, sys, tempfile
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
import re

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_forecast as sb
from tennis_softbook_forecast import FrozenCodeError, StaleExportError, verify_manifest  # noqa: F401  (re-exported)

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
VERSION = 'tennis-women-forecast-v1'
RUNNER = 'live_forecast_w.py'

# The private files this job may run or read, by sha256. A changed or missing file stops the run before any model code.
# The yearly files are made once a year off the PC and pinned here, so the PC never does the heavy yearly step.
PINS = {
    'build_spine.py': '7be46493630ab14af47c57d5a150931c44e02cb01668a8353b21745bbc593e23',
    'lib_wta.py': '197823fba178b0527f04f75dae2f1d1b706f762798d91c8c0f9e1ff4c6472e71',
    'model_w.py': 'e10dd26c0b3cd3602917001f2701b7fb3dc802c75ae743b08c047865ba7c4030',
    'tennis_math.py': '5fc379241d1f98149ec5a3142549b011b8bd0f60c95dc41bcbae4311113e931d',
    'h2lib.py': 'b76e136f56077164c7fb509311a2e1010649a1f6f3a094b6d66ad23d7a426fa3',
    'engine_w_lean.py': '2947f85aa3d586e940a4b823dd8693cf59b2d716ff7f1085e678dd38ce45e243',
    RUNNER: '45d7dc00268237a8d9e8f86e8e92814f4e86840b8d46cc28d957eb447a7ba931',
    'yearly/w1-fit-2026.json': 'f46fdd36a2e53980d3ef94c4d8d2f95e9f1ca2bcb85930cac550e4c02ed7bb46',
    'yearly/t1-ref-2026.npz': 'fcde5e7c965b02f01312a165fc4f58fe18b911edbc80becacd4cfd9d69bf6dc1',
    'yearly/w1-fit-2027.json': '607178b228412ed2584b3a2b94c4318fa24fade312f4dab30114540045d2655a',
    'yearly/t1-ref-2027.npz': 'f06014683c1b27a3589c3234ab212d83d8e1739fd2a817a6719be2dc98b4e535',
}

WOMEN_EXPORTS = ('today_wta.csv', 'players_wta.csv', 'tours_wta.csv', 'games_wta.csv', 'stat_wta.csv')
MAIN_TOUR, WTA_125 = 'WTA main tour', 'WTA 125'
SKIP_TOURNAMENTS = ('united cup', 'billie jean king')     # team events are never priced
MAX_PLAYERS = 300                                         # per tournament; a Grand Slam with qualifying is 256
STALE_WORK_HOURS = 6

FIELDS = ('generated_at', 'ratings_day', 'train_through', 'export_completed_at', 'tour', 'tour_id', 'tournament', 'court_id',
          'p1_id', 'p2_id', 'listed', 'listed_round', 'qualifying', 'w1_p1', 'w1_fair_odds_p1', 'cal_slope', 'fit_year', 'serve_level',
          't1_mean_total', 't1_mean_margin_p1', 't1_ess', 't1_total_from', 't1_total_pmf', 't1_margin_from', 't1_margin_pmf',
          'code_sha256', 'state_sha256')
RUNNER_FIELDS = ('key', 'p1_w1', 'cal_slope', 'fit_year', 'serve_level', 't1_mean_total', 't1_mean_margin_p1', 't1_ess', 't1_total_pmf', 't1_margin_pmf')
BANNED_COLUMNS = ('result', 'score', 'winner', 'price', 'odds', 'stake', 'bookmaker')
STATUS_BASE = {'version': VERSION, 'live_writes': False, 'alerts': False,
               'role': "Women's forecast files for the 2027 tennis rebuild. Paper only; nothing live reads them."}


class RowError(RuntimeError):
    pass


def tour_of(tour):
    """WTA main tour, WTA 125, or '' for everything else (ITF events, team events, juniors)."""
    name, rank = str((tour or {}).get('name', '')), sb._int((tour or {}).get('rank'))
    if any(word in name.lower() for word in SKIP_TOURNAMENTS):
        return ''
    if rank in (2, 3, 4):
        return MAIN_TOUR
    if rank == 1 and not re.match(r'W\d+', name):         # the export names ITF events by prize money: "W35 ...", "W100 ..."
        return WTA_125
    return ''


def build_keys(today_rows, tours, players, max_players=MAX_PLAYERS):
    """Every pair of known singles players per WTA main tour or WTA 125 draw. Lower id first. Nothing is guessed."""
    entrants, listed = {}, {}
    for row in today_rows:
        tour_id = sb._int(row.get('tour_id'))
        if not tour_of(tours.get(tour_id)):
            continue
        pair = [sb._int(row.get('player1_id')), sb._int(row.get('player2_id'))]
        good = [p for p in pair if p is not None and sb._single(p, players)]
        entrants.setdefault(tour_id, set()).update(good)
        if len(good) == 2 and good[0] != good[1] and not str(row.get('result') or '').strip():
            listed[(tour_id, min(good), max(good))] = sb._int(row.get('round_id'))
    keys = []
    for tour_id in sorted(entrants):
        tour, field = tours[tour_id], sorted(entrants[tour_id])
        if len(field) > max_players:
            raise ValueError(f'tournament {tour_id} lists {len(field)} players; refusing to cut the draw')
        for a, b in combinations(field, 2):
            round_id = listed.get((tour_id, a, b))
            keys.append({'tour_id': tour_id, 'tournament': tour.get('name', ''), 'tour': tour_of(tour), 'court_id': sb._int(tour.get('court_id')),
                         'p1_id': a, 'p2_id': b, 'listed': int((tour_id, a, b) in listed), 'listed_round': '' if round_id is None else round_id,
                         'qualifying': int(round_id is not None and round_id <= 3)})
    return keys


def check_export(root):
    """The verified export must hold the five women's files, and the files on disk must be the ones it verified."""
    oncourt = Path(root) / 'data/oncourt'
    try:
        exports = json.loads((oncourt / 'extraction-status.json').read_text(encoding='utf-8')).get('exports') or {}
    except (OSError, ValueError) as exc:
        raise StaleExportError('OnCourt export status could not be read') from exc
    for name in WOMEN_EXPORTS:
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
    """Ask the private runner for its rows on these keys. Returns (rows, the runner's note on its frozen state and its own cost)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='work-', dir=out))
    try:
        with (work / 'keys.csv').open('w', encoding='utf-8', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['key', 'tour_id', 'p1_id', 'p2_id', 'match_day', 'segment', 'qual', 'listed'])
            for n, k in enumerate(keys):
                writer.writerow([n, k['tour_id'], k['p1_id'], k['p2_id'], ratings_day.isoformat(), 'MAIN' if k['tour'] == MAIN_TOUR else 'W125',
                                 k['qualifying'], k['listed']])
        done = subprocess.run([sys.executable, str(Path(code) / RUNNER), '--root', str(root), '--work', str(work / 'model'), '--keys', str(work / 'keys.csv'),
                               '--ratings-day', ratings_day.isoformat(), '--rows', str(work / 'rows.csv'), '--state', str(Path(code) / 'yearly')],
                              capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f'the private runner failed: {(done.stderr or done.stdout)[-600:]}')
        return sb._read(work / 'rows.csv'), json.loads((work / 'rows.meta.json').read_text(encoding='utf-8'))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _spread(text, length):
    """A games spread as whole numbers per million. It must have the right length and add up to one."""
    try:
        values = [int(v) for v in str(text).split()]
    except ValueError as exc:
        raise RowError('a games spread cannot be read') from exc
    if len(values) != length or min(values) < 0 or abs(sum(values) - 1_000_000) > 200:
        raise RowError('a games spread has the wrong length or does not add up to one')
    return ' '.join(map(str, values))


def check_rows(keys, rows, state):
    """Refuse anything that is not one plain forecast per pair. Returns rows ready to save, in key order."""
    if rows and any(any(word in column.lower() for word in BANNED_COLUMNS) for column in rows[0]):
        raise RowError('the runner returned a result or bookmaker column')
    try:
        total_lo, total_hi = state['total_pmf_range']; margin_lo, margin_hi = state['margin_pmf_range']
    except (KeyError, TypeError, ValueError) as exc:
        raise RowError('the runner did not say which games its spreads cover') from exc
    clean = {}
    for row in rows:
        try:
            key, chance = int(row['key']), float(row['p1_w1'])
            numbers = {name: float(row[name]) for name in ('cal_slope', 'serve_level', 't1_mean_total', 't1_mean_margin_p1', 't1_ess')}
            fit_year = int(float(row['fit_year']))
        except (KeyError, TypeError, ValueError) as exc:
            raise RowError('the runner returned a row that cannot be read') from exc
        if not 0 <= key < len(keys) or key in clean:
            raise RowError('the runner returned an unknown pair or the same pair twice')
        if not (math.isfinite(chance) and 0 < chance < 1) or not all(math.isfinite(v) for v in numbers.values()):
            raise RowError('a chance is not between 0 and 1, or a number is not finite')
        clean[key] = {'key': key, 'p1_w1': chance, 'fit_year': fit_year, **numbers,
                      't1_total_pmf': _spread(row.get('t1_total_pmf'), total_hi - total_lo + 1),
                      't1_margin_pmf': _spread(row.get('t1_margin_pmf'), margin_hi - margin_lo + 1)}
    if set(clean) != set(range(len(keys))):
        raise RowError('the runner did not return a forecast for every pair')
    return [clean[k] for k in sorted(clean)], total_lo, margin_lo


def write_forecasts(out, now, keys, rows, meta, all_spreads=False):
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
        writer.writerow({'generated_at': sb._stamp(now), 'ratings_day': meta['ratings_day'], 'train_through': meta['train_through'],
                         'export_completed_at': meta['export_completed_at'], 'tour': k['tour'], 'tour_id': k['tour_id'], 'tournament': k['tournament'],
                         'court_id': k['court_id'], 'p1_id': k['p1_id'], 'p2_id': k['p2_id'], 'listed': k['listed'], 'listed_round': k['listed_round'],
                         'qualifying': k['qualifying'], 'w1_p1': f"{r['p1_w1']:.6f}", 'w1_fair_odds_p1': f"{1 / r['p1_w1']:.3f}",
                         'cal_slope': f"{r['cal_slope']:.6f}", 'fit_year': r['fit_year'], 'serve_level': f"{r['serve_level']:.5f}",
                         't1_mean_total': f"{r['t1_mean_total']:.4f}", 't1_mean_margin_p1': f"{r['t1_mean_margin_p1']:.4f}", 't1_ess': f"{r['t1_ess']:.1f}",
                         't1_total_from': meta['total_from'], 't1_total_pmf': r['t1_total_pmf'] if all_spreads or k['listed'] else '',
                         't1_margin_from': meta['margin_from'], 't1_margin_pmf': r['t1_margin_pmf'] if all_spreads or k['listed'] else '', 'code_sha256': meta['code_sha256'], 'state_sha256': meta['state_sha256']})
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


def run(root, out, code, now=None, *, pins=None, all_spreads=False):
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
        players = {sb._int(r['id']): r.get('name', '') for r in sb._read(oncourt / 'players_wta.csv')}
        tours = {sb._int(r['id']): r for r in sb._read(oncourt / 'tours_wta.csv')}
        today = sb._read(oncourt / 'today_wta.csv')
        listed_tours = {sb._int(r.get('tour_id')) for r in today}
        keys = build_keys(today, tours, players)
        status.update({'export_completed_at': sb._stamp(export_done), 'code_sha256': code_sha, 'state_sha256': '', 'rows': 0, 'pairs': len(keys),
                       'by_tour': {}, 'listed_matches': sum(k['listed'] for k in keys), 'tournaments': len({k['tour_id'] for k in keys}),
                       'skipped_tournaments': sorted(str(t.get('name', '')) for i, t in tours.items()
                                                     if i in listed_tours and any(w in str(t.get('name', '')).lower() for w in SKIP_TOURNAMENTS)),
                       'file': '', 'sha256': '', 'peak_mb': 0, 'seconds': 0})
        if keys:
            raw, state = run_models(keys, root=root, code=code, out=out, ratings_day=ratings_day)
            rows, total_from, margin_from = check_rows(keys, raw, state)
            frozen = {k: v for k, v in state.items() if k not in ('peak_mb', 'seconds', 'rows')}
            meta = {'ratings_day': ratings_day.isoformat(), 'train_through': sb._stamp(train_through), 'export_completed_at': sb._stamp(export_done),
                    'code_sha256': code_sha, 'state_sha256': sb.digest(frozen), 'total_from': total_from, 'margin_from': margin_from}
            path, _ = write_forecasts(out, now, keys, rows, meta, all_spreads)
            status.update({'state_sha256': meta['state_sha256'], 'rows': len(rows),
                           'by_tour': {t: sum(k['tour'] == t for k in keys) for t in sorted({k['tour'] for k in keys})},
                           'file': path.relative_to(out).as_posix(), 'sha256': sb.sha_bytes(path.read_bytes()),
                           'peak_mb': state.get('peak_mb', 0), 'seconds': state.get('seconds', 0)})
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
    parser.add_argument('--code', type=Path, default=os.environ.get('TENNIS_WOMEN_CODE'), help='private folder with the pinned files')
    parser.add_argument('--all-spreads', action='store_true', help='save the full games spreads for every pair, not only for listed matches')
    parser.add_argument('--verify', action='store_true', help='only check the saved files against the manifest')
    args = parser.parse_args(argv)
    if args.verify:
        print(f"Women's forecasts: {verify_manifest(args.out)} files match the manifest.")
        return 0
    if not args.code:
        parser.error('--code (or TENNIS_WOMEN_CODE) is required')
    status = run(args.root, args.out, Path(args.code), all_spreads=args.all_spreads)
    print(f"Women's forecasts: {status['rows']:,} pairs in {status['tournaments']} draws ({status['listed_matches']} listed matches), "
          f"ratings day {status['ratings_day']}, peak {status['peak_mb']} MB, {status['seconds']} s. Paper only; nothing live reads this.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
