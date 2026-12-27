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
  /** Under 75% to start and the teams are not out: no better than a B until they are. Set by panel.py. */
  doubt?: boolean;
  /** The lower of his shots and shots on target: for information, not a second tip. */
  second?: boolean;
  /** The other one of that pair, in words. */
  also?: string;
  /** Tonight's exact position from the official teams, and his own counts in his starts there, newest last. */
  role?: { name: string; moved: boolean; last: number[]; over: number };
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
export const gradeOf = (ev: number, odds: number, capped = false): Grade => (ev >= 0.2 - 1e-9 ? (capped ? "B" : "A") : ev >= 0.1 - 1e-9 || odds <= 2 + 1e-9 ? "B" : "C");

/** Refuses a file that is not the one the board expects, so a broken upload shows as an error and never as "no picks". */
export function readSnapshot(text: string): Snapshot {
  const s = JSON.parse(text) as Snapshot;
  const ids = new Set(s.matches?.map((m) => m.id));
  if (s.version !== 1 || !Number.isFinite(Date.parse(s.at)) || !Array.isArray(s.picks) ||
      !s.picks.every((p) => ids.has(p.match) && p.market in MARKETS && p.best > 1 && p.fair > 1 && Array.isArray(p.odds)))
    throw new Error("Unexpected picks file");
  return s;
}

/** Tonight's position and what he did there against this line, in one sentence. */
export function positionLine(role: NonNullable<Pick["role"]>): string {
  const n = role.last.length;
  const there = n ? `There he beat this line in ${role.over} of ${n} start${n === 1 ? "" : "s"}: ${role.last.slice(-10).join(", ")}${n > 10 ? " (last 10)" : ""}.` : "No starts there in our team sheets yet.";
  return `Position tonight: ${role.name}${role.moved ? ", not his usual one" : ""}. ${there}`;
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

/**
 * His shots and his shots on target are one tip: the one with more value keeps its grade, the other becomes a C.
 * The same rule as panel.py, worked out again here because the value changes with the chosen bookmaker.
 */
function oneTip(rows: Row[]): Row[] {
  const pairs = new Map<string, Row[]>();
  for (const r of rows)
    if ((r.market === "shots" || r.market === "shots_on_target") && !r.boost && r.shownGrade !== "C")
      pairs.set(`${r.match}|${r.pid}`, [...(pairs.get(`${r.match}|${r.pid}`) ?? []), r]);
  const lower = new Set([...pairs.values()].filter((g) => g.length === 2).map(([a, b]) => (a.shownEv >= b.shownEv ? b : a).id));
  return rows.map((r) => (lower.has(r.id) ? { ...r, shownGrade: "C", second: true } : r));
}

export type Filters = { grade: "AB" | "A" | "all"; match: string; market: string; book: string; search: string };
export type Row = Pick & { shownOdds: number; shownBooks: string[]; shownEv: number; shownGrade: Grade };

/**
 * The rows for these filters, best value first. With one bookmaker chosen, everything is worked out
 * again at that bookmaker's odds, and a pick that is not worth 5% there is left out.
 */
export function rowsFor(s: Snapshot, f: Filters): Row[] {
  const all: Row[] = [];
  for (const p of s.picks) {
    let row: Row = { ...p, shownOdds: p.best, shownBooks: p.books, shownEv: p.ev, shownGrade: p.grade };
    if (f.book !== "all") {
      if (p.boost && f.book !== "Grosvenor") continue;
      const o = p.odds.find((x) => x.book === f.book && !x.old);
      const ev = o ? o.odds * p.chance - 1 : -1;
      if (!o || ev < 0.05 - 1e-9) continue;
      row = { ...row, shownOdds: o.odds, shownBooks: [o.book], shownEv: ev, shownGrade: gradeOf(ev, o.odds, p.rare || p.doubt), second: false, also: undefined };
    }
    all.push(row);
  }
  const rows = (f.book === "all" ? all : oneTip(all)).filter((r) =>
    (f.match === "all" || r.match === f.match) && (f.market === "all" || r.market === f.market) &&
    (!f.search || `${r.player} ${r.club}`.toLowerCase().includes(f.search.trim().toLowerCase())) &&
    (f.grade === "all" || (f.grade === "A" ? r.shownGrade === "A" : r.shownGrade !== "C")));
  return rows.sort((a, b) => b.shownEv - a.shownEv);
}
