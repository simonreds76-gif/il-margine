import { compactHistory, type ProfitHistory } from "./model-profit-history";
import type { ModelRow } from "./admin-model-summary";

/** One logged player signal. `expected`: shown before the teams were out. `official`: the final signal. One unit each at the best odds of that moment. */
export type LoggedPick = {
  stage: "expected" | "official"; match: string; teams: string; kickoff: string; league: string | null; player: string;
  market: string; line: number; boost: boolean; books: string[]; odds: number; chance: number; ev: number; grade: "A" | "B" | "C";
  state: "waiting" | "held" | "settled" | "void"; hit: number | null; units: number | null;
};
export type PlayerRecord = { version: 1; at: string; picks: LoggedPick[] };

export const PLAYER_MARKETS: Record<string, string> = {
  shots: "Shots", shots_on_target: "Shots on target", fouls_committed: "Fouls", tackles: "Tackles",
};

/** Markets with no past odds, so never tested at the best odds. They are not in the main record (Fable, 30 December 2026). */
export const APART = ["tackles"];
/** "main": his own count in the tested markets. "boost": Bench Boost only. "all": everything. Else one market, his own count. */
export const inMarket = (p: LoggedPick, market: string) =>
  market === "all" || (market === "boost" ? p.boost : !p.boost && (market === "main" ? !APART.includes(p.market) : p.market === market));

/** The private paper test of fouls won: Bet365 only, his substitute counts. It has its own file and never mixes with the signals. */
export const FOULS_WON: Record<string, string> = { fouls_won: "Fouls won" };

/** The private paper test of cards at the best odds of all books. Its own file too. "Grade" is only the size of the edge there: B is 10% or more, C is 5 to 10%. */
export const CARDS: Record<string, string> = { cards: "Player to be booked" };
/** "long-odds": the silent paper test of odds from 5.01 to 7.00, in the same markets as the signals and never mixed with them. */
export type PaperTest = "fouls-won" | "cards" | "long-odds";

/** Refuses a file that is not the expected one: a broken upload must never look like an empty record. */
export function readPlayerRecord(text: string): PlayerRecord {
  const r = JSON.parse(text) as PlayerRecord;
  if (r.version !== 1 || !Number.isFinite(Date.parse(r.at)) || !Array.isArray(r.picks) || !r.picks.every((p) =>
    p.odds > 1 && Array.isArray(p.books) && Number.isFinite(Date.parse(p.kickoff)) &&
    (p.state !== "settled" || (typeof p.units === "number" && typeof p.hit === "number")))) throw new Error("Unexpected player record");
  return r;
}

export type Sums = {
  picks: number; settled: number; won: number; expected: number; units: number; roi: number | null;
  range: [number, number] | null; waiting: number; held: number; void: number; matches: number;
};

/**
 * Results of a group of picks. The range is a 95% one that treats every match as one event, because
 * picks of one match win and lose together. It is left out until 30 matches have settled.
 */
export function sums(picks: LoggedPick[]): Sums {
  const done = picks.filter((p) => p.state === "settled");
  const units = done.reduce((n, p) => n + p.units!, 0);
  const roi = done.length ? units / done.length : null;
  const byMatch = new Map<string, { units: number; bets: number }>();
  for (const p of done) {
    const m = byMatch.get(p.match) ?? { units: 0, bets: 0 };
    byMatch.set(p.match, { units: m.units + p.units!, bets: m.bets + 1 });
  }
  let range: Sums["range"] = null;
  const n = byMatch.size;
  if (roi !== null && n >= 30) {
    const spread = [...byMatch.values()].reduce((t, m) => t + (m.units - roi * m.bets) ** 2, 0);
    const error = Math.sqrt((n / (n - 1)) * spread) / done.length;
    range = [100 * (roi - 1.96 * error), 100 * (roi + 1.96 * error)];
  }
  const count = (state: LoggedPick["state"]) => picks.filter((p) => p.state === state).length;
  return {
    picks: picks.length, settled: done.length, won: done.filter((p) => p.hit! > p.line).length,
    expected: done.reduce((t, p) => t + p.chance, 0), units, roi: roi === null ? null : 100 * roi, range,
    waiting: count("waiting"), held: count("held"), void: count("void"), matches: n,
  };
}

/** Profit by match date (UK), in the form the monitor's graph takes. */
export function playerHistory(picks: LoggedPick[]): ProfitHistory {
  const days = new Map<string, { profit: number; settled: number }>();
  for (const p of picks) {
    if (p.state !== "settled") continue;
    const date = new Date(p.kickoff).toLocaleDateString("en-CA", { timeZone: "Europe/London" });
    const d = days.get(date) ?? { profit: 0, settled: 0 };
    days.set(date, { profit: d.profit + p.units!, settled: d.settled + 1 });
  }
  let cumulative = 0;
  const list = [...days].sort(([a], [b]) => a.localeCompare(b)).map(([date, d]) => {
    cumulative += d.profit;
    return { date, profit: d.profit, cumulative, settled: d.settled };
  });
  const settled = list.reduce((n, d) => n + d.settled, 0);
  return compactHistory({ days: list, settled, profit: cumulative, omitted: 0 }, { settled, profit: cumulative });
}

const signed = (n: number, digits: number) => `${n > 0 ? "+" : ""}${n.toFixed(digits)}`;

/** One model card per market: the final signals of grades A and B, the ones that go to Telegram. */
export function playerModels(record: PlayerRecord, now = Date.now()): { row: ModelRow; history: ProfitHistory }[] {
  return [...Object.entries(PLAYER_MARKETS), ["boost", "Bench Boost"]].map(([market, label]) => {
    const all = record.picks.filter((p) => inMarket(p, market) && p.stage === "official" && p.grade !== "C");
    const s = sums(all);
    const part = (grade: "A" | "B") => {
      const g = sums(all.filter((p) => p.grade === grade));
      return `Grade ${grade}: ${g.settled} settled${g.roi === null ? "" : `, ${signed(g.units, 2)}u, ROI ${signed(g.roi, 1)}%`}`;
    };
    const late = all.filter((p) => p.state === "waiting" && now - Date.parse(p.kickoff) > 48 * 3600000).length + s.held;
    return {
      history: playerHistory(all),
      row: {
        id: `player_${market}`, name: market === "boost" ? "Player props, Bench Boost" : `Player ${label.toLowerCase()}`, group: "Football research", cohort: "Forward paper",
        note: (market === "boost" ? "Only worth it with Grosvenor's Bench Boost, where his substitute counts too. " : "His own count only. ") + "Final signals of grades A and B, taken when teams are official, from 26 December 2026. One unit each at the best odds of every UK bookmaker we read. A non-starter is void. Zero real stake.",
        date: record.at, status: null, settled: s.settled, pending: s.waiting + s.held, wins: s.won, losses: s.settled - s.won,
        stake: s.settled, profit: s.units, roi: s.roi, overdue: late || null, lines: [part("A"), part("B")], link: "/admin/player-props?show=results",
      },
    };
  });
}
