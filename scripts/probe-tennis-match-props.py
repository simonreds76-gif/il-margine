"""One-off: does the per-match read still carry Bet365's tennis aces and double faults? Two reads at most. Prints counts only."""
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from moviodds_auth import AccessFailure
from moviodds_prices import GROUPS, QUOTES_URL, URL, download_response, utc

now = datetime.now(timezone.utc)
board = download_response(URL, {'sport': 'tennis', 'site': 'com'}, allow_main=True)
main = [m for m in board.get('matches') or [] if isinstance(m, dict) and m.get('sport') == 'tennis' and m.get('in_play') is False
        and str(m.get('league') or '').startswith(('ATP ', 'WTA ')) and 'Qualif' not in str(m.get('league')) and '/' not in str(m.get('home'))
        and (utc(m.get('kickoff_utc')) or now) > now]
main.sort(key=lambda m: m['kickoff_utc'])
print('board markets:', board.get('markets'), '| matches', len(board.get('matches') or []), '| tour singles ahead', len(main))
print('leagues:', dict(Counter(m['league'] for m in main)))
if main:
    m = main[0]
    print('match read: starts in', round((utc(m['kickoff_utc']) - now).total_seconds() / 3600, 1), 'hours,', m['league'])
    try:
        live = download_response(QUOTES_URL, {'fi': str(m['id']), 'site': 'com'})
    except AccessFailure as error:
        sys.exit(f'refused: {error.reason} {error.status}')
    counts = Counter(str(q.get('group_id')) for q in live.get('quotes') or [] if isinstance(q, dict))
    print('markets word:', live.get('markets'), '| quotes', sum(counts.values()), '| groups', len(counts))
    for group, names in GROUPS['tennis'].items():
        print(names[0], '| quotes', counts.get(group, 0), '| status', (live.get('group_status') or {}).get(group))
