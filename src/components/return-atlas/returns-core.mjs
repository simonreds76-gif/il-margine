// Pure historical-return calculations shared by all three previews.
export const ROUNDS = [
  {id:'r1', label:'First round', codes:[4]}, {id:'r2', label:'Second round', codes:[5]},
  {id:'r3', label:'Third and fourth round', codes:[6,7]}, {id:'rr', label:'Round robin', codes:[8]},
  {id:'qf', label:'Quarter-finals', codes:[9]}, {id:'sf', label:'Semi-finals', codes:[10]}, {id:'f', label:'Finals', codes:[12]},
  {id:'late', label:'Quarter-finals onwards', codes:[9,10,12]},
];
const roundCodes = Object.fromEntries(ROUNDS.map(round => [round.id, new Set(round.codes)]));

// Tournament, level and round live in their own files, so the published archive never changes.
export function addContext(matches, files) {
  const events = new Map();
  for (const {idLength, tour, levels, events: names, matches: details} of files) {
    const lower = tour === 'challenger';
    const keys = names.map(([key, label]) => {
      const id = lower ? 'c-' + key : key;
      events.set(id, lower ? label + ' Challenger' : label);
      return id;
    });
    const byId = new Map(details.map(row => [row[0], row]));
    for (const match of matches) {
      const row = byId.get(idLength ? match.id.slice(0, idLength) : match.id);
      if (row) Object.assign(match, {tier:levels[row[1]], round:row[2], tournament:keys[row[3]]});
    }
  }
  return {matches, events};
}

export function normalise(value) {
  return String(value).normalize('NFKD').replace(/\p{M}/gu, '').replace(/ø/gi, 'o').toLowerCase();
}

// Highlights describe today's player pool, even when viewing an older season.
// This activity rule does not rewrite or remove anyone's historical results.
export function recentlyActivePlayers(matches, players, asOf) {
  const cutoff = new Date(asOf + 'T12:00:00Z');
  cutoff.setUTCFullYear(cutoff.getUTCFullYear() - 1);
  const from = cutoff.toISOString().slice(0, 10);
  const active = new Set(matches.filter(m => m.date >= from && m.date <= asOf).flatMap(m => [m.p1, m.p2]));
  // ATP confirmed Thiem's retirement in October 2024. Never feature exhibition returns.
  const retired = new Set(['dominic thiem']);
  return players.filter(p => active.has(p.id) && !retired.has(normalise(p.name)));
}

const playerIndexes=new WeakMap();
// The chance each price really implies once the bookmaker margin is removed.
// Power method: it takes more margin off the outsider, where bookmakers charge more.
export function fairProbability(price, otherPrice) {
  const a = Math.log(price), b = Math.log(otherPrice);
  let power = 1;
  for (let i = 0; i < 20; i++) {
    const first = Math.exp(-power * a), second = Math.exp(-power * b), excess = first + second - 1;
    power += excess / (a * first + b * second);
    if (Math.abs(excess) < 1e-12) break;
  }
  return Math.exp(-power * a);
}
const fairFirst = new WeakMap();
function fairFor(match) {
  if (!fairFirst.has(match)) fairFirst.set(match, fairProbability(match.o1, match.o2));
  return fairFirst.get(match);
}

// Opening prices are kept in their own file; a match without one simply has no price move.
export function addOpening(matches, opening) {
  const byId = new Map(matches.map(match => [match.id, match]));
  for (const [id, open1, open2] of opening) {
    const match = byId.get(id);
    if (match) Object.assign(match, {open1, open2});
  }
  return matches;
}
// Bands are [lower, upper), so an exact boundary starts the next band.
export const ODDS_BANDS = [
  {id:'to-1.20', min:1, max:1.2, label:'Below 1.20', group:'Short prices'},
  {id:'1.20-1.50', min:1.2, max:1.5, label:'1.20–1.50', group:'Short prices'},
  {id:'1.50-1.80', min:1.5, max:1.8, label:'1.50–1.80', group:'Short prices'},
  {id:'1.80-2.00', min:1.8, max:2, label:'1.80–2.00', group:'Short prices'},
  {id:'2.00-2.20', min:2, max:2.2, label:'2.00–2.20', group:'Mid-range prices'},
  {id:'2.20-2.50', min:2.2, max:2.5, label:'2.20–2.50', group:'Mid-range prices'},
  {id:'2.50-3.00', min:2.5, max:3, label:'2.50–3.00', group:'Mid-range prices'},
  {id:'3.00-3.50', min:3, max:3.5, label:'3.00–3.50', group:'Mid-range prices'},
  {id:'3.50-4.00', min:3.5, max:4, label:'3.50–4.00', group:'Longer prices'},
  {id:'4.00-5.00', min:4, max:5, label:'4.00–5.00', group:'Longer prices'},
  {id:'5.00-6.00', min:5, max:6, label:'5.00–6.00', group:'Longer prices'},
  {id:'6.00-8.00', min:6, max:8, label:'6.00–8.00', group:'Longer prices'},
  {id:'8.00-10.00', min:8, max:10, label:'8.00–10.00', group:'Longer prices'},
  {id:'10.00-plus', min:10, max:Infinity, label:'10.00+', group:'Longer prices'},
];
export function resolveOddsRange({oddsRange='all', oddsMin='', oddsMax=''}={}) {
  if (oddsRange === 'all') return {min:1, max:Infinity, exclusive:false, upperExclusive:false, label:'Any odds'};
  if (oddsRange !== 'custom') {
    const preset = ODDS_BANDS.find(band => band.id === oddsRange);
    return preset ? {...preset, exclusive:false, upperExclusive:true} : null;
  }
  const empty = value => value === '' || value == null;
  const min = empty(oddsMin) ? 1 : Number(oddsMin);
  const max = empty(oddsMax) ? Infinity : Number(oddsMax);
  if (!Number.isFinite(min) || (!empty(oddsMin) && min <= 1) ||
      (!empty(oddsMax) && (!Number.isFinite(max) || max <= 1)) || min > max) return null;
  const label = empty(oddsMin) && empty(oddsMax) ? 'Any odds'
    : empty(oddsMin) ? `Up to ${max}` : empty(oddsMax) ? `${min} and above` : `${min}–${max} inclusive`;
  return {min, max, exclusive:empty(oddsMin), upperExclusive:false, label};
}
export function oddsRangeLabel(filters) { return resolveOddsRange(filters)?.label ?? 'Invalid odds range'; }

function playerMatches(matches,id){
 if(!playerIndexes.has(matches)){const index=new Map();for(const m of matches)for(const p of new Set([m.p1,m.p2])){if(!index.has(p))index.set(p,[]);index.get(p).push(m);}playerIndexes.set(matches,index);}
 return playerIndexes.get(matches).get(id)||[];
}
// Women's levels live in their own files and are never mixed with the men's.
const LEVELS = new Set(['ATP-main', 'Challenger-main', 'WTA-main', 'WTA125-main']);
export function observations(matches, playerId, filters = {}) {
  const { year = 'all', surface = 'all', role = 'all', side = 'player', priceSeries = 'all', since = '', tier = 'all', round = 'all', tournament = 'all', opponent: rival = 'all' } = filters;
  const range = resolveOddsRange(filters);
  if (!range) return [];
  const seen = new Set();
  return playerMatches(matches,playerId).filter(match => {
    if (seen.has(match.id)) return false;
    seen.add(match.id);
    return (priceSeries!=='last-pre-match'||['Valuebetennis','Last recorded pre-match'].includes(match.source)) && match.status === 'completed' && LEVELS.has(match.level) &&
      [match.p1, match.p2].includes(playerId) && [match.p1, match.p2].includes(match.winner) &&
      [match.o1, match.o2].every(price => Number.isFinite(price) && price > 1) &&
      (year === 'all' || (year === 'last12' ? match.date >= since : match.date.startsWith(String(year)))) &&
      (tier === 'all' || match.tier === tier) && (round === 'all' || roundCodes[round]?.has(match.round)) &&
      (tournament === 'all' || match.tournament === tournament) && (rival === 'all' || match.p1 === rival || match.p2 === rival) &&
      (surface === 'all' || match.surface === surface);
  }).map(match => {
    const isFirst = match.p1 === playerId;
    const playerOdds = isFirst ? match.o1 : match.o2;
    const opponentOdds = isFirst ? match.o2 : match.o1;
    const opponent = isFirst ? match.p2 : match.p1;
    const playerRole = playerOdds < opponentOdds ? 'favourite' : playerOdds > opponentOdds ? 'underdog' : 'level';
    const backedId = side === 'opponent' ? opponent : playerId;
    const odds = side === 'opponent' ? opponentOdds : playerOdds;
    const won = match.winner === backedId;
    const fairPlayer = isFirst ? fairFor(match) : 1 - fairFor(match);
    const openPlayer = isFirst ? match.open1 : match.open2, openOpponent = isFirst ? match.open2 : match.open1;
    return { ...match, playerId, opponent, playerRole, playerOdds, opponentOdds, odds, won, profit: won ? odds - 1 : -1,
      fairPlayer, fair: side === 'opponent' ? 1 - fairPlayer : fairPlayer,
      openPlayer, openOpponent, openOdds: side === 'opponent' ? openOpponent : openPlayer };
  }).filter(row => (role === 'all' || row.playerRole === role) &&
      (range.exclusive ? row.playerOdds > range.min : row.playerOdds >= range.min) && (range.upperExclusive ? row.playerOdds < range.max : row.playerOdds <= range.max))
    .sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
}

// How far flat stakes would drift by luck alone if every price were fair, 95 times in 100.
export const LUCK_MINIMUM = 30;
export function luckBand(rows) {
  let expected = 0, variance = 0;
  return rows.map(({fair, odds}, index) => {
    expected += fair * odds - 1;
    variance += odds ** 2 * fair * (1 - fair);
    const spread = 1.96 * Math.sqrt(variance);
    return {expected, low: Math.max(expected - spread, -(index + 1)), high: expected + spread};
  });
}
function luckRange(rows, roi) {
  if (rows.length < LUCK_MINIMUM) return null;
  const end = luckBand(rows).at(-1), low = end.low / rows.length * 100, high = end.high / rows.length * 100;
  return {low, high, position: roi > high ? 'above' : roi < low ? 'below' : 'inside'};
}

// A move is measured in chances, not odds: 1.20 to 1.15 and 6.00 to 5.00 are alike in odds only.
export const MOVE_MINIMUM = .01;
export function priceMoves(rows) {
  const covered = rows.filter(row => row.openOdds > 1).map(row => ({...row, openFair: fairProbability(row.openPlayer, row.openOpponent)}));
  const move = row => row.fairPlayer - row.openFair;
  const group = (id, label, test) => {
    const picked = covered.filter(test), bets = picked.length, wins = picked.filter(row => row.won).length;
    const roi = key => bets ? 100 * picked.reduce((sum, row) => sum + (row.won ? row[key] - 1 : -1), 0) / bets : null;
    return {id, label, bets, wins, losses: bets - wins, roiOpening: roi('openOdds'), roiClosing: roi('odds')};
  };
  return {covered: covered.length, groups: [
    group('shorter', 'Price shortened', row => move(row) >= MOVE_MINIMUM),
    group('steady', 'Little change', row => Math.abs(move(row)) < MOVE_MINIMUM),
    group('longer', 'Price drifted', row => move(row) <= -MOVE_MINIMUM),
    group('toFavourite', 'Underdog to favourite', row => row.openPlayer > row.openOpponent && row.playerOdds < row.opponentOdds),
    group('toUnderdog', 'Favourite to underdog', row => row.openPlayer < row.openOpponent && row.playerOdds > row.opponentOdds),
  ]};
}

export function seasonSurfaceGrid(rows, years, surfaces) {
  const tally = picked => ({bets: picked.length, profit: picked.reduce((sum, row) => sum + row.profit, 0),
    roi: picked.length ? 100 * picked.reduce((sum, row) => sum + row.profit, 0) / picked.length : null});
  return years.map(year => {
    const season = year === 'all' ? rows : rows.filter(row => row.date.startsWith(String(year)));
    return {year, all: tally(season), cells: surfaces.map(surface => ({surface, ...tally(season.filter(row => row.surface === surface))}))};
  });
}

export const featuredMinimum = minimum => Math.max(LUCK_MINIMUM, Number(minimum) || 0);

export function summarise(rows) {
  const bets = rows.length;
  const wins = rows.filter(row => row.won).length;
  const profit = rows.reduce((sum, row) => sum + row.profit, 0);
  const prices = rows.map(row => row.odds).sort((a, b) => a - b);
  let running = 0, peak = 0, drawdown = 0;
  const curve = [0, ...rows.map(row => {
    running += row.profit; peak = Math.max(peak, running);
    drawdown = Math.max(drawdown, peak - running); return running;
  })];
  const median = !bets ? null : bets % 2 ? prices[(bets - 1) / 2] : (prices[bets / 2 - 1] + prices[bets / 2]) / 2;
  const roi = bets ? profit / bets * 100 : null, expectedWins = rows.reduce((sum, row) => sum + row.fair, 0);
  return { bets, wins, losses: bets - wins, profit, roi, expectedWins, winsAbove: wins - expectedWins, luck: luckRange(rows, roi),
    winRate: bets ? wins / bets * 100 : null, median, drawdown, curve };
}

export function leaderboard(matches, players, filters = {}) {
  const query = normalise(filters.search || '');
  const result = players.filter(player => normalise(player.name).includes(query)).map(player => {
    const rows = observations(matches, player.id, filters);
    return { ...player, rows, ...summarise(rows) };
  }).filter(row => row.bets > 0 && row.bets >= Number(filters.minimum ?? 30));
  const sort = filters.sort || 'roi', direction = filters.direction === 'asc' ? 1 : -1;
  return result.sort((a, b) => {
    const primary = sort === 'name' ? a.name.localeCompare(b.name) : a[sort] - b[sort];
    return primary * direction || b.bets - a.bets || a.name.localeCompare(b.name);
  });
}
