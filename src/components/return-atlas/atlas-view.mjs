// One description of "what is being looked at", shared by the filters, the link and the share card.
import { ODDS_BANDS, ROUNDS, resolveOddsRange, oddsRangeLabel } from './returns-core.mjs';

const common = {year:'all', surface:'all', side:'player', oddsRange:'all', oddsMin:'', oddsMax:'', tier:'all', round:'all', tournament:'all'};
export const RANKING_DEFAULTS = {...common, role:'favourite', minimum:30, search:'', sort:'roi', direction:'desc', activity:'recent'};
export const RECORD_DEFAULTS = {...common, role:'all', opponent:'all'};

export const SURFACES = {'outdoor-hard':'Outdoor hard', clay:'Clay', grass:'Grass', 'indoor-hard':'Indoor hard'};
export const TIERS = {slam:'Grand Slams', masters:'Masters 1000', finals:'ATP Finals', tour:'ATP 250 and 500', challenger:'Challenger'};
export const MINIMUMS = [0, 5, 10, 30, 50, 100];
const SORTS = ['roi', 'winsAbove', 'profit', 'bets', 'name'];
export const LINK_KEYS = ['player', 'compare', 'year', 'surface', 'role', 'side', 'odds', 'min', 'players', 'sort', 'level', 'round', 'event', 'vs'];

export function viewToQuery(view, defaults) {
  const query = new URLSearchParams(), differs = key => key in defaults && String(view[key]) !== String(defaults[key]);
  for (const [key, name] of [['year','year'], ['surface','surface'], ['role','role']]) if (differs(key)) query.set(name, view[key]);
  if (differs('side')) query.set('side', 'against');
  if (view.oddsRange === 'custom') { if (view.oddsMin || view.oddsMax) query.set('odds', `${view.oddsMin}~${view.oddsMax}`); }
  else if (differs('oddsRange')) query.set('odds', view.oddsRange);
  if (differs('minimum')) query.set('min', view.minimum);
  if (differs('activity')) query.set('players', view.activity);
  if (differs('sort') || differs('direction')) query.set('sort', (view.direction === 'asc' ? '-' : '') + view.sort);
  for (const [key, name] of [['tier','level'], ['round','round'], ['tournament','event'], ['opponent','vs']]) if (differs(key)) query.set(name, view[key]);
  return query;
}

// Links are typed, shortened and edited by people: anything unknown is ignored, never shown.
export function queryToView(search, {players, years, tiers = TIERS}) {
  const query = new URLSearchParams(search), view = {};
  const take = (name, key, valid) => { const value = query.get(name); if (value !== null && valid(value)) view[key] = value; };
  take('year', 'year', v => v === 'last12' || years.map(String).includes(v));
  take('surface', 'surface', v => Object.hasOwn(SURFACES, v));
  take('role', 'role', v => ['favourite', 'underdog', 'all'].includes(v));
  if (query.get('side') === 'against') view.side = 'opponent';
  const odds = query.get('odds');
  if (odds && ODDS_BANDS.some(band => band.id === odds)) view.oddsRange = odds;
  else if (odds?.includes('~')) {
    const [oddsMin, oddsMax] = odds.split('~'), custom = {oddsRange:'custom', oddsMin, oddsMax};
    if ((oddsMin || oddsMax) && resolveOddsRange(custom)) Object.assign(view, custom);
  }
  if (query.has('min') && MINIMUMS.includes(Number(query.get('min')))) view.minimum = Number(query.get('min'));
  take('players', 'activity', v => ['recent', 'all'].includes(v));
  const sort = query.get('sort');
  if (sort && SORTS.includes(sort.replace(/^-/, ''))) Object.assign(view, {sort:sort.replace(/^-/, ''), direction:sort.startsWith('-') ? 'asc' : 'desc'});
  take('level', 'tier', v => Object.hasOwn(tiers, v));
  take('round', 'round', v => ROUNDS.some(round => round.id === v));
  take('event', 'tournament', v => /^[\p{L}\p{N}-]{2,60}$/u.test(v));
  take('vs', 'opponent', v => players.has(v));
  return view;
}

// A player link describes that player's record. It must not loosen the ranking behind it.
export function startingViews(search, {ids, ...known}) {
  const view = queryToView(search, known);
  return ids.length ? {ranking:{}, record:view} : {ranking:view, record:{}};
}

export function viewForScope(view, scope) {
  const lower = view.tournament.startsWith('c-');
  return {...view,
    tier: scope === 'Challenger' || (scope === 'ATP' && view.tier === 'challenger') ? 'all' : view.tier,
    tournament: (scope === 'ATP' && lower) || (scope === 'Challenger' && !lower) ? 'all' : view.tournament};
}

export const periodLabel = (year, range) => year === 'all' ? range : year === 'last12' ? 'Last 12 months' : String(year);

export function describeView(view, {events, name, range, tiers = TIERS}) {
  return [
    periodLabel(view.year, range),
    view.surface !== 'all' && SURFACES[view.surface],
    view.tier !== 'all' && tiers[view.tier],
    view.round !== 'all' && ROUNDS.find(round => round.id === view.round)?.label,
    view.tournament !== 'all' && (events?.get(view.tournament) ?? 'One tournament'),
    view.opponent && view.opponent !== 'all' && `vs ${name(view.opponent)}`,
    view.oddsRange !== 'all' && `Odds ${oddsRangeLabel(view)}`,
  ].filter(Boolean).join(' · ');
}
