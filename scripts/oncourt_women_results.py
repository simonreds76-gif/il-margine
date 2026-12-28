"""Recent women's results from the verified OnCourt export, saved privately for the tennis desk.

The desk settles men's bets from the oncourt_* tables. Women's player and tournament numbers overlap with the men's, so
they never go into those tables: this writes one small file, replaced at every run, to the desk's private storage.
Runs inside oncourt-load-supabase.py --quick, after the men's results. A failure is printed and never stops that run.
"""
import csv
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

BUCKET = 'tennis-price-moves-private'
PATH = 'presentation/oncourt-women/recent.json'
DAYS = 21
ITF = re.compile(r'^\s*(W\d+\b|\$?\d+K\b|ITF\b)', re.I)


def read(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)


def number(value):
    try:
        out = int(float(value))
    except (TypeError, ValueError):
        return 0
    return out if out > 0 else 0


def wanted(tour):
    """WTA main tour, WTA 125 and the United Cup. The export ranks ITF events like a WTA 125 and tells them apart by name."""
    rank = str(tour.get('rank') or '').strip()
    return rank in ('2', '3', '4') or (rank == '1' and not ITF.search(tour.get('name') or ''))


def build(folder, today, completed_at):
    folder = Path(folder)
    tours = {number(t.get('id')): t for t in read(folder / 'tours_wta.csv') if wanted(t)}
    since, until = (today - timedelta(days=DAYS)).isoformat(), today.isoformat()

    def recent(rows):
        for r in rows:
            a, b, tour, rnd = (number(r.get(k)) for k in ('winner_id', 'loser_id', 'tour_id', 'round_id'))
            try:
                day = date.fromisoformat(str(r.get('date') or '')[:10]).isoformat()
            except ValueError:
                continue
            result = str(r.get('result') or '').strip()
            if tour in tours and a and b and a != b and rnd and result and since <= day <= until:
                yield a, b, tour, rnd, result, day

    found, unsure = {}, set()
    for a, b, tour, rnd, result, day in recent(read(folder / 'games_wta.csv')):
        key = (tour, rnd, *sorted((a, b)))
        row = dict(tour_id=tour, round_id=rnd, winner_id=a, loser_id=b, result=result, date=day)
        if found.setdefault(key, row) != row:
            unsure.add(key)
    from oncourt_nonplayed import verified_nonplayed
    voids = [dict(tour_id=t, round_id=rnd, player1_id=a, player2_id=b, result=result, date=day)
             for a, b, t, rnd, result, day in recent(verified_nonplayed(folder / 'nonplayed-results_wta.csv'))]
    used = {p for key in found for p in key[2:]} | {v[k] for v in voids for k in ('player1_id', 'player2_id')}
    players = {str(number(p.get('id'))): p['name'].strip() for p in read(folder / 'players_wta.csv')
               if number(p.get('id')) in used and (p.get('name') or '').strip() and '/' not in p['name']}  # a pair is doubles
    known = lambda *ids: all(str(i) in players for i in ids)
    games = sorted((g for key, g in found.items() if key not in unsure and known(*key[2:])),
                   key=lambda g: (g['date'], g['tour_id'], g['round_id'], g['winner_id']))
    voids = [v for v in voids if known(v['player1_id'], v['player2_id'])]
    ids = {r['tour_id'] for r in (*games, *voids)}
    return dict(schema=1, completed_at=completed_at, games=games, voids=voids,
                tours=[dict(id=i, name=tours[i]['name'], date=str(tours[i].get('date') or '')[:10]) for i in sorted(ids)],
                players={k: v for k, v in players.items() if any(int(k) in (g['winner_id'], g['loser_id']) for g in games)
                         or any(int(k) in (v2['player1_id'], v2['player2_id']) for v2 in voids)})


def save(packet, base, headers):
    root = base.rstrip('/') + '/storage/v1'

    def ok(response):
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f'private storage HTTP {response.status_code}')
        return response

    bucket = ok(requests.get(f'{root}/bucket/{BUCKET}', headers=headers, timeout=20, allow_redirects=False)).json()
    if bucket.get('id') != BUCKET or bucket.get('public') is not False:
        raise RuntimeError('storage is not private')
    ok(requests.post(f'{root}/object/{BUCKET}/{PATH}', headers={**headers, 'x-upsert': 'true', 'cache-control': 'no-store'}, json=packet,
                     timeout=30, allow_redirects=False))
    back = ok(requests.get(f'{root}/object/authenticated/{BUCKET}/{PATH}', headers={**headers, 'Cache-Control': 'no-cache'},
                           params={'verify': packet['completed_at']}, timeout=20, allow_redirects=False)).json()
    if back != packet:
        raise RuntimeError('saved file differs')


def verified_at(folder):
    from tennis_refresh_freshness import verify_extraction
    return verify_extraction(Path(folder))['completed_at']


def publish(folder, base, headers, today=None):
    try:
        packet = build(folder, today or datetime.now().date(), verified_at(folder))
        save(packet, base, headers)
    except Exception as exc:  # noqa: BLE001 - the men's run matters more, and an address could hold a secret
        print(f"  Women's results for the desk: not saved ({type(exc).__name__}). The daily run carries on.")
        return False
    last = packet['games'][-1]['date'] if packet['games'] else 'none'
    print(f"  Women's results for the desk: {len(packet['games'])} matches, {len(packet['voids'])} walkovers, last {last}. Saved.")
    return True
