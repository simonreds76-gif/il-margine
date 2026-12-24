import { METRICS, SURFACES, returns, rowsFor, startDate, summary } from './core.mjs';
import { scheduleSummary } from './context.mjs';
import { readMatchupResearch } from '../../../components/return-atlas/research-links.mjs';
import { normalise } from '../../../components/return-atlas/returns-core.mjs';

export const VIEW = { record: 'profiles', history: '24', surface: 'all', region: 'all', country: 'all', before: '' };
export const HISTORY = { 12: 'Last 12 months', 24: 'Last 24 months', 36: 'Last 36 months', archive: 'All years' };
// Shown when no tour match is coming up: pairs people look for, most meetings first.
export const RIVALRIES = [['Carlos Alcaraz', 'Jannik Sinner'], ['Novak Djokovic', 'Carlos Alcaraz'], ['Jannik Sinner', 'Daniil Medvedev'], ['Novak Djokovic', 'Rafael Nadal'], ['Alexander Zverev', 'Daniil Medvedev'], ['Stefanos Tsitsipas', 'Alexander Zverev']];

// The archive has only a code for these.
const COUNTRIES = { COL: 'Colombia', CZE: 'Czech Republic', DEN: 'Denmark', ECU: 'Ecuador', EGY: 'Egypt', EST: 'Estonia', FIN: 'Finland', HKG: 'Hong Kong', HUN: 'Hungary', IRL: 'Ireland', LAT: 'Latvia', LTU: 'Lithuania', LUX: 'Luxembourg', MAS: 'Malaysia', NOR: 'Norway', PER: 'Peru', POL: 'Poland', RSA: 'South Africa', RUS: 'Russia', SGP: 'Singapore', SLO: 'Slovenia', SVK: 'Slovakia', THA: 'Thailand', TPE: 'Chinese Taipei', TUN: 'Tunisia', TUR: 'Turkey', UKR: 'Ukraine', URU: 'Uruguay', UZB: 'Uzbekistan' };
export const countryName = country => country.name === country.code ? COUNTRIES[country.code] ?? country.code : country.name;

/** Every choice in the address. Two players always come first, as in links from the other tennis pages. */
export function viewToQuery(ids, view) {
  const query = new URLSearchParams({ player: ids[0], compare: ids[1] });
  for (const key of Object.keys(VIEW)) if (view[key] !== VIEW[key]) query.set(key, view[key]);
  return query;
}
export function viewFromQuery(search, data) {
  const query = new URLSearchParams(search), asked = readMatchupResearch(search, data.players), view = { ...VIEW, record: asked.mode, surface: asked.surface };
  const countries = new Set(data.countries.map(c => c.code)), regions = new Set(data.countries.map(c => c.region));
  if (Object.hasOwn(HISTORY, query.get('history') ?? '')) view.history = query.get('history');
  if (regions.has(query.get('region'))) view.region = query.get('region');
  if (countries.has(query.get('country'))) view.country = query.get('country');
  const before = query.get('before') ?? '';
  if (/^\d{4}-\d\d-\d\d$/.test(before) && before >= '1990-01-02' && before < data.asOf) view.before = before;
  return { ids: asked.ready ? asked.ids : null, missing: asked.missing, view };
}
/** Finds a player by the text in the box: "Jannik Sinner", with or without accents or country. */
export function findPlayer(players, text) {
  const wanted = normalise(text).replace(/\s*\([a-z]{3}\)\s*$/, '').trim(), found = players.filter(p => normalise(p.name) === wanted);
  return found.length === 1 ? found[0] : null;
}

const filtersOf = (view, data) => ({ asOf: view.before || data.asOf, months: view.history, surface: view.surface, region: view.region, country: view.country });
const day = value => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`));
const signed = (value, digits = 1) => `${value > 0 ? '+' : ''}${value.toFixed(digits)}`;

/** Everything the page shows for two players, worked out in one place. */
export function compare(data, pair, view) {
  const filters = filtersOf(view, data), both = [pair, [pair[1], pair[0]]], h2h = view.record === 'h2h';
  const rowsOf = (slot, change = {}) => rowsFor(data, both[slot][0], { ...filters, ...(h2h ? { opponent: both[slot][1] } : {}), ...change });
  const sides = [0, 1].map(slot => { const rows = rowsOf(slot); return { rows, stats: summary(rows), returns: returns(rows) }; });
  const everything = { asOf: data.asOf, months: 'archive', surface: 'all', region: 'all', country: 'all', opponent: pair[1] };
  const meetings = rowsFor(data, pair[0], everything), won = meetings.filter(m => m.won).length;
  const lately = pair.map(i => scheduleSummary(data.schedules?.[i], filters.asOf, data.context, data.context?.mapped?.[i] !== false));

  const line = (label, values, { better = 'high', note, tone = false } = {}) => {
    const known = values.every(v => v.value !== null && v.value !== undefined);
    const lead = !known || !better || values[0].value === values[1].value ? null : (values[0].value > values[1].value) === (better === 'high') ? 0 : 1;
    return { label, note, lead, tone, values };
  };
  const plain = (value, text, small) => ({ value, text: value === null || value === undefined ? 'No data' : text, small });
  const rate = key => line(METRICS[key][0], sides.map(({ stats }) => { const m = stats.metrics[key]; return plain(m.rate, `${m.rate?.toFixed(1)}%`, m.matches && m.matches < stats.n ? `${m.matches} matches` : undefined); }));
  const count = (key, label, better) => line(label, sides.map(({ stats }) => { const m = stats.metrics[key]; return plain(m.perMatch, m.perMatch?.toFixed(1), m.matches && m.matches < stats.n ? `${m.matches} matches` : undefined); }), { better });
  const groups = [
    { title: 'Results and returns', rows: [
      line('Matches won', sides.map(({ stats }) => plain(stats.winRate, `${stats.winRate?.toFixed(0)}%`, `${stats.wins}–${stats.losses}`))),
      { ...line('ROI', sides.map(s => plain(s.returns.roi, s.returns.roi === null ? '' : `${signed(s.returns.roi)}%`)), { tone: true }), luck: sides.map(s => s.returns.luck), bets: sides.map(s => s.returns.bets) },
      line('Won vs expected', sides.map(({ stats }) => plain(stats.residual, stats.residual === null ? '' : signed(stats.residual), stats.priced ? `${stats.actual} won, ${stats.expected.toFixed(1)} expected` : undefined)), { tone: true }),
      line('Profit at 1u a match', sides.map(s => plain(s.returns.bets ? s.returns.profit : null, `${signed(s.returns.profit)}u`)), { tone: true }),
    ] },
    { title: 'Serve and return', rows: [rate('serve'), rate('first'), rate('second'), count('aces', 'Aces a match'), count('doubleFaults', 'Double faults a match', 'low'), rate('return')] },
  ];
  if (lately.some(Boolean)) groups.push({ title: 'Lately', rows: [
    line('Matches in 14 days', lately.map(s => plain(s ? s.fortnight.matches : null, String(s?.fortnight.matches), s?.fortnight.matches ? `${s.fortnight.sets} sets` : undefined)), { better: null }),
    line('Last match', lately.map(s => plain(s?.last ? s.gap : null, s?.last ? day(s.last.date) : '', s?.last ? `${s.gap} days ago` : undefined)), { better: null }),
  ] });

  const surfaces = Object.entries(SURFACES).map(([key, label]) => ({ key, label, sides: [0, 1].map(slot => { const rows = rowsOf(slot, { surface: key }), s = summary(rows), r = returns(rows); return { n: s.n, wins: s.wins, losses: s.losses, winRate: s.winRate, roi: r.roi, bets: r.bets }; }) }));
  const { opponent, ...h2hFilters } = { ...filters, months: 'archive', opponent: pair[1] };
  return { sides, groups, surfaces, h2h: { won, lost: meetings.length - won, last: meetings.at(-1) ?? null }, meetings: rowsFor(data, pair[0], { ...h2hFilters, opponent }).reverse(),
    from: startDate(filters.asOf, filters.months, h2h ? data.historyFrom : undefined) };
}
