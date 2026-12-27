import { devig, type DevigMethod } from "./math";

/** Chance of each score, home goals first. Built so that it agrees with the match odds that were typed in. */
export type ScoreGrid = number[][];
const GOALS = 15;
/** Low draws are a little more common than two teams scoring on their own would give. */
const LINK = -0.05;
function grid(home: number, away: number): ScoreGrid {
  const goals = (mean: number) => { const out = [Math.exp(-mean)]; for (let i = 1; i < GOALS; i++) out.push(out[i - 1] * mean / i); return out; };
  const h = goals(home), a = goals(away), cells = h.map(x => a.map(y => x * y));
  cells[0][0] *= 1 - home * away * LINK; cells[0][1] *= 1 + home * LINK; cells[1][0] *= 1 + away * LINK; cells[1][1] *= 1 - LINK;
  const total = cells.flat().reduce((sum, p) => sum + p, 0);
  return cells.map(row => row.map(p => p / total));
}
const chance = (cells: ScoreGrid, wanted: (home: number, away: number) => boolean) => cells.reduce((sum, row, h) => sum + row.reduce((s, p, a) => s + (wanted(h, a) ? p : 0), 0), 0);

/** Solve small systems by Newton steps with a numerical slope. */
function solve(start: number[], miss: (x: number[]) => number[]): number[] | null {
  let x = start, now = miss(x);
  const size = (v: number[]) => Math.max(...v.map(Math.abs));
  for (let round = 0; round < 60 && size(now) > 1e-9; round++) {
    const rows = now.map((value, i) => [...x.map((_, j) => (miss(x.map((v, k) => k === j ? v + 1e-6 : v))[i] - value) / 1e-6), -value]);
    for (let i = 0; i < x.length; i++) {
      const best = rows.slice(i).reduce((top, row, k) => Math.abs(row[i]) > Math.abs(rows[top][i]) ? k + i : top, i);
      [rows[i], rows[best]] = [rows[best], rows[i]];
      if (Math.abs(rows[i][i]) < 1e-12) return null;
      for (let k = 0; k < rows.length; k++) if (k !== i) { const f = rows[k][i] / rows[i][i]; rows[k] = rows[k].map((v, c) => v - f * rows[i][c]); }
    }
    const step = rows.map((row, i) => row[x.length] / row[i]);
    let scale = 1, next = x, after = now;
    do { next = x.map((v, i) => v + step[i] * scale); after = miss(next); scale /= 2; } while (!(size(after) < size(now)) && scale > 1e-4);
    if (!(size(after) < size(now))) break;
    x = next; now = after;
  }
  return size(now) < 1e-6 ? x : null;
}

/** Score chances that give back the same home and away chances. */
export function scoreGrid(home: number, away: number): ScoreGrid | null {
  if (!(home > 0 && away > 0 && home + away < 1)) return null;
  const make = ([h, a]: number[]) => grid(Math.exp(h), Math.exp(a));
  const found = solve([Math.log(1.3 * Math.sqrt(home / away)), Math.log(1.3 * Math.sqrt(away / home))], v => {
    const cells = make(v);
    return [chance(cells, (h, a) => h > a) - home, chance(cells, (h, a) => h < a) - away];
  });
  const cells = found && make(found);
  return cells && cells.every(row => row.every(p => p >= 0)) ? cells : null;
}

/** What a stake does on one line: shares of the time it wins, half wins, is refunded, half loses or loses. */
export type HandicapResult = { win: number; halfWin: number; refund: number; halfLose: number; lose: number; fairOdds: number };
export type HandicapOutcome = "win" | "halfWin" | "refund" | "halfLose" | "lose";

/** The result of a handicap bet when the backed team wins by `margin` (negative when it loses). Quarter lines are two half stakes. */
export function settleHandicap(line: number, margin: number): HandicapOutcome {
  const parts = Number.isInteger(line * 2) ? [line, line] : [line - 0.25, line + 0.25];
  const score = parts.reduce((sum, part) => sum + Math.sign(margin + part), 0);
  return score === 2 ? "win" : score === 1 ? "halfWin" : score === 0 ? "refund" : score === -1 ? "halfLose" : "lose";
}

export function handicapPrice(cells: ScoreGrid, side: "home" | "away", line: number): HandicapResult {
  const shares = { win: 0, halfWin: 0, refund: 0, halfLose: 0, lose: 0 };
  cells.forEach((row, h) => row.forEach((p, a) => { shares[settleHandicap(line, side === "home" ? h - a : a - h)] += p; }));
  const won = shares.win + shares.halfWin / 2, lost = shares.lose + shares.halfLose / 2;
  return { ...shares, fairOdds: 1 + lost / won };
}

/** Average gain per unit staked. */
export function handicapValue(price: HandicapResult, odds: number): number {
  return (price.win + price.halfWin / 2) * (odds - 1) - price.lose - price.halfLose / 2;
}

/** What comes back from a stake, the stake included. */
export function handicapReturn(outcome: HandicapOutcome, odds: number, stake: number): number {
  return stake * { win: odds, halfWin: (odds + 1) / 2, refund: 1, halfLose: 0.5, lose: 0 }[outcome];
}

export type MarginGroup = { label: string; outcome: HandicapOutcome; from: number; to: number };
const EDGE = 5;
/** Neighbouring results that pay the same, best first: "Win by 2 or more", "Win by 1", "Draw", ... */
export function handicapGroups(line: number): MarginGroup[] {
  const groups: Omit<MarginGroup, "label">[] = [];
  for (let margin = EDGE; margin >= -EDGE; margin--) {
    const outcome = settleHandicap(line, margin), last = groups.at(-1);
    if (last && last.outcome === outcome) last.to = margin; else groups.push({ outcome, from: margin, to: margin });
  }
  const goals = (n: number) => Math.abs(n);
  const label = ({ from, to }: Omit<MarginGroup, "label">) => {
    if (from === to) return from === 0 ? "Draw" : `${from > 0 ? "Win" : "Lose"} by ${goals(from)}`;
    if (to > 0) return to === 1 ? "Win by any score" : `Win by ${to} or more`;
    if (from < 0) return from === -1 ? "Lose by any score" : `Lose by ${goals(from)} or more`;
    if (from === EDGE) return to === 0 ? "Win or draw" : `Win, draw or lose by ${to === -1 ? "1" : `up to ${goals(to)}`}`;
    return from === 0 ? "Draw or lose" : `Lose, draw or win by ${from === 1 ? "1" : `up to ${from}`}`;
  };
  return groups.map(group => ({ ...group, label: label(group) }));
}

export const showLine = (line: number) => line === 0 ? "0" : `${line > 0 ? "+" : "−"}${Math.abs(line)}`;
/** Quarter lines are often written as the two halves: −0.75 is −0.5, −1. */
export const splitLine = (line: number) => Number.isInteger(line * 2) ? null
  : [line - 0.25, line + 0.25].sort((a, b) => Math.abs(a) - Math.abs(b)).map(showLine).join(", ");

/** The home line whose two sides are closest to even money. */
export function mainLine(cells: ScoreGrid): number {
  let best = 0, gap = Infinity;
  for (let line = -4; line <= 4; line += 0.25) {
    const { fairOdds } = handicapPrice(cells, "home", line), off = Math.abs(1 / fairOdds - 0.5);
    if (off < gap) { best = line; gap = off; }
  }
  return best;
}

export function fairChances(prices: number[], method: DevigMethod = "proportional"): number[] | null {
  if (prices.some(price => !Number.isFinite(price) || price <= 1 || price > 1000)) return null;
  const { probabilities } = devig(prices, method);
  return probabilities.every(p => p > 0 && p < 1) ? probabilities : null;
}
