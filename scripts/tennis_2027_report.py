#!/usr/bin/env python3
"""Private Monitor report for the 2027 tennis models: AD1, F1, H2, W1 and T1. Paper only.

Runs on the PC after the forecast jobs. It scores the paper records with the scorers that already exist, puts the figures,
the profit curves and the bets in one file and saves it in a private storage folder that only the admin page reads.
It changes no model, price, bet rule, verdict or public page and sends no message. This file holds no result.

    python scripts/tennis_2027_report.py --out <private folder> --past <private past-tests.json>
        --df-forecasts <folder> --paper-prices <folder> --review <private january_review.py>
        --women-status <status.json> --women-code <private folder> [--no-upload]

What it reads
  AD1     the double-fault forecast files and tennis_df_paper_score.py, with Bet365 lines taken from origin's site branch,
          because the PC's own copy of the lines is not kept complete.
  F1, H2  the paper price files and the private January scorer. Once a day in the evening run, and only the last week is scored again:
          older settled rows are kept, so the price download and the memory stay small. The registered review itself is
          still run in full by hand. H2's games handicaps are two readings that are never added together: Bet365's first
          line (the main one, from a small copy of the men's saved price files) and the sharp book's line.
  W1, T1  the women's part, tennis_2027_women.py: every bet at the first Bet365 odds with a forecast. Their registered test is not run here.
A model that cannot be scored keeps its last saved figures and shows the problem. The others go on.
"""
import argparse, csv, gzip, hashlib, importlib.util, io, json, math, os, shutil, subprocess, sys, tempfile, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tennis_2027_women as women
import tennis_softbook_forecast as sb

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
VERSION = 'tennis-2027-1'
BUCKET, PATH = 'statshub-daily-private', 'tennis-evidence-v1/models-2027/report.json'
BRANCH, INBOX = 'golden-with-speed-insights', 'data/tennis-props/inbox/'
MATCH_START = datetime(2027, 1, 1, tzinfo=UTC)            # the first day of the 2027 record: qualifying rounds are in, as for AD1 and the women
RESCORE_DAYS, PRICE_DAYS = 7, 14            # a match is on sale for less than a week before it starts
HANDICAPS = ('games_handicap', 'games_handicap_bet365')     # H2's handicap at the sharp book's line, and at Bet365's first line
FIRST_TOTAL = 'total_games_bet365'                          # H2's total games at Bet365's first line: its own rows, never mixed with the sharp book's line
HT1 = 'games_handicap_ht1'                                  # HT1, the market-derived handicap record: its own private scorer, its own rows
MEN_FILES = '*-prices.csv.gz'
HANDICAP_FAULT = 'Not scored on the last run. The figures below are the last good ones.'
NOT_STARTED = 'The record has not started yet.'
LIVE_BETS_SHOWN = 400

MODELS = (
    ('ad1', 'AD1', 'Double faults and aces, men'),
    ('f1', 'F1', 'Match odds, men'),
    ('h2', 'H2', 'Total games and handicaps, men'),
    ('w1', 'W1', 'Match odds, women'),
    ('t1', 'T1', 'Total games and handicaps, women'),
    ('ht1', 'HT1', 'Games handicaps, men: market-derived'),
)


def number(v):
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def record(rid, label, kind, bets, note=''):
    """Figures and daily curve from one list of bets. A void or waiting bet is in no figure but its own count."""
    settled = [b for b in bets if b['status'] in ('win', 'loss')]
    profit = round(sum(b['profit'] for b in settled), 4)
    by_day = defaultdict(lambda: [0.0, 0])
    for b in settled:
        by_day[b['start'][:10]][0] += b['profit']; by_day[b['start'][:10]][1] += 1
    days, total = [], 0.0
    for day in sorted(by_day):
        total += by_day[day][0]
        days.append({'date': day, 'profit': round(by_day[day][0], 6), 'cumulative': round(total, 6), 'settled': by_day[day][1]})
    n = len(settled)
    return {'id': rid, 'label': label, 'kind': kind, 'note': note, 'bets': len(bets), 'settled': n, 'wins': sum(b['status'] == 'win' for b in settled), 'losses': sum(b['status'] == 'loss' for b in settled),
            'pending': sum(b['status'] == 'pending' for b in bets), 'void': sum(b['status'] == 'void' for b in bets), 'other': sum(b['status'] == 'other' for b in bets),
            'profit': profit, 'roi': round(100 * profit / n, 2) if n else None, 'expected_wins': round(sum(b['chance'] for b in settled), 1), 'average_odds': round(sum(b['odds'] for b in settled) / n, 2) if n else None,
            'tournaments': len({b['tour'] for b in settled}), 'range': None, 'word': None, 'target': None, 'days': days}


def double_fault_bets(rows, names):
    """Rows of the scorer's ledger as bets for the page."""
    out = []
    for r in rows:
        status = {'pending': 'pending', 'void': 'void'}.get(r['status'], 'other')
        if r['status'] == 'settled':
            status = 'win' if str(r['won']) == '1' else 'loss'
        player = r.get('player')
        match = f"{player} v {r['opponent']}" if player else f"{names.get(int(r['p1_id']), r['p1_id'])} v {names.get(int(r['p2_id']), r['p2_id'])}"
        count = number(r.get('count'))
        out.append({'start': r['start_utc'], 'status': status, 'profit': number(r.get('profit')), 'odds': float(r['price']), 'chance': float(r['chance']), 'tour': int(r['tour_id']), 'test': r['test'],
                    'match': match, 'pick': f"{player or 'Match'} over {float(r['line']):g}", 'line': float(r['line']), 'count': None if count is None else int(count), 'later': number(r.get('later_price')), 'tournament': r.get('tournament', '')})
    return out


def match_model_bets(rows, market):
    """Picks of the January scorer as bets for the page. The chance is that of the side backed."""
    out = []
    for r in rows:
        if r['market'] != market or not r.get('pick'):
            continue
        chance = number(r['chance'])
        side = r['pick']
        if side in ('p2', 'under'):
            chance = 1 - chance
        status = 'pending' if r['status'] == 'pending' else 'void' if r['status'] in ('void', 'push') else ('win' if r['won'] else 'loss')
        pick = r['p1'] if side == 'p1' else r['p2'] if side == 'p2' else f"{side.capitalize()} {float(r['line']):g}"
        line = number(r.get('line'))
        if market in HANDICAPS + (HT1,):         # the saved line is the first player's: show the backed player with his own line
            line = line if side == 'p1' else -line
            pick = f'{pick} {line:+g}'
        out.append({'start': r['kickoff'], 'status': status, 'profit': number(r.get('profit')), 'odds': float(r['price']), 'chance': round(chance, 6), 'tour': int(r['tour_id']), 'match': f"{r['p1']} v {r['p2']}", 'pick': pick,
                    'line': line, 'count': None, 'later': number(r.get('close_price')), 'tournament': r.get('tournament', ''), 'tier': 'Challenger' if r['group'] == 'Challenger' else 'ATP'})
    return out


def merge_ledger(old, new, since):
    """Rows that started before `since` stay as saved. Everything later comes from the new scoring."""
    return sorted([r for r in old if sb_time(r['kickoff']) < since] + list(new), key=ledger_order)


def ledger_order(r):
    return r['kickoff'], r['tour_id'], r['p1_id'], r['p2_id'], r['market']


def sb_time(text):
    t = datetime.fromisoformat(str(text).replace('Z', '+00:00'))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def trim_oncourt(source, target, since):
    """A small copy of the export: players, tournaments, and the matches and stats from `since`. Read line by line.
    Returns the pairs that played, as (tournament, lower id, higher id)."""
    source, target = Path(source), Path(target)
    target.mkdir(parents=True, exist_ok=True)
    played, matches = set(), set()
    for name in ('players_atp.csv', 'tours_atp.csv', 'nonplayed-results_atp.csv'):
        if (source / name).is_file():
            shutil.copyfile(source / name, target / name)
    for name, keep in (('games_atp.csv', lambda r: str(r.get('date', ''))[:10] >= since), ('stat_atp.csv', lambda r: (r['winner_id'], r['loser_id'], r['tour_id'], r['round_id']) in matches)):
        with (source / name).open(encoding='utf-8-sig', newline='') as inp, (target / name).open('w', encoding='utf-8', newline='') as out:
            reader = csv.DictReader(inp); writer = csv.DictWriter(out, reader.fieldnames, lineterminator='\n'); writer.writeheader()
            for r in reader:
                if keep(r):
                    writer.writerow(r)
                    if name == 'games_atp.csv':
                        matches.add((r['winner_id'], r['loser_id'], r['tour_id'], r['round_id']))
                        w, l = int(r['winner_id']), int(r['loser_id'])
                        played.add((int(r['tour_id']), min(w, l), max(w, l)))
    return played


def trim_paper(source, target, played, since):
    """A small copy of the recent paper files that keeps every row of a pair that was listed or played. The files hold every
    possible pair of a draw; the scorer skips the ones that never met, so leaving them out changes nothing but the memory."""
    source, target = Path(source), Path(target)
    entries = [json.loads(x) for x in (source / 'manifest.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()] if (source / 'manifest.jsonl').is_file() else []
    recent = [e for e in entries if sb_time(e['generated_at']) >= since]
    pair = lambda r: (int(r['tour_id']), min(int(r['p1_id']), int(r['p2_id'])), max(int(r['p1_id']), int(r['p2_id'])))
    wanted = set(played)
    for e in recent:
        raw = (source / e['file']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != e['sha256']:
            raise ValueError(f"{e['file']} differs from the manifest")
        with gzip.open(io.BytesIO(raw), 'rt', encoding='utf-8', newline='') as handle:
            wanted.update(pair(r) for r in csv.DictReader(handle) if r['listed'] in ('1', '1.0'))
    target.mkdir(parents=True, exist_ok=True)
    lines = []
    for e in recent:
        text = io.StringIO()
        with gzip.open(source / e['file'], 'rt', encoding='utf-8', newline='') as handle:
            reader = csv.DictReader(handle); writer = csv.DictWriter(text, reader.fieldnames, lineterminator='\n'); writer.writeheader()
            writer.writerows(r for r in reader if pair(r) in wanted)
        packed = gzip.compress(text.getvalue().encode('utf-8'), mtime=0)
        path = target / e['file']; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(packed)
        lines.append(json.dumps({'file': e['file'], 'sha256': hashlib.sha256(packed).hexdigest(), 'generated_at': e['generated_at']}))
    (target / 'manifest.jsonl').write_text('\n'.join(lines) + '\n' if lines else '', encoding='utf-8')
    return len(recent)


def git(*args, timeout=90):
    done = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(f'git {args[0]} failed')
    return done.stdout


def fetch_lines(target, year=2027):
    """The year's saved Bet365 lines from the site branch, written to a work folder. The PC's own folder is not touched."""
    git('fetch', 'origin', BRANCH)
    names = [n for n in git('ls-tree', '-r', '--name-only', f'origin/{BRANCH}', '--', INBOX).decode().splitlines()
             if n.endswith('.csv') and Path(n).name.startswith((f'bet365-lines-{year}-', f'bet365-lines-history-{year}-'))]
    Path(target).mkdir(parents=True, exist_ok=True)
    for n in names:
        (Path(target) / Path(n).name).write_bytes(git('show', f'origin/{BRANCH}:{n}'))
    return len(names)


def score_double_faults(forecasts, small, work, out, now):
    """The registered scorer on the small export copy. Returns (ledger rows, summary)."""
    import tennis_df_paper_score as scorer
    if not (Path(forecasts) / 'manifest.jsonl').is_file():
        return [], {}                                        # no forecast file yet, so there can be no bet
    fetch_lines(work / 'lines')
    summary = scorer.run(forecasts, work / 'lines', small, ROOT / 'data/tennis-props/player-name-aliases.csv', Path(out) / 'double-faults', now)
    return sb._read(Path(out) / 'double-faults' / 'ledger.csv'), summary


def refresh_due(last, now):
    """F1 and H2 are scored in the evening run, so bets on the night's matches show before they start. The morning run steps in
    only when an evening was missed."""
    hours = (now - last).total_seconds() / 3600
    return hours >= 30 or (hours >= 10 and now.astimezone(UTC).hour >= 18)


class NotStarted(RuntimeError):
    """HT1's private scorer is not installed on this machine yet: the record has not started."""


class NotInThePrivateScorer(RuntimeError):
    pass


def handicap_prices(archive, since, sync=None, markets=('spread',)):
    """Bet365's rows of these markets (games handicaps unless asked otherwise) in the men's price files saved from the day of `since` on, from this PC's small copy of the private store."""
    if sync is None:
        from wta_returns_refresh import sync_recordings as sync
    sync(archive, files=MEN_FILES)
    rows = []
    for path in sorted((Path(archive) / women.PRICES).glob('*/*/*/' + MEN_FILES)):
        if '-'.join(path.parts[-4:-1]) >= since.date().isoformat():
            with gzip.open(path, 'rt', encoding='utf-8', newline='') as handle:
                rows += [r for r in csv.DictReader(handle) if r.get('bookmaker') == 'Bet365' and r.get('market') in markets]
    return rows


def score_match_models(review, paper, small, played, work, out, now, faults=None, sync=None, ht1=None):
    """F1 and H2 with the January scorer. Only the last week is scored again, once a day, in the evening run.
    H2's handicap bets come last and stand apart: if they cannot be scored, their last saved rows stay and everything else is still scored.
    The same holds for H2's total games at Bet365's first line, which are their own rows (FIRST_TOTAL), and for HT1, the market-derived
    handicap record: `ht1` is (its private scorer, the folder of the hashed model files), or None while the record has not started."""
    faults = {} if faults is None else faults
    if now < MATCH_START:
        return []
    saved_path = Path(out) / 'match-models.json'
    saved = json.loads(saved_path.read_text(encoding='utf-8')) if saved_path.is_file() else {'at': '2000-01-01T00:00:00+00:00', 'rows': []}
    if not refresh_due(sb_time(saved['at']), now):
        for part, name in (('h2-handicap', 'handicap_problem'), ('h2-total-bet365', 'first_total_problem'), ('ht1-record', 'ht1_problem')):
            if saved.get(name):
                faults[part] = saved[name]
        return saved['rows']
    since = max(MATCH_START, (now - timedelta(days=RESCORE_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0))
    trim_paper(paper, work / 'paper', played, since - timedelta(days=2))
    spec = importlib.util.spec_from_file_location('january_review_private', review)
    jr = importlib.util.module_from_spec(spec); spec.loader.exec_module(jr)
    load_env()
    rows, problems = jr.load_paper(work / 'paper')
    if problems:
        raise ValueError('a paper file could not be read')
    players, tours, games, nonplayed = jr.load_oncourt(small)
    can, sharp = hasattr(jr, 'score_first_handicaps'), []
    captures = jr.fetch_pinnacle((since - timedelta(days=1)).date().isoformat())
    ledger, _ = jr.score(rows, captures, games, players, tours, nonplayed, since=since, **({'handicaps': sharp} if can else {}))
    keep = ('tour_id', 'p1_id', 'p2_id', 'p1', 'p2', 'market', 'group', 'tournament', 'kickoff', 'status', 'chance', 'pick', 'price', 'close_price', 'won', 'profit', 'result', 'line')
    slim = lambda some: [{k: r.get(k) for k in keep} for r in some]
    old = [r for r in saved['rows'] if r['market'] in HANDICAPS]
    old_totals = [r for r in saved['rows'] if r['market'] == FIRST_TOTAL]
    old_ht1 = [r for r in saved['rows'] if r['market'] == HT1]
    merged = merge_ledger([r for r in saved['rows'] if r['market'] not in HANDICAPS + (FIRST_TOTAL, HT1)], slim(ledger), since)
    soft = {}

    def bet365(market):
        """Bet365's saved rows of one market. The price files are read once for both readings; a failed read fails both."""
        if not soft:
            found = handicap_prices(Path(out) / 'prices-men', since - timedelta(days=PRICE_DAYS - RESCORE_DAYS), sync, markets=('spread', 'total'))
            soft.update(rows={m: [r for r in found if r.get('market') == m] for m in ('spread', 'total')})
        return soft['rows'][market]
    try:
        if not can:
            raise NotInThePrivateScorer
        first, _ = jr.score_first_handicaps(sharp, rows, bet365('spread'))
        handicaps = merge_ledger(old, slim(r for r in sharp + first if r.get('pick')), since)
    except (Exception, SystemExit) as exc:
        handicaps, faults['h2-handicap'] = old, type(exc).__name__
    try:
        if not hasattr(jr, 'score_first_totals'):
            raise NotInThePrivateScorer
        first, _ = jr.score_first_totals(ledger, rows, bet365('total'))
        totals = merge_ledger(old_totals, slim({**r, 'market': FIRST_TOTAL} for r in first if r.get('pick')), since)
    except (Exception, SystemExit) as exc:
        totals, faults['h2-total-bet365'] = old_totals, type(exc).__name__
    try:
        if ht1 is None:
            raise NotStarted
        if not can:
            raise NotInThePrivateScorer
        scorer, code = ht1
        spec = importlib.util.spec_from_file_location('ht1_record_private', scorer)
        record = importlib.util.module_from_spec(spec); spec.loader.exec_module(record)
        found, _ = record.run(jr, code, work / 'paper', Path(out) / 'ht1', sharp, bet365('spread'), captures, now, since=since, frozen=Path(paper) / 'frozen')
        mine = merge_ledger(old_ht1, slim({**r, 'market': HT1} for r in found if r.get('pick')), since)
    except NotStarted:
        mine = old_ht1                       # no scorer on this machine yet: nothing to score and nothing wrong
    except (Exception, SystemExit) as exc:
        mine, faults['ht1-record'] = old_ht1, type(exc).__name__
    merged = sorted(merged + handicaps + totals + mine, key=ledger_order)
    sb._atomic(saved_path, json.dumps({'at': now.isoformat(), 'rows': merged, 'handicap_problem': faults.get('h2-handicap'), 'first_total_problem': faults.get('h2-total-bet365'),
                                       'ht1_problem': faults.get('ht1-record')}, default=str).encode())
    return merged


def build(*, now, statuses, past, df, match_rows, problems, previous, women_rows=()):
    """The report the page reads. Past tests and the 2027 record are never added together."""
    ledger, summary = df
    names = summary.get('_names', {})
    live = defaultdict(list)
    for b in double_fault_bets(ledger, names):
        live[f"ad1-{b.pop('test')}"].append(b)
    for market, model in (('match_winner', 'f1'), ('total_games', 'h2'), (FIRST_TOTAL, 'h2-total-bet365'), ('games_handicap_bet365', 'h2-handicap'), ('games_handicap', 'h2-handicap-sharp'), (HT1, 'ht1')):
        for b in match_model_bets(match_rows, market):
            live[f"{model}-{'atp' if b.pop('tier') == 'ATP' else 'challenger'}"].append(b)
    for b in women.women_bets(women_rows):
        live[b.pop('record')].append(b)
    plan = {'ad1': [('ad1-player', 'Player double faults'), ('ad1-match', 'Match double faults'), ('ad1-ladder', 'Match double faults: the ladder (third reading)')], 'f1': [('f1-atp', 'ATP'), ('f1-challenger', 'Challenger')],
            'h2': [('h2-atp', 'Total games, ATP: sharp book line'), ('h2-challenger', 'Total games, Challenger: sharp book line'),
                   ('h2-total-bet365-atp', 'Total games, ATP: Bet365 first line'), ('h2-total-bet365-challenger', 'Total games, Challenger: Bet365 first line'),
                   ('h2-handicap-atp', 'Handicaps, ATP: Bet365 first line'), ('h2-handicap-challenger', 'Handicaps, Challenger: Bet365 first line'),
                   ('h2-handicap-sharp-atp', 'Handicaps, ATP: sharp book line, second reading'), ('h2-handicap-sharp-challenger', 'Handicaps, Challenger: sharp book line, second reading')],
            'ht1': [('ht1-challenger', 'Handicaps, Challenger: Bet365 at the first read (main reading)'), ('ht1-atp', 'Handicaps, ATP: Bet365 at the first read (descriptive)')],
            **women.RECORDS}
    old_models = {m['id']: m for m in (previous or {}).get('models', [])}
    old_bets = (previous or {}).get('bets', [])
    at = now.astimezone(UTC).replace(microsecond=0).isoformat()
    key = lambda b: (b['record'], b['tour'], b['match'], b['pick'])      # not the start: matches are moved
    seen = {key(b): b['seen'] for b in old_bets}
    models, bets = [], []
    for mid, name, what in MODELS:
        problem = problems.get(mid)
        if problem and mid in old_models:
            records = [r for r in old_models[mid]['records'] if r['kind'] == 'live']
            bets += [b for b in old_bets if b['model'] == mid]
        else:
            records = []
            for rid, label in plan[mid]:
                part = 'ht1-record' if mid == 'ht1' else None if mid != 'h2' else 'h2-handicap' if 'handicap' in rid else 'h2-total-bet365' if 'total-bet365' in rid else None
                fault = problems.get(part) if part else None
                if rid == 'ad1-ladder' and not summary.get('counts', {}).get('ladder_contracts'):
                    fault = 'NotStarted'             # a third reading of its own: no ladder row has been read yet
                r = record(rid, label, 'live', live[rid], NOT_STARTED if fault == 'NotStarted' else HANDICAP_FAULT if fault else '')
                if mid == 'ad1':
                    import tennis_df_paper_score as scorer
                    rule = scorer.TESTS[rid.split('-')[1]]
                    r['target'] = {'bets': rule['verdict'], 'tournaments': rule['tournaments'], 'date': scorer.FINAL_DATE.isoformat()}
                    r['word'] = summary.get('tests', {}).get(rid.split('-')[1], {}).get('word')
                records.append(r)
                rows = [{**b, 'model': mid, 'record': rid, 'label': label} for b in sorted(live[rid], key=lambda b: b['start'])[-LIVE_BETS_SHOWN:]]
                bets += [{**b, 'seen': seen.get(key(b), at)} for b in rows]
        records += [{k: v for k, v in r.items() if k != 'model'} for r in past.get('records', []) if r['model'] == mid]
        status = statuses.get(mid)
        models.append({'id': mid, 'name': name, 'what': what, 'problem': problem, 'note': past.get('notes', {}).get(mid, ''), 'records': records,
                       'forecast': None if not status else {k: status.get(k) for k in ('state', 'checked_at', 'pairs', 'listed_matches')}})
    bets.sort(key=lambda b: b['start'])
    return {'version': VERSION, 'at': at, 'starts': MATCH_START.date().isoformat(), 'models': models, 'bets': bets}


def load_env():
    for name in ('.env.local', 'env.local'):
        if (ROOT / name).is_file():
            for line in (ROOT / name).read_text(encoding='utf-8', errors='replace').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def storage(method, path, body=None, headers=None):
    """One call to the private file store. The key comes from the environment and is never shown."""
    base = (os.environ.get('NEXT_PUBLIC_SUPABASE_URL') or '').rstrip('/')
    key = os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or ''
    if not base or not key:
        raise RuntimeError('the private store is not set up on this machine')
    request = urllib.request.Request(f'{base}/storage/v1/{path}', data=body, method=method, headers={'apikey': key, 'Authorization': f'Bearer {key}', **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b'{}')


def upload(report, call=storage):
    """Save the report, but only in a folder that is private."""
    if call('GET', f'bucket/{BUCKET}').get('public') is not False:
        raise PermissionError('the storage folder is not private')
    call('POST', f'object/{BUCKET}/{PATH}', json.dumps(report, separators=(',', ':')).encode(), {'Content-Type': 'application/json', 'x-upsert': 'true', 'cache-control': 'no-store'})


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return None


def run(args, now=None):
    now = (now or datetime.now(UTC)).astimezone(UTC)
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    past = json.loads(Path(args.past).read_text(encoding='utf-8'))
    paper_status, women_status = read_json(Path(args.paper_prices) / 'status.json'), read_json(args.women_status)
    statuses = {'ad1': read_json(Path(args.df_forecasts) / 'status.json'), 'f1': paper_status, 'h2': paper_status, 'w1': women_status, 't1': women_status, 'ht1': paper_status}
    ht1 = (args.ht1_record, args.rebuild_code) if getattr(args, 'ht1_record', None) and getattr(args, 'rebuild_code', None) else None
    work = Path(tempfile.mkdtemp(prefix='work-', dir=out))
    df, match_rows, women_rows, problems = ([], {}), [], [], {}
    try:
        played = trim_oncourt(ROOT / 'data/oncourt' if args.oncourt is None else args.oncourt, work / 'oncourt', '2026-12-28')
        try:
            df = score_double_faults(args.df_forecasts, work / 'oncourt', work, out, now)
            df[1]['_names'] = {sb._int(r['id']): r.get('name', '') for r in sb._read(work / 'oncourt/players_atp.csv')} if df[0] else {}
        except Exception as exc:
            problems['ad1'] = type(exc).__name__
        try:
            if ht1 is None:
                problems['ht1-record'] = 'NotStarted'
            match_rows = score_match_models(args.review, args.paper_prices, work / 'oncourt', played, work, out, now, problems, ht1=ht1)
        except (Exception, SystemExit) as exc:
            problems['f1'] = problems['h2'] = type(exc).__name__
        try:
            women_rows = women.score(args.women_code, Path(args.women_status).parent, ROOT / 'data/oncourt' if args.oncourt is None else args.oncourt, out / 'prices', work, out, now)
        except (Exception, SystemExit) as exc:
            problems['w1'] = problems['t1'] = type(exc).__name__
    finally:
        shutil.rmtree(work, ignore_errors=True)
    report = build(now=now, statuses=statuses, past=past, df=df, match_rows=match_rows, women_rows=women_rows, problems=problems, previous=read_json(out / 'report.json'))
    sb._atomic(out / 'report.json', json.dumps(report, separators=(',', ':')).encode())
    if not args.no_upload:
        load_env()
        upload(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('out', 'past', 'df-forecasts', 'paper-prices', 'review', 'women-status', 'women-code'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--oncourt', type=Path, help='the OnCourt export folder (default: the repo folder)')
    parser.add_argument('--ht1-record', type=Path, help="HT1's private scorer (ht1_record.py); without it the HT1 record has not started")
    parser.add_argument('--rebuild-code', type=Path, help='the folder of the hashed model files the paper price job runs; needed with --ht1-record')
    parser.add_argument('--no-upload', action='store_true')
    args = parser.parse_args(argv)
    report = run(args)
    for m in report['models']:
        live = [r for r in m['records'] if r['kind'] == 'live']
        print(f"{m['name']}: {sum(r['settled'] for r in live)} settled, {sum(r['pending'] for r in live)} waiting" + (f", NOT SCORED ({m['problem']})" if m['problem'] else ''))
    print('Report saved' + ('.' if args.no_upload else ' and sent to the private store.'))
    return 1 if any(m['problem'] for m in report['models']) else 0


if __name__ == '__main__':
    sys.exit(main())
