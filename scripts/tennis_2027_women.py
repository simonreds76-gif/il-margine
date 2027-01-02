#!/usr/bin/env python3
"""The women's part of the private 2027 report: every paper bet of W1 and T1 at the first Bet365 odds we saved
for which we had a forecast. A match listed before its forecast is shown at the next odds read that has one.

Display only. The registered forward test has its own count, its own quotes and its own look dates; none of that is run here
and no verdict is read. The bets come from the private scorer, unchanged and pinned by hash. Pinnacle is not read at all.

Once a day, in the evening run, the last week is scored again; older settled rows are kept, so the job stays small.
tennis_2027_report.py calls score(). This file holds no model and no result.
"""
import argparse, csv, hashlib, importlib, json, math, os, shutil, subprocess, sys, tempfile, types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_forecast as sb

UTC = timezone.utc
START = datetime(2027, 1, 1, tzinfo=UTC)
RESCORE_DAYS, PRICE_DAYS = 7, 14            # a match is on sale for less than a week before it starts
RESULTS_FROM = '2026-12-01'
PRICES = 'prices/tennis-softbook'
BOOK = 'Bet365'

# The private files this step runs or reads, by sha256. A changed or missing file stops the women's part.
PINS = {
    'wf1_score_w.py': '9d01a04b02f0d4487576f6b1f1a996e541cf1858dc2c4b5467c2024a3c8e9441',
    'timed_w.py': 'ce1c862baea0645340ebe6f6e4676ae2cfab9a5d43ed424187302a8023caf49b',
    'h2lib.py': 'b76e136f56077164c7fb509311a2e1010649a1f6f3a094b6d66ad23d7a426fa3',
    'tennis_math.py': '5fc379241d1f98149ec5a3142549b011b8bd0f60c95dc41bcbae4311113e931d',
    'build_spine.py': '7be46493630ab14af47c57d5a150931c44e02cb01668a8353b21745bbc593e23',
    'lib_wta.py': '197823fba178b0527f04f75dae2f1d1b706f762798d91c8c0f9e1ff4c6472e71',
    'yearly/t1-ref-2027.npz': 'f06014683c1b27a3589c3234ab212d83d8e1739fd2a817a6719be2dc98b4e535',
}

RECORDS = {'w1': (('w1-main', 'WTA main tour'), ('w1-125', 'WTA 125')),
           't1': (('t1-total-main', 'Total games, WTA main tour'), ('t1-total-125', 'Total games, WTA 125'), ('t1-handicap-main', 'Handicaps, WTA main tour'), ('t1-handicap-125', 'Handicaps, WTA 125'))}
PREFIX = {'match_odds': 'w1', 'total_games': 't1-total', 'games_handicap': 't1-handicap'}


class PrivateCodeError(RuntimeError):
    pass


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_code(code, pins=None):
    for name, wanted in (PINS if pins is None else pins).items():
        path = Path(code) / name
        if not path.is_file() or sha256(path) != wanted:
            raise PrivateCodeError(f'{name} is missing or changed')


def ledger_rows(lines, names):
    """The model's bets at the first Bet365 odds with a forecast, as plain rows that can be saved.

    No Pinnacle is passed to the scorer here, so its BOTH line is that moment: the first listing, or, when the match
    was listed before its forecast, the first later read with a usable price and a forecast."""
    out = []
    for e in lines:
        if e['moment'] != 'BOTH' or e['bookmaker'] != BOOK or e['status'] != 'ok' or not e['side_model']:
            continue
        a, line, profit = e['side_model'] == 'A', e['line'], e['pnl_model']
        out.append({'market': e['market'], 'tour': e['tour'], 'tour_id': int(e['tour_id']), 'tournament': e['tournament'], 'kickoff': str(e['kickoff']), 'p1_id': int(e['lo']), 'p2_id': int(e['hi']),
                    'p1': names.get(int(e['lo']), str(e['lo'])), 'p2': names.get(int(e['hi']), str(e['hi'])), 'side': e['side_model'], 'line': None if e['market'] == 'match_odds' else float(line),
                    'odds': float(e['oA'] if a else e['oB']), 'chance': round(float(e['pA_model'] if a else 1 - e['pA_model']), 6), 'result': e['result'], 'outcome': e['outcome'],
                    'profit': None if profit is None or math.isnan(profit) else round(float(profit), 6)})
    return out


def women_bets(rows):
    """Saved rows as bets for the page. A push gives the stake back, so it is shown as void."""
    out = []
    for r in rows:
        if r['result'] == 'completed':
            status = 'void' if r['outcome'] == 'push' else 'win' if r['outcome'] == r['side'] else 'loss'
        else:
            status = r['result'] if r['result'] in ('pending', 'void') else 'other'
        a = r['side'] == 'A'
        player = r['p1'] if a else r['p2']
        pick = player if r['market'] == 'match_odds' else f"{'Over' if a else 'Under'} {r['line']:g}" if r['market'] == 'total_games' else f"{player} {r['line'] if a else -r['line']:+g}"
        out.append({'record': f"{PREFIX[r['market']]}-{'125' if r['tour'] == 'WTA 125' else 'main'}", 'start': r['kickoff'], 'status': status, 'profit': r['profit'] if status in ('win', 'loss') else None, 'odds': r['odds'],
                    'chance': r['chance'], 'tour': r['tour_id'], 'match': f"{r['p1']} v {r['p2']}", 'pick': pick, 'line': r['line'], 'count': None, 'later': None, 'tournament': r['tournament']})
    return out


def price_window(archive, target, since):
    """Copy the women's price files saved from the day of `since` on. Returns how many."""
    root, n = Path(archive) / PRICES, 0
    for path in sorted(root.glob('*/*/*/*-women.csv.gz')):
        if '-'.join(path.parts[-4:-1]) >= since.date().isoformat():
            place = Path(target) / path.relative_to(root); place.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, place); n += 1
    return n


def keep(out, now, run):
    """Score the last week with run(since) when it is due, and keep the older rows as saved."""
    import tennis_2027_report as report
    if now < START:
        return []
    path = Path(out) / 'women.json'
    saved = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'at': '2000-01-01T00:00:00+00:00', 'rows': []}
    if not report.refresh_due(report.sb_time(saved['at']), now):
        return saved['rows']
    since = max(START, (now - timedelta(days=RESCORE_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0))
    rows = report.merge_ledger(saved['rows'], [r for r in run(since) if report.sb_time(r['kickoff']) >= since], since)
    sb._atomic(path, json.dumps({'at': now.isoformat(), 'rows': rows}).encode())
    return rows


def load_scorer(code):
    """The pinned scorer. Its reference spreads are worked out in small blocks: the same numbers with far less memory."""
    sys.dont_write_bytecode = True                          # leave no cache in the private folder
    sys.path.insert(0, str(code))
    try:
        import sklearn.linear_model  # noqa: F401
    except ImportError:                                     # only the report tables fit weights, and they are not used here
        fake = types.ModuleType('sklearn.linear_model'); fake.LogisticRegression = None
        sys.modules['sklearn'], sys.modules['sklearn.linear_model'] = types.ModuleType('sklearn'), fake
    scorer = importlib.import_module('wf1_score_w')
    whole = scorer.h2lib.dists
    scorer.h2lib.dists = lambda *a, **k: whole(*a, **{'chunk': 20, **k})
    return scorer


def results(code, oncourt, work):
    """The results table of the pinned builder, from a small copy of the export that starts in December 2026."""
    import pandas as pd
    folder = Path(work) / 'data' / 'oncourt'; folder.mkdir(parents=True)
    for name in ('players_wta.csv', 'tours_wta.csv'):
        shutil.copyfile(Path(oncourt) / name, folder / name)
    with (Path(oncourt) / 'games_wta.csv').open(encoding='utf-8-sig', newline='') as inp, (folder / 'games_wta.csv').open('w', encoding='utf-8', newline='') as out:
        reader = csv.DictReader(inp); writer = csv.DictWriter(out, reader.fieldnames, lineterminator='\n'); writer.writeheader()
        writer.writerows(r for r in reader if str(r.get('date', ''))[:10] >= RESULTS_FROM)
    env = {**os.environ, 'WTA_DATA': str(Path(work) / 'data') + os.sep, 'WTA_WORK': str(work) + os.sep, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8'}
    done = subprocess.run([sys.executable, str(Path(code) / 'build_spine.py')], cwd=str(code), env=env, capture_output=True, timeout=240, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if done.returncode:
        raise RuntimeError('the results table could not be built')
    table = pd.read_pickle(Path(work) / 'spine.pkl')
    return table[~table.united]


def run_scorer(code, forecasts, oncourt, archive, work, prices_from, now, sync=None):
    """The pinned scorer on this PC's inputs. Returns (its ledger, names by id, what was read)."""
    import pandas as pd
    check_code(code)
    if sync is None:
        from wta_returns_refresh import sync_recordings as sync
    sync(archive)
    folder = Path(work) / 'women'; folder.mkdir(parents=True)
    files = price_window(archive, folder / 'prices', prices_from)
    scorer = load_scorer(code)
    people = pd.read_csv(Path(oncourt) / 'players_wta.csv', usecols=['id', 'name'])
    rows = [r for r in scorer.read_soft(folder / 'prices') if r.get('bookmaker') == BOOK]
    table = results(code, oncourt, folder)
    ledger = scorer.build(rows, scorer.forecast_files(forecasts), None, scorer.Ref.load(Path(code) / 'yearly/t1-ref-2027.npz'), scorer.load_idmap(str(Path(code).parent / 'player-name-map.csv')), table,
                          index=scorer.T.name_index(people), now=now)
    return ledger, dict(zip(people.id, people.name)), {'price files': files, 'Bet365 price rows': len(rows), 'results since December': len(table)}


def score(code, forecasts, oncourt, archive, work, out, now, sync=None):
    """Rows of W1 and T1 for the page. `archive` is this PC's small copy of the private price store."""
    def run(since):
        if not (Path(forecasts) / 'manifest.jsonl').is_file():
            return []                                       # no forecast file yet, so there can be no bet
        ledger, names, _ = run_scorer(code, forecasts, oncourt, archive, work, since - timedelta(days=PRICE_DAYS - RESCORE_DAYS), now, sync)
        return ledger_rows(ledger.to_dict('records'), names) if len(ledger) else []
    return keep(out, now, run)


def main():
    """Check this PC's inputs before the first match. Every step runs for real; nothing is saved but the copy of the price files."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    for name in ('women-code', 'forecasts', 'archive'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--oncourt', type=Path, default=Path(__file__).resolve().parents[1] / 'data/oncourt')
    args = parser.parse_args()
    args.archive.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC)
    with tempfile.TemporaryDirectory(prefix='check-', dir=args.archive.parent) as work:
        ledger, _, read = run_scorer(args.women_code, args.forecasts, args.oncourt, args.archive, work, now - timedelta(days=PRICE_DAYS), now)
    print(', '.join(f'{k}: {v}' for k, v in read.items()) + f', quotes read: {len(ledger)}')
    print('Women check OK.')


if __name__ == '__main__':
    main()
