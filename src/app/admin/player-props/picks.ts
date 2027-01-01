/** The private picks file, and the small sums the panel does with it. No server code here: the board and its test both use it. */
export type Grade = "A" | "B" | "C";
/** checked: read by hand on Oddschecker or the bookmaker's own page, at the time in read. */
export type Odds = { book: string; odds: number; read: string; old: boolean; checked?: boolean };
export type Match = {
  id: string; kickoff: string; league: string; home: string; away: string;
  teams: "official" | "expected" | "none"; seen?: string | null; priced: string[];
};
export type Pick = {
  id: string; match: string; pid: string; player: string; club: string;
  market: "shots" | "shots_on_target" | "fouls_committed" | "tackles" | "saves"; line: number; boost: boolean;
  best: number; books: string[]; odds: Odds[]; chance: number; fair: number; ev: number; grade: Grade; take: number;
  /** Null for a goalkeeper who is expected but not confirmed: the saves model gives no percentage. */
  start: number | null; expected: number | null; matchup: number | null; zone: number | null; rate: number | null; mins: number | null;
  first: { at: string; odds: number };
  /** How often he beat this line in his last starts: [times, starts]. Missing in files saved before 27 December 2026. */
  landed?: [number, number] | null;
  /** The same over all his starts on record, every competition: [times, starts]. Missing before 30 December 2026. */
  whole?: [number, number] | null;
  /** 4 of his last 20 or fewer, or under 10% of 30 or more starts in all: never better than a B. Set by panel.py. */
  rare?: boolean;
  /** Under 75% to start and the teams are not out: no better than a B until they are. Set by panel.py. */
  doubt?: boolean;
  /** The middle price of the other bookmakers (null with fewer than three) and how many they are. Missing in files saved before 1 January 2027. */
  mid?: number | null; mids?: number;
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
/** With official teams only fresh odds count. These would be an A or a B on older ones: to check by hand, in no record. */
export type Tired = { match: string; player: string; market: Pick["market"]; line: number; odds: number; book: string; read: string; take: number; ev: number };
export type Snapshot = {
  /** Missing in files saved before 31 December 2026. */
  tired?: Tired[];
  version: 1; at: string; made: string | null; tested: Tested;
  reads: Record<string, string>; matches: Match[]; picks: Pick[];
  /** By "match|player". Missing in files saved before 25 December 2026, 13:00. */
  ladders?: Record<string, Rung[]>;
};

export const MARKETS: Record<Pick["market"], string> = { shots: "Shots", shots_on_target: "Shots on target", fouls_committed: "Fouls", tackles: "Tackles", saves: "Saves" };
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

/** The bookmakers of the shown odds, each with the time when its odds were checked by hand. */
export const shownNames = (r: Row, clock: (iso: string) => string) =>
  r.shownBooks.map((book) => {
    const o = r.odds.find((x) => x.book === book && x.checked);
    return o ? `${book} (checked ${clock(o.read)})` : book;
  }).join(", ");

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
      row = { ...row, shownOdds: o.odds, shownBooks: [o.book], shownEv: ev, shownGrade: gradeOf(ev, o.odds, p.rare || p.doubt || p.market === "tackles"), second: false, also: undefined };
    }
    all.push(row);
  }
  const rows = (f.book === "all" ? all : oneTip(all)).filter((r) =>
    (f.match === "all" || r.match === f.match) && (f.market === "all" || r.market === f.market) &&
    (!f.search || `${r.player} ${r.club}`.toLowerCase().includes(f.search.trim().toLowerCase())) &&
    (f.grade === "all" || (f.grade === "A" ? r.shownGrade === "A" : r.shownGrade !== "C")));
  return rows.sort((a, b) => b.shownEv - a.shownEv);
}

/** How the price we name sits against the other bookmakers. Information only: it changes no grade. */
export function middleNote(row: { mid?: number | null; mids?: number; shownOdds: number }): string | null {
  if (!row.mid) return null;
  const gap = Math.round(100 * (row.shownOdds / row.mid - 1));
  return `Others ${row.mid.toFixed(2)} in the middle (${row.mids})${gap > 0 ? `, ours ${gap}% higher` : ""}`;
}

/* GK Saves v1 picks in the same shape as the other signals, so they share the list, the grades and the Post form. */
type Line = Record<string, string>;
export type SavesRecord = Record<Grade, { bets: number; roi: number }>;

const OLD = 3 * 3600_000; // The model reads odds every two hours by day.
const LEAGUES: Record<string, string> = { epl: "Premier League", "serie-a": "Serie A", "la-liga": "La Liga", bundesliga: "Bundesliga", "ligue-1": "Ligue 1", "champions-league": "Champions League" };
const num = (v: string | undefined) => (v?.trim() ? Number(v) : NaN);
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z0-9]+/g, "-");
const bet = (r: Line) => `${r.event_id}|${plain(r.goalkeeper)}|${num(r.line)}`;

/**
 * The model's own choice in each match, one line per match as in its record. Where it already holds a bet, only that one
 * is shown, while it is still worth 5%. `same` says whether two club names are one club by our own ids.
 */
export function withSaves(s: Snapshot, rows: Line[], ledger: Line[], now: number, same: (a: string, b: string) => boolean): Snapshot {
  const open = rows.filter((r) => r.side === "over" && Date.parse(r.kickoff_at) > now && num(r.odds_decimal) > 1 && num(r.model_probability) > 0 && r.candidate_status !== "blocked");
  const held = new Map(ledger.filter((r) => r.status === "pending").map((r) => [r.event_id, r]));
  const chosen = new Map<string, Line>();
  for (const r of open) {
    const mine = held.get(r.event_id);
    if (r.candidate_status === "eligible_shadow" && (mine ? bet(mine) === bet(r) : r.strongest_for_fixture === "yes")) chosen.set(r.event_id, r);
  }
  const matches: Match[] = [...s.matches], picks: Pick[] = [...s.picks], ladders = { ...s.ladders };
  for (const r of chosen.values()) {
    const read = (x: Line): Odds => ({ book: x.bookmaker, odds: num(x.odds_decimal), read: x.captured_at, old: !(now - Date.parse(x.captured_at) <= OLD) });
    const keeper = open.filter((x) => x.event_id === r.event_id && plain(x.goalkeeper) === plain(r.goalkeeper));
    const odds = keeper.filter((x) => bet(x) === bet(r)).map(read).sort((a, b) => b.odds - a.odds);
    const best = Math.max(0, ...odds.filter((o) => !o.old).map((o) => o.odds));
    const chance = num(r.model_probability), ev = best * chance - 1;
    if (ev < 0.05 - 1e-9) continue;
    let match = matches.find((m) => m.kickoff.slice(0, 10) === r.kickoff_at.slice(0, 10) && same(m.home, r.home_team) && same(m.away, r.away_team));
    if (!match) matches.push(match = { id: `gk-${r.event_id}`, kickoff: r.kickoff_at, league: LEAGUES[r.league] ?? r.league, home: r.home_team, away: r.away_team, teams: "expected", priced: [] });
    const pid = `gk-${plain(r.goalkeeper)}`, mine = held.get(r.event_id);
    picks.push({
      id: `gk|${bet(r)}`, match: match.id, pid, player: r.goalkeeper, club: same(match.home, r.team) ? match.home : match.away,
      market: "saves", line: num(r.line), boost: false, best, books: odds.filter((o) => !o.old && o.odds === best).map((o) => o.book), odds,
      chance, fair: 1 / chance, ev, grade: gradeOf(ev, best), take: 1.05 / chance,
      start: r.lineup_status === "confirmed_starter" ? 1 : null, expected: num(r.model_mean), matchup: null, zone: null, rate: null, mins: null,
      first: mine ? { at: mine.created_at, odds: num(mine.odds_decimal) } : { at: r.captured_at, odds: num(r.odds_decimal) },
    });
    ladders[`${match.id}|${pid}`] = [...new Set(keeper.map((x) => num(x.line)))].sort((a, b) => a - b).flatMap((line): Rung[] => {
      const offers = keeper.filter((x) => num(x.line) === line).map(read).filter((o) => !o.old);
      if (!offers.length) return [];
      const top = Math.max(...offers.map((o) => o.odds)), p = num(keeper.find((x) => num(x.line) === line)!.model_probability);
      return [{ market: "saves", line, chance: p, fair: 1 / p, best: top, books: offers.filter((o) => o.odds === top).map((o) => o.book), ev: top * p - 1 }];
    });
  }
  matches.sort((a, b) => a.kickoff.localeCompare(b.kickoff));
  return { ...s, matches, picks, ladders };
}

/** What the model's own settled bets did in each grade, one unit each at the odds taken. Only bets under today's rules: the first 11, in August 2026, were at 5.50 to 11.00. */
export function savesRecord(ledger: Line[]): SavesRecord {
  const settled = ledger.filter((r) => (r.status === "won" || r.status === "lost") && !r.quarantine_reason && r.selection_policy === "near_even_value_v2");
  const of = (g: Grade) => {
    const mine = settled.filter((r) => gradeOf(num(r.edge), num(r.odds_decimal)) === g);
    const won = mine.reduce((sum, r) => sum + (r.status === "won" ? num(r.odds_decimal) - 1 : -1), 0);
    return { bets: mine.length, roi: mine.length ? (100 * won) / mine.length : 0 };
  };
  return { A: of("A"), B: of("B"), C: of("C") };
}
