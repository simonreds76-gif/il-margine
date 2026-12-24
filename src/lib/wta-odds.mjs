// The whole tour by price: every player in every match as one flat 1u bet at her own price. No model.
import { ODDS_BANDS, ROUNDS, fairProbability, summarise } from '../components/return-atlas/returns-core.mjs';
import { SURFACES } from '../components/return-atlas/atlas-view.mjs';
import { WTA_TIERS } from '../components/return-atlas/wta-data.mjs';

// Both sides of each match, with the chance the two prices imply once the margin is removed.
export function selections(matches) {
  return matches.flatMap(match => {
    const fair = fairProbability(match.o1, match.o2);
    return [[match.o1, match.o2, match.p1, fair], [match.o2, match.o1, match.p2, 1 - fair]].map(([odds, other, player, chance]) => {
      const won = match.winner === player;
      return {id:match.id + (player === match.p1 ? ':1' : ':2'), date:match.date, odds, won, profit:won ? odds - 1 : -1, fair:chance,
        side:odds < other ? 'favourite' : odds > other ? 'underdog' : 'level', surface:match.surface, tier:match.tier, round:match.round};
    });
  }).sort((a, b) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id));
}

const line = rows => { const {bets, wins, losses, profit, roi, expectedWins, winsAbove, luck} = summarise(rows); return {bets, wins, losses, profit, roi, expectedWins, winsAbove, luck}; };

export function bandTable(matches, picked = selections(matches)) {
  return ODDS_BANDS.map(band => ({id:band.id, label:band.label, group:band.group, ...line(picked.filter(row => row.odds >= band.min && row.odds < band.max))}));
}

export function sideTable(matches, picked = selections(matches)) {
  return [['favourite', 'Every favourite'], ['underdog', 'Every underdog']].map(([id, label]) => ({id, label, ...line(picked.filter(row => row.side === id))}));
}

/**
 * The same two tables inside each season, surface, level and round. Empty groups are left out.
 * @param {any[]} matches @param {number[]} years @param {Record<string,string>} [tiers]
 */
export function splitTables(matches, years, tiers = WTA_TIERS) {
  const picked = selections(matches), singleRounds = ROUNDS.filter(round => round.id !== 'late');
  const groups = (choices, test) => choices.map(([key, label]) => {
    const rows = picked.filter(row => test(row, key));
    return rows.length ? {key:String(key), label, bets:rows.length, sides:sideTable(null, rows), bands:bandTable(null, rows)} : null;
  }).filter(Boolean);
  return {
    season:groups(years.map(year => [String(year), String(year)]), (row, key) => row.date.startsWith(key)),
    surface:groups(Object.entries(SURFACES), (row, key) => row.surface === key),
    level:groups(Object.entries(tiers), (row, key) => row.tier === key),
    round:groups(singleRounds.map(round => [round.id, round.label]), (row, key) => singleRounds.find(round => round.id === key).codes.includes(row.round)),
  };
}
