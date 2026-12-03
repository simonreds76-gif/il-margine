import "server-only";
import { existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import type { ResearchClubMatch, ResearchPlayerMatch } from "./football-research";

export type ResearchCupClub = {
  matches: (ResearchClubMatch & {competition: string})[];
  players: Record<string,(ResearchPlayerMatch & {competition: string})[]>;
  members: {slug: string; name: string; position: string}[];
  benches?: Record<string,{date:string;opponent:string;venue:"home"|"away";competition:string;status:"unused"|"listed"}[]>;
  coverage: {finishedFixtures: number; fixturesWithPlayers: number; fixturesWithTeamStats: number; competitions: string[]};
};

const file = path.join(process.cwd(), "src", "data", "football-research-cups.json");
let snapshot: Record<string,ResearchCupClub> | undefined;
let modified = -1;

export function researchCupClub(slug: string): ResearchCupClub | null {
  if (!snapshot || process.env.NODE_ENV === "development") {
    if (!existsSync(file)) return null;
    const time = statSync(file).mtimeMs;
    if (!snapshot || time !== modified) {
      snapshot = (JSON.parse(readFileSync(file, "utf8")) as {clubs: Record<string,ResearchCupClub>}).clubs;
      modified = time;
    }
  }
  return Object.hasOwn(snapshot, slug) ? snapshot[slug] : null;
}
