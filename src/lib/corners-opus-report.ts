import { compactHistory, type ProfitDay, type ProfitHistory } from "./model-profit-history";
import type { ModelRow } from "./admin-model-summary";

/** The private paper record of Corners Opus 5.6, as the corners job writes it. Read only: nothing is worked out again here. */
export type CornerBet = {
  match: string; competition: string; kickoff: string; bet: string; label: string; odds: number; best: number; best_book: string;
  p: number; taken: string; later: number | null; last: number | null; state: "open" | "won" | "lost" | "void"; count: number | null; units: number | null;
};
export type CornersOpus = {
  version: "corners-opus-1"; at: string; started: string;
  record: { bets: number; settled: number; wins: number; losses: number; pending: number; void: number; profit: number; roi: number | null; profit_best: number | null; range: [number, number] | null; expected_wins: number; fair_wins: number };
  days: ProfitDay[]; bets: CornerBet[]; unknown_clubs: string[]; accuracy: Record<string, { matches: number; model: number; bet365: number }>;
};
export const CORNERS_OPUS_PATH = "football-evidence-v1/corners-opus/report.json";
/** For its grade until it has 100 live bets. */
export const CORNERS_OPUS_TEST = "604 matches, 1 Nov to 14 Dec 2026";

const number = (v: unknown) => typeof v === "number" && Number.isFinite(v);
const maybe = (v: unknown) => v === null || number(v);
const states = ["open", "won", "lost", "void"];

/** Refuses a file that is not the expected one: a broken upload must never look like an empty record. */
export function readCornersOpus(text: string): CornersOpus {
  const r = JSON.parse(text) as CornersOpus, t = r.record;
  const good = r.version === "corners-opus-1" && Number.isFinite(Date.parse(r.at)) && t && [t.bets, t.settled, t.wins, t.losses, t.pending, t.void, t.profit, t.expected_wins, t.fair_wins].every(number) && maybe(t.roi) && maybe(t.profit_best)
    && Array.isArray(r.days) && Array.isArray(r.unknown_clubs) && Array.isArray(r.bets)
    && r.bets.every(b => states.includes(b.state) && [b.odds, b.best, b.p].every(number) && [b.later, b.last, b.count, b.units].every(maybe) && Number.isFinite(Date.parse(b.kickoff)) && Number.isFinite(Date.parse(b.taken)));
  if (!good) throw new Error("Unexpected corners record");
  return r;
}

const signed = (n: number) => `${n > 0 ? "+" : ""}${n.toFixed(2)}u`;

export function cornersOpusModel(r: CornersOpus): { row: ModelRow; history: ProfitHistory } {
  const t = r.record;
  const row: ModelRow = {
    id: "corners_opus", name: "Corners Opus 5.6", group: "Football research", cohort: "Live paper", date: r.at, status: null, link: "#corners-opus-bets",
    note: "Started 2 January 2027 after the hidden test against Fable. One 1u paper bet a match on match or team corners, from 5% expected profit at odds of 1.50 to 3.00, at the first Bet365 price we read. Zero real stake.",
    settled: t.settled, pending: t.pending, wins: t.wins, losses: t.losses, stake: t.settled, profit: t.profit, roi: t.settled ? t.roi : null,
    lines: t.settled ? [`Won ${t.wins}, model expected ${t.expected_wins.toFixed(1)}, Bet365's own odds say ${t.fair_wins.toFixed(1)}.`, t.profit_best === null ? "" : `At the best price of four bookmakers: ${signed(t.profit_best)}.`] : null,
  };
  const history = t.settled ? compactHistory({ days: r.days, settled: t.settled, profit: r.days.at(-1)?.cumulative ?? 0, omitted: 0, note: "Paper bets, 1u each, at the Bet365 price." }, t) : { days: [], settled: 0, profit: 0, omitted: 0 };
  return { row, history };
}

export const openBets = (r: CornersOpus) => r.bets.filter(b => b.state === "open").sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff));
