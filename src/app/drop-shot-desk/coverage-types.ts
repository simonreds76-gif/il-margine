export type CoverageRow = {
  name: string;
  scheduled: number | null;
  odds: number;
  drops: number;
  retained: boolean;
};

export type FixtureProgramme = {
  day: string;
  observed: string;
  checked: string;
  retained: boolean;
  groups: {name: string; odds: number; drops: number; matches: {home: string; away: string; start: string}[];
    lastMoves?: {home:string; away:string; start:string; selection:string; before:string; after:string; old:number; new:number}[]}[];
};

export type CoverageReport = {
  tour: "ATP" | "WTA";
  observed: string;
  calendarComplete: boolean;
  days: Record<string, CoverageRow[]>;
  nextDay?: FixtureProgramme;
  programmes?: Record<string,FixtureProgramme>;
};
