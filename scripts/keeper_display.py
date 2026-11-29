"""Read a named keeper's own labelled cells on the public UK match card."""
import json
import math
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from zoneinfo import ZoneInfo

import requests

from football_grosvenor import team_key
from moviodds_prices import utc

VERSION = 'keeper_display_cell_v1'
UTC = timezone.utc
AGE = timedelta(minutes=10)


def fraction_price(value):
    if not re.fullmatch(r'[1-9]\d*/[1-9]\d*', str(value)):
        raise ValueError('unpriced_cell')
    return round(1 + float(Fraction(value)), 4)


def card_markets(card, target, fixture_id, now):
    """One page, two oriented club rows. Bind prices inside each milestone cell."""
    seen = utc(card.get('at'))
    start = utc(target.get('date') or target.get('startTime'))
    if (not seen or not start or not timedelta(0) <= now-seen <= AGE or start <= now
            or str(card.get('fixture')) != fixture_id or card.get('market') != 'Goalkeeper Saves'
            or card.get('when') != start.astimezone(ZoneInfo('Europe/London')).strftime('%d %b %H:%M').lstrip('0')):
        raise ValueError('fixture_or_time_mismatch')
    expected_url = f'https://www.bet365.com/#/AC/B1/C1/D8/E{fixture_id}/F3/I17/'
    if card.get('url') != expected_url:
        raise ValueError('unverified_player_stats_tab')
    teams = card['teams']
    if len(teams) != 2 or len({x[1].casefold() for x in teams}) != 2:
        raise ValueError('ambiguous_players')
    if card['title'].casefold() != ' v '.join(x[0].casefold() for x in teams):
        raise ValueError('wrong_fixture_header')
    props = []
    for side, (club, player, cells) in zip(('home','away'),teams):
        if not player.strip() or team_key(target[side]) != team_key(club):
            raise ValueError('club_mismatch')
        ladder = {}
        for cell in cells:
            label, *values = cell
            if not re.fullmatch(r'[1-9]\d*\+', label) or not values or len(set(values)) != 1:
                raise ValueError('ambiguous_cell')
            threshold = int(label[:-1])
            if threshold in ladder:
                raise ValueError('duplicate_milestone')
            ladder[threshold] = (fraction_price(values[0]),values[0])
        ordered = sorted(ladder.items())
        if len(ordered) < 2 or any(a[1][0]>=b[1][0] for a,b in zip(ordered,ordered[1:])):
            raise ValueError('inconsistent_ladder')
        for threshold,(odds,frac) in ordered:
            proof = dict(version=VERSION,market_view='player_stats',event_id=str(target['id']),kickoff=start.isoformat(),
                         home=target['home'],away=target['away'],venue=side,player=player,
                         milestone=f'{threshold}+',fraction=frac,observed_at=seen.isoformat())
            props.append(dict(label=player,hdp=threshold-.5,over=odds,
                              quote_verification=json.dumps(proof,separators=(',',':'))))
    return dict(name='Goalkeeper Saves', source='bet365_display', captured_at=seen.isoformat(), odds=props)


def proof_matches(row, proof):
    from goalkeeper_price_selection import normalized
    try:
        label = proof['milestone']
        seen = utc(row['captured_at'])
        start = utc(row['kickoff_at'])
        return (row.get('bookmaker')=='Bet365' and row.get('side')=='over'
                and proof['event_id']==str(row['event_id']) and seen is not None
                and seen==utc(proof['observed_at']) and start==utc(proof['kickoff']) and seen<start
                and proof['venue'] in ('home','away')
                and (not row.get('venue') or row['venue']==proof['venue'])
                and all(proof[s] and team_key(proof[s])==team_key(row[s+'_team']) for s in ('home','away'))
                and normalized(row.get('player') or row.get('goalkeeper')) in
                    {normalized(proof['player']),normalized(proof.get('resolved_goalkeeper') or proof['player'])}
                and bool(re.fullmatch(r'[1-9]\d*\+',label)) and float(row['line'])==int(label[:-1])-.5
                and math.isclose(float(row.get('odds_decimal') or row.get('odds')),fraction_price(proof['fraction']),
                                 rel_tol=0,abs_tol=.000051))
    except (ValueError,TypeError,KeyError,OverflowError):
        return False


# Normal browser navigation only. A challenge, unavailable market or changed
# layout is a coverage gap. Never inspect network responses or press an odds cell.
READ_CARD = """
const find = s => document.querySelector(s);
const header = [...document.querySelectorAll('.rrb-d7')].filter(e => e.innerText === 'Goalkeeper Saves');
if (header.length !== 1) {
  const body=document.body?.innerText || '';
  if (/access denied|verify you are human|not available in your (country|location)|restricted location/i.test(body)) return {blocked:true};
  if (/unable to display this content/i.test(body)) return {unavailable:true};
  return null;
}
const section = header[0].closest('.rrb-18');
const rows = [...section.querySelectorAll('.rgl-Market-pwidth40')];
if (!rows.length) return {closed:true};
return {url:location.href, title:find('.mrb-44da3c')?.innerText, when:find('.mrb-0f39a5')?.innerText,
  clock:document.body.innerText.match(/Server Time\\s+([\\d:]+) UK/i)?.[1],
  market:header[0].innerText, teams:rows.map(r => [r.firstElementChild.innerText,
    r.querySelector('.rrd-a9')?.innerText,
    [...r.nextElementSibling.querySelectorAll('.rrd-9e')].filter(c=>c.offsetWidth && c.offsetHeight &&
      !c.closest('[aria-disabled="true"],[disabled]')).map(c=>c.innerText.trim().split(/\\s+/))])};
"""


@contextmanager
def standard_browser():
    from tempfile import TemporaryDirectory
    binary=shutil.which('chromedriver')
    if not binary:
        raise RuntimeError('browser_unavailable')
    with TemporaryDirectory() as folder:
        log=os.path.join(folder,'driver.log')
        proc=subprocess.Popen([binary,'--port=0','--log-path='+log],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            from pathlib import Path
            port=None
            for _ in range(40):
                if Path(log).exists():
                    match=re.search(r'started successfully on port (\d+)',Path(log).read_text(errors='replace'))
                    if match:
                        port=match[1]
                        break
                time.sleep(.1)
            if not port:
                raise RuntimeError('browser_unavailable')
            url='http://127.0.0.1:'+port+'/session'
            caps={'browserName':'chrome','pageLoadStrategy':'eager','goog:chromeOptions':{'args':['--headless','--lang=en-GB']}}
            resp=requests.post(url,json={'capabilities':{'alwaysMatch':caps}},timeout=10)
            resp.raise_for_status()
            session=url+'/'+resp.json()['value']['sessionId']
            def command(name,body):
                res=requests.post(session+'/'+name,json=body,timeout=9)
                res.raise_for_status()
                return res.json()['value']
            try:
                command('timeouts',{'pageLoad':6500,'script':4000})
                yield command
            finally:
                try:
                    requests.delete(session,timeout=3)
                except requests.RequestException:
                    pass
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def browser_card(command, fixture):
    url=f'https://www.bet365.com/#/AC/B1/C1/D8/E{fixture}/F3/I17/'
    command('url',{'url':url})
    clicked=False
    refreshed=False
    for _ in range(22):
        card=command('execute/sync',{'script':READ_CARD,'args':[]})
        if card and card.get('blocked'):
            raise RuntimeError('bookmaker_access_unavailable')
        if card and card.get('unavailable') and not refreshed:
            command('refresh',{})
            refreshed=True
            continue
        if card and card.get('url')==url:
            now=datetime.now(UTC)
            clock=card.get('clock') or ''
            uk=now.astimezone(ZoneInfo('Europe/London'))
            if not re.fullmatch(r'\d{2}:\d{2}:\d{2}',clock):
                raise ValueError('uk_clock_unverified')
            h,m,s=map(int,clock.split(':'))
            diff=abs((uk.replace(hour=h,minute=m,second=s)-uk).total_seconds())
            if min(diff,86400-diff)>90:
                raise ValueError('uk_clock_unverified')
            return {**card,'at':now.isoformat(),'fixture':fixture}
        if card and card.get('closed') and not clicked:
            command('execute/sync',{'script':"const h=[...document.querySelectorAll('.rrb-d7')].find(e=>e.innerText==='Goalkeeper Saves'); if(h)h.closest('[role=button]').click();",'args':[]})
            clicked=True
        time.sleep(.35)
    raise ValueError('public_card_unavailable')


def add_display_markets(payload,targets,coverage,bridged=None):
    """Use the discovery feed for event links only. Never consume its keeper prices."""
    from contextlib import nullcontext
    index={str(t['id']):t for t in targets}
    result={'fixtures':{},'verified_events':0,'verified_cells':0}
    jobs=[r for r in coverage if str(r.get('event_id')) in index and str(r.get('source_event_id','')).isdigit()]
    if not jobs:
        return result
    try:
        with (nullcontext(None) if bridged is not None else standard_browser()) as command:
            misses=0
            for r in jobs[:30]:
                event=str(r['event_id']); fixture=str(r['source_event_id'])
                try:
                    if bridged is not None:
                        if fixture not in bridged:
                            raise ValueError('no_observation')
                        card=bridged[fixture]
                    elif misses>=3:
                        raise ValueError('browser_unavailable_after_three_pages')
                    else:
                        card=browser_card(command,fixture)
                    market=card_markets(card,index[event],fixture,datetime.now(UTC))
                    matches=[p for p in payload if str(p['id'])==event]
                    if len(matches)!=1:
                        raise ValueError('missing_or_ambiguous_fixture')
                    book=matches[0].setdefault('bookmakers',{}).setdefault('Bet365',[])
                    book[:]=[m for m in book if m.get('name')!='Goalkeeper Saves']
                    book.append(market)
                    misses=0
                    result['verified_events']+=1
                    result['verified_cells']+=len(market['odds'])
                    result['fixtures'][event]='verified'
                except (ValueError,KeyError,IndexError,TypeError,requests.RequestException) as exc:
                    reason=str(exc) if type(exc) is ValueError else type(exc).__name__
                    if reason=='public_card_unavailable' or isinstance(exc,requests.RequestException):
                        misses+=1
                    result['fixtures'][event]=reason
    except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired,requests.RequestException) as exc:
        result['browser_status']=str(exc) if type(exc) is RuntimeError else type(exc).__name__
    return result
