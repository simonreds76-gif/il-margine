#!/usr/bin/env python3
"""Joins saved bookmaker double-fault prices to saved paper forecasts and to results. Research only.

No model, weight, price or result lives in this file. It reads folders given on the command line and writes a
private folder. Nothing live reads its output and it writes nothing to the site or the database. Real stake is zero.

    python scripts/tennis_df_paper_score.py --forecasts <private forecast folder> --out <private folder>
        [--lines data/tennis-props/inbox] [--oncourt data/oncourt] [--aliases data/tennis-props/player-name-aliases.csv]

The join, as registered for the forward record and its first amendment:
  rows      ATP rows of one bookmaker, named "Player Double Faults" (player test), "Totals (Double Faults)" (match
            test) or "Match Double Faults" (the match ladder, a third test of its own since amendment 3), captured
            before the listed start. Any other row name is never used. Whole-number lines are left out.
            The match test and the ladder price the same count in two markets. They are never pooled: each is judged
            alone. Where a match has both, the two first prices for a line are listed side by side, description only.
  players   bookmaker names are matched to OnCourt ids by fixed rules (same words; the alias file; one player with that
            last name and first initial; one clearly closest spelling), among players who appear in a forecast file.
            A name that does not match is left out and listed.
  price     one contract = match, player (or the match), line. Its price is the first capture that has an eligible
            forecast before it. How many contracts had an earlier capture, and that earlier price, are kept as
            description only. The later price is the last capture before the start.
  forecast  eligible for a capture at T: a file written before T, with train_through before T, written no more than
            36 hours before T, holding the same two players. The newest one is used. Every file is first checked
            against the hash-chained manifest. A pair saved twice in one file (two formats at a Grand Slam, or two
            draws listed at once) takes the row of the draw and round it was listed in; if no file listed the match
            before its start, the played tournament and round decide.
  bet       flat 1 unit on the over when chance x price is 5% to 40% above 1 and the price is 1.40 to 6.00. One bet
            per player and match (per match for totals): the line with the highest edge.
            A forecast made for another draw than the match's own is never used: the next capture is tried.
  result    the one OnCourt result for that pair within two days of the start, at a main tour event. No result yet is
            pending, never a loss; a week after the start it is marked not played.
  retired   the bookmaker's rule, read 28 Dec 2026: after a retirement or disqualification a bet is void unless it was
            already decided. So an over that had passed its line is paid and any other is void. Walkovers and abandoned
            matches are void. The profit on completed matches only is always shown beside the main number.

Output, under --out: ledger.csv (one row per bet), summary.json (counts, the three tests, names left out) and
both-markets.csv (the two match markets side by side).
"""
import argparse, csv, difflib, gzip, hashlib, io, json, math, random, re, sys, unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_softbook_forecast as sb

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
VERSION = 'tennis-df-paper-score-v2'           # v2: the match ladder as a third test
BOOKMAKER = 'Bet365'
TESTS = {
    'player': {'market': 'double_faults', 'row_name': 'Player Double Faults', 'look': 150, 'verdict': 300, 'tournaments': 20, 'floor': 150},
    'match': {'market': 'match_double_faults', 'row_name': 'Totals (Double Faults)', 'look': None, 'verdict': 150, 'tournaments': 12, 'floor': 75},
    'ladder': {'market': 'match_double_faults', 'row_name': 'Match Double Faults', 'look': None, 'verdict': 150, 'tournaments': 12, 'floor': 75},
}
BOTH_MARKETS = ('start_utc', 'p1_id', 'p2_id', 'line', 'two_way_price', 'two_way_time', 'ladder_price', 'ladder_time')
RULE = {'ev_min': 0.05, 'ev_max': 0.40, 'odds_min': 1.40, 'odds_max': 6.00}
MAX_FORECAST_AGE = timedelta(hours=36)
NOT_PLAYED_AFTER = timedelta(days=7)
RESULT_WINDOW_DAYS = 2
RECORD_START = date(2027, 1, 1)
FINAL_DATE = date(2027, 7, 31)
LOOK_FAIL, VERDICT_FAIL = -0.15, -0.05
MAIN_TOUR_RANKS = (2, 3, 4)
BOOT_DRAWS, BOOT_SEED = 2000, 20270104
LEDGER = ('test', 'market', 'tournament', 'tour_id', 'start_utc', 'p1_id', 'p2_id', 'best_of', 'player_id', 'player', 'opponent', 'line', 'price', 'price_time',
          'chance', 'edge', 'mean', 'alpha', 'forecast_file', 'forecast_written', 'later_price', 'later_time', 'earlier_price', 'earlier_time',
          'status', 'count', 'won', 'profit', 'profit_at_later_price', 'result', 'event_id')


def when(text):
    """An ISO time with any number of decimals, as a UTC datetime."""
    m = re.match(r'(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$', str(text).strip())
    if not m:
        raise ValueError(f'not a time: {text!r}')
    zone = (m.group(4) or 'Z').replace('Z', '+00:00')
    zone = zone if ':' in zone else zone[:3] + ':' + zone[3:]
    return datetime.fromisoformat(f'{m.group(1)}T{m.group(2)}{(m.group(3) or ".0")[:7]}{zone}').astimezone(UTC)


def norm(name):
    text = unicodedata.normalize('NFKD', str(name)).encode('ascii', 'ignore').decode().lower().replace('-', ' ')
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z ]', ' ', text)).strip()


def chance_over(mean, alpha, line):
    """Chance that a negative binomial count (variance = mean + alpha * mean^2) is above a half line."""
    r = 1.0 / alpha
    p = r / (r + mean)
    below = sum(math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1) + r * math.log(p) + k * math.log1p(-p)) for k in range(int(math.floor(line)) + 1))
    return min(1.0, max(0.0, 1.0 - below))


def _forecast_files(folder):
    folder = Path(folder)
    sb.verify_manifest(folder)
    for entry in sb._manifest_lines(folder):
        name = entry['file']
        with gzip.open(folder / name, 'rt', encoding='utf-8', newline='') as handle:
            yield name, csv.DictReader(handle)


def forecast_players(folder):
    """Check the manifest and return every player id the forecast files hold."""
    ids = set()
    for _, rows in _forecast_files(folder):
        for r in rows:
            ids.add(int(r['p1_id'])); ids.add(int(r['p2_id']))
    return ids


def read_forecasts(folder, wanted):
    """Every file with its times, keeping only the rows of the pairs that have a price. Oldest first."""
    files = []
    for name, rows in _forecast_files(folder):
        kept, pairs, first = [], defaultdict(list), None
        for r in rows:
            first = first or r
            pair = (int(r['p1_id']), int(r['p2_id']))
            if pair in wanted:
                pairs[pair].append(len(kept)); kept.append(r)
        if first is not None:
            files.append({'file': name, 'written': when(first['generated_at']), 'train_through': when(first['train_through']), 'rows': kept, 'pairs': pairs})
    return sorted(files, key=lambda f: f['written'])


def read_lines(folder, since=RECORD_START):
    """Usable price rows, one per event, player, market, line and capture time. Also counts what was left out and why."""
    seen, rows, left = set(), [], defaultdict(int)
    wanted = {(t['market'], t['row_name']): name for name, t in TESTS.items()}
    for path in sorted(Path(folder).glob('bet365-lines-*.csv')):
        with path.open(encoding='utf-8', newline='') as handle:
            for r in csv.DictReader(handle):
                if r.get('bookmaker') != BOOKMAKER or r.get('tour') != 'ATP':
                    continue
                test = wanted.get((r.get('market'), r.get('raw_market_name')))
                if test is None:
                    continue
                if not str(r.get('over_odds') or '').strip():
                    left['no_over_price'] += 1
                    continue
                try:
                    t, start, line, price = when(r['capture_ts']), when(r['match_start_utc']), float(r['line']), float(r['over_odds'])
                except (KeyError, TypeError, ValueError):
                    left['unreadable'] += 1
                    continue
                if start.date() < since or t >= start or not price > 1:
                    continue
                mark = (test, r.get('event_id'), r['player'], r['opponent'], r['market'], line, t)      # the two match markets share a market key
                if mark in seen:
                    continue
                seen.add(mark)
                rows.append({'test': test, 'event_id': str(r.get('event_id') or ''), 'tournament': r.get('tournament', ''), 'player': r['player'], 'opponent': r['opponent'],
                             'market': r['market'], 'line': line, 'price': price, 't': t, 'start': start})
    return rows, left


class Names:
    """Bookmaker name to OnCourt id, among the players the forecasts know. Fixed rules, no guessing."""

    def __init__(self, players, ids, aliases=()):
        self.by_name = {}
        clash = set()
        for pid in ids:
            n = norm(players.get(pid, ''))
            if n:
                clash.add(n) if n in self.by_name else self.by_name.setdefault(n, pid)
        for n in clash:
            self.by_name.pop(n, None)
        self.alias = {norm(a): norm(b) for a, b in aliases}
        self.last = defaultdict(list)
        for n, pid in self.by_name.items():
            self.last[(n.split()[-1], n[0])].append(pid)
        self.cache = {}

    def find(self, name):
        if name not in self.cache:
            self.cache[name] = self._find(name)
        return self.cache[name]

    def _find(self, name):
        n = norm(name)
        n = self.alias.get(n, n)
        if n in self.by_name:
            return self.by_name[n]
        words = set(n.split())
        if len(words) < 2:
            return None
        same = [m for m in self.by_name if set(m.split()) == words or (words <= set(m.split())) or (len(m.split()) >= 2 and set(m.split()) <= words)]
        if len(same) == 1:
            return self.by_name[same[0]]
        initial = self.last.get((n.split()[-1], n[0]), [])
        if len(initial) == 1:
            return initial[0]
        close = difflib.get_close_matches(n, list(self.by_name), n=2, cutoff=0.86)
        if len(close) == 1 or (len(close) == 2 and difflib.SequenceMatcher(None, n, close[0]).ratio() - difflib.SequenceMatcher(None, n, close[1]).ratio() > 0.05):
            return self.by_name[close[0]]
        return None


def read_results(oncourt, since=RECORD_START):
    """Main tour results by pair, with the double faults of each player where the stats exist."""
    oncourt = Path(oncourt)
    tours = {sb._int(r['id']): r for r in sb._read(oncourt / 'tours_atp.csv')}
    stats = {}
    for r in sb._read(oncourt / 'stat_atp.csv'):
        stats[(r['winner_id'], r['loser_id'], r['tour_id'], r['round_id'])] = (r.get('w_df'), r.get('l_df'), r.get('w_svpt'), r.get('l_svpt'))
    by_pair = defaultdict(list)
    for r in sb._read(oncourt / 'games_atp.csv'):
        if str(r.get('date', '')) < since.isoformat():
            continue
        tour = tours.get(sb._int(r['tour_id']))
        if not tour or sb._int(tour.get('rank')) not in MAIN_TOUR_RANKS:
            continue
        w, l = sb._int(r['winner_id']), sb._int(r['loser_id'])
        by_pair[(min(w, l), max(w, l))].append({'winner': w, 'loser': l, 'tour_id': sb._int(r['tour_id']), 'round_id': sb._int(r['round_id']) or 0, 'rank': sb._int(tour['rank']),
                                               'tournament': tour.get('name', ''), 'date': date.fromisoformat(r['date'][:10]), 'result': str(r.get('result') or ''),
                                               'stat': stats.get((r['winner_id'], r['loser_id'], r['tour_id'], r['round_id']))})
    return by_pair


def find_result(by_pair, pair, start):
    """(state, game). state: one, none, unclear."""
    near = [g for g in by_pair.get(pair, []) if abs((g['date'] - start.date()).days) <= RESULT_WINDOW_DAYS]
    return ('one', near[0]) if len(near) == 1 else (('none', None) if not near else ('unclear', None))


def stopped_early(result):
    return bool(re.search(r'ret|w/o|def|unf|abn', result, re.I))


def decided_by_retirement(result):
    """True for a match that began and ended in a retirement or disqualification, not a walkover or an abandoned match."""
    return bool(re.search(r'ret|def', result, re.I)) and not re.search(r'w/o|unf|abn', result, re.I)


def eligible(files, pair, t):
    """The newest forecast file that existed for this pair when the price was taken, or None."""
    for f in reversed(files):
        if f['written'] < t and f['train_through'] < t and t - f['written'] <= MAX_FORECAST_AGE and pair in f['pairs']:
            return f
    return None


LISTING_LOOKBACK = timedelta(days=3)


def choose_row(files, f, pair, start, game):
    """The forecast row for this meeting. A pair can be saved twice in one file: in two formats at a Grand Slam, or in two
    draws listed at once. Then the row of the draw and round the match was listed in is taken; if no file listed the match
    in the three days before its start, the played tournament and round decide. If the two disagree, or neither is known
    yet, there is no bet: nothing is guessed. A single row is checked the same way, because last week's draw can be the
    only one saved when a price comes out."""
    rows = [f['rows'][n] for n in f['pairs'][pair]]
    want = None
    for g in reversed(files):
        if start - LISTING_LOOKBACK <= g['written'] < start and pair in g['pairs']:
            listed = [g['rows'][n] for n in g['pairs'][pair] if g['rows'][n]['listed'] == '1']
            if len(listed) > 1:
                return None
            if listed:
                want = (listed[0]['tour_id'], listed[0]['best_of'])
                break
    played = None if game is None else (str(game['tour_id']), '5' if game['rank'] == 4 and game['round_id'] >= 4 else '3')
    if want is not None and played is not None and want != played:
        return None                          # the listing and the played match disagree: left out, not guessed
    want = want or played
    if want is None and len(rows) == 1:
        return rows[0]
    hit = [r for r in rows if (r['tour_id'], r['best_of']) == want]
    return hit[0] if len(hit) == 1 else None


def match_names(lines, names):
    """Price rows with both players matched, plus the count and the names left out."""
    good, missed, unmatched = [], 0, set()
    for r in lines:
        a, b = names.find(r['player']), names.find(r['opponent'])
        if a is None or b is None or a == b:
            unmatched.update(n for n, i in ((r['player'], a), (r['opponent'], b)) if i is None)
            missed += 1
            continue
        good.append({**r, 'player_id': a, 'pair': (min(a, b), max(a, b))})
    return good, missed, sorted(unmatched)


def group_contracts(rows):
    """One contract = test, pair, player (or the match), line, and one meeting. Meetings are worked out per pair over all its
    prices, so every line and both tests agree on them. Two starts more than three days apart are two meetings; the start
    of a meeting is the latest one listed."""
    starts, meeting = defaultdict(set), {}
    for r in rows:
        starts[r['pair']].add(r['start'])
    for pair, times in starts.items():
        groups = []
        for t in sorted(times):
            if groups and t - groups[-1][-1] <= timedelta(days=3):
                groups[-1].append(t)
            else:
                groups.append([t])
        for n, group in enumerate(groups):
            meeting.update({(pair, t): (n, group[-1]) for t in group})
    contracts = {}
    for r in rows:
        n, start = meeting[(r['pair'], r['start'])]
        contracts.setdefault((r['test'], r['pair'][0], r['pair'][1], r['player_id'] if r['test'] == 'player' else 0, r['line'], n), []).append({**r, 'start': start})
    return contracts


def both_markets(rows):
    """Lines of one meeting priced in the two-way total and in the ladder: the first price of each, side by side. Description only."""
    first = {}
    for (test, lo, hi, who, line, meeting), caps in group_contracts(rows).items():
        if test != 'player' and line % 1 == 0.5:
            first[(lo, hi, meeting, line, test)] = min(caps, key=lambda c: c['t'])
    out = []
    for (lo, hi, meeting, line, test), two_way in sorted(first.items()):
        ladder = first.get((lo, hi, meeting, line, 'ladder'))
        if test == 'match' and ladder:
            out.append({'start_utc': sb._stamp(two_way['start']), 'p1_id': lo, 'p2_id': hi, 'line': line, 'two_way_price': two_way['price'], 'two_way_time': sb._stamp(two_way['t']),
                        'ladder_price': ladder['price'], 'ladder_time': sb._stamp(ladder['t'])})
    return out


def build(files, rows, results, now):
    """Every bet the rule picks, with its prices, forecast and result. Returns (bets, counts)."""
    counts = defaultdict(int)
    contracts = group_contracts(rows)
    picks = defaultdict(list)
    for (test, lo, hi, who, line, meeting), caps in sorted(contracts.items()):
        counts[f'{test}_contracts'] += 1
        if line % 1 != 0.5:
            counts[f'{test}_whole_number_line'] += 1
            continue
        caps.sort(key=lambda c: c['t'])
        pair, start = (lo, hi), caps[0]['start']
        state, game = find_result(results, pair, start)
        any_file, used = False, None
        for c in caps:
            f = eligible(files, pair, c['t'])
            if f is None:
                continue
            any_file, row = True, choose_row(files, f, pair, start, game)
            if row is not None:
                used = (c, f, row)
                break
        if used is None:
            counts[f"{test}_{'draw_or_format_not_known_yet' if any_file else 'no_forecast_before_any_price'}"] += 1
            continue
        cap, f, row = used
        if cap is not caps[0]:
            counts[f'{test}_had_an_earlier_price'] += 1
        side = 'match' if test != 'player' else ('p1' if who == lo else 'p2')
        mean, alpha = float(row[f'{side}_df_mean']), float(row[f'{side}_df_alpha'])
        chance = chance_over(mean, alpha, line)
        edge = chance * cap['price'] - 1
        if not (RULE['odds_min'] <= cap['price'] <= RULE['odds_max'] and RULE['ev_min'] <= edge <= RULE['ev_max']):
            continue
        picks[(test, lo, hi, who, meeting)].append({'cap': cap, 'first': caps[0], 'last': caps[-1], 'f': f, 'row': row, 'mean': mean, 'alpha': alpha, 'chance': chance, 'edge': edge,
                                                'line': line, 'state': state, 'game': game, 'start': start})
    bets = []
    for (test, lo, hi, who, meeting), options in sorted(picks.items()):
        p = max(options, key=lambda o: (o['edge'], -o['line']))
        cap, game, row = p['cap'], p['game'], p['row']
        bet = {'test': test, 'market': TESTS[test]['market'], 'tournament': row['tournament'], 'tour_id': int(row['tour_id']), 'start_utc': sb._stamp(p['start']), 'p1_id': lo, 'p2_id': hi,
               'best_of': int(row['best_of']), 'player_id': who or '', 'player': cap['player'] if test == 'player' else '', 'opponent': cap['opponent'] if test == 'player' else '',
               'line': p['line'], 'price': cap['price'], 'price_time': sb._stamp(cap['t']), 'chance': round(p['chance'], 6), 'edge': round(p['edge'], 6), 'mean': p['mean'], 'alpha': p['alpha'],
               'forecast_file': p['f']['file'], 'forecast_written': sb._stamp(p['f']['written']), 'later_price': p['last']['price'], 'later_time': sb._stamp(p['last']['t']),
               'earlier_price': p['first']['price'] if p['first'] is not cap else '', 'earlier_time': sb._stamp(p['first']['t']) if p['first'] is not cap else '',
               'status': 'pending', 'count': '', 'won': '', 'profit': '', 'profit_at_later_price': '', 'result': '', 'event_id': cap['event_id']}
        if p['state'] == 'unclear':
            bet['status'] = 'unclear'
        elif game is None and now - p['start'] > NOT_PLAYED_AFTER:
            bet['status'] = 'not_played'
        elif game is not None:
            bet['result'] = game['result']
            w_df, l_df = (game['stat'] or (None, None, None, None))[:2]
            try:
                count = (int(float(w_df)) + int(float(l_df))) if test != 'player' else int(float(w_df if who == game['winner'] else l_df))
            except (TypeError, ValueError):
                count = None
            bet['count'] = '' if count is None else count
            if stopped_early(game['result']) and not decided_by_retirement(game['result']):
                bet['status'] = 'void'
            elif stopped_early(game['result']) and count is not None and count < p['line']:
                bet['status'] = 'void'
            elif count is None:
                bet['status'] = 'no_stats'
            else:
                won = int(count > p['line'])
                bet.update({'status': 'settled', 'won': won, 'profit': round(cap['price'] - 1 if won else -1.0, 4), 'profit_at_later_price': round(p['last']['price'] - 1 if won else -1.0, 4)})
        bets.append(bet)
    return bets, dict(counts)


def lower_bound(bets, key, rng):
    """One-sided 95% lower bound of profit per bet, resampling whole groups."""
    groups = defaultdict(list)
    for b in bets:
        groups[key(b)].append(b['profit'])
    ids = sorted(groups, key=str)
    if len(ids) < 2:
        return None
    means = []
    for _ in range(BOOT_DRAWS):
        draw = [x for i in rng.choices(ids, k=len(ids)) for x in groups[i]]
        means.append(sum(draw) / len(draw))
    means.sort()
    return means[int(0.05 * BOOT_DRAWS)]


def read_test(name, bets, today):
    """The registered reading of one test: counts, profit, bounds and the word."""
    rule = TESTS[name]
    mine = [b for b in bets if b['test'] == name and b['start_utc'][:10] <= FINAL_DATE.isoformat()]
    settled = sorted((b for b in mine if b['status'] == 'settled'), key=lambda b: (b['start_utc'], b['p1_id'], b['p2_id'], str(b['player_id'])))
    out = {'bets_picked': len(mine), 'settled': len(settled), 'pending': sum(b['status'] == 'pending' for b in mine), 'void': sum(b['status'] == 'void' for b in mine), 'not_played': sum(b['status'] == 'not_played' for b in mine),
           'paid_before_a_retirement': sum(stopped_early(b['result']) for b in settled), 'settled_completed_only': sum(not stopped_early(b['result']) for b in settled),
           'no_stats': sum(b['status'] == 'no_stats' for b in mine), 'unclear': sum(b['status'] == 'unclear' for b in mine), 'look_at': rule['look'], 'verdict_at': rule['verdict'],
           'tournaments_needed': rule['tournaments'], 'final_date': FINAL_DATE.isoformat()}
    look_failed = False
    if rule['look'] and len(settled) >= rule['look']:
        first = settled[:rule['look']]
        out['look_profit_per_bet'] = round(sum(b['profit'] for b in first) / len(first), 4)
        look_failed = out['look_profit_per_bet'] <= LOOK_FAIL
    counted, seen = [], set()                  # the first bets that meet both counts, else all of them
    for b in settled:
        if len(counted) >= rule['verdict'] and len(seen) >= rule['tournaments']:
            break
        counted.append(b); seen.add(b['tour_id'])
    tournaments = len(seen)
    out['tournaments'] = tournaments
    if counted:
        n = len(counted); profit = sum(b['profit'] for b in counted)
        full_length = [b for b in counted if not stopped_early(b['result'])]          # wins against expected: completed matches, since a retirement can only add wins
        expected = sum(b['chance'] for b in full_length); wins = sum(b['won'] for b in full_length)
        spread = math.sqrt(sum(b['chance'] * (1 - b['chance']) for b in full_length))
        rng = random.Random(BOOT_SEED)
        by_tournament = lower_bound(counted, lambda b: b['tour_id'], rng); by_match = lower_bound(counted, lambda b: (b['p1_id'], b['p2_id'], b['start_utc']), rng)
        out.update({'bets_counted': n, 'wins': wins, 'wins_expected': round(expected, 2), 'profit': round(profit, 4), 'profit_per_bet': round(profit / n, 4),
                    'profit_per_bet_completed_only': round(sum(b['profit'] for b in full_length) / len(full_length), 4) if full_length else None,
                    'profit_per_bet_at_later_price': round(sum(b['profit_at_later_price'] for b in counted) / n, 4), 'average_price': round(sum(b['price'] for b in counted) / n, 3),
                    'lower_bound_by_tournament': None if by_tournament is None else round(by_tournament, 4), 'lower_bound_by_match': None if by_match is None else round(by_match, 4),
                    'half_of_bets_from_tournaments': _half(counted)})
        full = n >= rule['verdict'] and tournaments >= rule['tournaments']
        due = full or today >= FINAL_DATE
        if look_failed:
            word = 'REJECT FOR THIS USE'
        elif not due:
            word = 'RUNNING'
        elif n < rule['floor']:
            word = 'INCONCLUSIVE: NO CHANGE'
        elif profit / n <= VERDICT_FAIL:
            word = 'REJECT FOR THIS USE'
        elif full and profit > 0 and by_tournament is not None and by_match is not None and min(by_tournament, by_match) > 0 and wins >= expected - 2 * spread:
            word = 'READY FOR USER REVIEW'
        elif full and profit > 0:
            word = 'KEEP PAPER'
        else:
            word = 'INCONCLUSIVE: NO CHANGE'
        out['word'] = word
    else:
        out['word'] = 'INCONCLUSIVE: NO CHANGE' if today >= FINAL_DATE else 'RUNNING'
    return out


def _half(bets):
    sizes = sorted((sum(1 for b in bets if b['tour_id'] == t) for t in {b['tour_id'] for b in bets}), reverse=True)
    total, run = sum(sizes), 0
    for n, size in enumerate(sizes, 1):
        run += size
        if run * 2 >= total:
            return n
    return 0


def run(forecasts, lines, oncourt, aliases, out, now=None, since=RECORD_START):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    out = Path(out)
    rows, left = read_lines(lines, since)
    players = {sb._int(r['id']): r.get('name', '') for r in sb._read(Path(oncourt) / 'players_atp.csv')}
    alias_rows = [(r['alias'], r['player_name']) for r in sb._read(aliases) if r.get('tour') == 'ATP'] if aliases and Path(aliases).is_file() else []
    rows, missed, unmatched = match_names(rows, Names(players, forecast_players(forecasts), alias_rows))
    files = read_forecasts(forecasts, {r['pair'] for r in rows})
    bets, counts = build(files, rows, read_results(oncourt, since), now)
    counts['rows_name_not_matched'] = missed
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=LEDGER, lineterminator='\n')
    writer.writeheader()
    writer.writerows(bets)
    sb._atomic(out / 'ledger.csv', text.getvalue().encode('utf-8'))
    side, table = both_markets(rows), io.StringIO()
    writer = csv.DictWriter(table, fieldnames=BOTH_MARKETS, lineterminator='\n')
    writer.writeheader()
    writer.writerows(side)
    sb._atomic(out / 'both-markets.csv', table.getvalue().encode('utf-8'))
    summary = {'version': VERSION, 'scored_at': sb._stamp(now), 'forecast_files': len(files), 'price_rows_matched': len(rows), 'rows_unreadable': left.get('unreadable', 0), 'rows_without_an_over_price': left.get('no_over_price', 0),
               'counts': dict(sorted(counts.items())), 'names_not_matched': unmatched,
               'both_markets': {'lines': len(side), 'ladder_price_higher': sum(r['ladder_price'] > r['two_way_price'] for r in side),
                                'two_way_price_higher': sum(r['ladder_price'] < r['two_way_price'] for r in side), 'same_price': sum(r['ladder_price'] == r['two_way_price'] for r in side)}, 'tests': {name: read_test(name, bets, now.date()) for name in TESTS},
               'ledger_sha256': hashlib.sha256(text.getvalue().encode('utf-8')).hexdigest(), 'real_stake': 0,
               'note': 'Paper only. After a retirement an over that had passed its line is paid, any other bet is void. The earlier price and the two match markets side by side are description only. '
                       'The three tests are judged alone and never pooled.'}
    sb._atomic(out / 'summary.json', json.dumps(summary, indent=2, sort_keys=True).encode())
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--forecasts', type=Path, required=True, help='private folder written by tennis_df_forecast.py')
    parser.add_argument('--out', type=Path, required=True, help='private folder for the ledger and the summary')
    parser.add_argument('--lines', type=Path, default=ROOT / 'data/tennis-props/inbox')
    parser.add_argument('--oncourt', type=Path, default=ROOT / 'data/oncourt')
    parser.add_argument('--aliases', type=Path, default=ROOT / 'data/tennis-props/player-name-aliases.csv')
    args = parser.parse_args(argv)
    summary = run(args.forecasts, args.lines, args.oncourt, args.aliases, args.out)
    for name, t in summary['tests'].items():
        print(f"{name}: {t['settled']} settled of {t['bets_picked']} picked ({t['pending']} pending, {t['void']} void), "
              f"profit per bet {t.get('profit_per_bet', 'n/a')}, {t['word']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
