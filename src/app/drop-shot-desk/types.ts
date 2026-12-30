export type Circuit = "ATP" | "WTA" | "ITF";
export const CIRCUITS: readonly Circuit[] = ["ATP", "WTA", "ITF"];
/** The board a link names; anything else opens the ATP board, as it always has. */
export function circuitOf(value: string | undefined): Circuit {
  return CIRCUITS.find(c => c.toLowerCase() === value?.toLowerCase()) ?? "ATP";
}
export function inCircuit(tour: string, circuit: Circuit) {
  if (circuit === "ITF") return tour === "ITF Men" || tour === "ITF Women";
  return circuit === "WTA" ? tour === "WTA" || tour === "WTA 125" : tour === "ATP" || tour === "Challenger";
}
export type Limit = { amount:number; currency:string };
export type LimitRun = Limit & { start:string; end:string; joined:boolean };
export type Quote = { time: string; price: number; other?: number; gap?: boolean; omittedChanges?: boolean; limit?: Limit };
export type Move = {
  beforeLimit?: Limit; detectionLimit?: Limit;
  limitRuns?: LimitRun[]; fixtureRef?: string; market?:string; fixtureLabel?:string; profit?:number;
  activeUntil?: string; referenceUntil?: string; batchId?: string; batchAt?: string; alertedAt?: string;
  tour: string; league: string; displayLeague?: string; tournamentCity?: string; player: string; opponent: string; start: string;
  before: string; after: string; old: number; new: number; quotes: Quote[];
  result: string; score?: string; notified: boolean; fourPointAlert?: boolean; chartSummary?: boolean; captureCount?: number; qualifying?: boolean;
};
export type Fixture = { previousStart?:string; playState?:"scheduled"|"unknown"|"started"|"unplayed"; verifiedUntil?:string; priced?:boolean; activeUntil?: string; tour: string; league: string; displayLeague?: string; tournamentCity?: string; home: string; away: string; start: string; homePrice?: number; awayPrice?: number };
