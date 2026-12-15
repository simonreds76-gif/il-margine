"""Match reports and shared shot evidence for the scheduled penalty review."""
from collections import Counter
from datetime import timedelta
from hashlib import sha256

import requests
from functools import lru_cache

from football_feed_consumers import team
from penalty_weekly import LEAGUES, UK, align_takers, aliases, clock, day_board, match_incidents, normalized, participants, read_feed, require, review_outcomes, verified_incidents
from soccer_data_feed import Feed, Pending, dt


def matches_team(name, club):
    return team(name) in {team(n) for n in aliases(club)}


def internal_number(kind, value):
    # Numeric IDs are required by the existing row formatter.
    return str(int.from_bytes(sha256(f'{kind}/{value}'.encode()).digest()[:8], 'big') + 10**10)


def same_fixture(league, event, fixture):
    match = fixture['match']
    sides = participants(event['competitions'][0])
    return (fixture['league'] == league and dt(match['status']['utcTime']) == dt(event['date'])
            and all(matches_team(match[s]['name'], sides[s]['team']) for s in sides))


def checked_summary(league, event, read):
    report = read(league, 'summary', {'event': event['id']})
    counts = match_incidents(league, event, lambda *_: report)
    sides = participants(event['competitions'][0])
    for side in sides:
        stats, = [s for s in report['boxscore']['teams'] if s['team']['id'] == sides[side]['team']['id']]
        stat, = [x for x in stats['statistics'] if x['name']=='penaltyKickShots']
        require(int(stat['displayValue']) == sum(n for k,n in counts.items() if k[0] == side),
                'Penalty attempt count differs from match timeline')
    return report, sides, counts


def squad_and_changes(report, sides):
    lineups = {'lineupType': 'standard'}
    moves = []
    flags = {}
    for side, participant in sides.items():
        squad, = [r for r in report['rosters'] if r['homeAway'] == side and r['team']['id'] == participant['team']['id']]
        starters, bench = [], []
        for row in squad['roster']:
            player = row['athlete']
            require(bool(player['id'] and player['displayName']) and type(row['starter']) is bool, 'Incomplete matchday squad')
            members = starters if row['starter'] else bench
            members.append({'id': player['id'], 'name': player['displayName']})
            for flag in ('subbedIn', 'subbedOut'):
                require(type(row.get(flag)) is bool, 'Missing substitution status')
                if row[flag]:
                    flags[side, player['id'], flag] = 1
        require(len(starters) == 11 and bench and len({p['id'] for p in starters+bench}) == len(starters+bench),
                'Incomplete matchday squad')
        lineups[side+'Team'] = {'id': participant['team']['id'], 'starters': starters, 'subs': bench}
    seen = Counter()
    for event in report['keyEvents']:
        kind = event['type']['text'].lower()
        if kind != 'substitution' and 'red card' not in kind and 'second yellow' not in kind and 'yellow/red' not in kind:
            continue
        side, = [s for s in sides if sides[s]['team']['id'] == event['team']['id']]
        minute, added = clock(event['clock']['displayValue'])
        # The recorded half-time change applies after first-half stoppage time.
        if event['period']['number'] == 2 and (minute, added) == (45, 0):
            minute, added = 46, 0
        change = {'isHome': side == 'home', 'time': minute, 'overloadTime': added}
        players = [p['athlete'] for p in event['participants']]
        if kind == 'substitution':
            incoming, outgoing = players
            direct = (side, incoming['id'], 'subbedIn') in flags and (side, outgoing['id'], 'subbedOut') in flags
            reverse = (side, outgoing['id'], 'subbedIn') in flags and (side, incoming['id'], 'subbedOut') in flags
            require(incoming['id'] != outgoing['id'] and direct, 'Unverified substitution order')
            description = normalized(event['text'])
            backward = normalized(outgoing['displayName'] + ' replaces ' + incoming['displayName'])
            require(backward not in description, 'Unverified substitution order')
            if reverse:
                require(normalized(incoming['displayName'] + ' replaces ' + outgoing['displayName']) in description,
                        'Unverified substitution order')
            seen[side, incoming['id'], 'subbedIn'] += 1
            seen[side, outgoing['id'], 'subbedOut'] += 1
            change.update(type='Substitution', swap=[{'id': p['id']} for p in players])
        else:
            player, = players
            change.update(type='Card', card='red', playerId=player['id'])
        moves.append(change)
    require(seen == flags, 'Incomplete substitution timeline')
    return lineups, moves


class MatchReports:
    def __init__(self, config, read=read_feed, feed_factory=None, *, saved=None, private=None):
        self.config = config
        self.read = read
        self.shared = lru_cache(maxsize=1)(feed_factory or (lambda: Feed(cache_only=True)))
        self.saved = saved
        self.private = private or self.archive_incidents
        self.board = lru_cache(maxsize=30)(lambda league, date: day_board(league, date, self.read))

    def calendar(self, date, fixtures):
        leagues, errors = [], []
        for league in LEAGUES:
            matches = []
            try:
                board = self.board(league, date)
            except (ValueError, KeyError, TypeError, requests.RequestException) as exc:
                errors.append(f'{league} calendar: {type(exc).__name__}')
                continue
            for _, _, _, event in board:
                sides = participants(event['competitions'][0])
                report_key = internal_number('match', event['id'])
                known = [(mid, f) for mid, f in fixtures.items() if not f.get('duplicate_of')
                         and (f.get('report_key') == report_key or same_fixture(league, event, f))]
                duplicates = []
                if len(known) == 2 and report_key in dict(known):
                    canonical = dict(known)[report_key]
                    old_id, old = next((mid, f) for mid, f in known if mid != report_key)
                    # Keep both original ledger records. Link only two previously
                    # checked no-penalty records with the same final score and kickoff.
                    if (event['status']['type'].get('completed') is True and canonical.get('state') in ('verified','reverify')
                            and canonical.get('report_key') == report_key and canonical.get('verified_at')
                            and old.get('verified_at') and canonical.get('penalty_count') == old.get('penalty_count') == 0
                            and not old.get('observed_penalties') and not canonical.get('observed_penalties')
                            and old.get('report_key') in (None, report_key)
                            and all(same_fixture(league, event, f) for _, f in known)
                            and all(str(old['match'][side].get('score')) == str(sides[side].get('score')) for side in sides)):
                        duplicates = [old_id]
                        known = [(report_key, canonical)]
                require(len(known) <= 1, 'Ambiguous saved match identity')
                mid, prior = known[0] if known else (report_key, {})
                require((mid not in fixtures or prior) and prior.get('league', league) == league,
                        'Conflicting match identity')
                require(not prior or all(matches_team(prior['match'][s]['name'], sides[s]['team']) for s in sides),
                        'Changed match participants')
                status = event['status']['type']
                listed = event['competitions'][0]['status']['type']
                require(all(status.get(k) == listed.get(k) for k in ('state', 'completed', 'name')), 'Conflicting match status')
                m = {'id': mid, 'report_key': report_key, 'status': {
                    'utcTime': event['date'], 'started': status['state'] in ('in', 'post'),
                    'finished': status['completed'] is True and status['state']=='post',
                    'cancelled': status.get('name') in ('STATUS_POSTPONED', 'STATUS_CANCELED')}}
                for s in sides:
                    m[s] = prior['match'][s] if prior else {'id': int(sides[s]['team']['id']), 'name': sides[s]['team']['displayName']}
                if duplicates:
                    m['verified_duplicate_ids'] = duplicates
                matches.append(m)
            leagues.append({'id': self.config[league]['league_id'], 'matches': matches})
        return {'leagues': leagues, 'errors': errors}

    def evidence(self, fixture, previous=()):
        try:
            return self._completed_report(fixture, previous)
        except Pending as exc:
            raise ValueError(str(exc)) from exc

    def archive_incidents(self, league, event, *, precise=False):
        """Use the existing archived final match and its independent shot and timeline proof."""
        from hosted_match_consumers import BAD, session

        try:
            reader = session(self.shared())
            if reader is None:
                return None
            sides = participants(event['competitions'][0])
            clubs = {side: info['team'].get('displayName') or info['team']['name'] for side, info in sides.items()}
            doc = reader.find(league, dt(event['date']), clubs['home'], clubs['away'])
            if any(doc['fixture'][side + '_score'] != int(sides[side]['score']) for side in sides):
                return None
            ids = {side + '_team': {'id': sides[side]['team']['id']} for side in sides}
            penalties = reader.penalties(doc, ids)
            labels = {info['team']['id']: side for side, info in sides.items()}
            incidents = Counter((labels[p['team_id']], normalized(p['player_name']), *clock(p['label']),
                                 p['outcome']) for p in penalties)
            return incidents if precise else review_outcomes(incidents)
        except BAD:
            return None

    def _completed_report(self, fixture, previous):
        league = fixture['league']
        match = fixture['match']
        day = dt(match['status']['utcTime']).astimezone(UK).strftime('%Y%m%d')
        events = [e for *_, e in self.board(league, day) if same_fixture(league, e, fixture)]
        require(len(events) == 1, 'Fixture missing or ambiguous on its scheduled date')
        event, = events
        key = internal_number('match', event['id'])
        require(fixture.get('report_key', key) == key, 'Conflicting report identity')
        if event['status']['type'].get('name') in ('STATUS_POSTPONED','STATUS_CANCELED'):
            raise ValueError('match_postponed_or_cancelled')
        require(event['status']['type'].get('completed') is True, 'match_not_confirmed_complete')
        report, sides, counts = checked_summary(league, event, self.read)
        fixture['observed_penalties'] = [list(key) for key in sorted(counts.elements())]
        evidence, source = verified_incidents(league, event, self.saved, self.private)
        evidence = align_takers(evidence, counts)   # "Javi Puado" in PitchAPI is the report's "Javier Puado"
        require(evidence == counts, 'Penalty reports disagree for ' + event.get('name', event['id']))
        fixture['penalty_source'] = source
        if previous:
            saved = Counter()
            for row in previous:
                require(len(row['event_evidence']) == int(row['penalties_attempted']), 'Incomplete saved incident')
                for item in row['event_evidence']:
                    side, = [s for s in sides if matches_team(item['team'], sides[s]['team'])]
                    require(item['finished'] is True and item['penalty_kind']=='in_match'
                            and item['event_date']==fixture['date'] and normalized(item['taker'])==normalized(row['actual_taker']),
                            'Invalid saved penalty identity')
                    saved[side, normalized(item['taker']), int(item['minute']),
                          int((item.get('on_pitch_proof') or {}).get('added_time') or 0),item['event_result']] += 1
            require(saved == counts, 'Previously saved penalty evidence differs from the completed match')
            return None, None
        if not counts:
            return [], None
        shots = []
        for side, player, minute, added, result in sorted(evidence.elements()):
            # The cross-check supplies a stable report identity and pitch context.
            candidates = [e for e in report['keyEvents'] if e['type']['text'].lower().startswith('penalty - ')
                          and e.get('shootout') is not True and e['team']['id'] == sides[side]['team']['id']
                          and clock(e['clock']['displayValue']) == (minute, added)
                          and e['scoringPlay'] is (result == 'scored')
                          and [normalized(p['athlete']['displayName']) for p in e['participants']] == [player]]
            require(len(candidates) == 1, 'Ambiguous penalty identity')
            incident, = candidates
            athlete, = [p['athlete'] for p in incident['participants']]
            shots.append({'id': internal_number('attempt', incident['id']), 'min': minute, 'minAdded': added,
                          'fullName': athlete['displayName'], 'teamId': int(sides[side]['team']['id']),
                          'playerId': athlete['id'], 'situation': 'Penalty',
                          'eventType': 'Goal' if result == 'scored' else 'Miss'})
        lineup, moves = squad_and_changes(report, sides)
        general = {'matchId': int(match['id']), 'matchTimeUTCDate': event['date'], 'finished': True}
        for side in sides:
            general[side+'Team'] = {'id': int(sides[side]['team']['id']), 'name': match[side]['name']}
        props = {'general': general, 'header': {'status': {'finished': True}},
                 'content': {'shotmap': {'shots': shots}, 'lineup': lineup,
                             'matchFacts': {'events': {'ongoing': False, 'events': moves}}}}
        return shots, {'props': {'pageProps': props}}
