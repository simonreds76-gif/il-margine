"""Recent women's results from the verified OnCourt export, saved privately for the tennis desk.

The desk settles men's bets from the oncourt_* tables. Women's player and tournament numbers overlap with the men's, so
they never go into those tables: this writes one small file, replaced at every run, to the desk's private storage.
Two more small files go with it: the ITF women's results, kept apart so they can never settle a WTA bet, and the host
country of every tournament around today, men's and women's, for the flags on the desk.
Runs inside oncourt-load-supabase.py --quick, after the men's results. A failure is printed and never stops that run.
"""
import csv
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

BUCKET = 'tennis-price-moves-private'
PATH = 'presentation/oncourt-women/recent.json'
ITF_PATH = 'presentation/oncourt-women/recent-itf.json'
TOURS_PATH = 'presentation/oncourt-tours/recent.json'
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


def itf(tour):
    """The women's ITF events, by their prize level in the name (W35 Pune)."""
    return bool(ITF.search(tour.get('name') or ''))


def level(name, rank, women):
    """The desk's name for the tour of an event, or None for juniors, team ties and anything unclear."""
    if re.match(r'\s*([MW]\d+\b|\$?\d+K\b)', name, re.I):
        return 'ITF Women' if women else 'ITF Men'
    if women:
        return {1: 'WTA 125', 2: 'WTA', 3: 'WTA', 4: 'WTA'}.get(rank)
    if 'challenger' in name.lower():
        return 'Challenger'
    return {1: 'Challenger', 2: 'ATP', 3: 'ATP', 4: 'ATP'}.get(rank)


def host_countries(folder, today, completed_at, before=21, ahead=14):
    """Tournaments that began in the last three weeks or begin in the next two, with the country they are played in."""
    since, until = (today - timedelta(days=before)).isoformat(), (today + timedelta(days=ahead)).isoformat()
    found = []
    for women, name in ((False, 'tours_atp.csv'), (True, 'tours_wta.csv')):
        for t in read(Path(folder) / name):
            title, country, day = ((t.get(k) or '').strip() for k in ('name', 'country', 'date'))
            tour = level(title, number(t.get('rank')), women)
            if tour and re.fullmatch('[A-Z]{3}', country) and since <= day[:10] <= until:
                found.append(dict(tour=tour, name=title, date=day[:10], country=country))
    return dict(schema=1, completed_at=completed_at, tournaments=sorted(found, key=lambda t: (t['date'], t['tour'], t['name'])))


def build(folder, today, completed_at, wanted=wanted):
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


def save(packet, base, headers, path=PATH):
    root = base.rstrip('/') + '/storage/v1'

    def ok(response):
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f'private storage HTTP {response.status_code}')
        return response

    bucket = ok(requests.get(f'{root}/bucket/{BUCKET}', headers=headers, timeout=20, allow_redirects=False)).json()
    if bucket.get('id') != BUCKET or bucket.get('public') is not False:
        raise RuntimeError('storage is not private')
    ok(requests.post(f'{root}/object/{BUCKET}/{path}', headers={**headers, 'x-upsert': 'true', 'cache-control': 'no-store'}, json=packet,
                     timeout=30, allow_redirects=False))
    back = ok(requests.get(f'{root}/object/authenticated/{BUCKET}/{path}', headers={**headers, 'Cache-Control': 'no-cache'},
                           params={'verify': packet['completed_at']}, timeout=20, allow_redirects=False)).json()
    if back != packet:
        raise RuntimeError('saved file differs')


def verified_at(folder):
    from tennis_refresh_freshness import verify_extraction
    return verify_extraction(Path(folder))['completed_at']


def publish(folder, base, headers, today=None):
    today = today or datetime.now().date()

    def results(packet):
        last = packet['games'][-1]['date'] if packet['games'] else 'none'
        return f"{len(packet['games'])} matches, {len(packet['voids'])} walkovers, last {last}"

    jobs = (("Women's results", PATH, lambda at: build(folder, today, at), results),
            ("ITF women's results", ITF_PATH, lambda at: build(folder, today, at, itf), results),
            ('Tournament countries', TOURS_PATH, lambda at: host_countries(folder, today, at), lambda p: f"{len(p['tournaments'])} tournaments"))
    saved = True
    for label, path, make, said in jobs:  # one that fails never holds back the others
        try:
            packet = make(verified_at(folder))
            save(packet, base, headers, path)
            print(f'  {label} for the desk: {said(packet)}. Saved.')
        except Exception as exc:  # noqa: BLE001 - the men's run matters more, and an address could hold a secret
            print(f'  {label} for the desk: not saved ({type(exc).__name__}). The daily run carries on.')
            saved = False
    return saved
