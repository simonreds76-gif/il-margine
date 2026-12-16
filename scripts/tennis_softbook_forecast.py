"""Paper forecasts for the soft-book forward test of the 2027 tennis rebuild. Research only.

No live model, price, alert or record reads these files, and nothing here writes to the
site or the database. Real stake is zero.

Each run writes one match-winner chance for every pair of singles players in every ATP
and Challenger draw that OnCourt lists today (so later rounds are covered before the
draw produces them), using the frozen F1 model:

  - the five F1 code files are run byte for byte from a private folder; the run stops
    if any of them differs from the hash registered for the test;
  - the yearly fit uses training rows that are frozen on the first run of each year,
    so the fit is the same every day;
  - clock rule: a result dated D counts as known only from D+1 08:00 UTC. A run at or
    after 08:00 UTC on day Q uses results dated up to Q-1, an earlier run up to Q-2.
    train_through is the last second before that 08:00 mark.

Files (all local, outside the repo):
  <out>/YYYY/MM/DD/HHMM-forecasts.csv.gz   one row per tournament, pair and format; no result, no price
  <out>/manifest.jsonl                     one line per file with its sha256, chained to the line before
  <out>/frozen/f1-train-<year>.pkl         the frozen training rows and their sha256
  <out>/status.json                        how the last run went

Run it after each OnCourt export:
  python scripts/tennis_softbook_forecast.py --out <folder> --code <frozen F1 code folder>
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import date, datetime, time, timedelta, timezone
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
VERSION = 'tennis-softbook-forecast-v1'
# sha256 of the F1 files as registered for the forward test (softbook-forward-fixed-values.json, 15 Dec 2026)
FROZEN = {
    'lib_data.py': 'e29fc04b7cbdf901aa86fd17c5d227c87e919e2c79cf0b08b491367ff32531a3',
    'build_spine.py': '7608fe70b53b1f12e718a203ef926a9ffb443d6dd8674d0539bede9c37ef2893',
    'engine.py': 'b1ca4b0ddef7683fc9d679b2f974e87368aff248e8a78a840a64e7b4421006ec',
    # Lean copy of engine_h2.py that also writes engine.py's table, equal to the last digit (checked 16 Dec 2026).
    'engine_lean.py': 'c89d8c103bf14e9c8baf779b38b192646ae08bfdeb66efb4d82c2de1cac9eaab',
    'tennis_math.py': '5fc379241d1f98149ec5a3142549b011b8bd0f60c95dc41bcbae4311113e931d',
    'model.py': '6a235c3e5a277372a1f3fd7ae52482c89bd79b81b9566f710b2887ac38d02402',
}
FIELDS = ('generated_at', 'ratings_day', 'train_through', 'export_completed_at', 'model', 'tour_id', 'tournament', 'level',
          'court_id', 'best_of', 'p1_id', 'p2_id', 'listed', 'listed_round', 'p_f1', 'cal_slope', 'fit_year',
          'train_rows_sha256', 'code_sha256')
MAX_EXPORT_AGE = timedelta(hours=36)
MAX_PLAYERS = 300          # per tournament; a Grand Slam with qualifying is 256
# Runs one frozen file unchanged; only the data folder it reads is pointed at this PC's copy.
BOOT = ("import sys,runpy;sys.path.insert(0,sys.argv[3]);import lib_data;lib_data.D=sys.argv[1];"
        "s=sys.argv[2];sys.argv=[s]+sys.argv[4:];runpy.run_path(s,run_name='__main__')")


class FrozenCodeError(RuntimeError):
    pass


class StaleExportError(RuntimeError):
    pass


def clock(now):
    """(ratings day, train_through). Rows dated the ratings day see results dated up to the day before."""
    now = now.astimezone(UTC)
    day = now.date() if now.hour >= 8 else now.date() - timedelta(days=1)
    return day, datetime.combine(day, time(7, 59, 59), tzinfo=UTC)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha_bytes(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def verify_frozen(folder, hashes=None):
    hashes = FROZEN if hashes is None else hashes
    for name, expected in sorted(hashes.items()):
        path = Path(folder) / name
        if not path.is_file():
            raise FrozenCodeError(f'{name} is missing from the frozen code folder')
        if sha_bytes(path.read_bytes()) != expected:
            raise FrozenCodeError(f'{name} differs from the registered file')
    return digest(hashes)


def _int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def _single(player_id, players):
    name = players.get(player_id)
    return bool(name) and '/' not in name and '&' not in name and not name.strip().lower().startswith('unknown')


# Ranked like tour events in the OnCourt export but left out by name: team events (United Cup, Laver Cup) and
# events with other formats (Laver Cup match-tiebreak third set, Next Gen Finals short sets). Amendment 2 of SB1.
SKIP_TOURNAMENTS = ('united cup', 'laver cup', 'next gen')


def skipped_by_name(tour):
    name = str((tour or {}).get('name', '')).lower()
    return any(word in name for word in SKIP_TOURNAMENTS)


def build_keys(today_rows, tours, players, max_players=MAX_PLAYERS):
    """Every pair of known singles players per ATP or Challenger draw. Lower id first. Nothing is guessed."""
    entrants, listed = {}, {}
    for row in today_rows:
        tour_id = _int(row.get('tour_id'))
        tour = tours.get(tour_id)
        if not tour or _int(tour.get('rank')) not in (1, 2, 3, 4) or skipped_by_name(tour):
            continue
        pair = [_int(row.get('player1_id')), _int(row.get('player2_id'))]
        good = [p for p in pair if p is not None and _single(p, players)]
        entrants.setdefault(tour_id, set()).update(good)
        if len(good) == 2 and good[0] != good[1] and not str(row.get('result') or '').strip():
            round_id = _int(row.get('round_id'))
            best_of = 5 if _int(tour['rank']) == 4 and (round_id or 0) >= 4 else 3
            listed[(tour_id, min(good), max(good), best_of)] = round_id
    keys = []
    for tour_id in sorted(entrants):
        tour, field = tours[tour_id], sorted(entrants[tour_id])
        if len(field) > max_players:
            raise ValueError(f'tournament {tour_id} lists {len(field)} players; refusing to cut the draw')
        rank = _int(tour['rank'])
        for a, b in combinations(field, 2):
            for best_of in ((3, 5) if rank == 4 else (3,)):
                round_id = listed.get((tour_id, a, b, best_of))
                keys.append({'tour_id': tour_id, 'tournament': tour.get('name', ''), 'level': 'Challenger' if rank == 1 else 'ATP',
                             'court_id': _int(tour.get('court_id')), 'best_of': best_of, 'p1_id': a, 'p2_id': b,
                             'listed': int((tour_id, a, b, best_of) in listed), 'listed_round': '' if round_id is None else round_id})
    return keys


def training_rows(feat, year, folder):
    """The rows the yearly fit learns from, frozen on first use so every later run fits the same model."""
    import pandas as pd
    folder = Path(folder)
    path, mark = folder / f'f1-train-{year}.pkl', folder / f'f1-train-{year}.sha256'
    if path.exists():
        if not mark.exists() or sha_bytes(path.read_bytes()) != mark.read_text(encoding='utf-8').strip():
            raise FrozenCodeError(f'{path.name} differs from its recorded hash')
        return pd.read_pickle(path), mark.read_text(encoding='utf-8').strip()
    years = feat['date'].dt.year
    rows = feat[(feat['status'] != 'key') & feat['trank'].isin([1, 2, 3, 4]) & (years >= year - 9) & (years < year)].reset_index(drop=True)
    folder.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    rows.to_pickle(temp)
    value = sha_bytes(temp.read_bytes())
    temp.replace(path)
    mark.write_text(value, encoding='utf-8')
    return rows, value


def _frozen_script(code, name, work, data, args=(), env=None):
    done = subprocess.run([sys.executable, '-c', BOOT, data, str(Path(code) / name), str(code), *args], cwd=work,
                          env={**os.environ, **(env or {})}, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f'{name} failed: {(done.stderr or done.stdout)[-600:]}')
    return done.stdout


def run_f1(keys, *, root, code, out, ratings_day):
    """Chances from the frozen F1 files for the given keys. Returns (rows with p_f1, training rows sha256)."""
    import pandas as pd
    data = (Path(root) / 'data').as_posix() + '/'
    tours = pd.read_csv(Path(root) / 'data/oncourt/tours_atp.csv', usecols=['id', 'date', 'rank'])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='work-', dir=out))
    try:
        frame = pd.DataFrame(keys)
        engine_keys = pd.DataFrame({'date': ratings_day.isoformat(), 'tour_id': frame.tour_id, 'round_id': frame.best_of.map({3: 1, 5: 4}),
                                    'winner_id': frame.p1_id, 'loser_id': frame.p2_id})
        # The frozen model needs at least one row to price in each tour group. Add one throwaway row where a group has none.
        probes = []
        past = tours[tours['date'] <= ratings_day.isoformat()].sort_values('date')
        for label, ranks in (('Challenger', [1]), ('ATP', [2, 3, 4])):
            if not (frame.level == label).any():
                group = past[past['rank'].isin(ranks)]
                if group.empty:
                    raise RuntimeError(f'no past {label} tournament to anchor the model run')
                probes.append({'date': ratings_day.isoformat(), 'tour_id': int(group.iloc[-1]['id']), 'round_id': 1,
                               'winner_id': int(frame.p1_id.iloc[0]), 'loser_id': int(frame.p2_id.iloc[0])})
        probe_tours = {p['tour_id'] for p in probes}
        pd.concat([engine_keys, pd.DataFrame(probes)], ignore_index=True).to_csv(work / 'keys.csv', index=False)
        _frozen_script(code, 'build_spine.py', work, data)
        year = ratings_day.year
        # One pass of engine_lean.py: the key rows always, the full table only while this year's training rows are not frozen yet.
        need_full = not (out / 'frozen' / f'f1-train-{year}.pkl').exists()
        _frozen_script(code, 'engine_lean.py', work, data,
                       env={'KEYS': 'keys.csv', 'OUT': '-', 'OUT_F1': 'feat.pkl' if need_full else '', 'OUT_F1_KEYS': 'feat_keys.pkl'})
        feat = pd.read_pickle(work / 'feat.pkl') if need_full else None
        train, train_sha = training_rows(feat, year, out / 'frozen')
        pd.concat([train, pd.read_pickle(work / 'feat_keys.pkl')], ignore_index=True).to_pickle(work / 'feat_fit.pkl')
        del feat, train
        _frozen_script(code, 'model.py', work, data, args=(str(year), 'softbook'), env={'FEAT': 'feat_fit.pkl'})
        preds = pd.read_pickle(work / 'preds_softbook.pkl')
        preds = preds[(preds['status'] == 'key') & ~preds['tour_id'].isin(probe_tours)]
        preds = preds.assign(best_of=preds['bo5'].map({True: 5, False: 3}))[['tour_id', 'winner_id', 'loser_id', 'best_of', 'p_cal', 'cal_slope']]
        preds = preds.rename(columns={'winner_id': 'p1_id', 'loser_id': 'p2_id', 'p_cal': 'p_f1'})
        result = frame.merge(preds, on=['tour_id', 'p1_id', 'p2_id', 'best_of'], how='left', validate='one_to_one')
        if result['p_f1'].isna().any() or not result['p_f1'].between(0, 1).all():
            raise RuntimeError('the model run did not return a chance for every key')
        result['fit_year'] = year
        return result, train_sha
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _stamp(moment):
    return moment.astimezone(UTC).replace(microsecond=0).isoformat()


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_bytes(data)
    temp.replace(path)


def _manifest_lines(out):
    path = Path(out) / 'manifest.jsonl'
    return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x.strip()] if path.exists() else []


def write_forecasts(out, now, rows, meta):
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
        writer.writerow({'generated_at': _stamp(now), 'ratings_day': meta['ratings_day'], 'train_through': meta['train_through'],
                         'export_completed_at': meta['export_completed_at'], 'model': 'F1', 'tour_id': r['tour_id'],
                         'tournament': r['tournament'], 'level': r['level'], 'court_id': r['court_id'], 'best_of': r['best_of'],
                         'p1_id': r['p1_id'], 'p2_id': r['p2_id'], 'listed': r['listed'], 'listed_round': r['listed_round'],
                         'p_f1': f"{float(r['p_f1']):.6f}", 'cal_slope': f"{float(r['cal_slope']):.6f}", 'fit_year': r['fit_year'],
                         'train_rows_sha256': meta['train_rows_sha256'], 'code_sha256': meta['code_sha256']})
    packed = io.BytesIO()
    with gzip.GzipFile(fileobj=packed, mode='wb', mtime=0, filename='') as handle:
        handle.write(text.getvalue().encode('utf-8'))
    _atomic(path, packed.getvalue())
    lines = _manifest_lines(out)
    entry = {'file': path.relative_to(out).as_posix(), 'sha256': sha_bytes(packed.getvalue()), 'rows': len(rows),
             'generated_at': _stamp(now), 'train_through': meta['train_through'], 'prev': digest(lines[-1]) if lines else ''}
    with (out / 'manifest.jsonl').open('a', encoding='utf-8', newline='') as handle:
        handle.write(json.dumps(entry, sort_keys=True, separators=(',', ':')) + '\n')
    return path, True


def verify_manifest(out):
    """Check every forecast file against the manifest and the chain between lines. Returns the number of files."""
    previous = ''
    lines = _manifest_lines(out)
    for entry in lines:
        if entry.get('prev', '') != previous:
            raise ValueError(f"manifest chain broken at {entry.get('file')}")
        path = Path(out) / entry['file']
        if not path.is_file() or sha_bytes(path.read_bytes()) != entry['sha256']:
            raise ValueError(f"{entry['file']} is missing or differs from the manifest")
        previous = digest(entry)
    return len(lines)


def _read(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def _export_time(root, now):
    try:
        status = json.loads((Path(root) / 'data/oncourt/extraction-status.json').read_text(encoding='utf-8'))
        done = datetime.fromisoformat(str(status.get('completed_at')))
    except (OSError, ValueError, TypeError) as exc:
        raise StaleExportError('OnCourt export status could not be read') from exc
    done = done if done.tzinfo else done.replace(tzinfo=UTC)
    if status.get('state') != 'VERIFIED':
        raise StaleExportError(f"OnCourt export is {status.get('state')}, not VERIFIED")
    if not timedelta(0) <= now - done <= MAX_EXPORT_AGE:
        raise StaleExportError(f'OnCourt export finished {_stamp(done)}; too old or in the future')
    return done


def run(root, out, code, now=None):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    root, out = Path(root), Path(out)
    ratings_day, train_through = clock(now)
    status = {'version': VERSION, 'checked_at': _stamp(now), 'ratings_day': ratings_day.isoformat(), 'train_through': _stamp(train_through),
              'live_writes': False, 'role': 'Paper forecasts for the soft-book forward test. Nothing live reads them.'}
    try:
        export_done = _export_time(root, now)
        code_sha = verify_frozen(code)
        oncourt = root / 'data/oncourt'
        players = {_int(r['id']): r.get('name', '') for r in _read(oncourt / 'players_atp.csv')}
        tours = {_int(r['id']): r for r in _read(oncourt / 'tours_atp.csv')}
        keys = build_keys(_read(oncourt / 'today_atp.csv'), tours, players)
        status.update({'export_completed_at': _stamp(export_done), 'code_sha256': code_sha, 'rows': len(keys),
                       'listed_rows': sum(k['listed'] for k in keys), 'tournaments': len({k['tour_id'] for k in keys}),
                       'file': '', 'sha256': '', 'train_rows_sha256': ''})
        if keys:
            result, train_sha = run_f1(keys, root=root, code=code, out=out, ratings_day=ratings_day)
            meta = {'ratings_day': ratings_day.isoformat(), 'train_through': _stamp(train_through),
                    'export_completed_at': _stamp(export_done), 'code_sha256': code_sha, 'train_rows_sha256': train_sha}
            path, _ = write_forecasts(out, now, result.to_dict('records'), meta)
            status.update({'file': path.relative_to(out).as_posix(), 'sha256': sha_bytes(path.read_bytes()), 'train_rows_sha256': train_sha})
        status['state'] = 'CURRENT'
    except Exception as exc:
        status.update({'state': 'FAILED', 'error_type': type(exc).__name__})
        _atomic(out / 'status.json', json.dumps(status, indent=2, sort_keys=True).encode())
        raise
    _atomic(out / 'status.json', json.dumps(status, indent=2, sort_keys=True).encode())
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--out', type=Path, required=True, help='private folder for the forecasts, outside the repo')
    parser.add_argument('--code', type=Path, default=os.environ.get('TENNIS_F1_CODE'), help='folder with the five frozen F1 files')
    parser.add_argument('--verify', action='store_true', help='only check the saved files against the manifest')
    args = parser.parse_args(argv)
    if args.verify:
        print(f'Soft-book forecasts: {verify_manifest(args.out)} files match the manifest.')
        return 0
    if not args.code:
        parser.error('--code (or TENNIS_F1_CODE) is required')
    status = run(args.root, args.out, Path(args.code))
    print(f"Soft-book forecasts: {status['rows']:,} pairs in {status['tournaments']} draws ({status['listed_rows']} listed), "
          f"ratings day {status['ratings_day']}. Paper only; nothing live reads this.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
