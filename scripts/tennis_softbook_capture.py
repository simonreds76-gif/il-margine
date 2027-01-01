"""Soft-book tennis prices for the 2027 rebuild: Bet365, Paddy Power and Ladbrokes.

Research capture only. No model, alert, price or record reads these files live.

Each run saves, for ATP and Challenger singles not yet started:
  - Bet365 main lines from one MoviOdds board read (match winner, games handicap,
    total games, as Bet365 lists them), each with Bet365's own price time;
  - Paddy Power and Ladbrokes match odds from odds-api.io (one events call, then
    one call per 10 matches, capped), each with the book's update time.
Every row has the capture time, the scheduled start and, where one OnCourt
singles player matches the name exactly, his OnCourt id (else blank, never guessed).

WTA and WTA 125 singles go to their own file, HHMM-women.csv.gz (24 Dec, for the women's
model). Women's and men's OnCourt ids overlap, so they are never mixed with the men's rows.
Bet365 needs no extra call; the other two get at most 5 more calls, after the men's.
Bet365 labels WTA 125 events plain "WTA", so tour "WTA" there means level not stated.

Files: <out>/YYYY/MM/DD/HHMM-prices.csv.gz, HHMM-women.csv.gz and HHMM-raw.json.gz (all original
responses). Run it through the shared provider meter so GK saves keep priority.

From January 2027 Bet365 is read every hour, at :15 UK. The 08:15, 14:15 and 20:15 reads are as
above. The other 21 read the Bet365 board only: one board request, no odds-api.io call. They save
the same two price files (Bet365 rows only) and HHMM-board.json.gz in place of the raw file.
An hourly read missed by more than 45 minutes is skipped, so two reads never land together.

  python scripts/tennis_softbook_capture.py --out <folder> [--players data/oncourt/players_atp.csv]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ODDS_API = 'https://api.odds-api.io/v3'
BOOKS = 'Paddy Power,Ladbrokes'
MAX_MULTI_CALLS = 10          # at most 100 matches per run from odds-api.io
MAX_WOMEN_CALLS = 5           # and at most 50 women's matches, asked for after the men's
DAYS_AHEAD = 2
FIELDS = ('captured_at', 'source', 'bookmaker', 'event_id', 'league', 'tour', 'kickoff_utc', 'home', 'away',
          'home_oncourt_id', 'away_oncourt_id', 'market', 'group_id', 'group_name', 'side', 'line', 'handicap',
          'price', 'price_time', 'suspended')


def parse_time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def tour_of(league):
    """ATP or Challenger from a league label, else '' (ITF, WTA, UTR, exhibitions)."""
    text = re.sub(r'\s+', ' ', str(league or '')).strip().lower()
    if text.startswith('challenger'):
        return 'Challenger'
    if text.startswith('atp') or re.match(r'(australian open|french open|roland garros|wimbledon|us open)\b.*\bmen', text):
        return 'ATP'
    return ''


def women_tour_of(league):
    """WTA or WTA 125 from a league label, else '' (ITF, UTR, juniors, men, team events)."""
    text = re.sub(r'\s+', ' ', str(league or '')).strip().lower()
    if re.search(r'\b(junior|juniors|girls|wheelchair)\b', text):
        return ''
    if re.match(r'wta\b', text):
        return 'WTA 125' if re.search(r'\b125k?\b', text) else 'WTA'
    if re.match(r'(australian open|french open|roland garros|wimbledon|us open)\b.*\bwomen', text):
        return 'WTA'
    return ''


def is_doubles(*values):
    text = ' '.join(str(v or '') for v in values)
    return '/' in text or bool(re.search(r'\b(doubles|md|wd|xd)\b', text.lower()))


def market_of(group_name):
    name = str(group_name or '').lower()
    if name in ('to win', 'match winner', 'ml', 'to win match'):
        return 'ML'
    if 'handicap' in name:
        return 'spread'
    if 'total' in name:
        return 'total'
    return 'other'


def normalize_bet365(data, now, tour_of=tour_of):
    rows, skipped = [], Counter()
    for m in (data or {}).get('matches') or []:
        if not isinstance(m, dict) or m.get('sport', 'tennis') != 'tennis':
            continue
        start = parse_time(m.get('kickoff_utc'))
        if m.get('in_play') is not False or not start or start <= now:
            skipped['in_play_or_started'] += 1
            continue
        if is_doubles(m.get('league'), m.get('home'), m.get('away')):
            skipped['doubles'] += 1
            continue
        tour = tour_of(m.get('league'))
        if not tour:
            skipped['not_atp_or_challenger'] += 1
            continue
        for q in m.get('quotes') or []:
            if not isinstance(q, dict) or q.get('odds_dec') in (None, ''):
                continue
            market = market_of(q.get('group_name'))
            # The board names match-winner players in 'label'; 'side' is only sent for lines.
            side = q.get('side') or (q.get('label') if market == 'ML' else '') or ''
            rows.append({'captured_at': now.isoformat(), 'source': 'moviodds', 'bookmaker': 'Bet365',
                         'event_id': str(m.get('id')), 'league': m.get('league', ''), 'tour': tour,
                         'kickoff_utc': m.get('kickoff_utc', ''), 'home': m.get('home', ''), 'away': m.get('away', ''),
                         'market': market, 'group_id': str(q.get('group_id', '')),
                         'group_name': q.get('group_name', ''), 'side': side, 'line': q.get('line', ''),
                         'handicap': q.get('handicap', ''), 'price': q.get('odds_dec'), 'price_time': q.get('ts', ''),
                         'suspended': q.get('suspended', '')})
    return rows, skipped


def league_name(event):
    league = event.get('league')
    return league.get('name', '') if isinstance(league, dict) else str(league or '')


def select_events(events, now, days_ahead=DAYS_AHEAD, tour_of=tour_of):
    kept, skipped = [], Counter()
    for e in events or []:
        if not isinstance(e, dict) or not e.get('id'):
            continue
        start = parse_time(e.get('date'))
        if not start or start <= now or start > now + timedelta(days=days_ahead):
            skipped['outside_window'] += 1
        elif is_doubles(league_name(e), e.get('home'), e.get('away')):
            skipped['doubles'] += 1
        elif not tour_of(league_name(e)):
            skipped['not_atp_or_challenger'] += 1
        else:
            kept.append(e)
    kept.sort(key=lambda e: parse_time(e.get('date')))
    return kept, skipped


def person(name):
    """odds-api.io writes 'Last, First'; turn it into 'First Last'."""
    text = str(name or '').strip()
    if ',' in text:
        last, first = text.split(',', 1)
        text = f'{first.strip()} {last.strip()}'
    return text


def normalize_odds_api(events, payload, now, tour_of=tour_of):
    by_id = {str(e['id']): e for e in events}
    rows = []
    for item in payload or []:
        event = by_id.get(str((item or {}).get('id')))
        if not event:
            continue
        home, away = person(event.get('home')), person(event.get('away'))
        for book, markets in (item.get('bookmakers') or {}).items():
            for market in markets if isinstance(markets, list) else []:
                if str(market.get('name')) != 'ML':
                    continue
                for odds in market.get('odds') or []:
                    for side, name in (('home', home), ('away', away)):
                        if odds.get(side) in (None, ''):
                            continue
                        rows.append({'captured_at': now.isoformat(), 'source': 'odds-api.io', 'bookmaker': book,
                                     'event_id': str(event['id']), 'league': league_name(event),
                                     'tour': tour_of(league_name(event)), 'kickoff_utc': event.get('date', ''),
                                     'home': home, 'away': away, 'market': 'ML', 'group_id': '', 'group_name': 'ML',
                                     'side': name, 'line': '', 'handicap': '', 'price': odds.get(side),
                                     'price_time': market.get('updatedAt', ''), 'suspended': ''})
    return rows


def fold(name):
    text = unicodedata.normalize('NFKD', str(name or ''))
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    return ' '.join(re.sub(r"[^a-z0-9 ]", ' ', text.replace('-', ' ')).split())


def player_index(players):
    """Folded singles name -> set of OnCourt ids. Pairs and suffixed names are never singles keys."""
    index = defaultdict(set)
    for p in players or []:
        name = str(p.get('name') or '')
        if '/' in name or not str(p.get('id') or '').isdigit():
            continue
        index[fold(name)].add(str(p['id']))
    return index


def oncourt_id(name, index):
    words = fold(name).split()
    if not words:
        return ''
    candidates = {' '.join(words)}
    if len(words) > 1:  # "M Rifqi Fitriadi" vs OnCourt "Fitriadi M Rifqi"
        candidates |= {' '.join(words[-1:] + words[:-1]), ' '.join(words[1:] + words[:1])}
    found = set().union(*(index.get(c, set()) for c in candidates))
    return next(iter(found)) if len(found) == 1 else ''


def add_oncourt_ids(rows, index):
    cache = {}
    for r in rows:
        for side in ('home', 'away'):
            name = r.get(side, '')
            if name not in cache:
                cache[name] = oncourt_id(name, index)
            r[f'{side}_oncourt_id'] = cache[name]
    return rows


def load_players(path):
    if not path or not Path(path).is_file():
        return []
    with open(path, encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def _gzip_bytes(text):
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode='wb', mtime=0) as handle:
        handle.write(text.encode('utf-8'))
    return buffer.getvalue()


def _csv_bytes(rows):
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=FIELDS, extrasaction='ignore', lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return _gzip_bytes(text.getvalue())


def _status(exc):
    # The shared provider meter refuses calls to keep GK saves and scorer reservations: a skip, not a fault.
    return 'METER_SKIPPED' if type(exc).__name__ == 'Denied' else 'FAILED'


def failed_sources(receipt):
    return [s for s in ('bet365', 'odds_api', 'women') if receipt[s]['status'] == 'FAILED']


def map_folder(folder, players, pattern='*-prices.csv.gz'):
    """Fill OnCourt ids into saved price files (run where the player file exists). Returns files changed."""
    index, changed = player_index(players), 0
    for path in sorted(Path(folder).rglob(pattern)):
        with gzip.open(path, 'rt', encoding='utf-8') as handle:
            rows = list(csv.DictReader(handle))
        before = [(r.get('home_oncourt_id'), r.get('away_oncourt_id')) for r in rows]
        add_oncourt_ids(rows, index)
        if before == [(r['home_oncourt_id'], r['away_oncourt_id']) for r in rows]:
            continue
        temp = path.with_name(path.name + '.tmp')
        temp.write_bytes(_csv_bytes(rows))
        temp.replace(path)
        changed += 1
    return changed


def capture_women(board, events, now, odds_get):
    """Women's rows, receipt and raw odds from the board and events list already read for the men."""
    receipt, rows, payload, chosen = {'status': 'OK', 'requests': 0}, [], [], []
    try:
        rows += normalize_bet365(board, now, women_tour_of)[0]
        found, _ = select_events(events if isinstance(events, list) else [], now, tour_of=women_tour_of)
        chosen = found[:10 * MAX_WOMEN_CALLS]
        receipt.update(events=len(found), events_skipped_by_cap=len(found) - len(chosen))
        for i in range(0, len(chosen), 10):
            receipt['requests'] += 1
            part = odds_get('odds/multi', {'eventIds': ','.join(str(e['id']) for e in chosen[i:i + 10]), 'bookmakers': BOOKS})
            payload += part if isinstance(part, list) else []
    except Exception as exc:  # never stops or changes the men's files
        receipt.update(status=_status(exc), error=type(exc).__name__)
    rows += normalize_odds_api(chosen, payload, now, women_tour_of)
    receipt['rows'] = len(rows)
    return rows, receipt, payload


class _BoardOnly(Exception):
    """A Bet365-only read: the other two books are not asked."""


def capture(out, now, *, movi_get, odds_get, players, books=True):
    """movi_get() -> MoviOdds board; odds_get(path, params) -> odds-api.io JSON (key added by the caller).
    books=False is a Bet365-only read: the board and nothing else, odds_get is never called."""
    receipt = {'captured_at': now.isoformat(), 'read': 'all' if books else 'bet365', 'bet365': {'status': 'OK', 'requests': 1},
               'odds_api': {'status': 'OK' if books else 'NOT_READ', 'requests': 0}, 'live_writes': False}
    raw, rows, chosen, payload = {}, [], [], []
    try:
        board = movi_get()
        raw['moviodds_board'] = board
        bet365, skipped = normalize_bet365(board, now)
        rows += bet365
        receipt['bet365'].update(rows=len(bet365), skipped=dict(skipped))
    except Exception as exc:  # one failed source never stops the other
        receipt['bet365'].update(status=_status(exc), error=type(exc).__name__)
    try:
        if not books:
            raise _BoardOnly
        receipt['odds_api']['requests'] += 1
        found = odds_get('events', {'sport': 'tennis', 'status': 'pending',
                                    'from': now.strftime('%Y-%m-%dT%H:%M:%SZ'),
                                    'to': (now + timedelta(days=DAYS_AHEAD)).strftime('%Y-%m-%dT%H:%M:%SZ')})
        raw['odds_api_events'] = found
        events, skipped = select_events(found if isinstance(found, list) else [], now)
        chosen = events[:10 * MAX_MULTI_CALLS]
        receipt['odds_api'].update(events=len(events), skipped=dict(skipped), events_skipped_by_cap=len(events) - len(chosen))
        for i in range(0, len(chosen), 10):
            receipt['odds_api']['requests'] += 1
            part = odds_get('odds/multi', {'eventIds': ','.join(str(e['id']) for e in chosen[i:i + 10]), 'bookmakers': BOOKS})
            payload += part if isinstance(part, list) else []
    except _BoardOnly:
        pass
    except Exception as exc:  # out of calls or a failed read: the matches already read are kept
        receipt['odds_api'].update(status=_status(exc), error=type(exc).__name__)
    if books:
        raw['odds_api_multi'] = payload
    try:
        book_rows = normalize_odds_api(chosen, payload, now)
        rows += book_rows
        receipt['odds_api']['rows'] = len(book_rows)
    except Exception as exc:  # an odd answer never costs the Bet365 rows
        receipt['odds_api'].update(status=_status(exc), error=type(exc).__name__)
    add_oncourt_ids(rows, player_index(players))
    receipt['rows'] = len(rows)
    receipt['rows_with_both_ids'] = sum(bool(r['home_oncourt_id'] and r['away_oncourt_id']) for r in rows)
    women, receipt['women'], women_raw = capture_women(raw.get('moviodds_board'), raw.get('odds_api_events'), now, odds_get)
    if books:
        raw['odds_api_multi_women'] = women_raw
    folder = Path(out) / now.strftime('%Y/%m/%d')
    folder.mkdir(parents=True, exist_ok=True)
    stem = now.strftime('%H%M')
    (folder / f'{stem}-prices.csv.gz').write_bytes(_csv_bytes(rows))
    (folder / f'{stem}-women.csv.gz').write_bytes(_csv_bytes(women))
    (folder / f"{stem}-{'raw' if books else 'board'}.json.gz").write_bytes(_gzip_bytes(json.dumps({'receipt': receipt, **raw}, default=str)))
    return receipt


def _live_getters():
    import requests
    from moviodds_prices import URL, download_response

    key = os.environ.get('ODDS_API_KEY') or os.environ.get('ODDS_API_IO_KEY') or ''

    def movi():
        return download_response(URL, {'sport': 'tennis', 'site': 'com', 'links': '1'}, allow_main=True)

    def odds(path, params):
        if not key:
            raise RuntimeError('odds-api.io key missing')
        response = requests.get(f'{ODDS_API}/{path}', params={'apiKey': key, **params}, timeout=30)
        if response.status_code != 200:
            raise RuntimeError(f'odds-api.io {path} HTTP {response.status_code}')  # never the URL: it holds the key
        return response.json()
    return movi, odds


MAIN_SLOTS_UK = ('08:15', '14:15', '20:15')                   # all three books
SLOTS_UK = tuple(f'{hour:02d}:15' for hour in range(24))      # Bet365 every hour; the 21 that are not main slots read the board only
SLOT_GRACE_HOURS = 5                                          # a main read that was missed is caught up within five hours, as before
HOURLY_GRACE_HOURS = 0.75                                     # an hourly read missed by more than 45 minutes is skipped
SAVED = re.compile(r'(\d{4})/(\d{2})/(\d{2})/(\d{2})(\d{2})-(prices\.csv|raw\.json)\.gz$')


def _now():
    return datetime.now(timezone.utc).replace(second=0, microsecond=0)


def saved_capture_times(folder, all_books=False):
    """Capture times (UTC) of the reads already saved under the private archive folder: every read has a price file,
    and only a read of all three books has a raw file (a Bet365-only read saves a board file)."""
    out = []
    for path in Path(folder).rglob('*-raw.json.gz' if all_books else '*-prices.csv.gz'):
        hit = SAVED.search(path.relative_to(folder).as_posix())
        if hit:
            out.append(datetime(*(int(x) for x in hit.groups()[:5]), tzinfo=timezone.utc))
    return sorted(out)


def read_due(now, archive):
    """(UK slot to read now, in UTC; True for all three books, False for Bet365 only), or None if nothing is due.
    A main slot (08:15, 14:15, 20:15) is covered only by a read of all three books. Any saved read covers an hourly slot."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import daily_slots
    main = daily_slots.due_slot(now, MAIN_SLOTS_UK, saved_capture_times(archive, all_books=True), grace_hours=SLOT_GRACE_HOURS)
    if main is not None:
        return main, True
    hourly = daily_slots.due_slot(now, SLOTS_UK, saved_capture_times(archive), grace_hours=HOURLY_GRACE_HOURS)
    return None if hourly is None else (hourly, False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--players', type=Path, default=ROOT / 'data/oncourt/players_atp.csv')
    parser.add_argument('--players-wta', type=Path, default=ROOT / 'data/oncourt/players_wta.csv')
    parser.add_argument('--map-only', action='store_true', help='Only fill OnCourt ids into saved files under --out')
    parser.add_argument('--due-in', type=Path, help='Backup clock: capture only if a UK slot is due and not saved in this archive folder (hourly; all three books at 08:15, 14:15 and 20:15)')
    args = parser.parse_args(argv)
    if args.map_only:
        print(f'Files updated with OnCourt ids: {map_folder(args.out, load_players(args.players))}')
        print(f"Women's files updated with OnCourt ids: {map_folder(args.out, load_players(args.players_wta), '*-women.csv.gz')}")
        return 0
    now = _now()
    books = True                                  # a run by hand reads all three books
    if args.due_in is not None:
        due = read_due(now, args.due_in)
        if due is None:
            print('Soft-book capture: no slot due (already saved or outside the window). No calls made.')
            return 0
        slot, books = due
        print(f"Soft-book capture: slot {slot:%H:%M} UTC is due ({'all three books' if books else 'Bet365 only'}).")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    movi, odds = _live_getters()
    receipt = capture(args.out, now,
                      movi_get=movi, odds_get=odds, players=load_players(args.players), books=books)
    print(json.dumps(receipt, sort_keys=True))
    return 1 if failed_sources(receipt) else 0


if __name__ == '__main__':
    sys.exit(main())
