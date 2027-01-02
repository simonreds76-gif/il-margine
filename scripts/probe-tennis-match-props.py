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
atp = [m for m in main if m['league'].startswith('ATP ')]
main_ids = {str(q.get('match_id')) for q in board.get('quotes') or [] if 'andicap' in str(q.get('group_name'))}
print('ATP', len(atp), '| start hours', [round((utc(m['kickoff_utc']) - now).total_seconds() / 3600) for m in atp], '| keys', sorted(atp[0]) if atp else None)
with_line = [m for m in atp if str(m['id']) in main_ids]
print('ATP with a handicap line', len(with_line))
for m in ([with_line[0], with_line[-1]] if len(with_line) > 1 else atp[-2:]):
    print('match read: starts in', round((utc(m['kickoff_utc']) - now).total_seconds() / 3600, 1), 'hours')
    try:
        live = download_response(QUOTES_URL, {'fi': str(m['id']), 'site': 'com'})
    except AccessFailure as error:
        print(f'refused: {error.reason} {error.status}'); continue
    names = Counter((str(q.get('group_id')), str(q.get('group_name'))) for q in live.get('quotes') or [] if isinstance(q, dict))
    print('groups:', '; '.join(f'{g} {n} x{c}' for (g, n), c in sorted(names.items())))
    sample = next((q for q in live.get('quotes') or [] if 'ouble' in str(q.get('group_name')) or 'Ace' in str(q.get('group_name'))), None)
    if sample:
        print('keys', sorted(sample), '| shape', {k: v for k, v in sample.items() if k in ('group_name', 'market', 'market_name', 'side', 'selection', 'name', 'handicap', 'line')})
