import "server-only";
import editions from "@/data/football-tactical-lineups.json";
import type { BoardFixture } from "@/components/fair-odds-lab/daily-board-data";
import { researchNameKey } from "./football-research-links";

export type TacticalPlayer = {
  name: string;
  profileName?: string;
  number: number | null;
  role: string;
  /** Goalkeeper = -1. Outfield lines count upwards from the defence. */
  row: number | null;
  /** Zero is the team's left flank when facing the opposing goal. */
  slot: number | null;
};
export type TacticalSide = {
  status: "expected" | "confirmed";
  observedAt: string;
  formation: string;
  layout: "positioned" | "shape";
  players: TacticalPlayer[];
};
type Edition = {
  league: string; kickoff: string; teams: string[]; editions: TacticalSide[][];
};

function nameKey(player: {name:string;profileName?:string}) {
  return researchNameKey(player.profileName ?? player.name);
}

function samePlayers(a: {name:string;profileName?:string}[], b: {name:string;profileName?:string}[]) {
  const names = new Set(a.map(nameKey));
  return names.size === 11 && b.length === 11 && b.every(p => names.has(nameKey(p)));
}

export function chooseTacticalSide(fixture: BoardFixture, records: TacticalSide[], side: number): TacticalSide | null {
  const club = fixture.teams[side];
  const changed = Date.parse(fixture.lineupChangedAt ?? fixture.lineupObservedAt ?? "");
  const candidates = records.filter(r => fixture.lineupStatus !== "confirmed" || r.status === "confirmed");
  candidates.sort((a,b) => Number(b.status === "confirmed") - Number(a.status === "confirmed") ||
    Date.parse(b.observedAt) - Date.parse(a.observedAt));
  const latest = candidates[0];
  if (!latest) return null;
  const latestTime = Date.parse(latest.observedAt);
  // Reject equal-time, incompatible editions too. Their order in the file has no temporal meaning.
  const compatible = (r: TacticalSide) => r.status === latest.status &&
    r.formation === latest.formation && samePlayers(latest.players,r.players);
  if (candidates.some(r => r.status === latest.status && Date.parse(r.observedAt) === latestTime && !compatible(r))) return null;

  // A genuine board change supersedes a saved projection. Repeated polling does not.
  const useBoard = club.players.length > 0 && fixture.lineupStatus !== "pending" &&
    (fixture.lineupStatus === "confirmed" || latest.status !== "confirmed") &&
    (changed >= latestTime || (!Number.isFinite(changed) && fixture.lineupStatus === "confirmed"));
  if (useBoard && (club.formation !== latest.formation || !samePlayers(club.players, latest.players))) return null;

  for (const previous of candidates) {
    if (!compatible(previous)) break;
    if (previous.layout === "positioned") {
      const coords = new Map(previous.players.map(p => [nameKey(p), `${p.row}/${p.slot}`]));
      const tiedConflict = candidates.some(r => r.layout === "positioned" && r.observedAt === previous.observedAt &&
        compatible(r) && r.players.some(p => coords.get(nameKey(p)) !== `${p.row}/${p.slot}`));
      if (tiedConflict) {
        return {...latest, layout:"shape", players:latest.players.map(p => ({...p,row:null,slot:null,role:""}))};
      }
      if (previous === latest) return latest;
      const positions = new Map(previous.players.map(p => [nameKey(p),p]));
      const players = latest.players.map(p => {
        const position = positions.get(nameKey(p))!;
        return {...p, row:position.row, slot:position.slot, role:position.role};
      });
      return {...latest, layout:"positioned", players};
    }
  }
  return latest;
}

export function tacticalLineups(fixture: BoardFixture): [TacticalSide | null, TacticalSide | null] {
  const find = (editions as Edition[]).filter(r => r.league === fixture.league &&
    Date.parse(r.kickoff) === Date.parse(fixture.kickoffUtc) && r.teams.length === 2 &&
    r.teams.every((name,i) => researchNameKey(name) === researchNameKey(fixture.teams[i].name)));
  if (find.length !== 1) return [null, null];
  const select = (i: number) => chooseTacticalSide(fixture, find[0].editions.map(e => e[i]), i);
  return [select(0), select(1)];
}
