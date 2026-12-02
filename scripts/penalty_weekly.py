"""Run the weekly review, or independently reconcile saved incidents without publishing."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
from zoneinfo import ZoneInfo

import requests

LEAGUES = {'serie-a':'ita.1', 'epl':'eng.1', 'la-liga':'esp.1', 'bundesliga':'ger.1', 'ligue-1':'fra.1'}
UK = ZoneInfo('Europe/London')
LIVE_PHASES = {'STATUS_FIRST_HALF', 'STATUS_HALFTIME', 'STATUS_SECOND_HALF', 'STATUS_IN_PROGRESS'}

class IncompleteCalendar(ValueError):
    """A global fixture listing cannot establish coverage for this date."""

def require(condition, message):
    if not condition:
        raise ValueError(message)

def normalized(name):
    require(isinstance(name, str) and name.strip(), 'Missing name')
    plain = ''.join(c for c in unicodedata.normalize('NFKD', name.casefold()) if not unicodedata.combining(c))
    return ' '.join(re.findall(r'\w+', plain))

def primary_review(review, dates, verify_only):
    original = review._fetch_json

    @lru_cache(None)
    def calendar(date):
        data = original(review.MATCHES_URL, {'date':date,'timezone':'Europe/London','ccode3':'GBR'})
        if not isinstance(data, dict) or not isinstance(data.get('leagues'), list) or not data['leagues']:
            raise IncompleteCalendar('Missing global fixture listing for '+date)
        return data

    def shared(url, params):
        return calendar(params['date']) if url == review.MATCHES_URL else original(url, params)

    staged = {}
    review._fetch_json = shared
    try:
        for league in LEAGUES:
            health = {}
            rows = review.build_live_review_rows(league, dates, health)
            if not health.get('complete') or health.get('errors'):
                print('Incomplete primary fixture evidence for '+league, flush=True)
                return False
            staged[league] = rows, health
    except requests.HTTPError as ex:
        if ex.response is None or ex.response.status_code not in (401, 403, 429, 500, 502, 503, 504):
            raise
        print('Primary evidence unavailable (HTTP '+str(ex.response.status_code)+')', flush=True)
        return False
    except (requests.Timeout, requests.ConnectionError):
        print('Primary evidence connection unavailable', flush=True)
        return False
    except IncompleteCalendar as ex:
        print(str(ex), flush=True)
        return False
    finally:
        review._fetch_json = original
    if not verify_only:
        for league,(rows,health) in staged.items():
            conf = review.LEAGUE_CONFIGS[league]
            review._write_csv(conf['output_csv'], rows)
            review._write_json(conf['output_json'], {
                'schema_version':1, 'generated_at':datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                'league':league, 'row_count':len(rows), 'rows':rows, 'source_health':health})
    return True

def read_feed(league, path, params):
    url = 'https://site.api.espn.com/apis/site/v2/sports/soccer/'+LEAGUES[league]+'/'+path
    response = requests.get(url, params=params, timeout=(5, 15))
    response.raise_for_status()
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

def reconcile(config, dates, known, read=read_feed, now=None):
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
            else:
                raise ValueError('Unverified fixture status: '+e['name'])
        reports=list(pool.map(lambda pair:match_incidents(*pair,read),completed))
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
    for f in known.values():
        date=f['date'].replace('-','')
        if date not in dates or not f['match']['status'].get('finished'): continue
        candidates=[e for l,e in completed if l==f['league']
                    and datetime.fromisoformat(e['date'].replace('Z','+00:00'))==
                        datetime.fromisoformat(f['match']['status']['utcTime'].replace('Z','+00:00'))
                    and all(normalized(f['match'][s]['name']) in aliases(participants(e['competitions'][0])[s]['team'])
                            for s in ('home','away'))]
        require(len(candidates)==1,'Missing or ambiguous saved fixture: '+f['match']['home']['name']+' vs '+f['match']['away']['name'])
    gaps=[]
    for (league,e),report in zip(completed,reports):
        from_queue=expected[league,e['id']]
        if report!=from_queue:
            gaps.append(f"Penalty discrepancy in {e['name']}: missing from saved review {dict(report-from_queue)}, "
                        f"only in saved review {dict(from_queue-report)}")
        verified.add((league,e['id']))
    require(all(not inc or k in verified for k,inc in expected.items()),'Saved incident on unfinished fixture')
    if gaps:
        header=f'Checked {len(completed)} completed fixtures. {len(gaps)} with discrepancies.'
        if live:
            header+=' Live fixtures deferred: '+', '.join(live)+'.'
        raise ValueError('\n'.join([header,*gaps]))
    return len(completed),sum(sum(r.values()) for r in reports),future,live

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--days-back',type=int,choices=[2,8],required=True)
    parser.add_argument('--verify-only',action='store_true')
    args=parser.parse_args()
    scripts=Path.cwd()/'scripts'
    sys.path.insert(0,str(scripts))
    spec=importlib.util.spec_from_file_location('weekly_review',scripts/'goalscorer-live-penalty-review.py')
    review=importlib.util.module_from_spec(spec);spec.loader.exec_module(review)
    dates=review._fotmob_date_window(review._today_fotmob_date(),args.days_back)
    primary=primary_review(review,dates,args.verify_only)
    if primary:
        message='Primary penalty evidence checked for all five leagues.'
    else:
        ledger=json.loads((Path.cwd()/'data/goalscorer/penalty-hot-capture-state.json').read_bytes())
        try:
            matches,pens,future,live=reconcile(review.LEAGUE_CONFIGS,dates,ledger['fixtures'])
        except ValueError as exc:
            if os.getenv('GITHUB_STEP_SUMMARY'):
                with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as out:
                    print('### Penalty evidence needs review\n\n' + str(exc),file=out)
            raise
        message=(f'Independent check matched {pens} penalty attempts across {matches} completed fixtures. '
                 f'{future} fixtures were scheduled for later. The saved evidence was retained.')
        if live:
            message += f'\n\n{len(live)} live fixtures deferred to the next review:\n' + '\n'.join('- '+f for f in live)
    print(message,flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as out: print(message,file=out)
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf8') as out:
            print('publish='+str(primary and not args.verify_only).lower(),file=out)

if __name__=='__main__': main()
