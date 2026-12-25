// The record worked out from the bets themselves. Pure sums, so the page and the tests read the same numbers.
/** @typedef {{id:number,date:string|null,market:string,category:string,match:string,odds:number|null,stake:number,status:string,profit:number|null}} ListedBet */

const settled = rows => rows.filter(r => (r.status === 'won' || r.status === 'lost') && r.date && Number.isFinite(r.profit) && r.stake > 0)
  .sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
const sum = (rows, key) => rows.reduce((total, row) => total + row[key], 0);

function totals(rows) {
  const staked = sum(rows, 'stake'), profit = sum(rows, 'profit'), wins = rows.filter(r => r.status === 'won').length;
  return {bets: rows.length, wins, losses: rows.length - wins, staked, profit, roi: staked ? profit / staked * 100 : 0};
}

/** @param {ListedBet[]} all */
export function listedRecord(all) {
  const rows = settled(all);
  if (!rows.length) return null;
  const base = totals(rows), curve = [];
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
  return {...base, from: rows[0].date, to: rows.at(-1).date, drawdown, losingRun, curve};
}

/** Totals for one sport, or null when it has no settled bets. */
export function marketRecord(all, market) {
  const rows = settled(all).filter(r => r.market === market);
  return rows.length ? totals(rows) : null;
}

/** The full record: the earlier totals plus every bet listed since. This is the one set of figures the site shows. */
export function fullRecord(listed, earlier) {
  const bets = (listed?.bets ?? 0) + earlier.total_bets, wins = (listed?.wins ?? 0) + earlier.wins;
  const staked = (listed?.staked ?? 0) + earlier.total_stake, profit = (listed?.profit ?? 0) + earlier.total_profit;
  return {bets, wins, losses: bets - wins, staked, profit, roi: staked ? profit / staked * 100 : 0, winRate: bets ? wins / bets * 100 : 0};
}
