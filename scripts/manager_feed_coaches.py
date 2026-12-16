"""Coach of each team per match, from the private football feed's stored match data.

Replaces the retired coach source for the weekly Manager Atlas step. Every stored
fixture record (match-evidence-v1/fixtures/<id>/current.json in the private archive)
names each side's coach by the feed's coach number. A coach number is linked to a
Manager Atlas identity only when evidence agrees, never by a name guess:

1. reviewed: scripts/config/manager-feed-coaches.json (coach number -> manager id,
   with the evidence and review date), or
2. overlap: the same match is already in Manager Atlas, so its published manager on
   that side is the coach the feed names, or
3. club continuity: after its last Manager Atlas match the club shows one coach
   number only, and the manager on its last Manager Atlas match is the same, and the
   only, manager the Matchday board shows for it now.

A coach number with two different managers, or a manager with two coach numbers,
is linked to nobody. Matches it touches stay pending for identity review.
"""
from collections import defaultdict
import json
from pathlib import Path

LEAGUES = {1: 'premier-league', 3: 'la-liga', 4: 'serie-a', 5: 'bundesliga', 6: 'ligue-1'}
REQUIRED = ('id', 'league_id', 'event_date', 'home_team_id', 'away_team_id', 'status',
            'home_score', 'away_score', 'home_coach_id', 'away_coach_id')


class Hold(Exception):
    def __init__(self, code, reason, **extra):
        super().__init__(reason)
        self.code, self.extra = code, extra


def load_fixtures(directory):
    """Current fixture records only; history revisions are ignored."""
    rows = []
    for path in sorted(Path(directory).glob('*/current.json')):
        record = json.loads(path.read_text(encoding='utf-8'))['fixture']
        if not all(key in record for key in REQUIRED):
            raise ValueError('Stored feed fixture is missing fields: ' + path.parent.name)
        rows.append(record)
    if not rows:
        raise ValueError('No stored feed fixtures found')
    return rows


class CoachEvidence:
    def __init__(self, fixtures, clubs, manager_rows, board, reviewed):
        self.matches = []
        for f in fixtures:
            home, away = clubs.get(str(f['home_team_id'])), clubs.get(str(f['away_team_id']))
            if (f['status'] != 'finished' or f.get('replaced_by') or f['league_id'] not in LEAGUES
                    or not home or not away or not f['home_coach_id'] or not f['away_coach_id']):
                continue
            self.matches.append({'id': f['id'], 'date': f['event_date'][:10], 'league': LEAGUES[f['league_id']],
                                 'home': home['club'], 'away': away['club'], 'hg': f['home_score'], 'ag': f['away_score'],
                                 'homeCoach': f['home_coach_id'], 'awayCoach': f['away_coach_id']})
        links, basis = defaultdict(set), defaultdict(set)

        def link(coach, manager, why):
            links[coach].add(manager); basis[coach].add(why)

        for coach, row in reviewed.items():
            if not row.get('managerId') or not row.get('evidence') or not row.get('reviewedAt'):
                raise ValueError('Reviewed feed coach link needs managerId, evidence and reviewedAt')
            link(int(coach), row['managerId'], 'reviewed')
        published = {(r['date'], r['home'], r['away']): r for r in manager_rows}
        for m in self.matches:
            row = published.get((m['date'], m['home'], m['away']))
            if row:
                link(m['homeCoach'], row['homeManager'], 'overlap')
                link(m['awayCoach'], row['awayManager'], 'overlap')
        last = {}
        for r in sorted(manager_rows, key=lambda r: (r['date'], r['id'])):
            last[r['home']] = (r['date'], r['homeManager'])
            last[r['away']] = (r['date'], r['awayManager'])
        now = defaultdict(set)
        for fixture in board.get('fixtures', []):
            for side in ('home', 'away'):
                manager = fixture[side].get('manager') or {}
                if manager.get('id'):
                    now[fixture[side]['name']].add(manager['id'])
        seen = defaultdict(set)
        for m in self.matches:
            for side in ('home', 'away'):
                if m[side] in last and m['date'] > last[m[side]][0]:
                    seen[m[side]].add(m[side + 'Coach'])
        for club, coaches in seen.items():
            if len(coaches) == 1 and now.get(club) == {last[club][1]}:
                link(next(iter(coaches)), last[club][1], 'club-continuity')
        owners = defaultdict(set)
        for coach, managers in links.items():
            for manager in managers:
                owners[manager].add(coach)
        self.crosswalk, self.conflicts, self.basis = {}, {}, {}
        for coach, managers in links.items():
            manager = next(iter(managers))
            if len(managers) == 1 and len(owners[manager]) == 1:
                self.crosswalk[coach] = manager
                self.basis[coach] = '+'.join(sorted(basis[coach]))
            else:
                self.conflicts[coach] = sorted(managers)

    def match(self, date, league, home, away, hg, ag):
        found = [m for m in self.matches if (m['date'], m['league'], m['home'], m['away']) == (date, league, home, away)]
        if len(found) != 1:
            raise Hold('fixture_not_unique', 'No unique stored feed match')
        if (found[0]['hg'], found[0]['ag']) != (hg, ag):
            raise Hold('fixture_conflict', 'Stored feed score differs from the club archive',
                       providerMatchId='feed:' + str(found[0]['id']))
        return found[0]

    def managers(self, date, league, home, away, hg, ag):
        m = self.match(date, league, home, away, hg, ag)
        ids, unknown = [], []
        for side in ('home', 'away'):
            coach = m[side + 'Coach']
            if coach in self.crosswalk:
                ids.append(self.crosswalk[coach])
            else:
                unknown.append(f"{m[side]} coach {coach}" + (' (conflicting evidence)' if coach in self.conflicts else ''))
        if unknown:
            raise Hold('identity_review', 'Manager needs identity review: ' + ', '.join(unknown),
                       providerMatchId='feed:' + str(m['id']),
                       coaches=[{'id': 'feed:' + str(m['homeCoach'])}, {'id': 'feed:' + str(m['awayCoach'])}])
        return ids, m
