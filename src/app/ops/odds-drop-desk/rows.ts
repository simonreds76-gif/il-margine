// Server side of the desk. Turns the collector's snapshot into what the page
// needs: a list of rows, and one match with its full graph.
// Nothing here may be imported by a client component except as a type.
import {
  bookOrder,
  chartIndex,
  chartPoints,
  context,
  fixture,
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
  type Steam,
  type Step,
  type Tick,
} from "./moves";
import { packRuns, toColumns, type Columns } from "./pack";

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

// Everything a row on the list shows. buildRow is the only place that fills
// it: a new field (a verdict, fair odds, a grade) is added here, set there,
// and drawn in Board.tsx.
export type DeskRow = Base & {
  // Against this book's own record: below everything before it, or a step
  // down inside a drift.
  tag?: "low" | "pullback";
  // Seconds until the same book put the odds back.
  undone?: number;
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
export type SteamRow = {
  id: string;
  end: number;
  took: number;
  median: number;
  before: number;
  after: number;
  now?: { price: number; state: State };
  order: [string, number][];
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
};

// Looks up graphs and follow-on moves for the moves that pass `keep`. Matches
// never affect each other, so the short list can skip the started ones.
export function indexMoves(data: Snapshot, keep: (m: Move) => boolean = () => true): Index {
  const history: History = {};
  for (const [i, runs] of Object.entries(data.history ?? {})) {
    const m = data.moves[Number(i)];
    if (m && keep(m)) history[i] = runs;
  }
  const charts = chartIndex(data.moves, history);
  const seen = new Map<string, Tick[]>();
  const sequences = sequenceIndex([...(data.leadIn ?? []), ...data.moves].filter(keep));
  // Every drop of one sequence shares the same steps, so the order is worked out once.
  const orders = new Map<Step[], [string, number][]>();
  return {
    charts,
    order(m) {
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

export function buildRow(m: Move, index: Index): Omit<DeskRow, "spark"> {
  const points = m.kind === "price" ? index.points(seriesOf(m)) : [];
  const state = nowOf(m, points);
  const kind = context(m, points)?.kind;
  const undone = reversedIn(m, points);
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
    ...(below != null && { below }),
    ...(state && { now: { price: state.price, state: state.state } }),
    ...(day != null && { day: (day < 0 ? "−" : "+") + Math.abs(day).toFixed(1) + "%" }),
    ...(order.length > 0 && { order }),
  };
}

const middle = (xs: number[]) => {
  const v = [...xs].sort((x, y) => x - y);
  return v.length % 2 ? v[v.length >> 1] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
};

export function buildSteamRow(st: Steam, index: Index): SteamRow {
  const m = st.first;
  const before = middle(st.books.map((b) => b.before));
  const after = middle(st.books.map((b) => b.after));
  const latest = st.books
    .map((b) => index.points(selection(m) + "/" + b.book).at(-1)?.price)
    .filter((p): p is number => p != null);
  const price = latest.length ? middle(latest) : null;
  return {
    id: st.id,
    end: st.end,
    took: Math.max(0, st.end / 1000 - st.books[0].first.received),
    median: st.median,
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
    order: st.books.map((b) => [b.book, Math.round(b.first.quoted - m.quoted)]),
  };
}

// The list for one sport. "upcoming" leaves out matches that had started at
// `now` (seconds), which is what the desk opens with.
export function buildList(data: Snapshot, scope: Scope, now: number): DeskList {
  const keep = (m: Move) => scope === "all" || m.kickoff > now;
  const moves = data.moves.filter(keep);
  // Until the collector sends its own tally, the last 24h is worked out here,
  // from every match.
  const index = indexMoves(data, data.leaders ? keep : undefined);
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
    const { sport, event, home, away, kickoff, competition, league, order, ...rest } = buildRow(m, index);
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
      steams(moves, pointsOf).map((st): WireSteam => ({ ...buildSteamRow(st, index), row: rowAt.get(st.first)! })),
    ),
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
