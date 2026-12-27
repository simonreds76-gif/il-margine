"""Who takes each club's direct free kicks in the league this season, for the club penalty pages.

python club_free_kicks.py <archive copy> <public file>

Every finished league match is read once and its direct free-kick shots are kept in the private archive by player ID.
The public file holds counts only. A club shows when its matches are read (one may be missing) and its squad is known;
players who are not in the squad today are left out. Penalty orders are never read or changed here.
"""
import collections
import datetime as dt
import json
import os
import sys
from pathlib import Path

SEASON, START, END = '2026/27', '2026-08-01', '2027-07-01'
LEAGUES = (1, 3, 4, 5, 6)
READS, SPARE = 900, 1000          # most reads in one run, and reads always left for the live jobs
SETTLED = dt.timedelta(hours=12)  # shot lists are corrected in the hours after a match
SHOWN, MISSING_OK, KEEP, SILENT = 5, 1, .9, 6


def when(match):
    return dt.datetime.fromisoformat(match['event_date'].replace('Z', '+00:00'))


def kicks(doc, event):
    """[player, side, goal] of each direct free-kick shot, or None when the match cannot be trusted yet."""
    shots = (doc or {}).get('shotmap')
    if not shots or doc.get('event_id') != event:
        return None
    rows = [s for s in shots if s.get('sit') == 'free-kick']
    if any(type(s.get('player_id')) is not int or type(s.get('home')) is not bool for s in rows):
        return None
    return [[s['player_id'], 'home' if s['home'] else 'away', int(s.get('type') == 'goal')] for s in rows]


def read(feed, listed, saved, now, stop):
    """Read what is still missing, newest first. Returns how many matches were added.
    A match that gives no answer waits for the next run; six in a row end this one."""
    new = silent = 0
    try:
        for m in sorted(listed, key=lambda m: (m['event_date'], m['id']), reverse=True):
            if str(m['id']) in saved or now - when(m) < SETTLED:
                continue
            try:
                doc = feed.get(f"/api/v2/events/{m['id']}/stats/")
            except OSError as e:
                if getattr(e, 'code', None) in (401, 403):
                    raise
                silent += 1
                if silent == SILENT:
                    print(f'Stopped: {SILENT} matches in a row gave no answer')
                    break
                continue
            silent, found = 0, kicks(doc, m['id'])
            if found is not None:
                saved[str(m['id'])] = {**{k: m[k] for k in ('id', 'league_id', 'event_date', 'home_team_id', 'away_team_id')}, 'kicks': found}
                new += 1
    except stop as e:
        print('Stopped:', e)
    return new


def board(saved, listed, clubs, ids, people, squads):
    """The public counts. `clubs` is page to our club ID, `ids` our club ID to the feed's, `squads` who is there today."""
    unknown = [c for c in clubs.values() if c not in ids]
    if unknown:
        raise ValueError(f'No link for clubs {unknown}')
    out = {}
    for page, club in clubs.items():
        team = ids[club]
        mine = lambda games: [m for m in games.values() if team in (m['home_team_id'], m['away_team_id'])]
        games, squad = sorted(mine(saved), key=lambda m: m['event_date']), squads.get(team)
        if not games or not squad or sum(str(m['id']) not in saved for m in mine(listed)) > MISSING_OK:
            continue
        shots, goals, last = collections.Counter(), collections.Counter(), {}
        for m in games:
            side = 'home' if m['home_team_id'] == team else 'away'
            for player, where, goal in m['kicks']:
                if where == side:
                    shots[player] += 1
                    goals[player] += goal
                    last[player] = m['event_date'][:10]
        here = sorted((p for p in shots if p in squad and p in people), key=lambda p: (shots[p], last[p], goals[p], -p), reverse=True)
        out[page] = dict(matches=len(games), through=games[-1]['event_date'][:10], shots=sum(shots.values()), takers=[
            dict(id=people[p][0], name=people[p][1], shots=shots[p], goals=goals[p], last=last[p]) for p in here[:SHOWN]])
    return dict(season=SEASON, clubs=out)


def squad_of(listed, spells, club):
    """Today's squad by player ID. An empty squad list falls back on the player map's open spells at the club."""
    return {p['id'] for p in listed or []} or {
        v['ids']['feed'] for v in spells if any(s['club'] == club and s['to'] is None for s in v.get('clubs') or [])}


def publish(path, doc):
    """Write the public file when it changed. A board that lost many clubs is a fault, never news."""
    path = Path(path)
    old = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    if old and old.get('season') == doc['season'] and len(doc['clubs']) < KEEP * len(old['clubs']):
        raise ValueError(f"Only {len(doc['clubs'])} clubs, the last file has {len(old['clubs'])}")
    if doc == old:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return True


def main(archive, public):
    archive = Path(archive)
    sys.path.insert(0, str(archive / 'models/history'))
    import collect
    collect.END = END
    load = lambda p: json.loads((archive / p).read_text(encoding='utf-8'))
    store = archive / 'history/2026-2027/free-kicks.json'
    state = json.loads(store.read_text()) if store.exists() else dict(listed={}, saved={})
    now = dt.datetime.now(dt.timezone.utc)
    # The whole list on the first run and on Mondays, the last ten days otherwise.
    start = START if now.weekday() == 0 or not state['listed'] else max(START, f'{now - dt.timedelta(days=10):%Y-%m-%d}')
    feed = collect.Feed(collect.origin(), os.environ['FOOTBALL_CONTEXT_KEY'], int(os.environ.get('READS') or READS), SPARE)
    try:
        for league in LEAGUES:
            for m in collect.fixtures(feed, league, start):
                state['listed'][str(m['id'])] = {k: m[k] for k in ('id', 'league_id', 'event_date', 'home_team_id', 'away_team_id')}
    except collect.Stop as e:
        print('Stopped:', e)
    try:
        new = read(feed, state['listed'].values(), state['saved'], now, collect.Stop)
    finally:  # whatever goes wrong, a match that was read is never read again
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(state, sort_keys=True, separators=(',', ':')))
    settled = {k: m for k, m in state['listed'].items() if now - when(m) >= SETTLED}
    print(f"{new} new matches, {feed.used} reads, {len(state['saved'])} of {len(settled)} matches saved")

    clubs = json.loads((Path(__file__).resolve().parents[1] / 'config/free-kick-clubs.json').read_text())
    ids = {k: v['ids']['feed'] for k, v in load('identity/clubs.json').items() if 'feed' in v.get('ids', {})}
    known = {k: v for k, v in load('identity/players.json').items()
             if 'feed' in v.get('ids', {}) and v.get('name') and not v.get('merged_into')}
    people = {v['ids']['feed']: (k, v['name']) for k, v in known.items()}
    squads = {}
    for club in clubs.values():
        f = archive / f"registry/squads/{ids.get(club)}.json"
        squads[ids.get(club)] = squad_of(json.loads(f.read_text(encoding='utf-8')) if f.exists() else [], known.values(), club)
    doc = board(state['saved'], settled, clubs, ids, people, squads)
    print(f"{len(doc['clubs'])} of {len(clubs)} clubs, file {'changed' if publish(public, doc) else 'unchanged'}")
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
