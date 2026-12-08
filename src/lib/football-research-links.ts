import clubs from "../data/football-research-clubs.json";
import { foldNameText } from "./player-name-matching";

export function researchNameKey(text: string) {
  return foldNameText(text).toLowerCase().replace(/[^a-z0-9]/g, "");
}

const leagues: Record<string, string> = {
  epl: "premierleague", englandpremierleague: "premierleague", englishpremierleague: "premierleague",
  laligaeasports: "laliga", laligaspanish: "laliga", italianseriea: "seriea",
  germanbundesliga: "bundesliga", frenchligue1: "ligue1",
};

export function researchClubSlug(league: string, name: string): string | null {
  const competition = researchNameKey(league);
  const key = researchNameKey(name);
  if (!competition || !key) return null;
  const matches = clubs.filter(c => researchNameKey(c.league) === (leagues[competition] || competition)
    && c.aliases.some(alias => researchNameKey(alias) === key));
  return matches.length === 1 ? matches[0].slug : null;
}
