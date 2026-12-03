import "server-only";
import captures from "@/data/football-research-scorer-quotes.json";
import { anytimeMarket } from "./football-uk-prices";
import type { ResearchQuote } from "./football-research";
import type { BoardFixture } from "@/components/fair-odds-lab/daily-board-data";
import { researchClubSlug } from "./football-research-links";

type Capture = {league:string; kickoff:string; sides:{club:string;capturedAt:string;players:Record<string,Record<string, number>>}[]};

export function fixtureScorerPrices(fixture: BoardFixture) {
  const teams = fixture.teams.map(t => researchClubSlug(fixture.league,t.name));
  const capturesForFixture = (captures as Capture[]).filter(c => c.league === fixture.league &&
    Date.parse(c.kickoff) === Date.parse(fixture.kickoffUtc) && c.sides.length === 2 &&
    c.sides.every((side,i) => side.club === teams[i]));
  return (side:number, player:string | undefined): ResearchQuote[] => {
    if (!player) return [];
    return capturesForFixture.flatMap(c => {
      const s = c.sides[side];
      const prices = Object.hasOwn(s.players,player) ? s.players[player] : {};
      return Object.entries(prices).map(([bookmaker,decimal]) => ({
        fixture:fixture.teams.map(t => t.name).join(" v "),kickoff:fixture.kickoffUtc, market:anytimeMarket,
        line:null,side:"To score",bookmaker,decimal,capturedAt:s.capturedAt,
      }));
    });
  };
}
