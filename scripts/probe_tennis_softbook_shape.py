"""One-off read-only probe: what match-level tennis prices do MoviOdds and odds-api.io return?

Prints structure and counts only. Never prints keys or URLs. 1 MoviOdds + 2 odds-api.io requests.
"""
import collections, json, os, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(__file__))
import requests
from moviodds_prices import URL, download_response

def short(v, n=160):
    return json.dumps(v, default=str)[:n]

print('== MoviOdds tennis board (main lines)')
try:
    data = download_response(URL, {'sport': 'tennis', 'site': 'com', 'links': '1'}, allow_main=True)
    ms = [m for m in data.get('matches') or [] if isinstance(m, dict)]
    print('top keys', sorted(data)[:20], 'markets=', data.get('markets'), 'matches', len(ms))
    if ms:
        print('match keys', sorted(ms[0]))
        print('competitions', collections.Counter(str(m.get('competition') or m.get('league') or m.get('tournament')) for m in ms).most_common(25))
        print('in_play', collections.Counter(m.get('in_play') for m in ms))
        groups = collections.Counter(); sides = collections.Counter(); qkeys = set()
        for m in ms:
            for q in m.get('quotes') or []:
                groups[(str(q.get('group_id')), str(q.get('group') or q.get('market') or q.get('name')))] += 1
                qkeys |= set(q)
        print('quote keys', sorted(qkeys)); print('groups', groups.most_common(20))
        ex = next((m for m in ms if m.get('quotes')), ms[0])
        print('example match', short({k: v for k, v in ex.items() if k != 'quotes'}, 400))
        print('example quotes', short((ex.get('quotes') or [])[:6], 900))
except Exception as exc:
    print('MoviOdds failed', type(exc).__name__)

print('== odds-api.io tennis')
key = os.environ.get('ODDS_API_KEY', '')
base = 'https://api.odds-api.io/v3'
def get(path, params):
    r = requests.get(f'{base}/{path}', params={'apiKey': key, **params}, timeout=30)
    print(path, 'HTTP', r.status_code); r.raise_for_status(); return r.json()
try:
    now = datetime.now(timezone.utc)
    ev = get('events', {'sport': 'tennis', 'status': 'pending', 'from': now.strftime('%Y-%m-%dT%H:%M:%SZ'),
                        'to': (now + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M:%SZ')})
    print('events', len(ev), 'keys', sorted(ev[0]) if ev else None)
    print('leagues', collections.Counter(str((e.get('league') or {}).get('name') if isinstance(e.get('league'), dict) else e.get('league')) for e in ev).most_common(25))
    ids = [str(e['id']) for e in ev if 'challenger' in json.dumps(e).lower()][:5] + [str(e['id']) for e in ev if 'challenger' not in json.dumps(e).lower()][:5]
    if ids:
        multi = get('odds/multi', {'eventIds': ','.join(ids), 'bookmakers': 'Paddy Power,Ladbrokes'})
        for e in multi[:10]:
            books = e.get('bookmakers') or {}
            print('event', short({k: e.get(k) for k in ('home', 'away', 'date', 'league')}, 200))
            for b, mk in books.items():
                names = [m.get('name') for m in mk] if isinstance(mk, list) else list(mk)[:20]
                print('   ', b, names[:20])
            for b, mk in books.items():
                if isinstance(mk, list) and mk:
                    print('    sample', b, short(mk[0], 500)); break
except Exception as exc:
    print('odds-api failed', type(exc).__name__)
