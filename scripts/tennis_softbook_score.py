"""Joins saved soft-book match-winner prices to saved paper forecasts and to results. Research only.

No model, weight, price or result lives in this file. It reads private folders given on
the command line and writes a private folder. Nothing live reads its output, and it
writes nothing to the site or the database. Real stake is zero.

For each book, a match counts when its listing has both sides priced, is not suspended,
carries both exact OnCourt ids and has a price time before the start. The join then is:
  price    the first run that shows the match for that book ("first"), or the last one
           before the start ("last"). One match per book is the same event id, or the
           same pair on the same start day. An unusable first listing is left out; it is
           never swapped for a later one, also when the match comes back under a new id.
  forecast the newest saved forecast that was written before the price time (so it
           existed when the price was taken) and whose train_through is before it. Every
           forecast file is checked against the hash-chained manifest first. A draw with
           two formats takes the one of the listed round; the played round decides only
           when no forecast file listed the match before its start.
  draw     a finished draw stays in the forecast files for days, so two players can sit
           in last week's draw and in this week's at once. The match belongs to the
           tournament that holds its result (only which event it was is read, never who
           won), and that tournament's forecast is used. No result yet and two draws:
           left out until the result arrives. A result in two of them: never guessed.
  result   the one OnCourt result for that pair in that tournament. A retirement or a
           walkover is void. No result yet is pending, never a loss. Two results, two
           draws or a result dated far from the start: left out, never guessed.

Two readings per book: the forecast alone ("model") and the fixed blend with the book's
own margin-free price ("blend", market-derived). The blend weights, the money rule and
the look points come from a private rules file:
  {"weights": {"<segment>": {"book": w, "model": w}}, "ev_min": x, "ev_max": x, "max_odds": x,
   "looks": [n, ...], "final_date": "YYYY-MM-DD", "primary": {"bookmaker": "...", "segments": ["..."]}}

Only the three main reads of a day are read: the runs that take all three books, which save a raw
file beside their price file. The hourly Bet365-only reads save no raw file and are passed over,
so a first listing and a last price mean what they meant when the test was registered. The
counts say how many files were passed over.

Blank OnCourt ids are filled with the capture's exact-name rule (--players), once per
price file, and saved in <out>/id-fills.json. A saved fill is never changed, so a later
player file cannot move old rows. The price files are not rewritten.

Reporting only, no rule in it: every book but the primary one is shown in two parts, capture
runs before 5 January 2027 00:00 UTC and runs from then on, never added together (from
that time the second source is read about once a day). "Best of three" is the highest
price on each side among the books that list the same two players in the same run, with
the forecast alone; it needs two books and is descriptive.

Every run writes <out>/coverage.json with counts only. Money and probability numbers are
written only with --reveal, and only when a registered look point is due for a segment
(settled bets of the primary reading, or the final date). Each look is logged in
<out>/looks.jsonl and cannot be repeated.

  python scripts/tennis_softbook_score.py --prices <folder> --forecasts <folder> --results <oncourt folder>
      --rules <private json> --out <private folder> [--players players_atp.csv] [--reveal]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import random
import re
import sys
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
VERSION = 'tennis-softbook-score-v4'    # v2: a pair in two draws takes the draw that holds its result. v3: reporting in two parts. v4: main reads only
MAIN_READ = '-raw.json.gz'              # a main read (all three books) saves this beside its price file; an hourly Bet365-only read does not
MAIN_ROUND_MIN = 4            # OnCourt rounds below 4 are qualifying (the same cut the forecast job uses)
RESULT_DAYS = (-1, 3)         # a result may be dated from one day before to three days after the listed start
READINGS = ('blend', 'model')
PRICES = ('first', 'last')
SPLIT_AT = datetime(2027, 1, 5, tzinfo=timezone.utc)   # from this time the second source is read about once a day, not three times
PARTS = ('before', 'from')    # capture runs before SPLIT_AT and from it: the other books' tables are shown in these two parts, never pooled
SAME_MATCH = timedelta(days=1)                         # books list different starts for one match; starts this close are the same match
LEDGER = ('bookmaker', 'price', 'segment', 'tour_id', 'lo', 'hi', 'kickoff', 'run', 'price_time', 'o_lo', 'o_hi', 'forecast_file',
          'train_through', 'p_model', 'p_book', 'p_blend', 'outcome', 'lo_won', 'bet_model', 'profit_model', 'bet_blend', 'profit_blend')


class LookNotDue(RuntimeError):
    pass


def parse_time(value):
    try:
        stamp = datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return stamp.astimezone(UTC) if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def _int(value):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def _float(value):
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _logit(p):
    p = min(max(p, 1e-5), 1 - 1e-5)
    return math.log(p / (1 - p))


def margin_free(odds, other):
    """Chance of the first side with the margin removed by the power method."""
    a, b = 1 / odds, 1 / other
    lo, hi = 0.5, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        if a ** k + b ** k < 1:
            hi = k
        else:
            lo = k
    k = (lo + hi) / 2
    return a ** k / (a ** k + b ** k)


def blend(p_book, p_model, weights):
    return 1 / (1 + math.exp(-(weights['book'] * _logit(p_book) + weights['model'] * _logit(p_model))))


# ---------------------------------------------------------------- prices

def price_files(folder):
    """(the price files of the main reads, how many hourly Bet365-only price files were passed over)."""
    main, passed = [], 0
    for path in sorted(Path(folder).rglob('*-prices.csv.gz')):
        if path.with_name(path.name[:-len('-prices.csv.gz')] + MAIN_READ).is_file():
            main.append(path)
        else:
            passed += 1
    return main, passed


def read_prices(folder):
    """Every row of the main reads' price files. Hourly Bet365-only files are never read."""
    rows = []
    for path in price_files(folder)[0]:
        with gzip.open(path, 'rt', encoding='utf-8', newline='') as handle:
            for row in csv.DictReader(handle):
                row['_file'] = path.relative_to(folder).as_posix()
                rows.append(row)
    return rows


def fill_ids(rows, players, sidecar=None, now=None):
    """Fill blank OnCourt ids with the capture's own exact-name rule (one singles player or nothing).

    With a side file, each price file's names are resolved once and saved; a saved answer, blank included,
    is never changed. Without a player file only saved answers are applied."""
    import tennis_softbook_capture as capture
    saved = {'version': 1, 'files': {}}
    if sidecar and Path(sidecar).is_file():
        saved = json.loads(Path(sidecar).read_text(encoding='utf-8'))
    index, changed = (capture.player_index(players) if players else None), False
    for r in rows:
        known = saved['files'].get(r.get('_file')) if sidecar else None
        for side in ('home', 'away'):
            if str(r.get(f'{side}_oncourt_id') or '').strip():
                continue
            name = r.get(side, '')
            if known is not None and name in known['names']:
                r[f'{side}_oncourt_id'] = known['names'][name]
            elif index is not None and (known is None or known.get('open')):
                found = capture.oncourt_id(name, index)
                r[f'{side}_oncourt_id'] = found
                if sidecar:
                    known = saved['files'].setdefault(r.get('_file'), {'filled_at': (now or datetime.now(UTC)).replace(microsecond=0).isoformat(),
                                                                       'names': {}, 'open': True})
                    known['names'][name] = found
                    changed = True
    if changed:
        for item in saved['files'].values():
            item.pop('open', None)
        _atomic(Path(sidecar), json.dumps(saved, indent=1, sort_keys=True, ensure_ascii=False).encode('utf-8'))
    return rows


def _same(a, b):
    fold = lambda text: ' '.join(str(text or '').lower().split())
    return fold(a) == fold(b)


def listings(rows):
    """One entry per book, run and match from the match-winner rows, with a status and prices in lower-id order."""
    groups = defaultdict(list)
    for r in rows:
        if r.get('market') != 'ML':
            continue
        key = r.get('event_id') or f"{r.get('home')}|{r.get('away')}|{r.get('kickoff_utc')}"
        groups[(r.get('bookmaker', ''), r.get('captured_at', ''), key)].append(r)
    out = []
    for (book, run, key), part in groups.items():
        first = part[0]
        home_id, away_id = _int(first.get('home_oncourt_id')), _int(first.get('away_oncourt_id'))
        kickoff, run_time = parse_time(first.get('kickoff_utc')), parse_time(run)
        sides = {}
        for r in part:
            for side in ('home', 'away'):
                if _same(r.get('side'), first.get(side)):
                    sides.setdefault(side, r)
        entry = {'bookmaker': book, 'run': run_time, 'event_id': key, 'kickoff': kickoff, 'league': first.get('league', ''),
                 'home': first.get('home', ''), 'away': first.get('away', ''),
                 'ids': (min(home_id, away_id), max(home_id, away_id)) if None not in (home_id, away_id) and home_id != away_id else None}
        times = [parse_time(sides[s].get('price_time')) for s in sides]
        prices = {s: _float(sides[s].get('price')) for s in sides}
        if len(sides) < 2:
            entry['status'] = 'one_side_only'
        elif any(str(sides[s].get('suspended') or '').strip().lower() in ('true', '1', 'yes') for s in sides):
            entry['status'] = 'suspended'
        elif any(p is None or p <= 1 for p in prices.values()):
            entry['status'] = 'bad_price'
        elif home_id is None or away_id is None or home_id == away_id:
            entry['status'] = 'no_oncourt_id'
        elif any(t is None for t in times):
            entry['status'] = 'no_price_time'
        elif kickoff is None or run_time is None or max(times) >= kickoff or run_time >= kickoff:
            entry['status'] = 'price_time_not_before_start'
        else:
            flip = home_id > away_id
            entry.update(status='ok', lo=min(home_id, away_id), hi=max(home_id, away_id), price_time=max(times),
                         o_lo=prices['away' if flip else 'home'], o_hi=prices['home' if flip else 'away'])
        out.append(entry)
    return out


def _pair_keys(entry):
    """The pair by names and, when both ids are known, by ids."""
    fold = lambda text: ' '.join(str(text or '').lower().split())
    keys = [('names',) + tuple(sorted((fold(entry.get('home')), fold(entry.get('away')))))]
    if entry.get('ids'):
        keys.append(('ids',) + entry['ids'])
    return keys


def pick_listings(entries, which):
    """One entry per book and match. 'first': the first run that shows the match, usable or not. 'last': the last usable one.

    A match is the same event id, or the same pair on the same start day, so a match that comes back under a
    new event id keeps its first listing. 'relisted' counts the extra event ids folded into the match."""
    by_event, by_day, groups = {}, {}, []
    for entry in sorted(entries, key=lambda e: (e['run'] or datetime.min.replace(tzinfo=UTC))):
        day = entry['kickoff'].date().isoformat() if entry['kickoff'] else ''
        event_key = (entry['bookmaker'], entry['event_id'])
        day_keys = [(entry['bookmaker'], key, day) for key in _pair_keys(entry)]
        group = by_event.get(event_key) or next((by_day[k] for k in day_keys if k in by_day), None)
        if group is None:
            group = {'first': entry, 'last': None, 'events': set()}
            groups.append(group)
        by_event[event_key] = group
        for key in day_keys:
            by_day.setdefault(key, group)
        group['events'].add(entry['event_id'])
        if entry['status'] == 'ok':
            group['last'] = entry
    return [dict(g[which], relisted=len(g['events']) - 1) for g in groups if g[which] is not None]


# ---------------------------------------------------------------- forecasts

def load_forecasts(folder):
    """Saved forecast files, newest first, each checked against the manifest. Raises ValueError if one differs."""
    import tennis_softbook_forecast as forecast
    folder = Path(folder)
    forecast.verify_manifest(folder)
    files = []
    for entry in forecast._manifest_lines(folder):
        with gzip.open(folder / entry['file'], 'rt', encoding='utf-8', newline='') as handle:
            pairs = defaultdict(list)
            for r in csv.DictReader(handle):
                pairs[(_int(r['p1_id']), _int(r['p2_id']))].append(r)
        files.append({'file': entry['file'], 'generated_at': parse_time(entry['generated_at']),
                      'train_through': parse_time(entry['train_through']), 'pairs': pairs})
    return sorted(files, key=lambda f: f['generated_at'], reverse=True)


def pick_forecast(files, listing, home=None):
    """The newest forecast for the pair that existed at the price time: written and trained before it.

    `home` is the tournament that holds the match's result (see played_in). When it is known, only that tournament's rows count."""
    for item in files:
        if not (item['generated_at'] < listing['price_time'] and item['train_through'] < listing['price_time']
                and item['generated_at'] < listing['kickoff']):
            continue
        rows = item['pairs'].get((listing['lo'], listing['hi']))
        if home is not None:
            rows = [r for r in rows or [] if _int(r['tour_id']) == home]
        if not rows:
            continue
        if len({r['tour_id'] for r in rows}) > 1:
            return {'status': 'ambiguous_two_draws'}
        formats = {_int(r['best_of']): _float(r['p_f1']) for r in rows}
        found = {'status': 'matched', 'file': item['file'], 'train_through': item['train_through'], 'tour_id': _int(rows[0]['tour_id']),
                 'level': rows[0]['level'], 'formats': formats, 'p_model': None, 'listed_round': None}
        listed = _listed(files, listing, rows[0]['tour_id'], preferred=item)
        if listed:
            found['listed_round'] = _int(listed.get('listed_round'))
        if len(formats) == 1:
            found['p_model'] = next(iter(formats.values()))
        elif listed:
            found['p_model'] = formats.get(_int(listed['best_of']))
        return found
    return {'status': 'no_forecast'}


def _listed(files, listing, tour_id, preferred):
    """The row that lists this match with its round: from the chosen file, else from the newest file written before the start."""
    for item in [preferred] + [f for f in files if f is not preferred and f['generated_at'] < listing['kickoff']]:
        rows = [r for r in item['pairs'].get((listing['lo'], listing['hi']), []) if r['tour_id'] == tour_id and str(r.get('listed')) == '1']
        if len(rows) == 1:
            return rows[0]
    return None


# ---------------------------------------------------------------- results

def load_results(folder):
    """(tour_id, lower id, higher id) -> result rows, played and not played."""
    index = defaultdict(list)
    for name, played in (('games_atp.csv', True), ('nonplayed-results_atp.csv', False)):
        path = Path(folder) / name
        if not path.is_file():
            if played:
                raise FileNotFoundError(f'{name} is missing from the results folder')
            continue
        with path.open(encoding='utf-8-sig', newline='') as handle:
            for r in csv.DictReader(handle):
                w, l, tour = _int(r.get('winner_id')), _int(r.get('loser_id')), _int(r.get('tour_id'))
                if None in (w, l, tour):
                    continue
                index[(tour, min(w, l), max(w, l))].append({'winner': w, 'round_id': _int(r.get('round_id')), 'played': played,
                                                            'result': str(r.get('result') or ''), 'date': str(r.get('date') or '')[:10]})
    return index


def draws_by_pair(results):
    """(lower id, higher id) -> the tournaments that hold a result row for the pair."""
    out = defaultdict(set)
    for tour_id, lo, hi in results:
        out[(lo, hi)].add(tour_id)
    return out


def played_in(draws, results, lo, hi, kickoff):
    """The one tournament that holds this match's result near the listed start, or None. It says which event it was, never who won."""
    found = [t for t in draws.get((lo, hi), ()) if settle(results, t, lo, hi, kickoff)['status'] in ('completed', 'retired', 'walkover')]
    return found[0] if len(found) == 1 else None


def settle(results, tour_id, lo, hi, kickoff):
    rows = results.get((tour_id, lo, hi), [])
    if not rows:
        return {'status': 'pending'}
    if len(rows) > 1:
        return {'status': 'ambiguous_result'}
    row = rows[0]
    try:
        gap = (date.fromisoformat(row['date']) - kickoff.date()).days
    except ValueError:
        return {'status': 'ambiguous_result'}
    if not RESULT_DAYS[0] <= gap <= RESULT_DAYS[1]:
        return {'status': 'ambiguous_result'}
    if not row['played']:
        return {'status': 'walkover', 'round_id': row['round_id']}
    if re.search(r'ret|def|w/o|walk', row['result'].lower()):
        return {'status': 'retired', 'round_id': row['round_id']}
    if not row['result'].strip():
        return {'status': 'pending'}
    return {'status': 'completed', 'lo_won': int(row['winner'] == lo), 'round_id': row['round_id']}


# ---------------------------------------------------------------- money

def choose_bet(p_lo, o_lo, o_hi, rules):
    """'lo', 'hi' or None: flat one unit where expected value is inside the band and the odds under the cap."""
    for side, p, odds in (('lo', p_lo, o_lo), ('hi', 1 - p_lo, o_hi)):
        value = round(p * odds - 1, 9)
        if rules['ev_min'] <= value <= rules['ev_max'] and odds <= rules['max_odds']:
            return side
    return None


def profit(side, o_lo, o_hi, outcome):
    if outcome.get('status') != 'completed':
        return 0.0
    won = outcome['lo_won'] == (1 if side == 'lo' else 0)
    return ((o_lo if side == 'lo' else o_hi) - 1) if won else -1.0


def interval(rows, measure, draws=2000, seed=16122026):
    """95% interval by resampling whole tournaments. (None, None) with fewer than two tournaments."""
    groups = defaultdict(list)
    for r in rows:
        groups[r['tour_id']].append(r)
    keys = sorted(groups)
    if len(keys) < 2:
        return (None, None)
    rng, values = random.Random(seed), []
    for _ in range(draws):
        sample = [r for _ in keys for r in groups[keys[rng.randrange(len(keys))]]]
        value = measure(sample)
        if value is not None:
            values.append(value)
    if not values:
        return (None, None)
    values.sort()
    at = lambda q: values[min(len(values) - 1, max(0, int(round(q * (len(values) - 1)))))]
    return (at(0.025), at(0.975))


# ---------------------------------------------------------------- the join

def segment_of(level, round_id):
    if level != 'ATP':
        return level
    if round_id is None:
        return 'ATP'
    return 'ATP main' if round_id >= MAIN_ROUND_MIN else 'ATP qualifying'


def join(entries, files, results, rules, which):
    """Rows for one price choice: every matched listing with its forecast, outcome, and the two readings' bets."""
    rows, left_out = [], defaultdict(Counter)
    seen, draws = set(), draws_by_pair(results)
    for entry in sorted(pick_listings(entries, which), key=lambda e: e['run']):
        book = entry['bookmaker']
        if entry.get('relisted'):
            left_out[book]['relisted'] += entry['relisted']
        if entry['status'] != 'ok':
            left_out[book][entry['status']] += 1
            continue
        found = pick_forecast(files, entry, played_in(draws, results, entry['lo'], entry['hi'], entry['kickoff']))
        if found['status'] != 'matched':
            left_out[book][found['status']] += 1
            continue
        key = (book, found['tour_id'], entry['lo'], entry['hi'])
        if key in seen:
            left_out[book]['relisted'] += 1
            continue
        seen.add(key)
        outcome = settle(results, found['tour_id'], entry['lo'], entry['hi'], entry['kickoff'])
        round_id = found['listed_round'] if found['listed_round'] is not None else outcome.get('round_id')
        p_model = found['p_model']
        if p_model is None and round_id is not None:        # two formats and never listed: the played round decides
            p_model = found['formats'].get(5 if round_id >= MAIN_ROUND_MIN else 3)
        if outcome['status'] == 'ambiguous_result':
            left_out[book]['ambiguous_result'] += 1
            continue
        segment = segment_of(found['level'], round_id)
        row = {'bookmaker': book, 'price': which, 'segment': segment, 'tour_id': found['tour_id'], 'lo': entry['lo'], 'hi': entry['hi'],
               'kickoff': entry['kickoff'].isoformat(), 'run': entry['run'].isoformat(), 'price_time': entry['price_time'].isoformat(),
               'o_lo': entry['o_lo'], 'o_hi': entry['o_hi'], 'forecast_file': found['file'], 'train_through': found['train_through'].isoformat(),
               'p_model': p_model, 'p_book': margin_free(entry['o_lo'], entry['o_hi']), 'p_blend': None,
               'outcome': outcome['status'], 'lo_won': outcome.get('lo_won', '')}
        weights = rules.get('weights', {}).get(segment)
        if weights and p_model is not None:
            row['p_blend'] = blend(row['p_book'], p_model, weights)
        for reading in READINGS:
            p = row['p_' + reading]
            side = choose_bet(p, entry['o_lo'], entry['o_hi'], rules) if p is not None else None
            row['bet_' + reading] = side or ''
            row['profit_' + reading] = profit(side, entry['o_lo'], entry['o_hi'], outcome) if side else 0.0
        rows.append(row)
    return rows, left_out


def part_of(row):
    """'before' or 'from': on which side of SPLIT_AT the capture run of a listing or joined row falls."""
    run = row['run'] if isinstance(row['run'], datetime) else parse_time(row['run'])
    return 'from' if run >= SPLIT_AT else 'before'


def coverage(entries, rows, left_out, which, primary=None):
    """Counts only: no price, no chance, no result of any bet. With `primary`, the other books also get their counts in two parts."""
    cells = {}
    for book in sorted({e['bookmaker'] for e in entries}):
        mine = [r for r in rows if r['bookmaker'] == book]
        cell = {'listings': sum(1 for e in pick_listings(entries, 'first') if e['bookmaker'] == book),
                'left_out': dict(sorted(left_out.get(book, {}).items())), 'matched': dict(Counter(r['segment'] for r in mine)),
                'outcomes': {}, 'bets': {}}
        for segment in sorted({r['segment'] for r in mine}):
            part = [r for r in mine if r['segment'] == segment]
            cell['outcomes'][segment] = dict(Counter(r['outcome'] for r in part))
            cell['bets'][segment] = {}
            for reading in READINGS:
                bets = [r for r in part if r['bet_' + reading]]
                cell['bets'][segment][reading] = {'placed': len(bets), 'settled': sum(r['outcome'] == 'completed' for r in bets),
                                                  'void': sum(r['outcome'] in ('retired', 'walkover') for r in bets),
                                                  'pending': sum(r['outcome'] == 'pending' for r in bets)}
        if primary is not None and book != primary:
            listed = [e for e in pick_listings(entries, 'first') if e['bookmaker'] == book and e.get('run') is not None]
            cell['parts'] = {part: {'listings': sum(part_of(e) == part for e in listed),
                                    'matched': dict(Counter(r['segment'] for r in mine if part_of(r) == part))} for part in PARTS}
        cells[book] = cell
    return cells


def _log_loss(p, won):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return -math.log(p if won else 1 - p)


def score_rows(rows):
    """Money and probability lines for one segment. Called only at a registered look."""
    out = []
    for price in PRICES:
        for book in sorted({r['bookmaker'] for r in rows}):
            part = [r for r in rows if r['bookmaker'] == book and r['price'] == price]
            for reading in READINGS:
                done = [r for r in part if r['outcome'] == 'completed' and r['p_' + reading] is not None]
                if not done:
                    continue
                for r in done:
                    r['_d'] = _log_loss(r['p_' + reading], r['lo_won']) - _log_loss(r['p_book'], r['lo_won'])
                bets = [r for r in done if r['bet_' + reading]]
                mean = lambda rs, f: sum(f(r) for r in rs) / len(rs)
                roi = lambda rs: (lambda b: 100 * sum(r['profit_' + reading] for r in b) / len(b) if b else None)([r for r in rs if r['bet_' + reading]])
                line = {'bookmaker': book, 'price': price, 'reading': reading, 'matches': len(done), 'tournaments': len({r['tour_id'] for r in done}),
                        'log_loss': mean(done, lambda r: _log_loss(r['p_' + reading], r['lo_won'])),
                        'log_loss_book': mean(done, lambda r: _log_loss(r['p_book'], r['lo_won'])),
                        'log_loss_minus_book': mean(done, lambda r: r['_d']),
                        'log_loss_minus_book_95': interval(done, lambda rs: mean(rs, lambda r: r['_d'])),
                        'bets': len(bets), 'won': sum(r['profit_' + reading] > 0 for r in bets), 'lost': sum(r['profit_' + reading] < 0 for r in bets),
                        'void': sum(1 for r in part if r['bet_' + reading] and r['outcome'] in ('retired', 'walkover')),
                        'pending': sum(1 for r in part if r['bet_' + reading] and r['outcome'] == 'pending'),
                        'profit': sum(r['profit_' + reading] for r in bets), 'roi_pct': roi(done), 'roi_pct_95': interval(done, roi)}
                running = peak = drawdown = 0.0
                for r in sorted(bets, key=lambda r: r['kickoff']):
                    running += r['profit_' + reading]
                    peak = max(peak, running)
                    drawdown = max(drawdown, peak - running)
                line['max_drawdown'] = drawdown
                out.append(line)
    return out


def score_parts(rows, primary):
    """The lines of a look: the primary book in one part ('all'), every other book in two parts, never pooled."""
    out = [dict(line, part='all') for line in score_rows([r for r in rows if r['bookmaker'] == primary])]
    for part in PARTS:
        out += [dict(line, part=part) for line in score_rows([r for r in rows if r['bookmaker'] != primary and part_of(r) == part])]
    return out


def best_of_three(rows, rules):
    """Descriptive: the highest price on each side among the books that list the same two players in the same run, forecast alone.

    First listings that joined a forecast only. A group needs two books. The chance is the newest forecast's among the group's rows."""
    groups = defaultdict(list)
    for r in rows:
        if r['price'] == 'first' and r['p_model'] is not None:
            groups[(r['lo'], r['hi'], r['run'])].append(r)
    found = []
    for part in groups.values():
        part.sort(key=lambda r: r['kickoff'])
        match = [part[0]]
        for r in part[1:] + [None]:
            if r is None or parse_time(r['kickoff']) - parse_time(match[0]['kickoff']) > SAME_MATCH:
                if len({x['bookmaker'] for x in match}) >= 2:
                    newest = max(match, key=lambda x: (x['train_through'], x.get('forecast_file', '')))
                    o_lo, o_hi = max(x['o_lo'] for x in match), max(x['o_hi'] for x in match)
                    side = choose_bet(newest['p_model'], o_lo, o_hi, rules)
                    outcome = {'status': newest['outcome'], 'lo_won': newest['lo_won']}
                    found.append({'segment': newest['segment'], 'part': part_of(newest), 'tour_id': newest['tour_id'], 'outcome': newest['outcome'],
                                  'bet': side or '', 'profit': profit(side, o_lo, o_hi, outcome) if side else 0.0})
                match = []
            if r is not None:
                match.append(r)
    out = []
    roi = lambda rs: (lambda b: 100 * sum(r['profit'] for r in b) / len(b) if b else None)([r for r in rs if r['bet']])
    for segment, part in sorted({(g['segment'], g['part']) for g in found}):
        mine = [g for g in found if (g['segment'], g['part']) == (segment, part)]
        done = [g for g in mine if g['outcome'] == 'completed']
        bets = [g for g in done if g['bet']]
        out.append({'segment': segment, 'part': part, 'matches': len(done), 'tournaments': len({g['tour_id'] for g in done}), 'bets': len(bets),
                    'won': sum(g['profit'] > 0 for g in bets), 'lost': sum(g['profit'] < 0 for g in bets),
                    'void': sum(1 for g in mine if g['bet'] and g['outcome'] in ('retired', 'walkover')),
                    'pending': sum(1 for g in mine if g['bet'] and g['outcome'] == 'pending'),
                    'profit': sum(g['profit'] for g in bets), 'roi_pct': roi(done), 'roi_pct_95': interval(done, roi)})
    return out


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_bytes(data)
    temp.replace(path)


def looks_due(first_rows, rules, logged, today):
    """segment -> the registered look that is due now and has not been taken."""
    primary, due = rules.get('primary', {}), {}
    final = date.fromisoformat(rules['final_date']) if rules.get('final_date') else None
    for segment in primary.get('segments', []):
        settled = sum(1 for r in first_rows if r['bookmaker'] == primary.get('bookmaker') and r['segment'] == segment
                      and r['bet_blend'] and r['outcome'] == 'completed')
        taken = {x['look'] for x in logged if x['segment'] == segment}
        if 'final' in taken:
            continue
        if final and date.fromisoformat(today) >= final and settled:
            due[segment] = 'final'
            continue
        reached = [n for n in sorted(rules.get('looks', [])) if settled >= n]
        if reached and reached[-1] not in taken and not any(isinstance(t, int) and t > reached[-1] for t in taken):
            due[segment] = reached[-1]
    return due


def run(*, prices, forecasts, results, rules, out, players=None, reveal=False, today=None, now=None):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    today = today or now.date().isoformat()
    out = Path(out)
    rows = read_prices(prices)
    fill_ids(rows, players, out / 'id-fills.json', now)
    entries, files, outcome_index = listings(rows), load_forecasts(forecasts), load_results(results)
    joined, report = {}, {'version': VERSION, 'checked_at': now.replace(microsecond=0).isoformat(), 'live_writes': False,
                          'price_runs': len({r.get('captured_at') for r in rows}), 'price_rows': len(rows),
                          'price_files': dict(zip(('read', 'hourly_not_read'), (len(price_files(prices)[0]), price_files(prices)[1]))),
                          'forecast_files': len(files), 'coverage': {}}
    for which in PRICES:
        joined[which], left_out = join(entries, files, outcome_index, rules, which)
        report['coverage'][which] = coverage(entries, joined[which], left_out, which, primary=rules.get('primary', {}).get('bookmaker'))
    log_path = out / 'looks.jsonl'
    logged = [json.loads(x) for x in log_path.read_text(encoding='utf-8').splitlines() if x.strip()] if log_path.exists() else []
    due = looks_due(joined['first'], rules, logged, today)
    report['looks_due'] = due
    report['looks_taken'] = [{'segment': x['segment'], 'look': x['look'], 'at': x['at']} for x in logged]
    _atomic(out / 'coverage.json', json.dumps(report, indent=2, sort_keys=True).encode())
    if not reveal:
        return report
    if not due:
        raise LookNotDue('no registered look point is due; counts are in coverage.json')
    report['look'] = {}
    for segment, look in due.items():
        part = [dict(r) for which in PRICES for r in joined[which] if r['segment'] == segment]
        primary = rules['primary']['bookmaker']
        settled = sum(1 for r in joined['first'] if r['bookmaker'] == primary and r['segment'] == segment and r['bet_blend'] and r['outcome'] == 'completed')
        result = {'segment': segment, 'look': look, 'settled_primary_bets': settled, 'at': now.replace(microsecond=0).isoformat(),
                  'rows': score_parts(part, primary), 'best_of_three': [g for g in best_of_three(part, rules) if g['segment'] == segment]}
        slug = re.sub(r'[^a-z0-9]+', '-', segment.lower()).strip('-')
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=LEDGER, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        writer.writerows(part)
        _atomic(out / f'look-{look}-{slug}-ledger.csv', text.getvalue().encode())
        _atomic(out / f'look-{look}-{slug}.json', json.dumps(result, indent=2, sort_keys=True).encode())
        with log_path.open('a', encoding='utf-8', newline='') as handle:
            handle.write(json.dumps({'segment': segment, 'look': look, 'settled_primary_bets': settled, 'at': result['at']}, sort_keys=True) + '\n')
        report['look'][segment] = result
    return report


def _load_players(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--prices', type=Path, required=True, help='private folder with the saved price files')
    parser.add_argument('--forecasts', type=Path, required=True, help='private folder with the saved forecasts and manifest')
    parser.add_argument('--results', type=Path, required=True, help='OnCourt export folder')
    parser.add_argument('--rules', type=Path, required=True, help='private JSON with the fixed weights, money rule and look points')
    parser.add_argument('--out', type=Path, required=True, help='private folder for the counts and looks, outside the repo')
    parser.add_argument('--players', type=Path, help='players_atp.csv, to fill blank ids by the exact-name rule')
    parser.add_argument('--reveal', action='store_true', help='score a registered look that is due; refused otherwise')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    rules = json.loads(args.rules.read_text(encoding='utf-8'))
    try:
        report = run(prices=args.prices, forecasts=args.forecasts, results=args.results, rules=rules, out=args.out,
                     players=_load_players(args.players) if args.players else None, reveal=args.reveal)
    except LookNotDue as exc:
        print(f'Soft-book score: {exc}.')
        return 2
    first = report['coverage']['first']
    matched = sum(sum(c['matched'].values()) for c in first.values())
    settled = sum(n.get('completed', 0) for c in first.values() for n in c['outcomes'].values())
    print(f"Soft-book score: {report['price_runs']} price runs, {sum(c['listings'] for c in first.values())} first listings, "
          f"{matched} joined to a forecast, {settled} completed. Looks due: {report['looks_due'] or 'none'}. Paper only.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
