/** The private picks file, and the small sums the panel does with it. No server code here: the board and its test both use it. */
export type Grade = "A" | "B" | "C";
export type Odds = { book: string; odds: number; read: string; old: boolean };
export type Match = {
  id: string; kickoff: string; league: string; home: string; away: string;
  teams: "official" | "expected" | "none"; seen?: string | null; priced: string[];
};
export type Pick = {
  id: string; match: string; pid: string; player: string; club: string;
  market: "shots" | "shots_on_target" | "fouls_committed" | "tackles"; line: number; boost: boolean;
  best: number; books: string[]; odds: Odds[]; chance: number; fair: number; ev: number; grade: Grade; take: number;
  start: number; expected: number | null; matchup: number | null; zone: number | null; rate: number | null; mins: number | null;
  first: { at: string; odds: number };
  /** How often he beat this line in his last starts: [times, starts]. Missing in files saved before 27 December 2026. */
  landed?: [number, number] | null;
  /** 4 of his last 20 or fewer: never better than a B. Set by panel.py. */
  rare?: boolean;
};
/** One offered line of a player with a signal: our chance, the best odds and the value, good or bad. */
export type Rung = { market: Pick["market"]; line: number; chance: number; fair: number; best: number; books: string[]; ev: number };
export type Tested = Record<Grade, { bets: number; roi: number; low: number; high: number }>;
export type Snapshot = {
  version: 1; at: string; made: string | null; tested: Tested;
  reads: Record<string, string>; matches: Match[]; picks: Pick[];
  /** By "match|player". Missing in files saved before 25 December 2026, 13:00. */
  ladders?: Record<string, Rung[]>;
};

export const MARKETS: Record<Pick["market"], string> = { shots: "Shots", shots_on_target: "Shots on target", fouls_committed: "Fouls", tackles: "Tackles" };
/** At 2.00 or shorter, 5% of value is enough for a B. The same rule as panel.py in the match archive. */
export const gradeOf = (ev: number, odds: number, rare = false): Grade => (ev >= 0.2 - 1e-9 ? (rare ? "B" : "A") : ev >= 0.1 - 1e-9 || odds <= 2 + 1e-9 ? "B" : "C");

/** Refuses a file that is not the one the board expects, so a broken upload shows as an error and never as "no picks". */
export function readSnapshot(text: string): Snapshot {
  const s = JSON.parse(text) as Snapshot;
  const ids = new Set(s.matches?.map((m) => m.id));
  if (s.version !== 1 || !Number.isFinite(Date.parse(s.at)) || !Array.isArray(s.picks) ||
      !s.picks.every((p) => ids.has(p.match) && p.market in MARKETS && p.best > 1 && p.fair > 1 && Array.isArray(p.odds)))
    throw new Error("Unexpected picks file");
  return s;
}

/** A player's lines by market, in the order of MARKETS, with every line up to the highest one offered (null: nobody offers it). */
export function ladderOf(s: Snapshot, pick: { match: string; pid: string }): { market: Pick["market"]; rungs: (Rung | null)[] }[] {
  const all = s.ladders?.[`${pick.match}|${pick.pid}`] ?? [];
  return (Object.keys(MARKETS) as Pick["market"][]).flatMap((market) => {
    const mine = all.filter((r) => r.market === market);
    if (!mine.length) return [];
    const top = Math.max(...mine.map((r) => r.line));
    return [{ market, rungs: Array.from({ length: top + 0.5 }, (_, i) => mine.find((r) => r.line === i + 0.5) ?? null) }];
  });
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
      row = { ...row, shownOdds: o.odds, shownBooks: [o.book], shownEv: ev, shownGrade: gradeOf(ev, o.odds, p.rare) };
    }
    if (f.grade === "A" ? row.shownGrade !== "A" : f.grade === "AB" && row.shownGrade === "C") continue;
    rows.push(row);
  }
  return rows.sort((a, b) => b.shownEv - a.shownEv);
}
