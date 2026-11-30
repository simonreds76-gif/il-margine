export type CoverageRow = {
  name: string;
  scheduled: number | null;
  odds: number;
  drops: number;
  retained: boolean;
};

export type CoverageReport = {
  tour: "ATP" | "WTA";
  observed: string;
  calendarComplete: boolean;
  days: Record<string, CoverageRow[]>;
};
