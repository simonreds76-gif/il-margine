"""One-off: run the new tennis read on three matches and print counts only, never a price."""
import json, sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import importlib.util
import moviodds_prices as m
spec = importlib.util.spec_from_file_location('scrape', Path(__file__).with_name('tennis-props-scrape-bet365.py'))
scrape = importlib.util.module_from_spec(spec); spec.loader.exec_module(scrape)
original, kept = m.download_response, {}
def read(url, params, get=None, *, allow_main=False):
    data = original(url, params, get, allow_main=allow_main)
    if url == m.URL:
        atp = sorted((x for x in data['matches'] if x.get('sport') == 'tennis' and m.main_tour_singles(x, 'ATP') and not x.get('in_play')), key=lambda x: x['kickoff_utc'])
        print('market_count by start:', [(x['kickoff_utc'][5:16], x.get('market_count')) for x in atp])
        ahead = [x for x in atp if m.utc(x['kickoff_utc']) > datetime.now(timezone.utc)]
        data['matches'] = [ahead[0], ahead[len(ahead)//2], ahead[-1]]
    else:
        q = [x for x in data.get('quotes') or [] if str(x.get('group_id')) in m.GROUPS['tennis']]
        print('fixture read: groups', dict(Counter(str(x['group_name']) for x in q)), '| keys', sorted(q[0]) if q else None, '| server_time' in data)
    return data
m.download_response = read
events, receipt = m.capture('tennis', force=True)
print(json.dumps(receipt))
for e in events:
    rows = [r for k in e['bookmakers']['Bet365'] for r in scrape.extract_rows(e, 'Bet365', k)]
    print('rows', dict(Counter((r['tour'], r['market'], r['raw_market_name'], r['player'] == '').__str__() for r in rows)), '| starts', e['date'], '| id', str(e['id'])[:7])
