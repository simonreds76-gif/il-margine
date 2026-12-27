// Corners and cards. The price job works out the opening and current odds, the
// margin-free chances and the headline line; here they are only filtered,
// sorted and put into words.
import type { Tick } from "./moves";

export type Side = "over" | "under";
export type Points = [at: number, odds: number][];
export type SideLine = {
  line: number;
  opened: number;
  seen: number;
  changed: number;
  current: boolean;
  open: [number, number];
  now: [number, number];
  // Pinnacle's chance of over without the margin, at the opening and now.
  fair: [number, number];
  books: Record<string, Partial<Record<Side, Points>>>;
};
export type SideRow = {
  id: string;
  home: string;
  away: string;
  league: string;
  kickoff: number;
  market: "corners" | "cards";
  opened: number;
  seen: number;
  main: [number, number];
  lead: number;
  // Pinnacle's biggest stake now, and each change since the opening.
  max: number | null;
  stakes?: Points;
  currency?: string | null;
  lines: SideLine[];
};
export type SideFile = { written: number; full: number; quick: number; rows: SideRow[] };

export type Pick = {
  line: SideLine;
  side: Side;
  open: number;
  now: number;
  // Fall in the odds, in %. Below zero when they rose.
  drop: number;
  // Rise in the margin-free chance, in percentage points.
  pp: number;
};
export function pickOf(line: SideLine, side: Side): Pick {
  const i = side === "over" ? 0 : 1;
  const rise = 100 * (line.fair[1] - line.fair[0]);
  return {
    line,
    side,
    open: line.open[i],
    now: line.now[i],
    drop: (100 * (line.open[i] - line.now[i])) / line.open[i],
    pp: side === "over" ? rise : -rise,
  };
}
// The headline: the side of the lead line that got shorter.
export function leadOf(row: SideRow): Pick {
  const line = row.lines.find((l) => l.line === row.lead) ?? row.lines[0];
  return pickOf(line, line.fair[1] >= line.fair[0] ? "over" : "under");
}

export type SideFilters = {
  market: "" | "corners" | "cards";
  sort: "largest" | "newest" | "soonest";
  upcoming: boolean;
  query: string;
  league: string;
  least: number;
};
export type SideItem = SideRow & { pick: Pick };
export function sideItems(rows: SideRow[], f: SideFilters, now: number): SideItem[] {
  const words = f.query.trim().toLowerCase();
  return rows
    .filter(
      (r) =>
        (!f.market || r.market === f.market) &&
        (!f.upcoming || r.kickoff > now) &&
        (!f.league || r.league === f.league) &&
        (!words || (r.home + " v " + r.away + " " + r.league).toLowerCase().includes(words)),
    )
    .map((r) => ({ ...r, pick: leadOf(r) }))
    .filter((r) => r.pick.pp >= f.least)
    .sort(
      (a, b) =>
        (f.sort === "soonest" ? a.kickoff - b.kickoff : 0) ||
        (f.sort === "newest" ? b.pick.line.changed - a.pick.line.changed : 0) ||
        b.pick.pp - a.pick.pp ||
        a.kickoff - b.kickoff ||
        a.id.localeCompare(b.id, "en"),
    );
}

const SIGN: Record<string, string> = { USD: "$", EUR: "€", GBP: "£" };
export const money = (amount: number, currency?: string | null) =>
  (currency ? (SIGN[currency] ?? currency + " ") : "") + Math.round(amount).toLocaleString("en-GB");
// Biggest stake at the opening, when it was different, and now.
export function stakeOf(row: SideRow): { was: string | null; now: string; up: boolean } | null {
  if (row.max == null) return null;
  const first = row.stakes?.[0]?.[1] ?? row.max;
  return {
    was: first === row.max ? null : money(first, row.currency),
    now: money(row.max, row.currency),
    up: row.max > first,
  };
}

const lastAt = (points: Points | undefined, at: number) => (points ?? []).findLast(([t]) => t <= at)?.[1];
export function stakeAt(row: SideRow, at: number): string | null {
  const amount = lastAt(row.stakes, at);
  return amount == null ? null : money(amount, row.currency);
}
export type SideMove = {
  at: number;
  // The odds before, or null when only the stake changed and at the opening.
  was: number | null;
  odds: number;
  before: string | null;
  stake: string | null;
  up: boolean;
};
// Every Pinnacle move on one side of one line, newest first, with the biggest
// stake it took at that moment. A change of stake alone is a move too.
export function movesOf(row: SideRow, line: SideLine, side: Side): SideMove[] {
  const points = line.books.pinnacle?.[side] ?? [];
  if (!points.length) return [];
  const stakes = (row.stakes ?? []).filter(([t]) => t > points[0][0] && t <= line.seen);
  const times = [...new Set([...points, ...stakes].map(([t]) => t))].sort((a, b) => a - b);
  const out: SideMove[] = [];
  let [price, amount]: [number | undefined, number | undefined] = [undefined, undefined];
  for (const at of times) {
    const next = lastAt(points, at)!;
    const stake = lastAt(row.stakes, at);
    // Under half a cent is the feed's rounding.
    const moved = price === undefined || Math.abs(next - price) >= 0.005;
    if (!moved && stake === amount) continue;
    const changed = amount !== undefined && stake !== undefined && stake !== amount;
    out.push({
      at,
      was: moved ? (price ?? null) : null,
      odds: moved ? next : price!,
      before: changed ? money(amount!, row.currency) : null,
      stake: stake === undefined ? null : money(stake, row.currency),
      up: changed && stake! > amount!,
    });
    if (moved) price = next;
    amount = stake;
  }
  return out.reverse();
}

// Odds hold from one reading to the next, so every point joins the one before.
export function ticksOf(points: Points | undefined, seen: number): Tick[] {
  const ticks = (points ?? []).map(([at, price], i) => ({ t: at * 1000, price, joined: i > 0 }));
  const last = ticks.at(-1);
  if (last && seen * 1000 > last.t) ticks.push({ t: seen * 1000, price: last.price, joined: true });
  return ticks;
}

// Pinnacle first, then the UK books. A book keeps its colour everywhere.
const BOOKS: Record<string, [string, string]> = {
  pinnacle: ["Pinnacle", "#338ced"],
  paddypower: ["Paddy Power", "#00a888"],
  bet365: ["bet365", "#d28e05"],
  betfairexchange: ["Betfair Exchange", "#e76624"],
  "william-hill": ["William Hill", "#9887ef"],
  ladbrokes: ["Ladbrokes", "#e24d8b"],
};
const OTHER: Record<string, string> = {
  skybet: "Sky Bet",
  betfred: "Betfred",
  unibetuk: "Unibet",
  betvictor: "BetVictor",
  grosvenor: "Grosvenor",
  "888sport": "888sport",
  betfair: "Betfair",
};
export const sideBook = (id: string) => BOOKS[id]?.[0] ?? OTHER[id] ?? id;
export const sideColor = (id: string) => BOOKS[id]?.[1] ?? "#94a8b6";
export const bookIds = (line: SideLine) => {
  const order = [...Object.keys(BOOKS), ...Object.keys(OTHER)];
  return Object.keys(line.books).sort((a, b) => order.indexOf(a) - order.indexOf(b));
};
