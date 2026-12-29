// Server side of the desk. Turns the collector's snapshot into what the page
// needs: a list of rows, and one match with its full graph.
// Nothing here may be imported by a client component except as a type.
import {
  bookOrder,
  chartIndex,
  chartPoints,
  context,
  fixture,
  flickerOf,
  nowOf,
  outOfLine,
  reversedIn,
  selection,
  sequenceIndex,
  seriesOf,
  steams,
  tallyOf,
  type Base,
  type History,
  type LeaderPeriod,
  type Leaders,
  type Move,
  type RunPoint,
  type Step,
  type Tick,
} from "./moves";
import { packRuns, toColumns, type Columns } from "./pack";
import {
  GRACE,
  lastScan,
  marketAt,
  opportunity,
  standing,
  V3_EDGE,
  verdict,
  waves,
  type LineRun,
  type Verdict,
  type Wave,
} from "./verdict";

export type Run = {
  state: "running" | "complete" | "failed";
  poll: number;
  calls: number;
  due: number | null;
};
export type Health = {
  at: number | null;
  fixtures: number;
  total: number;
  stale: number;
  fresh: number;
  missing: number;
  scheduled?: number;
  unpolled?: number;
  priced?: number;
  flagged?: number;
  old_quote?: number;
  retained?: number;
  old_snapshot?: number;
  invalid_clock?: number;
  // The collector replays every new move against its chart record.
  chart_checked_day?: number;
  chart_failed_day?: number;
};
export type Snapshot = {
  run?: Run | null;
  sport: string;
  threshold: number;
  history?: History;
  leagues?: { league: string; competition: string; scheduled: number; priced: number; eligible: number }[];
  moves: Move[];
  leadIn?: Move[];
  leaders?: Leaders;
  health: Health;
};

type State = "shorter" | "held" | "reversed" | "drifted";
type Match = Pick<Base, "sport" | "event" | "home" | "away" | "kickoff" | "competition" | "league">;

// The paper verdict of a consensus move. `moved` is set on every consensus
// move; the rest only when three or more books can be compared.
export type Call = Partial<Verdict> & {
  moved?: number;
  bestBook?: string;
  bestOdds?: number;
  // The books it was worked out from.
  board?: string;
};

// Everything a row on the list shows. buildRow is the only place that fills
// it: a new field (a verdict, fair odds, a grade) is added here, set there,
// and drawn in Board.tsx.
export type DeskRow = Base &
  Call & {
    // Against this book's own record: below everything before it, or a step
    // down inside a drift.
    tag?: "low" | "pullback";
    // Seconds until the same book put the odds back.
    undone?: number;
    // Seconds since the same book last had these odds: a jump in its feed.
    flicker?: number;
    // % below the lowest of the other books at that moment.
    below?: number;
    // The odds at this book now, against the move.
    now?: { price: number; state: State };
    // Change since the first odds of the day at this book, ready to print.
    day?: string;
    // Books in the order they moved: [book, seconds after the first].
    order?: [string, number][];
    // Which small graph belongs to the row: an index into DeskList.sparks.
    spark?: number;
  };
// One consensus move, with the odds as the median of its books.
export type SteamRow = Call & {
  id: string;
  end: number;
  took: number;
  median: number;
  before: number;
  after: number;
  now?: { price: number; state: State };
  order: [string, number][];
};

// A consensus move that was a Bet one minute after it was first seen, which is
// when the lab judges it. The verdict fields are the ones of that moment.
export type BetRow = Base &
  Call & {
    // When it was judged, in seconds.
    taken: number;
    // Seconds until that book went under the minimum or stopped offering the
    // odds. Absent while they are still there, or if they lasted to kick-off.
    gone?: number;
    // That book's latest odds: now, or the last before kick-off.
    last?: number;
    // The verdict on the odds now, while the match has not started.
    stands?: string;
  };

// On the wire the match is written once, and rows point at it.
export type WireRow = Omit<DeskRow, keyof Match | "order"> & { m: number; o?: number };
export type WireSteam = SteamRow & { row: number };
export type Scope = "upcoming" | "all";
export type DeskList = {
  scan: number;
  scope: Scope;
  sport: string;
  threshold: number;
  run?: Run | null;
  health: Health;
  slate: { total: number; priced: number };
  names: [string, string][];
  leaders?: Leaders;
  tally?: LeaderPeriod;
  matches: Match[];
  // WireRow and WireSteam as columns. `m` points at matches, `o` at orders,
  // and a steam's `row` at the first move of the consensus move.
  rows: Columns;
  orders: [string, number][][];
  sparks: number[][];
  steams: Columns;
  bets: BetRow[];
};
// One match: its moves, and the full graph of every selection and book.
export type MatchData = {
  scan: number;
  sport: string;
  fx: string;
  moves: Move[];
  leadIn: Move[];
  history: History;
};

export const scanOf = (data: Snapshot | null) => data?.run?.poll ?? 0;

export type Index = {
  charts: Map<string, RunPoint[]>;
  points: (id: string) => Tick[];
  // The books behind a drop, in the order they moved.
  order: (m: Move) => [string, number][];
  // The consensus move a drop belongs to, by the collector's rule.
  wave: (m: Move) => Wave | undefined;
  // All of them, each with the move that came first.
  waves: () => { wave: Wave; first: Move }[];
  // Every book's odds on the line of a move, all sides together.
  board: (m: Move) => Record<string, LineRun[]>;
  // Every known receipt of its match, any book and any line, in seconds.
  scans: (m: Move) => number[];
  // Verdicts already worked out: every row of one consensus move shares one.
  calls: Map<Wave, { at: number; call: Call }>;
};

// The snapshot match by match, each with its own small history.
type Part = { moves: Move[]; leadIn: Move[]; history: History; scans?: number[] };
export type Parts = Map<string, Part>;
const partKey = (m: Move) => m.event + "/" + m.kickoff;
export function splitMatches(data: Snapshot): Parts {
  const parts: Parts = new Map();
  const part = (m: Move) => {
    const id = partKey(m);
    let found = parts.get(id);
    if (!found) parts.set(id, (found = { moves: [], leadIn: [], history: {} }));
    return found;
  };
  data.moves.forEach((m, i) => {
    const p = part(m);
    const runs = data.history?.[i];
    if (runs) p.history[p.moves.length] = runs;
    p.moves.push(m);
  });
  for (const m of data.leadIn ?? []) part(m).leadIn.push(m);
  return parts;
}
// The file holds receipts only where a run of odds starts or ends. A run that
// still stands ends at the last scan, so the latest scan is always exact. An
// earlier one is known when any line of the match started or ended there.
function scansOf(p: Part) {
  if (!p.scans) {
    const seen = new Set<number>();
    for (const runs of Object.values(p.history)) for (const [start, , end] of runs) seen.add(start).add(end);
    p.scans = [...seen].sort((a, b) => a - b).map((ms) => ms / 1000);
  }
  return p.scans;
}

// Looks up graphs and follow-on moves for the moves that pass `keep`. Matches
// never affect each other, so the short list can skip the started ones.
export function indexMoves(data: Snapshot, keep: (m: Move) => boolean = () => true, parts?: Parts): Index {
  const history: History = {};
  for (const [i, runs] of Object.entries(data.history ?? {})) {
    const m = data.moves[Number(i)];
    if (m && keep(m)) history[i] = runs;
  }
  const charts = chartIndex(data.moves, history);
  const seen = new Map<string, Tick[]>();
  let sequences: Map<Move, Step[]> | undefined;
  // Every drop of one sequence shares the same steps, so the order is worked out once.
  const orders = new Map<Step[], [string, number][]>();
  const found = new Map<string, Wave[]>();
  const bySelection = new Map<string, Move[]>();
  for (const m of [...(data.leadIn ?? []), ...data.moves]) {
    if (m.kind !== "price" || !keep(m)) continue;
    const id = selection(m);
    if (!bySelection.has(id)) bySelection.set(id, []);
    bySelection.get(id)!.push(m);
  }
  const wavesOf = (id: string) => {
    if (!found.has(id)) found.set(id, waves(bySelection.get(id)!.sort((a, b) => a.received - b.received)));
    return found.get(id)!;
  };
  const inWave = (m: Move, w: Wave, since: number) =>
    Number(m.drop) > 0 && m.received > since && m.received <= w.end && w.books.some((b) => b.book === m.book);
  const boards = new Map<string, Record<string, LineRun[]>>();
  return {
    charts,
    calls: new Map(),
    scans: (m) => scansOf((parts ??= splitMatches(data)).get(partKey(m))!),
    wave: (m) =>
      m.kind === "price" ? wavesOf(selection(m)).findLast((w) => inWave(m, w, w.detected - WAVE)) : undefined,
    waves: () =>
      [...bySelection].flatMap(([id, moves]) =>
        wavesOf(id).map((wave) => ({
          wave,
          first: moves.filter((m) => inWave(m, wave, wave.end - WAVE)).reduce((a, b) => (b.quoted < a.quoted ? b : a)),
        })),
      ),
    board(m) {
      const id = [fixture(m), m.market, m.period, m.line].join("/");
      let books = boards.get(id);
      if (books) return books;
      boards.set(id, (books = {}));
      for (const book of BOOKS) {
        // The collector writes one stretch for all sides of a line, so the
        // sides join again on the moment it starts.
        const joined = new Map<number, LineRun>();
        for (const side of SIDES[m.market] ?? [])
          for (const [start, price, end] of charts.get(selection({ ...m, side }) + "/" + book) ?? []) {
            if (!joined.has(start)) joined.set(start, [start / 1000, end / 1000, {}]);
            joined.get(start)![2][side] = price;
          }
        if (joined.size) books[book] = [...joined.values()].sort((a, b) => a[0] - b[0]);
      }
      return books;
    },
    order(m) {
      sequences ??= sequenceIndex([...(data.leadIn ?? []), ...data.moves].filter(keep));
      const steps = sequences.get(m);
      if (!steps) return [];
      let found = orders.get(steps);
      if (!found) orders.set(steps, (found = bookOrder(steps).map((x) => [x.book, x.after])));
      return found;
    },
    points(id) {
      let found = seen.get(id);
      if (!found) seen.set(id, (found = ticks(charts.get(id))));
      return found;
    },
  };
}
// The recorded odds of one series. Without extra moves the first argument of
// chartPoints is only a label.
const ticks = (runs: RunPoint[] | undefined) => chartPoints({} as Move, [], runs);

const BOOKS = ["crown", "sbobet", "macau", "m8bet", "nova88", "hkjc"];
const DAY = 86400;
const WAVE = 15 * 60;
const SIDES: Record<string, string[]> = {
  "1x2": ["home", "draw", "away"],
  asian_handicap: ["home", "away"],
  totals: ["over", "under"],
};

// The paper verdict of a drop from the odds at `at` (seconds). Empty when it
// is not part of a consensus move.
export function callOf(m: Move, index: Index, at: number): Call {
  const wave = index.wave(m);
  if (!wave) return {};
  const known = index.calls.get(wave);
  if (known?.at === at) return known.call;
  const moved = wave.books.length;
  const offers = at < m.kickoff ? marketAt(index.board(m), m.market, m.side, at, GRACE, index.scans(m)) : [];
  const best = opportunity(offers);
  const call: Call = best
    ? {
        moved,
        ...verdict(best, m.period, m.kickoff - at, moved, V3_EDGE),
        bestBook: best.book,
        bestOdds: best.odds,
        board: offers.map((x) => x.book).join(" "),
      }
    : { moved };
  index.calls.set(wave, { at, call });
  return call;
}

export function buildRow(m: Move, index: Index, now: number): Omit<DeskRow, "spark"> {
  const points = m.kind === "price" ? index.points(seriesOf(m)) : [];
  const state = nowOf(m, points);
  const kind = context(m, points)?.kind;
  const undone = reversedIn(m, points);
  const flicker = flickerOf(m, points);
  const below =
    m.kind === "price" && Number(m.drop) > 0
      ? outOfLine(
          m,
          BOOKS.filter((b) => b !== m.book).map((b) => index.points(selection(m) + "/" + b)),
        )
      : null;
  const day = state && points[0] ? (100 * (state.price - points[0].price)) / points[0].price : null;
  const order = index.order(m);
  return {
    sport: m.sport,
    event: m.event,
    home: m.home,
    away: m.away,
    kickoff: m.kickoff,
    competition: m.competition,
    league: m.league,
    poll: m.poll,
    book: m.book,
    market: m.market,
    period: m.period,
    side: m.side,
    line: m.line,
    kind: m.kind,
    old: m.old,
    new: m.new,
    drop: m.drop,
    received: m.received,
    quoted: m.quoted,
    ...((kind === "low" || kind === "pullback") && { tag: kind }),
    ...(undone != null && { undone }),
    ...(flicker != null && { flicker }),
    ...(below != null && { below }),
    ...(state && { now: { price: state.price, state: state.state } }),
    ...(day != null && { day: (day < 0 ? "−" : "+") + Math.abs(day).toFixed(1) + "%" }),
    ...(order.length > 0 && { order }),
    ...callOf(m, index, now),
  };
}

const middle = (xs: number[]) => {
  const v = [...xs].sort((x, y) => x - y);
  return v.length % 2 ? v[v.length >> 1] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
};

export function buildSteamRow(wave: Wave, first: Move, index: Index, now: number): SteamRow {
  const before = middle(wave.books.map((b) => b.was));
  const after = middle(wave.books.map((b) => b.price));
  const latest = wave.books
    .map((b) => index.points(selection(first) + "/" + b.book).at(-1)?.price)
    .filter((p): p is number => p != null);
  const price = latest.length ? middle(latest) : null;
  return {
    id: selection(first) + "/" + Math.round(wave.end * 1000),
    end: Math.round(wave.end * 1000),
    took: Math.max(0, wave.end - first.received),
    median: wave.median,
    before,
    after,
    ...(price != null && {
      now: {
        price,
        state:
          price < after - 0.0005
            ? "shorter"
            : price <= after + 0.005
              ? "held"
              : price >= before - 0.0005
                ? "reversed"
                : "drifted",
      },
    }),
    order: wave.books.map((b) => [b.book, b.after]),
    ...callOf(first, index, now),
  };
}

// Seconds from `taken` until a book's odds on a side fell under `minimum`, or
// the book was missing from the line at a later scan, looking no further than
// `until`. Undefined if they never did.
export function goneAfter(
  runs: LineRun[],
  side: string,
  taken: number,
  minimum: number,
  until: number,
  scans: number[],
) {
  for (let i = runs.findLastIndex(([start]) => start <= taken); i >= 0; i++) {
    const [, end] = runs[i];
    const next = runs[i + 1]?.[0] <= until ? runs[i + 1] : undefined;
    const missed = scans.find((t) => t > end + 1 && t <= until);
    const left = missed != null ? !next || next[0] > missed + 1 : !next && until > end + GRACE;
    if (left) return Math.max(0, end - taken);
    if (!next) return;
    if ((next[2][side] ?? 0) < minimum) return next[0] - taken;
  }
}

// The Bets of one match. A Bet needs a full-time line where three books
// shortened one side, so nothing else is looked at.
function betsOfMatch(data: Snapshot, id: string, part: Part, now: number): BetRow[] {
  const lines = new Map<string, Map<string, Set<string>>>();
  for (const m of [...part.leadIn, ...part.moves]) {
    if (m.kind !== "price" || m.period !== "full_time" || !(Number(m.drop) > 0)) continue;
    const line = m.market + "/" + m.line;
    if (!lines.has(line)) lines.set(line, new Map());
    const sides = lines.get(line)!;
    if (!sides.has(m.side)) sides.set(m.side, new Set());
    sides.get(m.side)!.add(m.book);
  }
  for (const [line, sides] of lines) if (![...sides.values()].some((books) => books.size >= 3)) lines.delete(line);
  if (!lines.size) return [];
  const own = { ...data, moves: part.moves, leadIn: part.leadIn, history: part.history };
  const keep = (m: Move) => m.period === "full_time" && lines.has(m.market + "/" + m.line);
  const index = indexMoves(own, keep, new Map([[id, part]]));
  return index.waves().flatMap(({ wave, first }): BetRow[] => {
    const taken = wave.detected + 60;
    if (taken > now || !part.moves.includes(first)) return [];
    const call = callOf(first, index, taken);
    if (call.verdict !== "Bet") return [];
    const runs = index.board(first)[call.bestBook!];
    const scans = index.scans(first);
    const until = Math.min(now, first.kickoff);
    const gone = goneAfter(runs, first.side, taken, call.minimum!, until, scans);
    const last =
      now < first.kickoff
        ? standing(runs, now, GRACE, lastScan(scans, now))?.[first.side]
        : runs.findLast(([start]) => start <= until)?.[2][first.side];
    const stands = now < first.kickoff ? callOf(first, index, now) : {};
    const { sport, event, home, away, kickoff, competition, league, poll, book, market, period, side, line, kind } =
      first;
    return [
      {
        ...{ sport, event, home, away, kickoff, competition, league, poll, book, market, period, side, line, kind },
        ...{ old: first.old, new: first.new, drop: first.drop, received: first.received, quoted: first.quoted },
        ...call,
        taken,
        ...(gone != null && { gone: Math.round(gone) }),
        ...(last != null && { last }),
        ...(gone == null && stands.verdict && { stands: stands.verdict + " " + stands.grade }),
      },
    ];
  });
}

// The list for one sport. "upcoming" leaves out matches that had started at
// `now` (seconds), which is what the desk opens with.
export function buildList(data: Snapshot, scope: Scope, now: number): DeskList {
  const keep = (m: Move) => scope === "all" || m.kickoff > now;
  const moves = data.moves.filter(keep);
  // Until the collector sends its own tally, the last 24h is worked out here,
  // from every match.
  const parts = splitMatches(data);
  const index = indexMoves(data, data.leaders ? keep : undefined, parts);
  const matches: Match[] = [];
  const matchAt = new Map<string, number>();
  const rowAt = new Map<Move, number>();
  const sparkAt = new Map<string, number>();
  for (const m of moves) {
    if (m.kind !== "price") continue;
    const id = seriesOf(m);
    if (index.charts.get(id)?.length && !sparkAt.has(id)) sparkAt.set(id, sparkAt.size);
  }
  const orders: [string, number][][] = [];
  const orderAt = new Map<object, number>();
  const rows = moves.map((m, i): WireRow => {
    const { sport, event, home, away, kickoff, competition, league, order, ...rest } = buildRow(m, index, now);
    // Names can change between two scans of one match, so they are part of the key.
    const id = event + "\n" + kickoff + "\n" + home + "\n" + away + "\n" + league + "\n" + competition;
    let at = matchAt.get(id);
    if (at == null) {
      matchAt.set(id, (at = matches.length));
      matches.push({ sport, event, home, away, kickoff, competition, league });
    }
    rowAt.set(m, i);
    const spark = m.kind === "price" ? sparkAt.get(seriesOf(m)) : undefined;
    let o: number | undefined;
    if (order) {
      o = orderAt.get(order);
      if (o == null) orderAt.set(order, (o = orders.push(order) - 1));
    }
    return { m: at, ...rest, ...(o != null && { o }), ...(spark != null && { spark }) };
  });
  const sparks = [...sparkAt.keys()].map((id) => packRuns(index.charts.get(id)!));
  const names = new Map((data.leagues ?? []).map((l) => [l.league, l.competition]));
  for (const m of data.moves) if (m.league) names.set(m.league, m.competition);
  const slate = data.leagues ?? [];
  const pointsOf = (m: Move, book: string) => index.points(selection(m) + "/" + book);
  return {
    scan: scanOf(data),
    scope,
    sport: data.sport,
    threshold: data.threshold,
    run: data.run,
    health: data.health,
    slate: { total: slate.length, priced: slate.filter((l) => l.priced > 0).length },
    names: [...names],
    leaders: data.leaders,
    ...(!data.leaders && {
      tally: tallyOf(steams(data.moves, pointsOf).filter((w) => w.end / 1000 >= now - DAY)),
    }),
    matches,
    rows: toColumns(rows),
    orders,
    sparks,
    steams: toColumns(
      index
        .waves()
        .filter(({ first }) => rowAt.has(first))
        .map(({ wave, first }): WireSteam => ({ ...buildSteamRow(wave, first, index, now), row: rowAt.get(first)! })),
    ),
    // Started matches are in it too.
    bets: [...parts].flatMap(([id, part]) => betsOfMatch(data, id, part, now)),
  };
}

// One match for the graph panel, or null when it is not in this scan.
export function matchOf(data: Snapshot, fx: string): MatchData | null {
  const at = data.moves.flatMap((m, i) => (fixture(m) === fx ? i : []));
  if (!at.length) return null;
  const history: History = {};
  at.forEach((from, to) => {
    const runs = data.history?.[from];
    if (runs) history[to] = runs;
  });
  return {
    scan: scanOf(data),
    sport: data.sport,
    fx,
    moves: at.map((i) => data.moves[i]),
    leadIn: (data.leadIn ?? []).filter((m) => fixture(m) === fx),
    history,
  };
}
