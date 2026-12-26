import "server-only";
import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import playerMetrics from "../data/football-research-metrics.json";
import clubMetrics from "../data/football-research-club-metrics.json";
import { researchNameKey } from "./football-research-links";

export type ResearchQuote = {
  fixture: string; kickoff: string; market: string; line: number | null; side: string;
  bookmaker: string; decimal: number; capturedAt: string;
};
type Match = { date: string; opponent: string; venue: "home" | "away"; metricValues?: (number | null)[] };
export type ResearchMetric = {key: string; label: string; group: string; aggregation: "sum" | "mean" | "max"};
export const researchMetricCatalog = playerMetrics as ResearchMetric[];
export const researchClubMetricCatalog = clubMetrics as ResearchMetric[];
export type ResearchClubMatch = Match & {
  gf: number; ga: number; xg: number | null; xga: number | null; shots: number | null;
  onTarget: number | null; corners: number | null; fouls: number | null; saves: number | null;
};
export type ResearchPlayerMatch = Match & {
  minutes: number; started: boolean | null; goals: number | null; assists: number | null;
  shots: number | null; onTarget: number | null; xg: number | null; fouls: number | null;
  foulsWon: number | null; tackles: number | null; saves: number | null; priorSeriesXg: number | null;
};
export type ResearchPlayer = {
  slug: string; name: string; aliases: string[]; position: string; matches: ResearchPlayerMatch[];
  quotes: ResearchQuote[];
  bench?: {date:string;opponent:string;venue:"home"|"away";status:"unused"|"listed"}[];
  identityNote?: string;
};
export type ResearchClub = {
  slug: string; name: string; league: string; matches: ResearchClubMatch[];
  players: ResearchPlayer[]; quotes: ResearchQuote[];
};

const snapshotFile = path.join(process.cwd(), "src", "data", "football-research.json");
type ProfileSnapshot = {asOf: string; season: string; clubs: ResearchClub[]};
let cached: ProfileSnapshot | undefined;
let modified = -1;
function currentSnapshot(): ProfileSnapshot {
  if (cached && process.env.NODE_ENV !== "development") return cached;
  const time = statSync(snapshotFile).mtimeMs;
  if (!cached || time !== modified) {
    cached = JSON.parse(readFileSync(snapshotFile, "utf8")) as ProfileSnapshot;
    modified = time;
  }
  return cached;
}
export const researchSnapshot = {
  get asOf() { return currentSnapshot().asOf; },
  get season() { return currentSnapshot().season; },
  get clubs() { return currentSnapshot().clubs; },
};

export function researchClub(slug: string) {
  return researchSnapshot.clubs.find(club => club.slug === slug) ?? null;
}

/** Restrict every alias to one unique player in this club. */
export function researchPlayer(club: ResearchClub, name: string): ResearchPlayer | null {
  const key = researchNameKey(name);
  if (!key) return null;
  const found = club.players.filter(p => [p.name, p.slug, ...p.aliases].some(alias => researchNameKey(alias) === key));
  return found.length === 1 ? found[0] : null;
}

export function latestPlayedLeagueDate(matches: ResearchPlayerMatch[], before: number) {
  return matches.reduce<string | null>((latest, match) => {
    const date = Date.parse(match.date);
    return match.minutes > 0 && date < before && (!latest || date > Date.parse(latest)) ? match.date : latest;
  }, null);
}
