"""Daily comparison snapshots. No synthetic quotes, selections or network calls."""
from __future__ import annotations
import csv
from collections import Counter
import hashlib
import json
import math
import runpy
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import Counter
import lineup_cross_check as CHECK
import fotmob_saved_formations as FORMATIONS
import penalty_orders as ORDERS
from goalscorer_penalty_utils import penalty_transfer_info, best_name_match

from player_name_matching import fold_name_text

ROOT = Path(__file__).resolve().parents[1]
LEAGUES = {'serie-a':'Serie A','epl':'Premier League','la-liga':'La Liga','bundesliga':'Bundesliga','ligue-1':'Ligue 1'}
# Which model prices the public board: {"model": "goalscorer_v3"} reads the new model's file where it has priced a fixture.
BOARD_MODEL_FILE = 'data/goalscorer/board-model.json'
NEW_MODEL_FILE = 'fair-odds-player-forecasts-v3.json'
# Every bookmaker's latest real price, carried from run to run (see hold_quotes).
HELD_QUOTES_FILE = 'data/goalscorer/board-latest-quotes.json'
# Anytime-scorer odds rarely shorten fast: a price collected after the XI was set stays usable until kickoff, for up to 36 hours.
PRICE_HOLD=timedelta(hours=36)
SHEETS_FILE = 'data/goalscorer/pitchapi-upcoming-lineups.json'   # PitchAPI team sheets
# No value gap is published when the bookmaker's price or our fair odds are above this (same rule as the page, scorer-comparison.ts): in the
# 10 Dec 2026 test against Paddy Power closing prices the model's gaps at longer odds lost clearly.
VALUE_MAX_ODDS = 10.0

# Why the new model has no price for a fixture: (the label in the run's totals, what the page says).
NOT_PRICED = {
    'incomplete_lineup': ('line-up not complete', 'Model price not available: the line-up is not complete yet.'),
    'club_not_recognised': ('club not matched', "Model price not available: the club could not be matched to the model's match data."),
    'no_match_odds_yet': ('no match odds', 'Model price not available: no match odds for this fixture yet.'),
    'no_league_history': ('no league level', 'Model price not available: no match data for this league yet.'),
}
NO_PRICE_YET = ('no price yet', 'Model price not available for this line-up yet.')

def norm(value):
    value = fold_name_text(value)
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value or '')).lower() if c.isalnum())

def old_signals_retired(root=None):
    """True once the owner has retired the previous goalscorer model's picks: its record stays, nothing new is issued."""
    return (read_json((root or ROOT)/BOARD_MODEL_FILE) or {}).get('old_model_signals')=='retired'

def board_uses_new_model(root=None):
    """True once the public board is priced by the new goalscorer model only."""
    return (read_json((root or ROOT)/BOARD_MODEL_FILE) or {}).get('model')=='goalscorer_v3'

def records_daily_comparisons(root=None):
    """The daily comparison files are the previous model's record. A board on the new model adds nothing to them."""
    return not board_uses_new_model(root)

def fingerprint(fixture):
    content = [fixture.get('lineup_type','')]
    for side in ('home','away'):
        content += [sorted(norm(n) for n in fixture.get(side+'_players', [])), fixture.get(side+'_formation','')]
    return hashlib.sha256(json.dumps(content,sort_keys=True).encode()).hexdigest()[:20]


def retain_prematch_forecasts(previous, current, fixtures):
    """Keep authentic pre-kickoff estimates when a later run reprices old games."""
    def fixture_key(row):
        return (str(row.get('match_date', ''))[:10], norm(row.get('home_team')), norm(row.get('away_team')))
    def player_key(row):
        return (*fixture_key(row), norm(row.get('player_team')), norm(row.get('player_name')))
    lineups = {fixture_key(f): f for f in fixtures}
    old = {player_key(row): row for row in previous}
    retained = []
    for row in current:
        fixture = lineups.get(fixture_key(row), {})
        kickoff = instant(fixture.get('kickoff_utc'))
        generated = instant(row.get('generated_at'))
        prior = old.get(player_key(row), {})
        prior_time = instant(prior.get('generated_at'))
        if (kickoff and generated and generated >= kickoff and prior_time and prior_time < kickoff
                and prior.get('lineup_fingerprint') == fingerprint(fixture)
                and prior.get('allocation_status') in {'confirmed_roster', 'expected_roster', 'estimated_roster'}):
            retained.append(prior)
        else:
            retained.append(row)
    return retained

def read_json(path, fallback=None):
    try: return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError): return fallback if fallback is not None else {}

def number(value):
    if value is None or isinstance(value,bool) or value == '': return None
    try: n=float(value)
    except (TypeError,ValueError): return None
    return n if math.isfinite(n) else None

def instant(value):
    try:
        dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError,TypeError): return None

def fixture_key(f):
    return (str(f.get('match_date',''))[:10],norm(f.get('home_team')),norm(f.get('away_team')))

def fixture_id(league, f):
    return f'{league}-{f.get("fotmob_match_id") or "-".join(fixture_key(f))}'

def board_confirmed_ids(root=ROOT):
    """Fixtures our own line-up source calls confirmed, whatever the second source says."""
    return {fixture_id(league,f) for league in LEAGUES
            for f in read_json(root/'data/goalscorer'/f"{'' if league=='serie-a' else league+'-'}confirmed-lineups.json").get('fixtures',[])
            if f.get('lineup_type')=='standard'}

def confirmed_signatures(path):
    return {fixture_key(f):fingerprint(f) for f in read_json(path).get('fixtures',[]) if f.get('lineup_type')=='standard'}

def has_new_confirmed(before, path):
    now=datetime.now(timezone.utc)
    return any(f.get('lineup_type')=='standard' and before.get(fixture_key(f))!=fingerprint(f)
               and (instant(f.get('kickoff_utc')) or now-timedelta(days=1))>now
               for f in read_json(path).get('fixtures',[]))

def seed_lineup_context(odds_rows, lineup_map):
    """Identity-only inputs permit pricing without a market. Never become odds rows."""
    result=list(odds_rows)
    seen={(r['match_date'],norm(r['home_team']),norm(r['away_team']),norm(r['player_name'])) for r in result}
    for key,f in lineup_map.items():
        if not key[0]: continue
        for side in ('home','away'):
            keepers={norm(e.get('name')) for e in f.get(side+'_starters',[]) if e.get('role_group')=='GK'}
            for name in f.get(side+'_players',[]):
                identity=(*fixture_key(f),norm(name))
                if identity in seen or norm(name) in keepers: continue
                result.append(dict(match_date=f['match_date'],home_team=f['home_team'],away_team=f['away_team'],
                    player_name=name,player_team=f[side+'_team'],bookmaker='',competition='',
                    odds_decimal=0.0,implied_prob=0.0,captured_at='',kickoff_at=f.get('kickoff_utc',''),
                    source='lineup_context_only',notes='',board_context_only=True))
                seen.add(identity)
    return sorted(result,key=lambda r:(r['match_date'],r['home_team'],r['away_team'],r.get('captured_at','')))

def _latest_quotes(rows, now):
    """One latest valid quote per bookmaker and player, for fixtures inside the board's window."""
    latest={}
    fields=('match_date','home_team','away_team','player_team','player_name','canonical_player_name',
            'bookmaker','odds_decimal','captured_at','kickoff_at','source','market')
    for row in rows:
        date=str(row.get('match_date') or '')[:10]
        capture=instant(row.get('captured_at'))
        odds=number(row.get('odds_decimal'))
        book=norm(row.get('bookmaker'))
        if not book or not capture or capture>now or not odds or odds<=1: continue
        if not (now-timedelta(hours=4)).date().isoformat()<=date<=(now+timedelta(days=4)).date().isoformat(): continue
        if not all(row.get(k) for k in ('home_team','away_team','player_name')): continue
        key=(book,date,*(norm(row.get(k)) for k in ('home_team','away_team','player_team','player_name')))
        if key not in latest or capture>instant(latest[key]['captured_at']):
            latest[key]={k:row.get(k,'') for k in fields}
    return [latest[k] for k in sorted(latest)]

def _saved_quotes(root):
    base=root/'data/goalscorer'
    rows=read_json(base/'bet365-latest-quotes.json').get('quotes',[])+read_json(root/HELD_QUOTES_FILE).get('quotes',[])
    archive=base/'goalscorer-odds-history.csv'
    if archive.exists():
        with archive.open(encoding='utf-8-sig',newline='') as handle:
            rows += list(csv.DictReader(handle))
    return rows

def latest_bookmaker_quotes(root, now):
    """Retain current real prices across clean CI checkouts, independent of model coverage."""
    return _latest_quotes(_saved_quotes(root),now)

def hold_quotes(root, now):
    """Save every bookmaker's latest real price, so a run that rewrites the price file empty does not blank the board.

    A run that only refreshes line-ups leaves the comparison file with no prices until the next full run. The
    saved quote keeps its own capture time, so the page still shows how old it is."""
    rows=_saved_quotes(root)
    for league in LEAGUES:
        try:
            with (root/'data/goalscorer'/(league if league!='serie-a' else '')/'goalscorer-live-comparison.csv').open(encoding='utf-8-sig',newline='') as handle:
                rows += list(csv.DictReader(handle))
        except OSError: pass
    quotes=_latest_quotes(rows,now)
    base=root/'data/goalscorer'
    # The Bet365 file stays what its name says.
    (base/'bet365-latest-quotes.json').write_text(
        json.dumps(dict(schemaVersion=1,quotes=[q for q in quotes if norm(q.get('bookmaker'))=='bet365']),ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    (root/HELD_QUOTES_FILE).write_text(json.dumps(dict(schemaVersion=1,quotes=quotes),ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    return quotes

def saved_feed_formations(fixture):
    saved = fixture.get("feed_formations")
    if (not isinstance(saved, dict) or saved.get("fixture_id") != fixture.get("fixture_id")
            or saved.get("kickoff_utc") != fixture.get("kickoff_utc")
            or saved.get("lineup_fingerprint") != fingerprint(fixture)):
        return {}
    return {side: shape for side in CHECK.SIDES if (shape := FORMATIONS.formation(saved.get(side)))}


def _sheet_formations(fixture, sheet, source, identities):
    if (not sheet or sheet.get("fixture_id") not in (None, fixture.get("fixture_id"))
            or not CHECK._confirmed_sheet(sheet, CHECK._sheet_players(sheet))):
        return {}
    if sheet["home"].get("team_id") == sheet["away"].get("team_id"):
        return {}
    return {side: FORMATIONS.formation(sheet[side].get("formation"))
            for side in CHECK.matching_sides(fixture, sheet, source, identities) if sheet[side].get("team_id")}


def build_board(root=ROOT, now=None):
    now=now or datetime.now(timezone.utc)
    fixtures=[]
    kits={norm(k):v for k,v in read_json(root/'data/goalscorer/team-kit-colors.json').items() if isinstance(v,dict)}
    logos=read_json(root/'data/goalscorer/team-logo-map.json').get('leagues',{})
    team_key = runpy.run_path(str(ROOT/'scripts/goalscorer-model.py'))['_team_key']
    def price_key(row):
        return (str(row.get('match_date') or '')[:10], norm(team_key(row.get('home_team') or '')),
                norm(team_key(row.get('away_team') or '')), norm(team_key(row.get('player_team') or '')),
                norm(row.get('canonical_player_name') or row.get('player_name')))
    raw_quotes=latest_bookmaker_quotes(root,now)
    switched=board_uses_new_model(root)
    sheets=CHECK.sheets_by_fixture(read_json(root/SHEETS_FILE))
    feed=CHECK.sheets_by_fixture(read_json(root/CHECK.FEED_SHEETS_FILE))
    statshub=CHECK.sheets_by_fixture(read_json(root/CHECK.STATSHUB_SHEETS_FILE))
    saved_formations=FORMATIONS.by_fixture(read_json(root/FORMATIONS.FORMATIONS_FILE))
    identities=CHECK.load_identities(root)
    verdicts=Counter(); unmatched=disputed=0
    for league,label in LEAGUES.items():
        prefix='' if league=='serie-a' else league+'-'
        lineup_payload=read_json(root/'data/goalscorer'/f'{prefix}confirmed-lineups.json')
        out=root/'data/goalscorer'/(league if league!='serie-a' else '')
        # A switched board reads the new model's file only. A fixture it could not price shows its line-up and
        # bookmaker prices with the model price marked not available: never another model's price.
        forecast_payload=read_json(out/(NEW_MODEL_FILE if switched else 'fair-odds-player-forecasts.json'))
        forecasts={}
        forecast_rows={}
        for r in forecast_payload.get('players',[]):
            forecasts[price_key(r)]=r
            forecast_rows.setdefault(price_key(r),[]).append(r)
        not_priced={price_key(r)[:3]:r.get('reason') for r in forecast_payload.get('unpriced',[])} if switched else {}
        # Before a club's line-up is out the new model prices the eleven it started in its last league match.
        projected={price_key(r)[:3]:r for r in forecast_payload.get('projected',[])} if switched else {}
        # The latest real quote of every bookmaker, kept apart: {bookmaker: {price key: row}}.
        quotes={}
        def keep(r):
            book=norm(r.get('bookmaker'))
            if not book: return
            held=quotes.setdefault(book,{})
            key=price_key(r)
            if (r.get('captured_at') or '')>(held.get(key,{}).get('captured_at') or ''): held[key]=r
        try:
            with (out/'goalscorer-live-comparison.csv').open(encoding='utf-8-sig',newline='') as handle:
                for r in csv.DictReader(handle): keep(r)
        except OSError: pass
        # A real quote is still useful when model identity/history is missing.
        for r in raw_quotes: keep(r)
        # The orders the site publishes, including those saved in the admin.
        hierarchy=ORDERS.load_orders(root)[league]
        for f in lineup_payload.get('fixtures',[]):
            kickoff=instant(f.get('kickoff_utc'))
            if not kickoff or not now-timedelta(hours=4)<=kickoff<=now+timedelta(days=3): continue
            sheet=CHECK.sheet_for(sheets,league,f)
            feed_sheet=CHECK.sheet_for(feed,league,f)
            hub_sheet=CHECK.sheet_for(statshub,league,f)
            verdict, conflicts, alternate=CHECK.consensus(f,sheet,feed_sheet,hub_sheet,identities=identities)
            if alternate:
                f=CHECK.apply_alternate(f,alternate)
            # The model prices this eleven before PitchAPI's positions are drawn on it. The positions add a formation
            # to the same names, so a price for either form is a price for the eleven shown.
            eleven=fingerprint(f)
            # A confirmed eleven from a source without positions takes them from PitchAPI's sheet when the names agree.
            if sheet and sheet.get('fixture_id') in (None,f.get('fixture_id')) and CHECK._confirmed_sheet(sheet,CHECK._sheet_players(sheet)):
                f=CHECK.with_sheet_positions(f,sheet,sorted(CHECK.matching_sides(f,sheet,'PitchAPI',identities)))
            # Two other sources confirmed the eleven but PitchAPI only has its predicted sheet: its codes, newcomers
            # placed in the spot of the player they replaced, shown as estimated until PitchAPI confirms.
            elif verdict==CHECK.AGREED and sheet and sheet.get('fixture_id') in (None,f.get('fixture_id')):
                f=CHECK.with_predicted_positions(f,sheet,CHECK.SIDES)
            if verdict==CHECK.AGREED:
                captured_shapes=FORMATIONS.for_fixture(saved_formations,league,f)
                feed_shapes={**saved_feed_formations(f),
                             **{s:v for s,v in _sheet_formations(f,feed_sheet,'private feed',identities).items() if v}}
                pitch_shapes=_sheet_formations(f,sheet,'PitchAPI',identities)
            verdicts[verdict]+=1
            disputed+=bool(conflicts)
            for left,right,count in conflicts:
                print(f"Confirmed XI disagreement for {league} {f['home_team']} v {f['away_team']} "
                      f"at {f['kickoff_utc']}: {left} and {right} differ by {count} starters.")
                unmatched+=count
            projection=projected.get(price_key(f)[:3])
            source=None
            if projection:
                missing=[side for side in ('home','away') if len(f.get(side+'_players') or [])!=11]
                if missing and all(side in (projection.get('lineup_source') or {}) for side in missing):
                    f=dict(f,lineup_type=f.get('lineup_type') if len(missing)<2 and f.get('lineup_type')!='pending' else 'predicted',
                           **{side+key:projection[side+key] for side in missing for key in ('_players','_starters','_formation') if side+key in projection})
                    source=projection['lineup_source'][missing[0]] if len(missing)==2 else 'partly_'+projection['lineup_source'][missing[0]]
            # The API supplies fixture-wide scorer names without player_team.
            # Resolve against BOTH lineups, rejecting any name shared by two players.
            fixture_prefix=price_key(f)[:3]
            roster=[(name,f.get(side+'_team','')) for side in ('home','away') for name in f.get(side+'_players',[])]
            names=[name for name,_ in roster]
            fixture_quotes={}
            for book,held in quotes.items():
                # Only this fixture's rows, grouped by club so each starter is matched within one squad.
                by_team={}
                for key,row in held.items():
                    if key[:3]==fixture_prefix and key[3]: by_team.setdefault(key[:-1],{})[key[-1]]=row
                for key,row in held.items():
                    if key[:3]!=fixture_prefix or key[3]: continue
                    matched=best_name_match(row.get('canonical_player_name') or row.get('player_name',''),names)
                    owners=[team for name,team in roster if matched and norm(name)==norm(matched)]
                    if len(owners)!=1: continue
                    squad=by_team.setdefault((*fixture_prefix,norm(team_key(owners[0]))),{})
                    if (row.get('captured_at') or '')>(squad.get(norm(matched),{}).get('captured_at') or ''):
                        squad[norm(matched)]=row
                fixture_quotes[book]=by_team
            def quoted(book,key,name):
                same_team=fixture_quotes.get(book,{}).get(key[:-1],{})
                quote=same_team.get(key[-1],{})
                if not quote:
                    # Use the same ambiguity-rejecting name matcher as the model.
                    match=best_name_match(name,[v.get('canonical_player_name') or v.get('player_name','') for v in same_team.values()])
                    quote=next((v for v in same_team.values() if match and match==(v.get('canonical_player_name') or v.get('player_name'))),{})
                return quote
            shown={eleven,fingerprint(f)}
            teams=[]
            for side in ('home','away'):
                team=f.get(side+'_team','')
                names=f.get(side+'_players',[])
                entries={norm(e.get('name')):e for e in f.get(side+'_starters',[])}
                starters=[dict(entries.get(norm(n),{}),name=n) for n in names]
                duty=penalty_transfer_info(ORDERS.club_order(hierarchy,team),names)
                players=[]
                for index,e in enumerate(starters):
                    name=e.get('name','')
                    key=price_key(dict(f,player_team=team,player_name=name))
                    model=forecasts.get(key,{})
                    if not model:
                        team_models=[v for k,v in forecasts.items() if k[:-1]==key[:-1]]
                        matched_model=best_name_match(name,[v.get('player_name','') for v in team_models], minimum_score=94)
                        matches=[v for v in team_models if matched_model and v.get('player_name')==matched_model]
                        model=matches[0] if len(matches)==1 else {}
                    # An older price for another eleven can sit beside the current one: take the one for this eleven.
                    model=next((v for v in reversed(forecast_rows.get(price_key(model),[])) if v.get('lineup_fingerprint') in shown),model) if model else model
                    quote=quoted('bet365',key,name)
                    # Every bookmaker's latest pre-kickoff price for this starter, highest first.
                    listed=[]
                    for book in fixture_quotes:
                        offer=quoted(book,key,name)
                        price=number(offer.get('odds_decimal'));seen=instant(offer.get('captured_at'))
                        if price is not None and price>1 and seen and seen<=now and seen<kickoff:
                            listed.append(dict(bookmaker=str(offer.get('bookmaker') or '').strip(),decimal=price,capturedAt=offer.get('captured_at')))
                    listed.sort(key=lambda offer:(-offer['decimal'],offer['bookmaker']))
                    p=number(model.get('probability'))
                    valid=model.get('lineup_fingerprint') in shown and model.get('allocation_status') in {'confirmed_roster','expected_roster','estimated_roster'} and model.get('method') in {'model','fallback'}
                    limited=bool(model.get('limited_data') or model.get('context_only_prior') or model.get('method')=='fallback')
                    if not valid or model.get('trust_tier') == 'T3' or p is None or not 0<p<1: p=None
                    odds=number(quote.get('odds_decimal'))
                    if odds is not None and odds<=1: odds=None
                    capture=instant(quote.get('captured_at'))
                    changed=instant(f.get('changed_at'))
                    fresh=bool(capture and timedelta(0)<=now-capture<=PRICE_HOLD and now<kickoff and (not changed or capture>=changed))
                    model_time=instant(model.get('generated_at') or forecast_payload.get('generated_at'))
                    if model_time and model_time>=kickoff: p=None
                    compared=bool(p and odds and odds<=VALUE_MAX_ODDS and 1/p<=VALUE_MAX_ODDS+1e-9 and fresh and kickoff>now and not limited)
                    reason = None if p else ('Goalkeepers are not priced by this outfield model.' if e.get('role_group')=='GK' else
                        NOT_PRICED.get(not_priced.get(fixture_prefix),NO_PRICE_YET)[1] if switched and not model else
                        'Player history could not be matched.' if not model else
                        'The squad could not be fully resolved.' if model.get('allocation_status')=='incomplete_roster' else
                        'Waiting for a forecast matching the latest lineup.')
                    active=best_name_match(name,[duty.get('active_taker','')]) is not None
                    players.append(dict(id=str(e.get('player_id') or norm(name)),name=name,number=e.get('shirt_number'),
                        role=e.get('role_group') or '',lineIndex=e.get('line_index'),positionId=e.get('position_id'),slotIndex=e.get('slot_index'),
                        photoUrl=f"https://images.fotmob.com/image_resources/playerimages/{e['player_id']}.png" if str(e.get('player_id','')).isdigit() else None,
                        modelProbability=p,fairOdds=round(1/p,2) if p else None,bookmakerOdds=odds,
                        priceCapturedAt=quote.get('captured_at') or None,priceFresh=fresh,atgPrices=listed,
                        gapPp=round(100*(p-1/odds),2) if compared else None,
                        modelEvPct=round(100*(p*odds-1),2) if compared else None,
                        expectedMinutes=number(model.get('expected_minutes')),penaltyActive=active,
                        penaltyInheritedFrom=duty.get('inherited_from') if active and duty.get('penalty_transfer') else None,
                        modelVersion=model.get('model_version'),modelGeneratedAt=model_time.isoformat() if model_time else None,
                        inputThrough=model.get('input_through') if p else None,
                        # The new model's own data check: its club's last played match, and when that was checked.
                        latestClubMatch=model.get('latest_club_match') if p else None,
                        historyCheckedAt=model.get('history_checked_at') if p else None,
                        pricingStatus=('limited_data' if limited else 'available') if p else 'goalkeeper_unpriced' if e.get('role_group')=='GK' else 'awaiting_model',
                        pricingReason=('Estimate uses limited player history or a positional baseline; no value gap is published.' if limited and p else reason),
                        bookmakerStatus='quoted' if odds else 'not_in_feed',
                        bookmakerReason=None if odds else 'No matched Bet365 anytime-goalscorer quote in the latest captured feed.',
                        historyMatches=model.get('history_matches'), rateBasis=model.get('rate_basis')))
                team_logos=logos.get(league,{}).get('teams',{})
                logo=next((v.get('logo_path') for k,v in team_logos.items() if norm(k)==norm(team) or norm(v.get('fotmob_name'))==norm(team)),None)
                kit=kits.get(norm(team),{})
                shape=f.get(side+'_formation','')
                formation_source=None
                if verdict==CHECK.AGREED and any(e.get('position_source')=='PitchAPI' for e in f.get(side+'_starters',[])):
                    # Positions came from PitchAPI's sheet, so its shape is the one drawn.
                    shape,formation_source=f.get(side+'_formation',''),'pitchapi'
                elif verdict==CHECK.AGREED and any(e.get('position_source')=='PitchAPI estimated' for e in f.get(side+'_starters',[])):
                    shape,formation_source=f.get(side+'_formation',''),'pitchapi-estimated'
                elif verdict==CHECK.AGREED:
                    shape,formation_source=next(((value, name) for value,name in (
                        (captured_shapes.get(side),'fotmob'), (feed_shapes.get(side),'feed'),
                        (pitch_shapes.get(side),'pitchapi'),
                        (FORMATIONS.formation(shape) if not alternate else '', 'lineup'),
                    ) if value), ('', None))
                teams.append(dict(name=team,formation=shape,formationSource=formation_source,players=players,logoPath=logo,
                    primaryColor=kit.get('primary'),secondaryColor=kit.get('secondary'),
                    substitutes=f.get(side+'_subs',[]),activePenaltyTaker=duty.get('active_taker') or None,
                    penaltyInheritedFrom=duty.get('inherited_from') if duty.get('penalty_transfer') else None,
                    lineupComplete=len(players)==11 and len({norm(p['name']) for p in players})==11))
            has_price=any(player['modelProbability'] for team in teams for player in team['players'])
            fixtures.append(dict(id=fixture_id(league,f),league=league,competition=label,
                lineupSource=source,
                modelNotPriced=None if has_price else NOT_PRICED.get(not_priced.get(fixture_prefix),NO_PRICE_YET)[0],
                kickoffUtc=kickoff.isoformat(),date=kickoff.astimezone(ZoneInfo('Europe/London')).date().isoformat(),
                lineupStatus='confirmed' if verdict==CHECK.AGREED else 'expected' if verdict==CHECK.DIFFERENT or f.get('lineup_type') in ('standard','predicted') else 'pending',
                lineupObservedAt=f.get('observed_at'),lineupChangedAt=f.get('changed_at'),teams=teams,
                positionsEstimated=any(t['formationSource']=='pitchapi-estimated' for t in teams)))
    if fixtures: print(CHECK.summary(verdicts,unmatched,disputed=disputed))
    return dict(schemaVersion=1,generatedAt=now.isoformat(),referenceBookmaker='Bet365',
                leaguesCovered=list(LEAGUES.values()),fixtures=sorted(fixtures,key=lambda f:f['kickoffUtc']))

def model_totals(payload):
    """What the run log says about the board's model prices: how many, from which model, and why any are missing."""
    fixtures=payload['fixtures']
    priced=[p for f in fixtures for t in f['teams'] for p in t['players'] if p.get('modelProbability')]
    return dict(fixtures=len(fixtures),fixtures_priced=sum(not f.get('modelNotPriced') for f in fixtures),players_priced=len(priced),
        players_on_limited_history=sum(p.get('pricingStatus')=='limited_data' for p in priced),
        players_without_history=sum(p.get('rateBasis')=='role_baseline' for p in priced),
        old_model_rows=sum(not str(p.get('modelVersion') or '').startswith('goalscorer_v3') for p in priced),
        not_priced=dict(Counter(f['modelNotPriced'] for f in fixtures if f.get('modelNotPriced'))))

def record_daily_board(payload, root=ROOT):
    """Freeze the first fresh official comparison per player, including negative EV.

    These are unit-stake evaluation records, not recommendations or placed bets.
    They stay separate from the previous top-five selection policy.
    """
    # Recorded as before, on our own source's confirmed line-up: the cross-check changes what the board shows,
    # not which comparisons are recorded (a player who does not start is void at settlement).
    official=board_confirmed_ids(root)
    for league in LEAGUES:
        path=root/'data/goalscorer'/f'fair-odds-daily-{league}.csv'
        rows=[]
        if path.exists():
            with path.open(encoding='utf-8-sig',newline='') as handle: rows=list(csv.DictReader(handle))
        seen={(r['date'],r['match'],r['team'],r['player']) for r in rows}
        added=0
        for f in payload['fixtures']:
            if f['league']!=league or not (f['lineupStatus']=='confirmed' or f['id'] in official): continue
            for team in f['teams']:
                if not team['lineupComplete']: continue
                for p in team['players']:
                    if p.get('gapPp') is None: continue
                    key=(f['date'],f"{f['teams'][0]['name']} vs {f['teams'][1]['name']}",team['name'],p['name'])
                    if key in seen: continue
                    rows.append(dict(date=key[0],match=key[1],team=key[2],player=key[3],kickoff=f['kickoffUtc'],
                        home_team=f['teams'][0]['name'],away_team=f['teams'][1]['name'],competition=f['competition'],
                        signal_type='fair_odds_daily_board',tracking_tier='first_official_comparison',
                        player_id=p['id'],market_player_name=p['name'],model_p_atgs=p['modelProbability'],
                        model_fair_odds=p['fairOdds'],model_version=p['modelVersion'],model_calibration_version='raw',
                        best_bookmaker='Bet365',best_bookmaker_odds=p['bookmakerOdds'],ev=p['modelEvPct']/100,
                        captured_at=p['priceCapturedAt'],compared_at=p['modelGeneratedAt'],recorded_at=payload['generatedAt'],
                        recommended_stake_units='0',evaluation_stake_units='1',public_action='comparison_only',
                        public_policy_reason='daily_first_official_v1',super_sub_contract_verified='0',
                        super_sub_tracking_policy='bet365_automatic_20260909',
                        settled='',goals_scored='',bet_outcome='',settled_at='',pnl_units='',settlement_note=''))
                    seen.add(key);added+=1
        if added:
            path.parent.mkdir(parents=True,exist_ok=True)
            fields=list(dict.fromkeys(k for row in rows for k in row))
            with path.open('w',encoding='utf-8',newline='') as handle:
                writer=csv.DictWriter(handle,fieldnames=fields);writer.writeheader();writer.writerows(rows)

def write_board(output=None, record=True):
    output=output or ROOT/'public/fair-odds-lab/daily-board.json'
    now=datetime.now(timezone.utc)
    hold_quotes(ROOT,now)
    payload=build_board(now=now)
    if record and records_daily_comparisons(ROOT): record_daily_board(payload)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(payload,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    print(f'Daily Lab: {len(payload["fixtures"])} fixtures -> {output}')
    print('Model prices: '+json.dumps(dict(model_totals(payload),new_model_only=board_uses_new_model(ROOT)),sort_keys=True))
    for f in payload['fixtures']:
        players=[p for t in f['teams'] for p in t['players']]
        priced=sum(p['bookmakerOdds'] is not None for p in players)
        listed=sum(bool(p['atgPrices']) for p in players)
        print(f"  Bet365 coverage: {f['date']} {f['teams'][0]['name']} vs {f['teams'][1]['name']}: {priced}/{len(players)} players; any bookmaker: {listed}/{len(players)}")

if __name__=='__main__': write_board()
