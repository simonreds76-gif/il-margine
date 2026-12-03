import "server-only";
import snapshot from "../data/football-research.json";
import { researchNameKey } from "./football-research-links";

export type ResearchQuote = {
  fixture: string; kickoff: string; market: string; line: number | null; side: string;
  bookmaker: string; decimal: number; capturedAt: string;
};
type Match = { date: string; opponent: string; venue: "home" | "away" };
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
};
export type ResearchClub = {
  slug: string; name: string; league: string; matches: ResearchClubMatch[];
  players: ResearchPlayer[]; quotes: ResearchQuote[];
};

export const researchSnapshot = snapshot as { asOf: string; season: string; clubs: ResearchClub[] };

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
