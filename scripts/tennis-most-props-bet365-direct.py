#!/usr/bin/env python3
"""Bounded public Bet365 Popular-market capture. No login, bets or API requests."""
from __future__ import annotations
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INBOX = ROOT/'data/tennis-props/inbox'
TENNIS_URL = 'https://www.bet365.com/#/AS/B13/'
HEADING = 'Most Aces/Double Faults'
FIELDS = ['event_id','date','tour','tournament','bookmaker','player1','player2',
          'player1_odds','draw_odds','player2_odds','capture_ts','match_start_utc',
          'market','source_url','evidence_path','evidence_sha256','raw_market_name',
          'raw_outcome_count','raw_label_sample']

def helper():
    spec=importlib.util.spec_from_file_location('bet365_break_helpers',ROOT/'scripts/tennis-props-scrape-bet365-direct.py')
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

H=helper()

def utc():
    return datetime.now(timezone.utc).replace(microsecond=0)

def parse_market(text, player1, player2):
    """Exact observed row-major table. Reject missing prices and changed layouts."""
    tokens=[s.strip() for s in text.splitlines() if s.strip() and s.strip()!='BB']
    expected=[HEADING,'Aces','Double Faults',player1,None,None,player2,None,None,'Tie',None,None]
    if len(tokens)!=len(expected) or any(want is not None and tokens[i]!=want for i,want in enumerate(expected)):
        raise ValueError('incomplete_or_changed_market_layout')
    prices=[H.decimal_odds(tokens[i]) for i in (4,5,7,8,10,11)]
    if any(p is None or not math.isfinite(p) or p<=1 for p in prices):
        raise ValueError('invalid_or_suspended_price')
    a,d,b,e,t,f=prices
    return {'most_aces':(a,t,b),'most_double_faults':(d,f,e)}

def short_name(full):
    bits=H.norm_name(full).split()
    return ' '.join([bits[0][0],*bits[1:]]) if len(bits)>1 else ' '.join(bits)

def seed_pairs(path, as_of):
    found={}
    last=(datetime.fromisoformat(as_of).date()+timedelta(days=2)).isoformat()
    for row in H.read_rows(path):
        p,q=row.get('player',''),row.get('opponent','')
        day=row.get('scheduled_date') or row.get('date','')
        if not p or not q or not day or not as_of<=day<=last:
            continue
        key=(day,*H.pair_key(p,q))
        found.setdefault(key,dict(player1=p,player2=q,date=day,tour=row.get('tour',''),tournament=row.get('tournament','')))
    return list(found.values())

def resolve_pair(display,seeds):
    wanted=sorted(H.norm_name(x) for x in display)
    matches=[s for s in seeds if sorted(short_name(s[k]) for k in ('player1','player2'))==wanted]
    return matches[0] if len(matches)==1 else None

def write_csv(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    with temporary.open('w',encoding='utf8',newline='') as h:
        writer=csv.DictWriter(h,fieldnames=FIELDS,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    temporary.replace(path)

def persist(outdir,as_of,rows,audit):
    outdir.mkdir(parents=True,exist_ok=True)
    for market in ('most_aces','most_double_faults'):
        stem=market.replace('_','-')
        selected=[r for r in rows if r['market']==market]
        write_csv(outdir/f'bet365-{stem}-1x2-{as_of}.csv',selected)
        history=outdir/f'bet365-{stem}-history-{as_of[:7]}.csv'
        old=H.read_rows(history)
        keys={(r['event_id'],r['capture_ts'],r['market']) for r in old}
        write_csv(history,old+[r for r in selected if (r['event_id'],r['capture_ts'],r['market']) not in keys])
    (outdir/f'bet365-most-props-status-{as_of}.json').write_text(json.dumps({
        'generated_at_utc':utc().isoformat(),'status':'CAPTURED' if rows else 'NO_VALID_PRICES',
        'rows':len(rows),'fixtures':len({r['event_id'] for r in rows}),'audit':audit},indent=2)+'\n',encoding='utf8')

def import_evidence(args):
    source=Path(args.evidence_json)
    packets=json.loads(source.read_text(encoding='utf8'))
    seeds=seed_pairs(Path(args.seed),args.date)
    rows=[];audit=[]
    for packet in packets:
        try:
            if not re.fullmatch(r'https://www\.bet365\.com/#/AC/B13/[^\s]+',packet['url']):raise ValueError('invalid_source_url')
            stamp=datetime.fromisoformat(packet['captured_at'].replace('Z','+00:00'))
            if stamp.tzinfo is None or not 0<=(utc()-stamp).total_seconds()<=21600:raise ValueError('stale_or_future_quote')
            match=re.search(r'([^\n]+) vs ([^\n]+)',packet['header'])
            if not match:raise ValueError('missing_fixture_header')
            p,q=match.group(1).strip(),match.group(2).strip()
            matches=[s for s in seeds if H.pair_key(s['player1'],s['player2'])==H.pair_key(p,q)]
            if len(matches)!=1:raise ValueError('ambiguous_or_unseeded_fixture')
            seed=matches[0]
            start=H.parse_event_start(packet['header'],p,q,seed['date'])
            if not start or start[:10]!=seed['date'] or utc()>=datetime.fromisoformat(start.replace('Z','+00:00')):raise ValueError('unverified_or_started_fixture')
            event=re.search(r'/E(\d+)/',packet['url'])
            if not event:raise ValueError('missing_source_event_id')
            for market,(one,tie,two) in parse_market(packet['market_text'],p,q).items():
                rows.append(dict(event_id='bet365-direct-'+event.group(1),date=start[:10],tour=seed['tour'],tournament=seed['tournament'],bookmaker='Bet365',player1=p,player2=q,
                    player1_odds=f'{one:.6f}',draw_odds=f'{tie:.6f}',player2_odds=f'{two:.6f}',capture_ts=stamp.isoformat(),match_start_utc=start,market=market,
                    source_url=packet['url'],evidence_path=str(source.resolve()),evidence_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),raw_market_name=HEADING,raw_outcome_count='3',raw_label_sample=f'{p} | Tie | {q}'))
            audit.append({'players':[p,q],'status':'CAPTURED_CONNECTED_BROWSER','source_url':packet['url']})
        except (ValueError,KeyError,TypeError) as error:
            audit.append({'status':'REJECTED','detail':str(error)})
    persist(Path(args.out_dir),args.date,rows,audit)
    print(f'Verified connected-browser markets: {len(rows)} rows, {len(rows)//2} fixtures')
    return 0 if rows else 2

def capture(args):
    from playwright.sync_api import sync_playwright
    seeds=seed_pairs(Path(args.seed),args.date)
    outdir=Path(args.out_dir);outdir.mkdir(parents=True,exist_ok=True)
    evidence=outdir/'bet365-most-props-evidence'/utc().strftime('%Y%m%dT%H%M%SZ')
    evidence.mkdir(parents=True,exist_ok=True)
    rows=[];audit=[];seen=set()
    executable=H.browser_executable()
    if not executable: raise RuntimeError('No installed browser')
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(executable),headless=True)
        context=browser.new_context(locale='en-GB',timezone_id='Europe/London',viewport={'width':1440,'height':1000})
        page=context.new_page();page.set_default_timeout(12000)
        page.goto(TENNIS_URL,wait_until='domcontentloaded',timeout=30000)
        H.accept_cookies(page)
        try:
            page.locator('.cpr-e, .rcl-ParticipantFixtureDetails_TeamNames').first.wait_for(timeout=20000)
        except Exception:
            (evidence/'discovery-failure.txt').write_text(page.locator('body').inner_text(),encoding='utf8')
            page.screenshot(path=str(evidence/'discovery-failure.png'))
            raise
        # Observed current fixture rows and the older public desktop layout.
        fixtures=page.locator('.cpr-e, .rcl-ParticipantFixtureDetails_TeamNames')
        displays=[t.splitlines() for t in fixtures.all_inner_texts()]
        candidates=[]
        for display in displays:
            display=[s.strip() for s in display if s.strip()]
            if len(display)!=2:continue
            seed=resolve_pair(display,seeds)
            if seed and (seed['date'],*H.pair_key(*display)) not in seen:
                seen.add((seed['date'],*H.pair_key(*display)));candidates.append((display,seed))
        for display,seed in candidates[:args.max_events]:
            item={'players':display,'seed':seed,'status':'ERROR'}
            try:
                page.get_by_text(display[0],exact=True).first.click()
                page.get_by_role('button',name=re.compile('^Popular Popular$')).first.wait_for()
                body=page.locator('body').inner_text()
                match=re.search(r'([^\n]+) vs ([^\n]+)',body)
                if not match:raise ValueError('missing_match_header')
                p,q=match.group(1).strip(),match.group(2).strip()
                if H.pair_key(p,q)!=H.pair_key(seed['player1'],seed['player2']):raise ValueError('fixture_identity_mismatch')
                start=H.parse_event_start(body,p,q,seed['date'])
                if not start or start[:10]!=seed['date']:raise ValueError('unverified_fixture_start')
                button=page.get_by_role('button',name=HEADING+' Bet Builder',exact=True)
                button.wait_for()
                # Read only the enclosing table, never prices from neighbouring markets.
                raw=button.evaluate('(el) => el.parentElement.parentElement.innerText')
                prices=parse_market(raw,p,q)
                stamp=utc()
                if stamp>=datetime.fromisoformat(start.replace('Z','+00:00')):raise ValueError('match_already_started')
                event=re.search(r'/E(\d+)/',page.url)
                if not event:raise ValueError('missing_source_event_id')
                rawfile=evidence/f'{event.group(1)}.json'
                rawfile.write_text(json.dumps({'url':page.url,'captured_at':stamp.isoformat(),'header':body[:600],'market_text':raw,'seed':seed,'start':start},indent=2)+'\n',encoding='utf8')
                digest=hashlib.sha256(rawfile.read_bytes()).hexdigest()
                for market,(one,tie,two) in prices.items():
                    rows.append(dict(event_id='bet365-direct-'+event.group(1),date=start[:10],tour=seed['tour'],tournament=seed['tournament'],bookmaker='Bet365',player1=p,player2=q,
                        player1_odds=f'{one:.6f}',draw_odds=f'{tie:.6f}',player2_odds=f'{two:.6f}',capture_ts=stamp.isoformat(),match_start_utc=start,market=market,
                        source_url=page.url,evidence_path=str(rawfile.resolve()),evidence_sha256=digest,raw_market_name=HEADING,raw_outcome_count='3',raw_label_sample=f'{p} | Tie | {q}'))
                item.update(status='CAPTURED',source_url=page.url)
            except Exception as error:
                item['detail']=f'{type(error).__name__}: {error}'[:350]
            audit.append(item);print(json.dumps(item),flush=True)
            page.goto(TENNIS_URL,wait_until='domcontentloaded',timeout=30000)
            page.locator('.cpr-e, .rcl-ParticipantFixtureDetails_TeamNames').first.wait_for(timeout=20000)
        audit.append({'status':'COVERAGE','seed_fixtures':len(seeds),'visible_seeded_fixtures':len(candidates),'attempted':min(len(candidates),args.max_events),
                      'scope':'Visible public tennis fixture board; unlisted or unseeded fixtures are not claimed as captured.'})
        browser.close()
    persist(outdir,args.date,rows,audit)
    return 0 if rows else 2

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date',default=utc().date().isoformat())
    parser.add_argument('--seed',default=str(ROOT/'data/tennis-props/player-props-board.csv'))
    parser.add_argument('--out-dir',default=str(INBOX))
    parser.add_argument('--max-events',type=int,default=16)
    parser.add_argument('--evidence-json',default='')
    parser.add_argument('--unattended-check',action='store_true',help='Diagnostic only; stop on site security blocks')
    args=parser.parse_args();args.max_events=max(0,min(args.max_events,40))
    if args.evidence_json:return import_evidence(args)
    if not args.unattended_check:
        print('Connected-browser evidence required: unattended browser is blocked by Bet365. No requests made.')
        return 2
    try:return capture(args)
    except Exception as error:
        persist(Path(args.out_dir),args.date,[],[{'status':'CAPTURE_FAILED','detail':f'{type(error).__name__}: {error}'[:350]}]);return 2

if __name__=='__main__':raise SystemExit(main())
