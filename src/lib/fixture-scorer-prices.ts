import "server-only";
import captures from "@/data/football-research-scorer-quotes.json";
import { cache } from "react";
import { publishedResearch, readPublishedResearchFile } from "./published-football-research";
import { anytimeMarket } from "./football-uk-prices";
import type { ResearchQuote } from "./football-research";
import type { BoardFixture } from "@/components/fair-odds-lab/daily-board-data";
import { researchClubSlug } from "./football-research-links";

type Capture = {league:string; kickoff:string; sides:{club:string;capturedAt:string|null;players:Record<string,Record<string, number>>}[]};

const publishedScorerPrices = cache(async (): Promise<Capture[]> => {
  const manifest = await publishedResearch();
  const entry = manifest?.scorerPrices;
  if (!manifest || !entry || typeof entry.path !== "string" ||
      !/^research\/scorers\/[a-f0-9]{12,64}\.json$/.test(entry.path) ||
      !(Date.parse(entry.asOf)<=Date.parse(manifest.asOf))) return [];
  const data = await readPublishedResearchFile(entry.path);
  if (!Array.isArray(data)) return [];
  return data.filter((c): c is Capture => typeof c?.league==="string" && Number.isFinite(Date.parse(c.kickoff)) &&
    Array.isArray(c.sides) && c.sides.length===2 && c.sides.every((s:Capture["sides"][number]) =>
      s && typeof s.club==="string" && s.players && typeof s.players==="object" &&
      !Array.isArray(s.players) && (s.capturedAt===null ? Object.keys(s.players).length===0 :
        Date.parse(s.capturedAt)<=Date.parse(entry.asOf) && Date.parse(s.capturedAt)<Date.parse(c.kickoff))));
});

export async function fixtureScorerPrices(fixture: BoardFixture) {
  const teams = fixture.teams.map(t => researchClubSlug(fixture.league,t.name));
  const capturesForFixture = [...captures as Capture[], ...await publishedScorerPrices()].filter(c => c.league === fixture.league &&
    Date.parse(c.kickoff) === Date.parse(fixture.kickoffUtc) && c.sides.length === 2 &&
    c.sides.every((side,i) => side.club === teams[i]));
  return (side:number, player:string | undefined): ResearchQuote[] => {
    if (!player) return [];
    return capturesForFixture.flatMap(c => {
      const s = c.sides[side];
      const capturedAt=s.capturedAt;
      if (!capturedAt) return [];
      const prices = Object.hasOwn(s.players,player) ? s.players[player] : {};
      if (!prices || typeof prices !== "object" || Array.isArray(prices)) return [];
      return Object.entries(prices).map(([bookmaker,decimal]) => ({
        fixture:fixture.teams.map(t => t.name).join(" v "),kickoff:fixture.kickoffUtc, market:anytimeMarket,
        line:null,side:"To score",bookmaker,decimal,capturedAt,
      }));
    });
  };
}
