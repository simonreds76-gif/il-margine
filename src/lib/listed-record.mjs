// The record worked out from the bets themselves. Pure sums, so the page and the tests read the same numbers.
/** @typedef {{id:number,date:string|null,market:string,category:string,match:string,odds:number|null,stake:number,status:string,profit:number|null}} ListedBet */

const settled = rows => rows.filter(r => (r.status === 'won' || r.status === 'lost') && r.date && Number.isFinite(r.profit) && r.stake > 0)
  .sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
const sum = (rows, key) => rows.reduce((total, row) => total + row[key], 0);

function totals(rows) {
  const staked = sum(rows, 'stake'), profit = sum(rows, 'profit'), wins = rows.filter(r => r.status === 'won').length;
  return {bets: rows.length, wins, losses: rows.length - wins, staked, profit, roi: staked ? profit / staked * 100 : 0};
}

/** Where 95 in 100 records at these odds and stakes would finish with no edge, as ROI. Bets on one match win and lose together, so they count as one result. */
function varianceRange(rows, staked) {
  const single = rows.reduce((v, r) => v + (r.odds ? r.stake ** 2 * (r.odds - 1) : r.profit ** 2), 0), matches = new Map();
  for (const r of rows) { const key = `${r.date}|${r.match}`; matches.set(key, (matches.get(key) ?? 0) + r.profit); }
  const grouped = [...matches.values()].reduce((v, profit) => v + profit ** 2, 0);
  const high = 196 * Math.sqrt(Math.max(single, grouped)) / staked;
  return {low: -high, high};
}

/** @param {ListedBet[]} all */
export function listedRecord(all) {
  const rows = settled(all);
  if (!rows.length) return null;
  const base = totals(rows), priced = rows.filter(r => r.odds > 1), curve = [];
  let total = 0, run = 0, losingRun = 0;
  for (const row of rows) {
    total += row.profit;
    run = row.status === 'lost' ? run + 1 : 0; losingRun = Math.max(losingRun, run);
    const day = curve.at(-1);
    if (day?.date === row.date) { day.total = total; day.bets++; } else curve.push({date: row.date, total, bets: 1});
  }
  let high = {date: rows[0].date, total: 0}, drawdown = {units: 0, from: rows[0].date, to: rows[0].date};
  for (const day of curve) {
    if (day.total >= high.total) high = day;
    else if (high.total - day.total > drawdown.units) drawdown = {units: high.total - day.total, from: high.date, to: day.date};
  }
  const range = varianceRange(rows, base.staked);
  return {...base, from: rows[0].date, to: rows.at(-1).date,
    strikeRate: base.wins / base.bets * 100,
    breakEven: priced.length ? priced.reduce((s, r) => s + 1 / r.odds, 0) / priced.length * 100 : null,
    averageOdds: priced.length ? sum(priced, 'odds') / priced.length : null, averageStake: base.staked / base.bets,
    drawdown, losingRun, curve, range, position: base.roi > range.high ? 'above' : base.roi < range.low ? 'below' : 'inside'};
}

/** Football first, then tennis, each with its competitions, most bets first. */
export function recordGroups(all) {
  const rows = settled(all);
  return ['props', 'tennis'].flatMap(market => {
    const mine = rows.filter(r => r.market === market);
    if (!mine.length) return [];
    const categories = [...new Set(mine.map(r => r.category))].map(category => ({category, ...totals(mine.filter(r => r.category === category))}));
    return [{market, ...totals(mine), competitions: categories.sort((a, b) => b.bets - a.bets)}];
  });
}

export function withEarlier(listed, earlier) {
  const bets = (listed?.bets ?? 0) + earlier.total_bets, staked = (listed?.staked ?? 0) + earlier.total_stake, profit = (listed?.profit ?? 0) + earlier.total_profit;
  return {bets, staked, profit, roi: staked ? profit / staked * 100 : 0};
}
