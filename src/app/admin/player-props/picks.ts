/** The private picks file, and the small sums the panel does with it. No server code here: the board and its test both use it. */
export type Grade = "A" | "B" | "C";
export type Odds = { book: string; odds: number; read: string; old: boolean };
export type Match = {
  id: string; kickoff: string; league: string; home: string; away: string;
  teams: "official" | "expected" | "none"; seen?: string | null; priced: string[];
};
export type Pick = {
  id: string; match: string; player: string; club: string;
  market: "shots" | "shots_on_target" | "fouls_committed" | "tackles"; line: number; boost: boolean;
  best: number; books: string[]; odds: Odds[]; chance: number; fair: number; ev: number; grade: Grade; take: number;
  start: number; expected: number | null; matchup: number | null; zone: number | null; rate: number | null; mins: number | null;
  first: { at: string; odds: number };
};
export type Tested = Record<Grade, { bets: number; roi: number; low: number; high: number }>;
export type Snapshot = {
  version: 1; at: string; made: string | null; tested: Tested;
  reads: Record<string, string>; matches: Match[]; picks: Pick[];
};

export const MARKETS: Record<Pick["market"], string> = { shots: "Shots", shots_on_target: "Shots on target", fouls_committed: "Fouls", tackles: "Tackles" };
export const gradeOf = (ev: number): Grade => (ev >= 0.2 - 1e-9 ? "A" : ev >= 0.1 - 1e-9 ? "B" : "C");

/** Refuses a file that is not the one the board expects, so a broken upload shows as an error and never as "no picks". */
export function readSnapshot(text: string): Snapshot {
  const s = JSON.parse(text) as Snapshot;
  const ids = new Set(s.matches?.map((m) => m.id));
  if (s.version !== 1 || !Number.isFinite(Date.parse(s.at)) || !Array.isArray(s.picks) ||
      !s.picks.every((p) => ids.has(p.match) && p.market in MARKETS && p.best > 1 && p.fair > 1 && Array.isArray(p.odds)))
    throw new Error("Unexpected picks file");
  return s;
}

export type Filters = { grade: "AB" | "A" | "all"; match: string; market: string; book: string; search: string };
export type Row = Pick & { shownOdds: number; shownBooks: string[]; shownEv: number; shownGrade: Grade };

/**
 * The rows for these filters, best value first. With one bookmaker chosen, everything is worked out
 * again at that bookmaker's odds, and a pick that is not worth 5% there is left out.
 */
export function rowsFor(s: Snapshot, f: Filters): Row[] {
  const rows: Row[] = [];
  for (const p of s.picks) {
    if (f.match !== "all" && p.match !== f.match) continue;
    if (f.market !== "all" && p.market !== f.market) continue;
    if (f.search && !`${p.player} ${p.club}`.toLowerCase().includes(f.search.trim().toLowerCase())) continue;
    let row: Row = { ...p, shownOdds: p.best, shownBooks: p.books, shownEv: p.ev, shownGrade: p.grade };
    if (f.book !== "all") {
      if (p.boost && f.book !== "Grosvenor") continue;
      const o = p.odds.find((x) => x.book === f.book && !x.old);
      const ev = o ? o.odds * p.chance - 1 : -1;
      if (!o || ev < 0.05 - 1e-9) continue;
      row = { ...row, shownOdds: o.odds, shownBooks: [o.book], shownEv: ev, shownGrade: gradeOf(ev) };
    }
    if (f.grade === "A" ? row.shownGrade !== "A" : f.grade === "AB" && row.shownGrade === "C") continue;
    rows.push(row);
  }
  return rows.sort((a, b) => b.shownEv - a.shownEv);
}
