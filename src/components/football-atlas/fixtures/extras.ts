export type SeasonRecord = { p: number; w: number; d: number; l: number; gf: number; ga: number };
export type TeamSeason = { all: SeasonRecord; home: SeasonRecord; away: SeasonRecord; last: string };
export type Person = { name: string; image: string | null };
export type MeetingForm = { last: string; n: number; goals: number; over: number; both: number };
/** What Matchday knows about a fixture besides its history: built on the server, small enough to ship whole. */
export type MatchdayExtras = {
  form: Record<string, MeetingForm>;
  season: { label: string; through: string; teams: Record<string, TeamSeason> };
  penalties: Record<string, { first: Person; second: Person | null; href: string }>;
  lab: Record<string, { href: string; scorers: (Person & { fair: number })[][] }>;
};
