"""Paper score for one registered slice: saved match-winner forecasts against one soft book's last price. Research only.

No model, weight, price, tournament name or result lives in this file. It reads private folders given on the
command line and writes a private folder. Nothing live reads its output, and it writes nothing to the site or
the database. Real stake is zero. The soft-book scorer (tennis_softbook_score.py) is imported, never changed.

Which tournaments count, the money rule, the blend weights and the look points come from a private rules file:
  {"primary": {"bookmaker": "...", "price": "last", "segment": "main"}, "sharp_bookmaker": "...",
   "events": {"rank": n, "court_id": n, "names": [...]}, "apart": {...}, "first_year": yyyy,
   "bet": {"ev_min": x, "min_odds": x, "max_odds": x}, "bet_descriptive": {...}, "weights": {"book": w, "model": w},
   "start_days": n, "close_minutes": n, "same_time_minutes": n, "hours_split": n,
   "looks": [{"name": "...", "kind": "descriptive|failure|verdict", "after": "<event name>", "year": yyyy}],
   "failure": {"min_bets": n, "small_below": n, "roi_floor_small_pct": x, "roi_floor_pct": x},
   "verdict": {"min_bets": n, "min_tournaments": n}, "min_close_share": x, "rough_below_tournaments": n,
   "draws": n, "seed": n}

The join, for each book and match of a counted tournament:
  start    the sharp book's start time, not the soft-book file's. A start that moves by up to start_days is the
           same match and its newest posted start is used. No sharp match, or two that fit: left out, counted.
  price    "last": the last capture run before that start which shows the match with both sides priced, not
           suspended and both OnCourt ids exact. "first": the first such run (shown apart).
  forecast the newest saved forecast written before that run and trained only on results known before it. The
           clock is the run, because the price was on offer at the run. (The soft-book test keeps its own clock.)
  draw     a finished draw stays in the forecast files for days, so two players can sit in last week's draw and in
           this week's at once. The match belongs to the tournament that holds its result. With no result yet and
           two counted draws: left out, counted, never guessed.
  bet      one per match: the side whose chance x price - 1 is at or above the floor with its price inside the
           band; if both, the higher value. Flat one unit. Retirement or walkover: void.
           A listed match with no result three days after its tournament's final was not played: void.
  close    the sharp book's last price in the minutes before the start, margin removed by the power method.
           Value against the close = price taken x that chance - 1. No close: the bet keeps its money numbers.

Every run writes <out>/coverage.json with counts only. Money and probability numbers are written only with
--reveal, and only when a registered look is due: three days after the date of the named event's final in the
results. A look counts the tournaments up to its named event, however late it is taken. It is refused, and not
spent, when no sharp capture was read around one of them. Each look is logged in <out>/looks.jsonl and cannot be repeated.

  python scripts/tennis_hard_masters_score.py --prices <folder> --forecasts <folder> --results <oncourt folder>
      --rules <private json> --out <private folder> [--sharp <csv or json of the sharp book's captures>] [--reveal]
Without --sharp the captures are read from the price-history table, only around each counted tournament; the
address and key come from the environment and are never printed.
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
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_score as sb  # noqa: E402

UTC = timezone.utc
VERSION = 'tennis-hard-masters-score-v1'
FETCH_DAYS = (-4, 18)        # the price-history table is read only around each counted tournament: from 4 days before its listed week to 18 after
FINAL_ROUND = 12
PRICES = ('last', 'first')
VOID = ('retired', 'walkover', 'not_played')
SETTLE_DAYS = 3             # a look opens this many days after the final's date; a counted match with no result by then was not played
LEDGER = ('bookmaker', 'price', 'segment', 'tour_id', 'event', 'lo', 'hi', 'start', 'run', 'hours_band', 'o_lo', 'o_hi', 'forecast_file',
          'train_through', 'p_model', 'p_book', 'p_blend', 'outcome', 'lo_won', 'bet', 'profit', 'clv', 'bet_descriptive',
          'profit_descriptive', 'sharp_o_lo', 'sharp_o_hi', 'bet_sharp', 'profit_sharp')
FOLD = str.maketrans({'ø': 'o', 'Ø': 'o', 'ł': 'l', 'Ł': 'l', 'đ': 'd', 'Đ': 'd', 'ß': 'ss', 'æ': 'ae', 'œ': 'oe'})


class LookNotDue(RuntimeError):
    pass


# ---------------------------------------------------------------- names

def tokens(name):
    text = re.sub(r'\([^)]*\)|\[[^\]]*\]', ' ', str(name or '').replace('-', ' '))
    out = []
    for word in text.replace(',', ' ').split():
        plain = unicodedata.normalize('NFD', word.translate(FOLD).lower())
        plain = ''.join(c for c in plain if unicodedata.category(c) != 'Mn').replace("'", '').replace('.', '')
        if len(plain) > 1:
            out.append(plain)
    return out


def surname_keys(name):
    """Keys a player can be met by: the last word, a two-word surname, and the part before a comma ("One, Ada")."""
    text = str(name or '')
    if ',' in text:
        family = tokens(text.split(',')[0])
        return {family[-1], ' '.join(family), family[0]} if family else set()
    words = tokens(text)
    if not words:
        return set()
    keys = {words[-1]}
    if len(words) >= 3:
        keys |= {words[-2], f'{words[-2]} {words[-1]}'}
    if re.search(r'(^|\s)[A-Za-z]\.?\s*$', text.strip()):          # "One A." style: surname first
        keys.add(words[0])
    return keys


def same_player(a, b):
    return bool(surname_keys(a) & surname_keys(b))


def _full(name):
    return tuple(sorted(tokens(name)))


# ---------------------------------------------------------------- the sharp book's captures

def read_sharp(path):
    path = Path(path)
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8-sig', newline='') as handle:
        if path.name.replace('.gz', '').endswith('.json'):
            return json.load(handle)
        return list(csv.DictReader(handle))


def _get_json(url, headers):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as resp:
        return json.loads(resp.read().decode('utf-8'))


def fetch_sharp(since, bookmaker, until=None, base_url=None, key=None, opener=None):
    """One book's captures from `since` (to `until`) out of the price-history table, in a fixed order. The key travels in a header and is never printed."""
    base_url = base_url or os.environ.get('NEXT_PUBLIC_SUPABASE_URL') or os.environ.get('SUPABASE_URL')
    key = key or os.environ.get('SUPABASE_SERVICE_ROLE_KEY')
    if not base_url or not key:
        raise SystemExit('The price-history address or key is missing from the environment.')
    opener = opener or _get_json
    headers = {'apikey': key, 'Authorization': f'Bearer {key}'}
    rows, offset = [], 0
    while True:
        query = urllib.parse.urlencode([('select', 'captured_at,player1_name,player2_name,odds1,odds2,kickoff_iso'),
                                        ('bookmaker', f'eq.{bookmaker}'), ('captured_at', f'gte.{since}')] +
                                       ([('captured_at', f'lt.{until}')] if until else []) +
                                       [('order', 'captured_at.asc,id.asc'), ('limit', '1000'), ('offset', str(offset))])
        batch = opener(f"{base_url.rstrip('/')}/rest/v1/bookmaker_odds_history?{query}", headers)
        rows.extend(batch)
        if len(batch) < 1000:
            return rows
        offset += 1000


def fetch_windows(tours, rules, today):
    """(from, to) days to read for each counted tournament that has begun, so a season is never read whole."""
    out = []
    for row in tours:
        if sb._int(row.get('id')) in target_tours([row], rules):
            first = date.fromisoformat(str(row['date'])[:10]) + timedelta(days=FETCH_DAYS[0])
            if first <= today:
                out.append((first.isoformat(), (first + timedelta(days=FETCH_DAYS[1] - FETCH_DAYS[0])).isoformat()))
    return sorted(out)


def sharp_events(rows, start_days):
    """One event per pair of names. A start that moves by up to start_days is the same match; its newest posted start is the start."""
    pairs = defaultdict(list)
    for r in rows:
        cap = {'seen': sb.parse_time(r.get('captured_at')), 'kickoff': sb.parse_time(r.get('kickoff_iso')),
               'p1': str(r.get('player1_name') or ''), 'p2': str(r.get('player2_name') or ''),
               'o1': sb._float(r.get('odds1')), 'o2': sb._float(r.get('odds2'))}
        if cap['seen'] is None or cap['kickoff'] is None or '/' in cap['p1'] + cap['p2'] or not cap['p1'] or not cap['p2']:
            continue
        pairs[tuple(sorted(' '.join(n.lower().split()) for n in (cap['p1'], cap['p2'])))].append(cap)
    events = []
    for caps in pairs.values():
        caps.sort(key=lambda c: c['kickoff'])
        part = [caps[0]]
        for cap in caps[1:] + [None]:
            if cap is None or cap['kickoff'] - part[-1]['kickoff'] > timedelta(days=start_days):
                part.sort(key=lambda c: c['seen'])
                events.append({'p1': part[0]['p1'], 'p2': part[0]['p2'], 'caps': part, 'start': part[-1]['kickoff']})
                part = []
            if cap is not None:
                part.append(cap)
    return events


def index_events(events):
    index = defaultdict(list)
    for event in events:
        for key in surname_keys(event['p1']) | surname_keys(event['p2']):
            index[key].append(event)
    return index


def find_event(index, name_a, name_b, anchor, start_days):
    """(event, 'ok') or (None, reason). Both names must fit and the start must be within start_days of the listed one."""
    seen, found = set(), []
    for key in surname_keys(name_a):
        for event in index.get(key, []):
            if id(event) in seen:
                continue
            seen.add(id(event))
            fits = ((same_player(name_a, event['p1']) and same_player(name_b, event['p2'])) or
                    (same_player(name_a, event['p2']) and same_player(name_b, event['p1'])))
            if fits and abs(event['start'] - anchor) <= timedelta(days=start_days):
                found.append(event)
    if len(found) > 1:                                             # a shared surname: only identical full names settle it
        exact = [e for e in found if {_full(e['p1']), _full(e['p2'])} == {_full(name_a), _full(name_b)}]
        found = exact if len(exact) == 1 else found
    if not found:
        return None, 'no_sharp_start'
    return (found[0], 'ok') if len(found) == 1 else (None, 'two_sharp_events')


def sharp_price(event, name_lo, name_hi, start, *, minutes, near=None):
    """(price of the lower id, price of the higher id) from one capture before the start, or None.

    Without `near`: the last capture in the `minutes` before the start. With it: the capture nearest to that time, within `minutes`."""
    best = None
    for cap in event['caps']:
        if cap['o1'] is None or cap['o2'] is None or cap['o1'] <= 1 or cap['o2'] <= 1 or cap['seen'] >= start:
            continue
        gap = abs(cap['seen'] - near) if near else start - cap['seen']
        if gap > timedelta(minutes=minutes):
            continue
        if best is None or (gap < best[0] if near else cap['seen'] > best[1]['seen']):
            best = (gap, cap)
    if best is None:
        return None
    cap = best[1]
    straight = same_player(name_lo, cap['p1']) and same_player(name_hi, cap['p2'])
    turned = same_player(name_lo, cap['p2']) and same_player(name_hi, cap['p1'])
    if straight and turned:                                        # a shared surname: the full names decide
        straight, turned = _full(name_lo) == _full(cap['p1']), _full(name_lo) == _full(cap['p2'])
    if straight == turned:
        return None
    return (cap['o1'], cap['o2']) if straight else (cap['o2'], cap['o1'])


# ---------------------------------------------------------------- tournaments, listings, forecasts

def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def target_tours(tours, rules):
    """tour_id -> {'kind': 'primary' or 'apart', 'name', 'year'} for the tournaments the rules name, from first_year on."""
    out = {}
    for row in tours:
        tour_id, year = sb._int(row.get('id')), sb._int(str(row.get('date') or '')[:4])
        if tour_id is None or year is None or year < rules['first_year']:
            continue
        for kind, key in (('primary', 'events'), ('apart', 'apart')):
            want = rules.get(key) or {}
            if (sb._int(row.get('rank')) == want.get('rank') and sb._int(row.get('court_id')) == want.get('court_id')
                    and any(n.lower() in str(row.get('name') or '').lower() for n in want.get('names', []))):
                out[tour_id] = {'kind': kind, 'name': str(row.get('name') or ''), 'year': year, 'date': str(row.get('date') or '')[:10]}
    return out


def listings(rows):
    """One entry per book, run and match from the match-winner rows. No clock is checked here: the start comes from the sharp feed."""
    groups = defaultdict(list)
    for r in rows:
        if r.get('market') == 'ML':
            key = r.get('event_id') or f"{r.get('home')}|{r.get('away')}|{r.get('kickoff_utc')}"
            groups[(r.get('bookmaker', ''), r.get('captured_at', ''), key)].append(r)
    out = []
    for (book, run, _), part in groups.items():
        first = part[0]
        home_id, away_id = sb._int(first.get('home_oncourt_id')), sb._int(first.get('away_oncourt_id'))
        sides = {}
        for r in part:
            for side in ('home', 'away'):
                if sb._same(r.get('side'), first.get(side)):
                    sides.setdefault(side, r)
        prices = {s: sb._float(sides[s].get('price')) for s in sides}
        entry = {'bookmaker': book, 'run': sb.parse_time(run), 'listed_start': sb.parse_time(first.get('kickoff_utc')),
                 'league': str(first.get('league') or '')}
        if len(sides) < 2:
            entry['status'] = 'one_side_only'
        elif any(str(sides[s].get('suspended') or '').strip().lower() in ('true', '1', 'yes') for s in sides):
            entry['status'] = 'suspended'
        elif any(p is None or p <= 1 for p in prices.values()):
            entry['status'] = 'bad_price'
        elif home_id is None or away_id is None or home_id == away_id:
            entry['status'] = 'no_oncourt_id'
        elif entry['run'] is None or entry['listed_start'] is None:
            entry['status'] = 'no_time'
        else:
            flip = home_id > away_id
            entry.update(status='ok', lo=min(home_id, away_id), hi=max(home_id, away_id),
                         name_lo=first.get('away' if flip else 'home', ''), name_hi=first.get('home' if flip else 'away', ''),
                         o_lo=prices['away' if flip else 'home'], o_hi=prices['home' if flip else 'away'])
        out.append(entry)
    return out


def matches(entries, start_days):
    """Usable entries grouped into matches: one book, one pair, listed starts within start_days of each other."""
    by_pair = defaultdict(list)
    for entry in entries:
        if entry['status'] == 'ok':
            by_pair[(entry['bookmaker'], entry['lo'], entry['hi'])].append(entry)
    out = []
    for part in by_pair.values():
        part.sort(key=lambda e: (e['listed_start'], e['run']))
        group = [part[0]]
        for entry in part[1:] + [None]:
            if entry is None or entry['listed_start'] - group[-1]['listed_start'] > timedelta(days=start_days):
                out.append(sorted(group, key=lambda e: e['run']))
                group = []
            if entry is not None:
                group.append(entry)
    return out


def draws_by_pair(results):
    out = defaultdict(set)
    for tour_id, lo, hi in results:
        out[(lo, hi)].add(tour_id)
    return out


def played_in(draws, results, lo, hi, start):
    """The one tournament that holds this match's result, counted or not, or None. Only says which event it was, never who won."""
    found = [t for t in draws.get((lo, hi), ()) if sb.settle(results, t, lo, hi, start)['status'] in ('completed', 'retired', 'walkover')]
    return found[0] if len(found) == 1 else None


def pick_forecast(files, lo, hi, run, start, tours):
    """The newest forecast for the pair in a counted tournament that existed at the run: written and trained before it."""
    for item in files:
        if not (item['generated_at'] < run and item['train_through'] < run):
            continue
        rows = [r for r in item['pairs'].get((lo, hi), []) if sb._int(r['tour_id']) in tours]
        if not rows:
            continue
        if len({r['tour_id'] for r in rows}) > 1:
            return {'status': 'two_draws'}
        if len({sb._int(r['best_of']) for r in rows}) > 1:
            return {'status': 'two_formats'}
        listed = sb._listed(files, {'lo': lo, 'hi': hi, 'kickoff': start}, rows[0]['tour_id'], preferred=item)
        return {'status': 'matched', 'file': item['file'], 'train_through': item['train_through'], 'tour_id': sb._int(rows[0]['tour_id']),
                'p_model': sb._float(rows[0]['p_f1']), 'listed_round': sb._int(listed.get('listed_round')) if listed else None}
    return {'status': 'no_forecast'}


# ---------------------------------------------------------------- money and verdicts

def choose_bet(p_lo, o_lo, o_hi, rule):
    """'lo', 'hi' or None: the side with value at or above the floor and its price inside the band; if both, the higher value."""
    best = None
    for side, p, odds in (('lo', p_lo, o_lo), ('hi', 1 - p_lo, o_hi)):
        value = round(p * odds - 1, 9)
        if value < rule['ev_min'] or value > rule.get('ev_max', float('inf')) or not rule.get('min_odds', 1.0) <= odds <= rule['max_odds']:
            continue
        if best is None or value > best[0]:
            best = (value, side)
    return best[1] if best else None


def _below(pair):
    return pair[1] is not None and pair[1] < 0


def _above(pair):
    return pair[0] is not None and pair[0] > 0


def failure_verdict(line, rules):
    """The failure-only look: 'NO LOOK', 'REJECT FOR THIS USE' or 'CONTINUE'. Nothing can pass here."""
    rule = rules['failure']
    if line['settled'] < rule['min_bets']:
        return 'NO LOOK'
    floor = rule['roi_floor_small_pct'] if line['settled'] < rule['small_below'] else rule['roi_floor_pct']
    if line['roi_pct'] is not None and line['roi_pct'] <= floor:
        return 'REJECT FOR THIS USE'
    if (line['close_share'] is not None and line['close_share'] >= rules['min_close_share'] and _below(line['clv_95'])
            and line['blend_minus_book'] is not None and line['blend_minus_book'] > 0):
        return 'REJECT FOR THIS USE'
    return 'CONTINUE'


def verdict(line, rules):
    rule = rules['verdict']
    if line['settled'] < rule['min_bets'] or line['tournaments'] < rule['min_tournaments'] or line['roi_pct'] is None:
        return 'INCONCLUSIVE: NO CHANGE'
    if line['roi_pct'] <= 0:
        return 'REJECT FOR THIS USE'
    if line['close_share'] is None or line['close_share'] < rules['min_close_share']:
        return 'INCONCLUSIVE: NO CHANGE'
    if _above(line['clv_95']) and line['blend_minus_book'] is not None and line['blend_minus_book'] < 0:
        return 'READY FOR USER REVIEW'
    return 'INCONCLUSIVE: NO CHANGE'


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def summary(rows, rules, bet='bet', profit='profit'):
    """Money, accuracy and value lines for one cell (one book, one price choice, one segment)."""
    done = [r for r in rows if r['outcome'] == 'completed' and r['p_model'] is not None]
    bets = [r for r in done if r[bet]]
    closed = [r for r in bets if r['clv'] != '']
    won = lambda r: r['lo_won'] == (1 if r[bet] == 'lo' else 0)
    roi = lambda rs: (lambda b: 100 * sum(r[profit] for r in b) / len(b) if b else None)([r for r in rs if r[bet]])
    clv = lambda rs: (lambda b: 100 * _mean(r['clv'] for r in b) if b else None)([r for r in rs if r[bet] and r['clv'] != ''])
    span = lambda rs, f: sb.interval(rs, f, draws=rules['draws'], seed=rules['seed'])
    gap = lambda key: (lambda rs: _mean(sb._log_loss(r[key], r['lo_won']) - sb._log_loss(r['p_book'], r['lo_won']) for r in rs if r[key] is not None))
    line = {'matches': len(done), 'settled': len(bets), 'won': sum(won(r) for r in bets), 'lost': sum(not won(r) for r in bets),
            'void': sum(1 for r in rows if r[bet] and r['outcome'] in VOID), 'pending': sum(1 for r in rows if r[bet] and r['outcome'] == 'pending'),
            'tournaments': len({r['tour_id'] for r in bets}), 'profit': round(sum(r[profit] for r in bets), 6), 'roi_pct': roi(done),
            'roi_pct_95': span(done, roi),
            'expected_wins': sum(r['p_model'] if r[bet] == 'lo' else 1 - r['p_model'] for r in bets),
            'with_close': len(closed), 'close_share': len(closed) / len(bets) if bets else None, 'clv_pct': clv(done), 'clv_95': span(done, clv),
            'model_minus_book': gap('p_model')(done), 'model_minus_book_95': span(done, gap('p_model')),
            'blend_minus_book': gap('p_blend')(done), 'blend_minus_book_95': span(done, gap('p_blend'))}
    line['rough'] = line['tournaments'] < rules['rough_below_tournaments']
    taken, other = (lambda r: r['o_lo'] if r[bet] == 'lo' else r['o_hi']), (lambda r: r['o_hi'] if r[bet] == 'lo' else r['o_lo'])
    for name, key in (('by_event', lambda r: r['event']), ('by_hours', lambda r: r['hours_band']),
                      ('by_side', lambda r: 'underdog' if taken(r) > other(r) else 'favourite')):
        cells = defaultdict(lambda: {'settled': 0, 'profit': 0.0})
        for r in bets:
            cells[key(r)]['settled'] += 1
            cells[key(r)]['profit'] += r[profit]
        line[name] = {k: {'settled': v['settled'], 'profit': round(v['profit'], 6)} for k, v in sorted(cells.items())}
    return line


# ---------------------------------------------------------------- the join

def join(entries, files, results, events, tours, names, rules):
    """Rows for every book, price choice and counted match, plus what was left out and why (one count per book and match)."""
    wanted = {pair for item in files for pair, rows in item['pairs'].items() if any(sb._int(r['tour_id']) in tours for r in rows)}
    index, draws, rows, left_out = index_events(events), draws_by_pair(results), [], defaultdict(Counter)
    for group in matches(entries, rules['start_days']):
        head = group[-1]
        book, lo, hi = head['bookmaker'], head['lo'], head['hi']
        if (lo, hi) not in wanted:
            continue
        name_lo, name_hi = names.get(lo) or head['name_lo'], names.get(hi) or head['name_hi']
        event, why = find_event(index, name_lo, name_hi, head['listed_start'], rules['start_days'])
        if event is None:
            left_out[book][why] += 1
            continue
        start = event['start']
        home = played_in(draws, results, lo, hi, start)
        if home is not None and home not in tours:
            continue                                               # another event's match; the pair is only left over in a counted draw
        own = tours if home is None else {home: tours[home]}
        before = [e for e in group if e['run'] < start]
        if not before:
            left_out[book]['no_price_before_start'] += 1
            continue
        reasons = []
        for which, entry in (('last', before[-1]), ('first', before[0])):
            found = pick_forecast(files, lo, hi, entry['run'], start, own)
            if found['status'] != 'matched' or found['p_model'] is None:
                reasons.append(found['status'] if found['status'] != 'matched' else 'no_forecast')
                continue
            outcome = sb.settle(results, found['tour_id'], lo, hi, start)
            if outcome['status'] == 'ambiguous_result':
                reasons.append('ambiguous_result')
                continue
            tour = tours[found['tour_id']]
            round_id = found['listed_round'] if found['listed_round'] is not None else outcome.get('round_id')
            stage = 'round_unknown' if round_id is None else ('main' if round_id >= sb.MAIN_ROUND_MIN else 'qualifying')
            segment = stage if tour['kind'] == 'primary' else ('apart' if stage == 'main' else f'apart {stage}')
            hours = (start - entry['run']).total_seconds() / 3600
            p_model, p_book = found['p_model'], sb.margin_free(entry['o_lo'], entry['o_hi'])
            row = {'bookmaker': book, 'price': which, 'segment': segment, 'tour_id': found['tour_id'], 'event': f"{tour['name']} {tour['year']}",
                   'lo': lo, 'hi': hi, 'start': start.isoformat(), 'run': entry['run'].isoformat(),
                   'hours_band': f"under {rules['hours_split']} hours" if hours < rules['hours_split'] else f"{rules['hours_split']} hours or more",
                   'o_lo': entry['o_lo'], 'o_hi': entry['o_hi'], 'forecast_file': found['file'], 'train_through': found['train_through'].isoformat(),
                   'p_model': p_model, 'p_book': p_book, 'p_blend': sb.blend(p_book, p_model, rules['weights']),
                   'outcome': outcome['status'], 'lo_won': outcome.get('lo_won', '')}
            side = choose_bet(p_model, entry['o_lo'], entry['o_hi'], rules['bet'])
            row['bet'], row['profit'] = side or '', (sb.profit(side, entry['o_lo'], entry['o_hi'], outcome) if side else 0.0)
            close = sharp_price(event, name_lo, name_hi, start, minutes=rules['close_minutes'])
            row['clv'] = ''
            if side and close:
                p_close = sb.margin_free(*close)
                row['clv'] = (entry['o_lo'] * p_close if side == 'lo' else entry['o_hi'] * (1 - p_close)) - 1
            other = choose_bet(p_model, entry['o_lo'], entry['o_hi'], rules['bet_descriptive']) if rules.get('bet_descriptive') else None
            row['bet_descriptive'], row['profit_descriptive'] = other or '', (sb.profit(other, entry['o_lo'], entry['o_hi'], outcome) if other else 0.0)
            near = sharp_price(event, name_lo, name_hi, start, minutes=rules['same_time_minutes'], near=entry['run'])
            row['sharp_o_lo'], row['sharp_o_hi'] = near or ('', '')
            there = choose_bet(p_model, near[0], near[1], rules['bet']) if near else None
            row['bet_sharp'], row['profit_sharp'] = there or '', (sb.profit(there, near[0], near[1], outcome) if there else 0.0)
            rows.append(row)
        if len(reasons) == len(PRICES):
            left_out[book][reasons[0]] += 1
    return rows, left_out


def coverage(entries, rows, left_out, rules):
    """Counts only: no price, no chance, no result of any bet."""
    names = [n.lower() for key in ('events', 'apart') for n in (rules.get(key) or {}).get('names', [])]
    cells = {}
    for book in sorted({e['bookmaker'] for e in entries} | set(left_out)):
        mine = [r for r in rows if r['bookmaker'] == book]
        cell = {'league_check': dict(sorted(Counter(e['status'] for e in entries if e['bookmaker'] == book
                                                    and any(n in e['league'].lower() for n in names)).items())),
                'left_out': dict(sorted(left_out.get(book, {}).items())), 'matched': {}, 'outcomes': {}, 'bets': {}}
        for which in PRICES:
            part = [r for r in mine if r['price'] == which]
            cell['matched'][which] = dict(sorted(Counter(r['segment'] for r in part).items()))
            cell['outcomes'][which] = {s: dict(sorted(Counter(r['outcome'] for r in part if r['segment'] == s).items()))
                                       for s in sorted({r['segment'] for r in part})}
            cell['bets'][which] = {}
            for segment in sorted({r['segment'] for r in part}):
                bets = [r for r in part if r['segment'] == segment and r['bet']]
                cell['bets'][which][segment] = {'placed': len(bets), 'settled': sum(r['outcome'] == 'completed' for r in bets),
                                                'void': sum(r['outcome'] in VOID for r in bets), 'pending': sum(r['outcome'] == 'pending' for r in bets),
                                                'with_close': sum(r['clv'] != '' and r['outcome'] == 'completed' for r in bets)}
        cells[book] = cell
    return cells


# ---------------------------------------------------------------- looks

def is_primary(row, rules):
    primary = rules['primary']
    return row['bookmaker'] == primary['bookmaker'] and row['price'] == primary['price'] and row['segment'] == primary['segment']


def finished(results, tours, today):
    """Counted tournaments whose final (singles or doubles, whichever is dated last) was played at least SETTLE_DAYS ago."""
    last = {}
    for (tour_id, _, _), found in results.items():
        for r in found:
            if tour_id in tours and r['played'] and r['round_id'] == FINAL_ROUND and r['result'].strip():
                last[tour_id] = max(last.get(tour_id, ''), r['date'])
    done = set()
    for tour_id, day in last.items():
        try:
            if (today - date.fromisoformat(day)).days >= SETTLE_DAYS:
                done.add(tour_id)
        except ValueError:
            continue
    return done


def looks_due(over, tours, rules, logged):
    """The registered looks that are due and not taken: the named event is finished (see `finished`)."""
    taken, due = {x['look'] for x in logged}, []
    for look in rules.get('looks', []):
        tour_ids = [t for t, v in tours.items() if v['kind'] == 'primary' and v['year'] == look['year'] and look['after'].lower() in v['name'].lower()]
        if look['name'] not in taken and len(tour_ids) == 1 and tour_ids[0] in over:
            due.append(look)
    return due


def look_tours(look, tours):
    """The counted tournaments of a look: every one listed up to its named event, so a look taken late reads nothing newer."""
    last = max(v['date'] for v in tours.values() if v['kind'] == 'primary' and v['year'] == look['year'] and look['after'].lower() in v['name'].lower())
    return {t: v for t, v in tours.items() if v['date'] <= last}


def unread(tours, events):
    """Names of counted tournaments with no sharp capture around them: the read failed, so nothing may be scored yet."""
    days = [e['start'].date() for e in events]
    span = lambda v: [date.fromisoformat(v['date']) + timedelta(days=n) for n in FETCH_DAYS]
    return sorted(f"{v['name']} {v['year']}" for v in tours.values() if v['kind'] == 'primary' and not any(span(v)[0] <= d <= span(v)[1] for d in days))


def take_look(look, rows, rules):
    """The numbers of one look. A failure look under its bet count opens nothing."""
    mine = [r for r in rows if is_primary(r, rules)]
    line = summary(mine, rules)
    if look['kind'] == 'failure':
        outcome = failure_verdict(line, rules)
        if outcome == 'NO LOOK':
            return {'kind': 'failure', 'outcome': outcome, 'settled': line['settled']}
    else:
        outcome = verdict(line, rules) if look['kind'] == 'verdict' else 'DESCRIPTIVE'
    cells = {}
    for book, which, segment in sorted({(r['bookmaker'], r['price'], r['segment']) for r in rows}):
        part = [r for r in rows if (r['bookmaker'], r['price'], r['segment']) == (book, which, segment)]
        if not all(is_primary(r, rules) for r in part):
            cells[f'{book} | {which} | {segment}'] = summary(part, rules)
    return {'kind': look['kind'], 'outcome': outcome, 'primary': line, 'shown_apart': cells,
            'primary_other_bet_rule': summary(mine, rules, bet='bet_descriptive', profit='profit_descriptive'),
            'primary_at_sharp_price': {k: v for k, v in summary(mine, rules, bet='bet_sharp', profit='profit_sharp').items()
                                       if 'clv' not in k and 'close' not in k}}     # value against the close is about the soft price only


def run(*, prices, forecasts, results, rules, out, sharp, reveal=False, now=None):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    out, folder = Path(out), Path(results)
    price_rows = sb.read_prices(prices)
    players = read_csv(folder / 'players_atp.csv') if (folder / 'players_atp.csv').is_file() else None
    sb.fill_ids(price_rows, players, out / 'id-fills.json', now)
    names = {sb._int(p.get('id')): str(p.get('name') or '') for p in players or [] if '/' not in str(p.get('name') or '')}
    tours = target_tours(read_csv(folder / 'tours_atp.csv'), rules)
    entries, files, outcome_index = listings(price_rows), sb.load_forecasts(forecasts), sb.load_results(folder)
    events = sharp_events(sharp, rules['start_days'])
    rows, left_out = join(entries, files, outcome_index, events, tours, names, rules)
    over = finished(outcome_index, tours, now.date())
    for row in rows:
        if row['outcome'] == 'pending' and row['tour_id'] in over:
            row['outcome'] = 'not_played'
    log_path = out / 'looks.jsonl'
    logged = [json.loads(x) for x in log_path.read_text(encoding='utf-8').splitlines() if x.strip()] if log_path.exists() else []
    due = looks_due(over, tours, rules, logged)
    report = {'version': VERSION, 'checked_at': now.replace(microsecond=0).isoformat(), 'live_writes': False,
              'price_runs': len({r.get('captured_at') for r in price_rows}), 'forecast_files': len(files), 'sharp_events': len(events),
              'tournaments': {str(k): f"{v['kind']}: {v['name']} {v['year']}" for k, v in sorted(tours.items())},
              'coverage': coverage(entries, rows, left_out, rules), 'looks_due': [look['name'] for look in due],
              'looks_taken': [{'look': x['look'], 'outcome': x['outcome'], 'at': x['at']} for x in logged]}
    sb._atomic(out / 'coverage.json', json.dumps(report, indent=2, sort_keys=True).encode())
    report['_rows'] = rows
    if not reveal:
        return report
    if not due:
        raise LookNotDue('no registered look is due; counts are in coverage.json')
    missing = unread({t: v for look in due for t, v in look_tours(look, tours).items()}, events)
    if missing:
        raise LookNotDue(f"no sharp captures were read for {', '.join(missing)}; nothing is scored and no look is spent")
    report['look'] = {}
    for look in due:
        counted = look_tours(look, tours)
        part = [r for r in rows if r['tour_id'] in counted]
        result = take_look(look, part, rules)
        stamp = now.replace(microsecond=0).isoformat()
        if 'primary' in result:
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=LEDGER, extrasaction='ignore', lineterminator='\n')
            writer.writeheader()
            writer.writerows(part)
            sb._atomic(out / f"look-{look['name']}-ledger.csv", text.getvalue().encode())
        sb._atomic(out / f"look-{look['name']}.json", json.dumps(dict(result, look=look['name'], at=stamp), indent=2, sort_keys=True).encode())
        with log_path.open('a', encoding='utf-8', newline='') as handle:
            handle.write(json.dumps({'look': look['name'], 'outcome': result['outcome'], 'settled': result.get('settled', result.get('primary', {}).get('settled')),
                                     'at': stamp}, sort_keys=True) + '\n')
        report['look'][look['name']] = result
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--prices', type=Path, required=True, help='private folder with the saved soft-book price files')
    parser.add_argument('--forecasts', type=Path, required=True, help='private folder with the saved forecasts and manifest')
    parser.add_argument('--results', type=Path, required=True, help='OnCourt export folder (results, tournaments, players)')
    parser.add_argument('--rules', type=Path, required=True, help='private JSON with the tournaments, money rule, weights and look points')
    parser.add_argument('--out', type=Path, required=True, help='private folder for the counts and looks, outside the repo')
    parser.add_argument('--sharp', type=Path, help="csv or json of the sharp book's captures; without it they are read from the price-history table")
    parser.add_argument('--reveal', action='store_true', help='score a registered look that is due; refused otherwise')
    args = parser.parse_args(argv)
    rules = json.loads(args.rules.read_text(encoding='utf-8'))
    if args.sharp:
        sharp = read_sharp(args.sharp)
    else:
        sharp = []
        for window in fetch_windows(read_csv(args.results / 'tours_atp.csv'), rules, datetime.now(UTC).date()):
            sharp.extend(fetch_sharp(window[0], rules['sharp_bookmaker'], until=window[1]))
    try:
        report = run(prices=args.prices, forecasts=args.forecasts, results=args.results, rules=rules, out=args.out, sharp=sharp, reveal=args.reveal)
    except LookNotDue as exc:
        print(f'Hard Masters paper score: {exc}.')
        return 2
    book = report['coverage'].get(rules['primary']['bookmaker'], {})
    cell = book.get('bets', {}).get(rules['primary']['price'], {}).get(rules['primary']['segment'], {})
    print(f"Hard Masters paper score: {len(report['tournaments'])} tournaments, {cell.get('placed', 0)} bets placed, {cell.get('settled', 0)} settled, "
          f"left out {book.get('left_out') or 'none'}. Looks due: {report['looks_due'] or 'none'}. Paper only.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
