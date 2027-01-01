/** The private report of the 2027 tennis models, as scripts/tennis_2027_report.py writes it. Read only: nothing is worked out again here. */
import type { ProfitDay } from "./model-profit-history";

export type Record2027 = {
  id: string; label: string; kind: "live" | "past"; note: string; bets: number; settled: number; wins: number; losses: number; pending: number; void: number; other: number;
  profit: number; roi: number | null; expected_wins: number | null; average_odds: number | null; tournaments: number; range: [number, number] | null;
  word: string | null; target: { bets: number; tournaments: number; date: string } | null; days: ProfitDay[];
};
export type Model2027 = { id: string; name: string; what: string; problem: string | null; note: string; records: Record2027[]; forecast: { state: string; checked_at: string; pairs: number | null; listed_matches: number | null } | null };
export type Bet2027 = { model: string; record: string; label: string; start: string; seen: string; status: "win" | "loss" | "pending" | "void" | "other"; profit: number | null; odds: number; chance: number; match: string; pick: string; count: number | null; later: number | null };
export type Report2027 = { version: string; at: string; starts: string; models: Model2027[]; bets: Bet2027[] };

export const REPORT_BUCKET = "statshub-daily-private";
export const REPORT_PATH = "tennis-evidence-v1/models-2027/report.json";

const number = (v: unknown) => typeof v === "number" && Number.isFinite(v);
const maybe = (v: unknown) => v === null || number(v);
const kinds = ["live", "past"];
const recordOk = (r: Record2027) => !!r && typeof r.id === "string" && typeof r.label === "string" && kinds.includes(r.kind)
  && [r.bets, r.settled, r.wins, r.losses, r.pending, r.void, r.other, r.profit, r.tournaments].every(number) && [r.roi, r.expected_wins, r.average_odds].every(maybe)
  && (r.range === null || r.range.length === 2 && r.range.every(number)) && Array.isArray(r.days);
const betOk = (b: Bet2027) => !!b && number(b.odds) && number(b.chance) && maybe(b.profit) && Number.isFinite(Date.parse(b.start)) && Number.isFinite(Date.parse(b.seen));
export function readReport(data: unknown): Report2027 | null {
  const r = data as Report2027;
  return r?.version === "tennis-2027-1" && Number.isFinite(Date.parse(r.at)) && Number.isFinite(Date.parse(r.starts)) && Array.isArray(r.models) && r.models.every(m => Array.isArray(m?.records) && m.records.every(recordOk))
    && Array.isArray(r.bets) && r.bets.every(betOk) ? r : null;
}
const day = (s: string) => new Date(s).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
/** The bets to look at now: AD1, H2 (total games and handicaps), HT1 (market-derived handicaps) and the women's bets at Bet365's first odds (W1, T1). F1's would drown them. */
const DAY = 24 * 3600000, WATCHED = ["ad1", "h2", "ht1", "w1", "t1"];
export const newBets = (r: Report2027, now: number) => r.bets.filter(b => WATCHED.includes(b.model) && (b.status === "pending" || now - Date.parse(b.seen) <= DAY))
  .sort((a, b) => Number(b.status === "pending") - Number(a.status === "pending") || (a.status === "pending" ? 1 : -1) * (Date.parse(a.start) - Date.parse(b.start)));
export const betsTitle = (title: string, listed: number, all: number) => `${title} (${listed < all ? `the newest ${listed.toLocaleString("en-GB")} of ${all.toLocaleString("en-GB")}` : listed})`;
export const progress = (r: Record2027) => r.target ? `${r.settled} of ${r.target.bets} bets, ${r.tournaments} of ${r.target.tournaments} tournaments. Verdict then, or on ${day(r.target.date)}.` : null;
export function modelWarning(m: Model2027, now: number): string | null {
  if (m.problem) return "Not scored on the last run. The figures below are the last good ones.";
  if (!m.forecast) return "No forecast run seen yet.";
  if (m.forecast.state !== "CURRENT") return "The last forecast run failed.";
  return now - Date.parse(m.forecast.checked_at) > 30 * 3600000 ? "No forecast run in the last 30 hours." : null;
}
