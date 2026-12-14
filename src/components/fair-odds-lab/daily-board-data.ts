export type BoardPlayer = {
  id: string; name: string; number?: string | number | null; role: string; lineIndex?: number | null; slotIndex?: number | null;
  photoUrl?: string | null; modelProbability: number | null; fairOdds: number | null;
  bookmakerOdds: number | null; priceCapturedAt: string | null; expectedMinutes: number | null;
  modelGeneratedAt: string | null; modelVersion: string | null; pricingStatus: string; inputThrough?: string | null;
  latestLeagueAppearance?: string | null; historyVerifiedAt?: string | null;
  /** New model only: its club's last played league match, and when the board run checked it. */
  latestClubMatch?: string | null; historyCheckedAt?: string | null;
  pricingReason?: string | null; bookmakerReason?: string | null; bookmakerStatus?: string; historyMatches?: number | null; rateBasis?: string | null;
  atgPrices?: {bookmaker:string; decimal:number; capturedAt:string}[];
  penaltyActive: boolean; penaltyInheritedFrom: string | null;
};
export type BoardTeam = { name: string; formation: string; players: BoardPlayer[]; substitutes: string[]; primaryColor?: string; secondaryColor?: string; logoPath?: string;
  lineupComplete: boolean; activePenaltyTaker: string | null; penaltyInheritedFrom: string | null };
export type BoardFixture = { id: string; league: string; competition: string; date: string; kickoffUtc: string;
  lineupStatus: "expected" | "confirmed" | "pending"; lineupObservedAt: string | null; lineupChangedAt: string | null; teams: BoardTeam[];
  /** "last_league_eleven" when no line-up is out yet and the eleven is the club's last league start. */
  lineupSource?: string | null;
  /** Confirmed eleven placed from PitchAPI's predicted sheet until PitchAPI confirms its own. */
  positionsEstimated?: boolean };
export type DailyBoard = { schemaVersion: number; generatedAt: string | null; fixtures: BoardFixture[]; leaguesCovered: string[] };

/** The reader's view of the board: the same player shape, pricing contract and penalty context as the fixture page. */
export type LabPlayerForm = { appearances: number; goals: number | null; shots: number | null; onTarget: number | null };
export type LabPlayer = import("./TacticalPitch").PitchPlayer & { id: string; expectedMinutes: number | null; form: LabPlayerForm | null };
export type LabTeam = Omit<import("./TacticalPitch").PitchSide, "players"> & {
  players: LabPlayer[]; substitutes: string[]; complete: boolean; clubHref: string | null;
  penalty: import("./penalty-context").PenaltyContext;
};
export type LabFixture = {
  id: string; href: string; league: string; competition: string; date: string; kickoffUtc: string;
  lineupStatus: BoardFixture["lineupStatus"]; lineupSource?: string | null; lineupObservedAt: string | null; lineupChangedAt: string | null; teams: LabTeam[];
  positionsEstimated?: boolean;
};
export const competitions = [["epl", "Premier League"], ["serie-a", "Serie A"], ["la-liga", "La Liga"], ["bundesliga", "Bundesliga"], ["ligue-1", "Ligue 1"]];
export type LabBoardView = { leagueImages: Record<string,string>; generatedAt: string | null; signalsIssuedAt: string | null; fixtures: LabFixture[] };
export const emptyBoard: DailyBoard ={ schemaVersion: 1, generatedAt: null, fixtures: [], leaguesCovered: [] };
export function isDailyBoard(value: unknown): value is DailyBoard {
  if (!value || typeof value !== "object") return false;
  const b = value as DailyBoard;
  return b.schemaVersion === 1 && Array.isArray(b.fixtures) && b.fixtures.every(f =>
    typeof f.id === "string" && typeof f.date === "string" && Number.isFinite(Date.parse(f.kickoffUtc)) &&
    Array.isArray(f.teams) && f.teams.length === 2 && f.teams.every(t => typeof t.name === "string" &&
      Array.isArray(t.players) && t.players.every(p => typeof p.name === "string" && typeof p.id === "string" &&
        (p.modelProbability === null || typeof p.modelProbability === "number" && p.modelProbability > 0 && p.modelProbability < 1) &&
        (p.bookmakerOdds === null || typeof p.bookmakerOdds === "number" && Number.isFinite(p.bookmakerOdds) && p.bookmakerOdds > 1))));
}
