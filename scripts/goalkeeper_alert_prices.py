"""Build the Telegram comparison for one keeper saves contract from existing captures."""
import gzip
import html
import json
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from football_grosvenor import team_key
from goalkeeper_price_selection import contract_key, current_offers, normalized, number, stamp
from moviodds_gk_verification import reconcile
from moviodds_prices import soccer_target_matches
from paddy_keeper_prices import matching_paddy_prices


MAX_AGE = timedelta(minutes=10)
COMPETITIONS = {'serie-a': 'italy-serie-a', 'bundesliga': 'germany-bundesliga',
                'epl': 'england-premier-league', 'la-liga': 'spain-la-liga',
                'ligue-1': 'france-ligue-1'}


from goalkeeper_quote_integrity import display_quote


def read_capture(path):
    try:
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, EOFError):
        return {}


def load_sources(folder):
    aerial = folder.parent / 'aerial'
    try:
        status = json.loads((folder / 'gk-saves-capture-status.json').read_text(encoding='utf-8'))
        paddy = status.get('paddy_keeper_comparison') if isinstance(status, dict) else []
    except (OSError, ValueError):
        paddy = []
    return (read_capture(folder / 'moviodds-direct-latest.json.gz'),
            read_capture(aerial / 'calendar.json.gz'), read_capture(aerial / 'heights.json.gz'),
            paddy if isinstance(paddy, list) else [])


def fixture_team_ids(row, calendar, now):
    kickoff = stamp(row.get('kickoff_at'))
    observed = stamp(calendar.get('observed_at'))
    if not observed or observed > now or not kickoff:
        return {}
    matches = [m for m in calendar.get('fixtures', []) if stamp(m.get('date')) == kickoff
               and all(team_key(m.get(s)) == team_key(row.get(s + '_team'))
                       and m.get(s + '_id') and m.get(s) for s in ('home', 'away'))]
    if len(matches) != 1:
        return {}
    return {s: str(matches[0][s + '_id']) for s in ('home', 'away')}


def club_for(player, roster, now):
    clubs = set()
    for member in roster.values():
        if normalized(member.get('name')) != normalized(player):
            continue
        observed = stamp(member.get('club_observed_at'))
        if (observed and timedelta(0) <= now-observed <= timedelta(days=90)
                and member.get('club_source_sha256') and member.get('team_id')
                and (member.get('role_group') == 'keepers' or member.get('positions') == 'GK')):
            clubs.add((str(member.get('id')), str(member['team_id'])))
    return next(iter(clubs))[1] if len(clubs) == 1 else None


def unconfirmed_keeper_sides(held, calendar, roster, now, max_age=timedelta(hours=12)):
    """Bet365 lists one keeper per team: the expected starter (Simone, 11 Dec 2026).

    held: shown-only Bet365 keeper rows (bet365-unconfirmed-latest.json). Each listed name is
    mapped to his club by our roster and to a side by this exact fixture's club ids. An event
    resolves only when every listed keeper maps into the two clubs, one per side.
    """
    events = {}
    for row in held:
        captured = stamp(row.get('captured_at'))
        kickoff = stamp(row.get('kickoff_at'))
        if (str(row.get('bookmaker') or 'Bet365') != 'Bet365' or not captured or not kickoff or kickoff <= now
                or not timedelta(0) <= now - captured <= max_age or not display_quote(row)):
            continue
        events.setdefault(str(row['event_id']), (row, set()))[1].add(str(row['player']).strip())
    resolved = {}
    for event_id, (row, names) in events.items():
        ids = fixture_team_ids(row, calendar, now)
        if len(set(ids.values())) != 2:
            continue
        clubs = {name: club_for(name, roster, now) for name in names}
        if not set(clubs.values()) <= set(ids.values()) or None in clubs.values():
            continue
        for side, club in ids.items():
            keepers = [name for name, c in clubs.items() if c == club]
            if len(keepers) == 1:
                resolved[event_id, keepers[0]] = side
    return resolved


def listed_keeper_sides(rows, sources, now):
    """Map each uniquely listed keeper to the club in this exact upcoming match."""
    from goalkeeper_quote_integrity import verified_quote
    from moviodds_prices import fresh
    packet, calendar, roster = sources[:3]
    named = {}
    for row in rows:
        if row.get('bookmaker')!='Bet365' or not fresh(row.get('captured_at'),now) or not verified_quote(row):
            continue
        proof=json.loads(row['quote_verification'])
        if proof.get('version')=='keeper_display_cell_v1':
            named.setdefault((str(row['event_id']),row['player']),set()).add(proof['venue'])
    displayed = {key:next(iter(sides)) for key,sides in named.items() if len(sides)==1}
    raw = packet.get('raw') or {}
    if raw.get('site') != 'com':
        return displayed
    contexts = {}
    for row in rows:
        if (row.get('bookmaker') == 'Bet365' and verified_quote(row)
                and fresh(row.get('captured_at'),now)):
            if json.loads(row['quote_verification']).get('version') != 'keeper_display_cell_v1':
                contexts[str(row['event_id'])] = row
    resolved = {}
    for event_id,row in contexts.items():
        ids = fixture_team_ids(row, calendar, now)
        if len(set(ids.values())) != 2:
            continue
        target = dict(home=row['home_team'],away=row['away_team'],date=row['kickoff_at'],
                      league=COMPETITIONS.get(row['league'],row['league']))
        matches = [m for m in raw.get('matches',[]) if soccer_target_matches(m,target)]
        if len(matches) != 1:
            continue
        match = matches[0]
        proof = json.loads(row['quote_verification'])
        status = (match.get('group_status') or {}).get('177703') or {}
        if (str(match['id']) != proof['fixture_id'] or match.get('in_play') is not False
                or match.get('suspended') or match.get('removed') or status.get('stale') or status.get('suspended')
                or status.get('removed') or not fresh(status.get('polled_at'),now)):
            continue
        names = {q['line'] for q in match.get('quotes',[]) if str(q.get('group_id'))=='177703'
                 and q.get('line') and not q.get('removed')}
        sides = {name:club_for(name,roster,now) for name in names}
        if set(sides.values()) == set(ids.values()):
            for side,club in ids.items():
                keepers = [name for name in names if sides[name] == club]
                if len(keepers) == 1:
                    resolved[event_id, keepers[0]] = side
    return {**resolved,**displayed}


def listed_prices(row, packet, team_ids, roster, now):
    # The receipt binds the two raw reads to the internal event. Check orientation,
    # competition and kickoff again before using any player ladder.
    raw = packet.get('raw') or {}
    if row.get('side') != 'over' or raw.get('site') != 'com':
        return []
    links = [r for r in (packet.get('receipt') or {}).get('goalkeeper_fixture_coverage', [])
             if str(r.get('event_id')) == str(row.get('event_id')) and r.get('source_event_id')]
    if len(links) != 1:
        return []
    fixture = str(links[0]['source_event_id'])
    target = dict(home=row.get('home_team'), away=row.get('away_team'), date=row.get('kickoff_at'),
                  league=COMPETITIONS.get(row.get('league'), row.get('league')))
    boards = [b for b in raw.get('matches', []) if str(b.get('id')) == fixture
              and soccer_target_matches(b, target)]
    live = (packet.get('goalkeeper_live_responses') or {}).get(fixture)
    if len(boards) != 1 or not live:
        return []
    board = boards[0]
    if board.get('in_play') is not False or board.get('suspended') or board.get('removed'):
        return []
    quotes, _ = reconcile(board, live, row['event_id'], now, display_only=True)
    if not quotes:
        return []
    observed = min(stamp(b['group_status']['177703']['polled_at']) for b in (board, live))
    scope = row.get('contract_scope') or 'named_player'
    team_contract = scope.startswith('team_goalkeeper_') and row.get('alert_model') != 'keeper_watch_v1'
    team_id = team_ids.get(scope.removeprefix('team_goalkeeper_'))
    prices = []
    for quote in quotes:
        if float(quote['handicap']) != number(row.get('line')):
            continue
        name = quote['line']
        if team_contract:
            club = club_for(name, roster, now)
            if team_id and club:
                if club != team_id:
                    continue
            elif not (row.get('identity_basis') in ('same_fixture_lineup_side','same_event_bet365_and_lineup_side')
                      and normalized(name) == normalized(row.get('goalkeeper'))):
                continue
        elif normalized(name) != normalized(row.get('goalkeeper')):
            continue
        prices.append(dict(bookmaker='Bet365', goalkeeper=name, odds=float(quote['odds_dec']),
                           captured_at=observed.isoformat(), contract_scope='named_player',
                           observed_only=live.get('source') == 'cache'))
    return prices


def paired_prices(row, offers, now, sources):
    kickoff = stamp(row.get('kickoff_at'))
    key = contract_key(row)
    fair = number(row.get('fair_odds'))
    if not key or not kickoff or kickoff <= now or fair is None or fair <= 1:
        return []
    packet, calendar, roster = sources[:3]
    team_ids = fixture_team_ids(row, calendar, now)
    venue = row.get('venue') or str(row.get('contract_scope') or '').removeprefix('team_goalkeeper_')
    if venue not in team_ids:
        club = club_for(row.get('goalkeeper'), roster, now)
        venue = next((s for s, team in team_ids.items() if team == club), None)
    quotes = []
    leagues = set()
    for offer in current_offers(offers, now):
        if offer['bookmaker'].casefold() == 'paddy power':
            continue  # Use the fresh full-match snapshot, including the bookmaker update time.
        other = contract_key(offer)
        if (other[0] != key[0] or other[2:] != key[2:] or stamp(offer.get('kickoff_at')) != kickoff
                or now-stamp(offer['captured_at']) > MAX_AGE
                or any(team_key(offer.get(s)) != team_key(row.get(s)) for s in ('home_team','away_team'))):
            continue
        scope = offer.get('contract_scope') or 'named_player'
        same_team_market = venue in ('home', 'away') and scope == 'team_goalkeeper_' + venue
        named_on_team = (offer['bookmaker']=='Bet365' and offer.get('venue')==venue
                         and scope=='named_player' and row.get('contract_scope')=='team_goalkeeper_'+str(venue)
                         and row.get('identity_basis')=='bookmaker_team_side'
                         and json.loads(offer.get('quote_verification') or '{}').get('version')=='keeper_display_cell_v1')
        if other != key and not same_team_market and not named_on_team:
            continue
        if scope.startswith('team_goalkeeper_') and venue in ('home','away') and not same_team_market:
            continue
        view = ''
        if offer['bookmaker'] == 'Bet365':
            proof = json.loads(offer.get('quote_verification') or '{}')
            if proof.get('version') == 'keeper_display_cell_v1':
                if proof.get('market_view') != 'player_stats':
                    continue
                view = 'player_stats'
        quotes.append(dict(market_view=view, bookmaker=offer['bookmaker'], odds=float(offer['odds_decimal']),
                           goalkeeper=offer['goalkeeper'] if scope == 'named_player' else '',
                           contract_scope=scope, captured_at=offer['captured_at'], observed_only=False))
        if offer.get('league'):
            leagues.add(offer['league'])
    # Compact Keeper Watch reports omit the league. Recover it from this
    # fixture's exact current contract instead of guessing by club name.
    context = row
    if not row.get('league') and len(leagues) == 1:
        context = {**row, 'league':next(iter(leagues))}
    quotes += listed_prices(context, packet, team_ids, roster, now)
    groups = {}
    for q in quotes:
        identity = (q['bookmaker'].casefold(), q['contract_scope'], normalized(q['goalkeeper']))
        groups.setdefault(identity, []).append(q)
    unique = []
    for group in groups.values():
        if max(q['odds'] for q in group)-min(q['odds'] for q in group) > .0001:
            continue
        unique.append(min(group, key=lambda q:q['observed_only']))
    if not {'bet365','grosvenor'} <= {q['bookmaker'].casefold() for q in unique}:
        return []
    if len(sources) > 3:
        names = {normalized(q['goalkeeper']) for q in unique if q['bookmaker'].casefold() == 'bet365' and q['goalkeeper']}
        team_side = str(row.get('contract_scope') or '').removeprefix('team_goalkeeper_')
        paddy = matching_paddy_prices(row, sources[3], names, team_side if team_side in ('home','away') else venue, now)
        by_contract = {}
        for q in paddy:
            by_contract.setdefault((q['contract_scope'], normalized(q['goalkeeper'])), []).append(q)
        for group in by_contract.values():
            if len({q['odds'] for q in group}) == 1:
                unique.append(max(group, key=lambda q:stamp(q['captured_at'])))
    return sorted(unique, key=lambda q:(-q['odds'], q['bookmaker'], q['goalkeeper']))


GENERIC_KEEPERS = {'home goalkeeper', 'away goalkeeper', ''}
_PLAIN = str.maketrans({'ł': 'l', 'Ł': 'L', 'ø': 'o', 'Ø': 'O', 'đ': 'd', 'Đ': 'D', 'ß': 'ss', 'æ': 'ae', 'Æ': 'AE'})


def keeper_name(value):
    """Name for matching across feeds: Bet365 writes Lukasz where our map has Łukasz."""
    return normalized(str(value or '').translate(_PLAIN))


def unconfirmed_comparison(row, held, sources, now, max_age=timedelta(hours=12)):
    """Odds comparison for a signal with no verified Bet365 pair (Simone, 11 Dec 2026).

    The tracked price leads; Bet365's MoviOdds price for the same keeper and line is added as an
    unconfirmed feed quote, plus Paddy Power when it has a fresh matching price. Empty when Bet365
    has nothing fresh for this keeper, so the plain message is kept.
    """
    kickoff = stamp(row.get('kickoff_at'))
    if not held or not kickoff or kickoff <= now:
        return []
    try:
        line = float(row['line'])
    except (KeyError, TypeError, ValueError):
        return []
    scope = str(row.get('contract_scope') or '')
    team_side = scope.removeprefix('team_goalkeeper_') if scope.startswith('team_goalkeeper_') else None
    keeper = str(row.get('goalkeeper') or '').strip()
    side = str(row.get('side') or '').casefold()
    if keeper.casefold() in GENERIC_KEEPERS:
        if team_side not in ('home', 'away'):
            return []
        sides = unconfirmed_keeper_sides(held, sources[1], sources[2], now, max_age)
        names = {keeper_name(n) for (event, n), side in sides.items() if event == str(row.get('event_id')) and side == team_side}
    else:
        names = {keeper_name(keeper)}
    latest = {}
    for q in held:
        captured = stamp(q.get('captured_at'))
        odds = number(q.get('odds_decimal'))
        try:
            same_line = float(q.get('line')) == line
        except (TypeError, ValueError):
            same_line = False
        if (str(q.get('event_id')) != str(row.get('event_id')) or stamp(q.get('kickoff_at')) != kickoff or not same_line
                or str(q.get('side') or 'over').casefold() != side or str(q.get('bookmaker') or 'Bet365') != 'Bet365'
                or not captured or not timedelta(0) <= now - captured <= max_age or keeper_name(q.get('player')) not in names
                or odds is None or odds <= 1 or not display_quote(q)):
            continue
        name = keeper_name(q.get('player'))
        if name not in latest or captured > stamp(latest[name]['captured_at']):
            latest[name] = dict(market_view='', bookmaker='Bet365', odds=odds,
                                goalkeeper=str(q.get('player')).strip(), contract_scope='named_player',
                                captured_at=q['captured_at'], observed_only=True)
    if len(latest) != 1:
        return []
    bet365 = next(iter(latest.values()))
    tracked = dict(market_view='', bookmaker=str(row.get('bookmaker') or 'Grosvenor'), odds=float(row['odds_decimal']),
                   goalkeeper='' if team_side else keeper, contract_scope=scope or 'named_player',
                   captured_at=row.get('captured_at'), observed_only=False)
    quotes = [tracked, bet365]
    if len(sources) > 3:
        paddy = matching_paddy_prices(row, sources[3], {normalized(bet365['goalkeeper'])}, team_side, now)
        if len({q['odds'] for q in paddy}) == 1:
            quotes.append(max(paddy, key=lambda q: stamp(q['captured_at'])))
    return sorted(quotes, key=lambda q: (-q['odds'], q['bookmaker'], q['goalkeeper']))


def display_with_latest_bet365(row, verified, held, sources, now):
    """Use newer same-keeper held odds for display while retaining their quote status."""
    observed = unconfirmed_comparison(row, held, sources, now)
    if not observed or not verified:
        return observed if observed else verified
    latest = next(q for q in observed if q["bookmaker"].casefold() == "bet365")
    same_keeper = [q for q in verified if q["bookmaker"].casefold() == "bet365"
                   and keeper_name(q["goalkeeper"]) == keeper_name(latest["goalkeeper"])]
    if not same_keeper or any(stamp(q["captured_at"]) >= stamp(latest["captured_at"]) for q in same_keeper):
        return verified
    return sorted([q for q in verified if q not in same_keeper] + [latest],
                  key=lambda q: (-q["odds"], q["bookmaker"], q["goalkeeper"]))


def format_prices(row, *, rich=True):
    quotes = row['display_prices']
    push = number(row.get('push_probability')) or 0
    win = number(row.get('model_probability'))
    if win is None:
        win = (1-push)/float(row['fair_odds'])
    lines = []
    best = max(q['odds'] for q in quotes)
    for q in quotes:
        name = q['goalkeeper'] or 'team keeper'
        price = f"{q['odds']:.3f}"
        if price.endswith('0'):
            price = price[:-1]
        ev = 100*(win*q['odds']+push-1)
        label = ' · best price' if abs(q['odds']-best) < .000001 else ''
        if q['observed_only']:
            label += ' · unconfirmed feed quote'
        book = q['bookmaker']
        if book == 'Bet365' and q.get('market_view') == 'player_stats':
            book = 'Bet365 (Player Stats → Goalkeeper Saves)'
            name += f" · {int(float(row['line']) + .5)}+"
        if rich:
            book, name, price = html.escape(book), html.escape(name), f'<b>{price}</b>'
        observed = stamp(q['captured_at']).astimezone(ZoneInfo('Europe/London')).strftime('%H:%M')
        lines.append(f"{book} · {name} · {price} · EV {ev:+.1f}%{label} · {observed} UK")
    if all(q['bookmaker'].casefold() != 'paddy power' for q in quotes):
        lines.append('Paddy Power · no fresh matching odds')
    return '\n'.join(lines)+'\n'
