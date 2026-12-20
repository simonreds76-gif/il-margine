"""Run the weekly review, or independently reconcile saved incidents without publishing.

Completed penalty incidents come from saved PitchAPI matches first and the
verified private match archive second. ESPN supplies the calendar and can
cross-check disagreements. It cannot supply the only penalty evidence.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import unicodedata
from zoneinfo import ZoneInfo

import requests

try:
    import pitchapi_store as STORE      # kept next to this file; without it every fixture uses the old report
except ImportError:
    STORE = None

LEAGUES = {'serie-a':'ita.1', 'epl':'eng.1', 'la-liga':'esp.1', 'bundesliga':'ger.1', 'ligue-1':'fra.1'}
UK = ZoneInfo('Europe/London')
LIVE_PHASES = {'STATUS_FIRST_HALF', 'STATUS_HALFTIME', 'STATUS_SECOND_HALF', 'STATUS_IN_PROGRESS'}
KICKOFF_GRACE = timedelta(minutes=60)
CLUB_WORDS = {'fc','cf','afc','ac','as','ss','sc','us','rc','rcd','cd','ud','sv','vfl','vfb','tsg','fsv','ogc','aj','de','club','calcio'}
PITCH_OUTCOMES = {'Goal': 'scored', 'Miss': 'missed', 'AttemptSaved': 'saved', 'Post': 'woodwork',
                  'BlockedShot': 'missed', 'MissedShots': 'missed', 'SavedShot': 'saved'}

def require(condition, message):
    if not condition:
        raise ValueError(message)

def normalized(name):
    require(isinstance(name, str) and name.strip(), 'Missing name')
    plain = ''.join(c for c in unicodedata.normalize('NFKD', name.casefold()) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'\w+', plain))

def read_feed(league, path, params):
    url = 'https://site.api.espn.com/apis/site/v2/sports/soccer/'+LEAGUES[league]+'/'+path
    response = requests.get(url, params=params, timeout=(5, 15), allow_redirects=False)
    response.raise_for_status()
    require(response.status_code == 200, 'Unexpected match report response')
    return response.json()

def participants(comp):
    teams = {t['homeAway']:t for t in comp['competitors']}
    require(len(comp['competitors'])==2 and set(teams)=={'home','away'}
            and len({t['team']['id'] for t in teams.values()})==2, 'Invalid fixture sides')
    return teams

def day_board(league, date, read):
    board = read(league, 'scoreboard', {'dates':date})
    require([l['slug'] for l in board['leagues']]==[LEAGUES[league]] and isinstance(board['events'],list),
            'Wrong or incomplete competition calendar for '+league+' '+date)
    fixtures = []
    for event in board['events']:
        comp, = event['competitions']
        kickoff = datetime.fromisoformat(event['date'].replace('Z','+00:00'))
        require(kickoff.tzinfo and kickoff.astimezone(UK).strftime('%Y%m%d')==date and comp['id']==event['id'],
                'Fixture identity/date mismatch for '+league+' '+date)
        participants(comp)
        fixtures.append((league, date, kickoff, event))
    return fixtures

def aliases(team):
    names={normalized(team[k]) for k in ('displayName','shortDisplayName','name') if team.get(k)}
    for team_id,label,other in [('104','as roma','roma'),('90','deportivo','deportivo a coruna')]:
        if team['id']==team_id and label in names: names.add(other)
    # The calendar says "Hamburg SV"; PitchAPI and the private feed say "Hamburger SV".
    if 'hamburg sv' in names: names.add('hamburger sv')
    # The calendar says "FC Cologne"; PitchAPI says "1. FC Köln".
    if 'fc cologne' in names or 'cologne' in names: names.add('koln')
    return names

def clock(value):
    match = re.fullmatch(r"(\d+)'?(?:\+(\d+)'?)?", value)
    require(match is not None, 'Missing incident minute')
    return int(match[1]), int(match[2] or 0)

def match_incidents(league, event, read):
    details = read(league, 'summary', {'event':event['id']})
    head = details['header']
    comp, = head['competitions']
    listed, = event['competitions']
    sides = participants(comp)
    original = participants(listed)
    require(head['id']==comp['id']==event['id'] and head['league']['slug']==LEAGUES[league]
            and comp['date']==event['date'] and comp['status']['type']['completed'] is True
            and all(sides[k]['team']['id']==original[k]['team']['id'] and sides[k]['score']==original[k]['score'] for k in sides),
            'Result identity or score mismatch')
    events = details['keyEvents']
    require(isinstance(events,list) and any(e['type']['text']=='Kickoff' for e in events)
            and any(e['type']['text']=='End Regular Time' for e in events), 'Incomplete match timeline')
    seen=set()
    incidents=Counter()
    goals=0
    for e in events:
        if e.get('shootout') is True: continue
        require(e['id'] not in seen, 'Repeated match event')
        seen.add(e['id'])
        goals += int(e.get('scoringPlay') is True)
        kind=e['type']['text'].lower()
        if kind in ('penalty - scored','penalty - missed','penalty - saved','penalty - hit woodwork'):
            who, = e['participants']
            side, = [s for s,t in sides.items() if t['team']['id']==e['team']['id']]
            require(e['scoringPlay'] is (kind=='penalty - scored'), 'Ambiguous penalty result')
            incidents[(side,normalized(who['athlete']['displayName']),*clock(e['clock']['displayValue']),
                       'scored' if e['scoringPlay'] else 'missed')]+=1
        elif 'penalt' in kind:
            raise ValueError('Unresolved penalty event type: '+kind)
    require(goals==sum(int(t['score']) for t in sides.values()), 'Incomplete scoring timeline')
    return incidents

def saved_matches(folder):
    """{league: [saved match]} from the PitchAPI season files (month files, or an old single file)."""
    if STORE is None:
        return {}
    return {league: list((STORE.read(Path(folder) / (league + '.json.gz')) or {}).get('matches', {}).values()) for league in LEAGUES}

def words(name):
    return set(normalized(name).split()) - CLUB_WORDS

def saved_match(league, event, saved):
    """The one saved PitchAPI match for a completed fixture: same kick-off, clubs and final score. None otherwise."""
    try:
        teams = participants(event['competitions'][0])
        kickoff = datetime.fromisoformat(event['date'].replace('Z', '+00:00'))
        found = []
        for match in (saved or {}).get(league) or []:
            if (match.get('status') == 'finished' and match.get('time_utc')
                    and datetime.fromisoformat(str(match['time_utc']).replace('Z', '+00:00')) == kickoff
                    and all(str(match[s].get('score')) == str(teams[s].get('score'))
                            and words(match[s]['name']) & {w for alias in aliases(teams[s]['team']) for w in alias.split()}
                            for s in ('home', 'away'))):
                found.append(match)
        return found[0] if len(found) == 1 else None
    except (KeyError, TypeError, ValueError):
        return None


def saved_incidents(league, event, saved, *, precise=False):
    """The penalties of a completed fixture from its saved PitchAPI match, as {(side, taker, minute, result): n}.
    None when the match is not saved or cannot be trusted as the same, complete match."""
    try:
        match = saved_match(league, event, saved)
        if match is None:
            return None
        shots = match.get('shots') or []
        goals = sum(shot.get('ev') == 'Goal' for shot in shots)
        if not shots or goals != sum(int(match[s]['score']) for s in ('home', 'away')):
            return None
        names = {player['id']: player['name'] for player in match.get('players') or []}
        sides = {match['home']['id']: 'home', match['away']['id']: 'away'}
        incidents = Counter()
        penalties = [shot for shot in shots if shot.get('sit') == 'Penalty' and not shot.get('own')]
        for shot in penalties:
            minute, added = shot['min'], shot.get('add')
            if (type(minute) is not int or not 1 <= minute <= 90
                    or (minute in (45, 90) and type(added) is not int)
                    or (added is not None and (type(added) is not int or added < 0 or added and minute not in (45, 90)))
                    or shot['ev'] not in PITCH_OUTCOMES):
                return None
            incidents[(sides[shot['team']], normalized(names[shot['p']]), minute, added or 0,
                       PITCH_OUTCOMES[shot['ev']])] += 1
        return incidents if precise else review_outcomes(incidents)
    except (KeyError, TypeError, ValueError):
        return None

def same_taker(a, b):
    """One taker written two ways: same surname, and one first name shortens the other ("oli" / "oliver")."""
    a, b = a.split(), b.split()
    return (len(a) == len(b) >= 2 and a[1:] == b[1:]
            and (a[0].startswith(b[0]) or b[0].startswith(a[0])))


def align_takers(incidents, reference, outcome=None):
    """Write a taker as `reference` does when it is plainly the same penalty: same side, minute and result,
    and the same taker written another way (PitchAPI "Oli McBurnie", the match report "Oliver McBurnie").
    `outcome` maps this side's result to the reference's wording (saved/missed -> missed) when they differ."""
    outcome = outcome or (lambda result: result)
    names = {(r[0], r[1]) for r in reference}
    out = Counter()
    for key, count in incidents.items():
        if (key[0], key[1]) not in names:
            same = {r[1] for r in reference if r[0] == key[0] and r[2:4] == key[2:4] and r[4] == outcome(key[4])
                    and same_taker(key[1], r[1])}
            if len(same) == 1:
                key = (key[0], same.pop(), *key[2:])
        out[key] += count
    return out


class PenaltySourceUnavailable(ValueError):
    pass


def review_outcomes(incidents):
    result = Counter()
    for (*identity, outcome), count in incidents.items():
        result[(*identity, 'scored' if outcome == 'scored' else 'missed')] += count
    return result


def verified_incidents(league, event, saved, private, *, precise=False):
    pitch = saved_incidents(league, event, saved, precise=precise)
    if pitch is not None:
        return pitch, 'pitchapi'
    archived = private(league, event) if private is not None else None
    if archived is None:
        raise PenaltySourceUnavailable('No verified penalty source for ' + event.get('name', event['id']))
    return archived, 'private_feed'


def reconcile(config, dates, known, read=read_feed, now=None, saved=None, sources=None, private=None):
    """Verify the saved review against complete evidence in source order."""
    now = now or datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[(l,d) for l in LEAGUES for d in dates]
        fixtures=[f for board in pool.map(lambda args:day_board(*args,read),jobs) for f in board]
        ids=[(league,e['id']) for league,_,_,e in fixtures]
        require(len(ids)==len(set(ids)), 'Duplicate fixture in calendar')
        expected = {k:Counter() for k in ids}
        completed=[]
        live=[]
        future=0
        for league,date,kick,e in fixtures:
            typ=e['status']['type']
            listed=e['competitions'][0]['status']['type']
            require(all(typ.get(k)==listed.get(k) for k in ('state','completed','name')),
                    'Conflicting fixture status: '+e['name'])
            if typ['completed'] is True and typ['state']=='post':
                completed.append((league,e))
            elif (typ['completed'] is False and typ['state']=='in' and typ.get('name') in LIVE_PHASES
                  and timedelta(0)<=now-kick<=timedelta(hours=4)):
                live.append(f"{league} {e['name']}")
            elif typ['completed'] is False and typ['state']=='pre' and typ.get('name')=='STATUS_SCHEDULED' and kick>now:
                future+=1
            elif (typ['completed'] is False and typ['state']=='pre' and typ.get('name')=='STATUS_SCHEDULED'
                  and timedelta(0)<=now-kick<=KICKOFF_GRACE):
                # The feed can still say scheduled for a while after the listed kick-off (lag, or a late start).
                # Wait for the next run, as for a match in play; past the grace it is flagged as before.
                live.append(f"{league} {e['name']}")
            else:
                raise ValueError('Unverified fixture status: '+e['name'])
    for league in LEAGUES:
        queue=json.loads(config[league]['output_json'].read_text(encoding='utf-8-sig'))
        require(queue['league']==league and isinstance(queue['rows'],list), 'Invalid saved queue')
        for row in queue['rows']:
            date=row['date'].replace('-','')
            if date not in dates: continue
            proof=row['event_evidence']
            require(len(proof)==int(row['penalties_attempted']) and len(proof)>0,'Incomplete saved incident evidence')
            for item in proof:
                home,away=item['match'].split(' vs ')
                options=[]
                for l,d,kick,e in fixtures:
                    if (l,d)!=(league,date): continue
                    teams=participants(e['competitions'][0])
                    if normalized(home) in aliases(teams['home']['team']) and normalized(away) in aliases(teams['away']['team']):
                        options.append((e,teams))
                require(len(options)==1,'Could not uniquely match '+item['match']+' on '+row['date'])
                e,teams=options[0]
                side,=[s for s,t in teams.items() if normalized(item['team']) in aliases(t['team'])]
                require(item['finished'] is True and item['event_date']==row['date'] and item['penalty_kind']=='in_match' and
                        normalized(item['taker'])==normalized(row['actual_taker']), 'Incomplete saved taker evidence')
                timing=item.get('on_pitch_proof') or {}
                expected[league,e['id']][(side,normalized(item['taker']),int(item['minute']),
                                          int(timing.get('added_time') or 0),item['event_result'])]+=1
    verified=set()
    holds={}
    for f in known.values():
        date=f['date'].replace('-','')
        if date not in dates or not f['match']['status'].get('finished'): continue
        candidates=[e for l,e in completed if l==f['league']
                    and datetime.fromisoformat(e['date'].replace('Z','+00:00'))==
                        datetime.fromisoformat(f['match']['status']['utcTime'].replace('Z','+00:00'))
                    and all(normalized(f['match'][s]['name']) in aliases(participants(e['competitions'][0])[s]['team'])
                            for s in ('home','away'))]
        require(len(candidates)==1,'Missing or ambiguous saved fixture: '+f['match']['home']['name']+' vs '+f['match']['away']['name'])
        # The penalty capture already knows this fixture and is holding it for an evidence review.
        if f.get('state')=='pending' and f.get('evidence_case'):
            holds[f['league'],candidates[0]['id']]=(Counter(tuple(p) for p in f.get('observed_penalties') or []),
                                                     f['evidence_case'].get('reason') or f.get('reason',''),
                                                     f['evidence_case'].get('first_observed',''))
    used=Counter()
    def report(pair):
        league,e=pair
        try:
            evidence, source = verified_incidents(league, e, saved, private)
        except PenaltySourceUnavailable as error:
            return error
        used[source] += 1
        evidence = align_takers(evidence, expected[league,e['id']])
        if evidence != expected[league,e['id']]:
            try:
                corroboration = align_takers(match_incidents(league, e, read), evidence)
            except requests.RequestException:
                corroboration = None
            require(corroboration is None or corroboration == evidence,
                    'Penalty reports disagree for ' + e.get('name', e['id']))
        return evidence
    with ThreadPoolExecutor(max_workers=3) as pool:
        reports=list(pool.map(report,completed))
    if sources is not None: sources.update(used)
    gaps=[]
    held=[]
    deferred_evidence=set()
    for (league,e),report in zip(completed,reports):
        if isinstance(report, PenaltySourceUnavailable):
            deferred_evidence.add((league,e['id']))
            held.append(f"{league} {e['name']}: {report}. Saved review left as recorded.")
            continue
        from_queue=expected[league,e['id']]
        if report!=from_queue:
            missing,extra=report-from_queue,from_queue-report
            hold=holds.get((league,e['id']))
            if hold and not extra and hold[0]==report and missing:
                # Only an exact, explicitly held set of penalties is excused; anything else is a silent miss.
                held.append(f"{league} {e['name']}: {dict(missing)} held for review ({hold[1]}, since {hold[2] or 'unknown'})")
            else:
                gaps.append(f"Penalty discrepancy in {e['name']}: missing from saved review {dict(missing)}, "
                            f"only in saved review {dict(extra)}")
        verified.add((league,e['id']))
    require(all(not inc or k in verified or k in deferred_evidence for k,inc in expected.items()),'Saved incident on unfinished fixture')
    if gaps:
        header=f'Checked {len(verified)} completed fixtures. {len(gaps)} with discrepancies.'
        if live:
            header+=' Live fixtures deferred: '+', '.join(live)+'.'
        if held:
            header+=' Also held by the capture for review: '+'; '.join(held)+'.'
        raise ValueError('\n'.join([header,*gaps]))
    return len(verified),sum(sum(r.values()) for r in reports if isinstance(r, Counter)),future,live,held

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--days-back',type=int,choices=[2,8],required=True)
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    root = Path.cwd()
    folder = root / 'data/goalscorer'
    config = {league: {'output_json': folder / ((league+'-' if league!='serie-a' else '')+'penalty-duty-live-review.json')}
              for league in LEAGUES}
    today = datetime.now(UK).date()
    dates = [(today - timedelta(days=offset)).strftime('%Y%m%d') for offset in range(args.days_back, -1, -1)]
    ledger = json.loads((folder / 'penalty-hot-capture-state.json').read_bytes())
    from penalty_match_reports import MatchReports

    sources = {}
    reports = MatchReports(config)
    try:
        matches, pens, future, live, held = reconcile(config, dates, ledger['fixtures'],
                                                      saved=saved_matches(folder / 'pitchapi'),
                                                      sources=sources, private=reports.archive_incidents)
    except ValueError as exc:
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf8') as out:
                print('### Penalty evidence needs review\n\n' + str(exc), file=out)
        raise
    message = (f'Checked {pens} penalty attempts across {matches} completed fixtures. '
               f'{future} fixtures were scheduled for later.')
    if isinstance(sources, dict) and sources:
        message += (f"\n\n{sources.get('pitchapi', 0)} fixtures verified from saved PitchAPI matches, "
                    f"{sources.get('private_feed', 0)} from the private archive.")
    if live:
        message += '\n\nLive fixtures deferred to the next review:\n' + '\n'.join('- '+f for f in live)
    if held:
        # Visible on every run; the capture's own health check raises the alarm if a hold lasts.
        message += '\n\nFixtures pending verified penalty evidence (INSUFFICIENT DATA):\n' + '\n'.join('- '+f for f in held)
        for f in held:
            print('::warning::Penalty held for review: '+f,flush=True)
    print(message,flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as out: print(message,file=out)
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf8') as out:
            print('publish='+str(not args.verify_only and bool(matches)).lower(),file=out)

if __name__=='__main__': main()
