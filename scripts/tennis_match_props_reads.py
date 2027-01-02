"""Bet365 double faults and aces for ATP main tour matches, read inside the hourly tennis board job.

Two reads a match, as the double-fault record registers them: one early, after our forecast is saved, and one
shortly before the start. The fixtures come from the board that job has just read, so only the matches
themselves cost a call. Rows go to the month's own history file, next to the props job's, so the two jobs never
edit the same file. Prints counts only.
"""
import argparse
import csv
import gzip
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import moviodds_prices as movi

EARLY_HOURS = (11, 15, 19, 23)          # UK. Right after the two forecast runs, and twice for matches listed since.
LATE = (timedelta(minutes=25), timedelta(minutes=85))    # one hourly read falls in this hour before every start


def scraper():
    spec = importlib.util.spec_from_file_location('tennis_props_scraper', Path(__file__).with_name('tennis-props-scrape-bet365.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def newest_board(folder):
    files = [*Path(folder).rglob('*-board.json.gz'), *Path(folder).rglob('*-raw.json.gz')]
    if not files:
        return None
    with gzip.open(max(files, key=lambda p: p.stat().st_mtime), 'rt', encoding='utf-8') as handle:
        return json.load(handle).get('moviodds_board')


def late_test(rows, now):
    """A match with saved double faults, starting 25 to 85 minutes from now, and not read since 85 minutes before."""
    last = {}
    for row in rows:
        taken = movi.utc(row.get('capture_ts'))
        if row.get('bookmaker') == 'Bet365' and row.get('market') == 'double_faults' and taken and now-taken <= timedelta(days=7):
            pair = frozenset({movi.key(row.get('player')), movi.key(row.get('opponent'))})
            last[pair] = max(taken, last.get(pair, taken))
    return lambda pair, start: pair in last and LATE[0] <= start-now < LATE[1] and last[pair] < start-LATE[1]


def main(argv=None, clock=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', type=Path, required=True, help='Folder the board capture has just written')
    parser.add_argument('--inbox', type=Path, required=True)
    args = parser.parse_args(argv)
    clock = clock or (lambda: datetime.now(timezone.utc))
    now, scrape = clock(), scraper()
    history = args.inbox/f'bet365-lines-history-{now:%Y-%m}-matches.csv'
    board = newest_board(args.board)
    if not board:
        print('Tennis match props: no board read in this run. No calls made.')
        return 0
    saved = scrape.saved_rows(args.inbox, now)
    data, report = movi.tennis_match_board([], now, listing=board, late=late_test(saved, now), early=now.astimezone(movi.UK).hour in EARLY_HOURS,
                                           done=movi.saved_matches(saved, now), clock=clock)
    events, skipped = movi.normalize(data, 'tennis', clock(), match_ladder=True)
    rows = scrape.dedupe_snapshot_rows([row for event in events for market in event['bookmakers']['Bet365'] for row in scrape.extract_rows(event, 'Bet365', market)])
    args.inbox.mkdir(parents=True, exist_ok=True)
    added = scrape.append_history_rows(history, rows) if rows else 0
    print('Tennis match props: ' + json.dumps({**report, 'rows': len(rows), 'rows_added': added, 'skipped': dict(skipped)}))
    return 1 if report['errors'] and not report['read'] else 0


if __name__ == '__main__':
    sys.exit(main())
