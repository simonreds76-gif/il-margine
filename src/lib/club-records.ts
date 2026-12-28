import data from "@/data/club-records.json";
import { researchClubSlug } from "./football-research-links";

export type ClubLine = { label: string; bets: number; wins: number; profit: number; roi: number; expected: number; wonAbove: number };
export type ClubRecord = ClubLine & {
  name: string; league: string; crest: string | null; first: string | null; last: string | null;
  luck: { low: number; high: number; position: "above" | "inside" | "below" } | null;
  chart: [string, number, number, number][]; ways: ClubLine[]; seasons: ClubLine[];
  /** This season only. */ home: ClubLine; away: ClubLine;
};
/** What the most profitable clubs of one season returned in the next one. */
export const nextSeason = data.next as { best: number; clubs: number; inProfit: number; bets: number; roi: number; before: number; from: string };
export const clubRecords = data.records as unknown as ClubRecord[];
const bySlug = new Map(clubRecords.map(record => [researchClubSlug(record.league, record.name), record]));
export const clubRecord = (slug: string) => bySlug.get(slug) ?? null;

export const signed = (value: number, digits = 1) => `${value > 0 ? "+" : ""}${value.toFixed(digits)}`;
export const leagueNames: Record<string, string> = { "premier-league": "Premier League", "la-liga": "La Liga", "serie-a": "Serie A", bundesliga: "Bundesliga", "ligue-1": "Ligue 1" };

/** The answer in words, or an honest "too few". */
export function clubRecordAnswer(record: ClubRecord, name: string) {
  const start = `1u on ${name} to win every top-division match since ${record.first?.slice(0, 4)} returned ${signed(record.roi)}% over ${record.bets} bets, ${signed(record.profit)}u in all.`;
  if (!record.luck) return `${start} That is too few bets to judge.`;
  const { low, high, position } = record.luck, range = `Variance alone would give anything from ${signed(low)}% to ${signed(high)}%`;
  return `${start} ${range}, ${position === "inside" ? "so variance would explain it" : `so this is ${position} variance`}.`;
}

/** Dates for the chart's year marks: over a long record, one mark every three years so they never touch. */
export function chartDates(chart: ClubRecord["chart"]) {
  const years = [...new Set(chart.map(([month]) => Number(month.slice(0, 4))))];
  const mark = new Map(years.map((year, i) => [year, years.length > 6 ? years[i - i % 3] : year]));
  return chart.map(([month]) => ({ date: `${mark.get(Number(month.slice(0, 4)))}-${month.slice(5)}-15` }));
}
