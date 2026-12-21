export type Move = {
  poll: number;
  sport: string;
  event: string;
  home: string;
  away: string;
  kickoff: number;
  competition: string;
  league: string;
  book: string;
  market: string;
  period: string;
  side: string;
  line: string;
  kind: "price" | "shift";
  old: string;
  new: string;
  drop: number | null;
  received: number;
  quoted: number;
  books: string[];
  leaders: string[];
  lag: number | null;
  uk: { at: number; book: string; price: number } | null;
};
export type Order = "largest" | "newest" | "soonest";
export type Step = {
  move: Move;
  lag: number;
  quoteLag: number;
  role: "First" | "Joint first" | "Confirmed" | "Further drop";
};

const priority = ["crown", "sbobet", "macau", "m8bet", "nova88", "hkjc"];
export const fixture = (m: Move) => [m.sport, m.event, m.kickoff].join("/");
const selection = (m: Move) => [fixture(m), m.market, m.period, m.line, m.side].join("/");
export const keyOf = (m: Move) => [selection(m), m.kind, m.poll, m.book].join("/");

export function ordered(rows: Move[], order: Order) {
  return [...rows].sort((a, b) => {
    const size = Number(b.drop) - Number(a.drop);
    const latest = b.poll - a.poll;
    const start = order === "soonest" ? a.kickoff - b.kickoff : 0;
    return (
      start ||
      (order === "newest" ? latest || size : size || latest) ||
      priority.indexOf(a.book) - priority.indexOf(b.book) ||
      keyOf(a).localeCompare(keyOf(b), "en")
    );
  });
}

export function groupByFixture(rows: Move[]) {
  const groups = new Map<string, Move[]>();
  for (const m of rows) {
    const id = fixture(m);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id)!.push(m);
  }
  return [...groups.values()];
}

// Index the unfiltered snapshot so a smaller move or a hidden book still counts.
// Within one scan the provider clocks are for display only. Detection is tied.
export function sequenceIndex(rows: Move[]) {
  const current = new Map<string, Move[]>();
  const series: Move[][] = [];
  const drops = rows
    .filter((m) => m.kind === "price" && Number(m.drop) > 0)
    .sort(
      (a, b) => a.poll - b.poll || a.quoted - b.quoted || priority.indexOf(a.book) - priority.indexOf(b.book),
    );
  for (const m of drops) {
    const id = selection(m);
    let group = current.get(id);
    if (!group || m.poll - group[0].poll > 600) {
      group = [];
      series.push(group);
      current.set(id, group);
    }
    group.push(m);
  }
  const result = new Map<Move, Step[]>();
  for (const group of series) {
    const first = group[0];
    const earliest = Math.min(...group.map((m) => m.quoted));
    const joint = group[1]?.poll === first.poll;
    const seen = new Set<string>();
    const entries: Step[] = [];
    for (const move of group) {
      const opening = move.poll === first.poll;
      const role = seen.has(move.book)
        ? "Further drop"
        : opening
          ? joint
            ? "Joint first"
            : "First"
          : "Confirmed";
      seen.add(move.book);
      entries.push({
        move,
        role,
        quoteLag: Math.round(move.quoted - earliest),
        lag: opening ? 0 : Math.round(move.received - first.received),
      });
      result.set(move, entries);
    }
  }
  return result;
}

export function checkAt(now: number, due?: number | null) {
  if (!due) return now + 60;
  const saved = due + 30;
  if (now < saved) return saved;
  return now + (now - saved < 600 ? 60 : 300);
}

// Drops spotted this close to kick-off are mostly closing or in-play
// transitions, so Review can keep them out of the headline rows.
export const FINAL_SECONDS = 300;
export const lateMove = (m: Move) => m.kickoff - m.received < FINAL_SECONDS;

export type GroupOptions = {
  hideLate?: boolean;
  // Distinct books that dropped the same selection in one sequence.
  books?: (m: Move) => number;
};

// The filter admits matches. A qualifying match keeps every smaller drop
// within the user's book and market scope. Rank matches by the chosen order,
// then put the biggest shortening at the head of each match.
export function matchGroups(rows: Move[], view: string, cutoff: number, order: Order, opts: GroupOptions = {}) {
  const pool = rows.filter((m) =>
    view === "shift"
      ? m.kind === "shift"
      : m.kind === "price" && ((view !== "review" && view !== "drops") || Number(m.drop) > 0),
  );
  const review = view === "review";
  const eligible = (m: Move) => !review || !opts.hideLate || !lateMove(m);
  const strength = (m: Move) => (review && opts.books ? Math.min(2, opts.books(m)) : 0);
  const qualifying = review ? pool.filter((m) => Number(m.drop) >= cutoff && eligible(m)) : pool;
  const sorted = ordered(qualifying, order);
  // Confirmed moves outrank single-book moves only in the Largest view.
  if (order === "largest") sorted.sort((x, y) => strength(y) - strength(x));
  const ranked = groupByFixture(sorted);
  const index = new Map(groupByFixture(pool).map((g) => [fixture(g[0]), g]));
  return ranked.map((g) => {
    const all = ordered(index.get(fixture(g[0]))!, view === "shift" ? "newest" : "largest");
    if (!review) return all;
    const head = [...all].sort((x, y) => strength(y) - strength(x)).find((m) => eligible(m) && Number(m.drop) >= cutoff) ?? all[0];
    return [head, ...all.filter((m) => m !== head)];
  });
}

export type RunPoint = [number, number, number, number];
export type History = Record<string, RunPoint[]>;
export const seriesOf = (m: Move) => [selection(m), m.book].join("/");
export function chartIndex(moves: Move[], history: History = {}) {
  const index = new Map<string, RunPoint[]>();
  for (const [i, points] of Object.entries(history)) {
    const m = moves[Number(i)];
    if (!m || m.kind !== "price" || !Array.isArray(points)) continue;
    index.set(
      seriesOf(m),
      points.filter(
        ([t, p, end]) =>
          Number.isFinite(t) &&
          Number.isFinite(p) &&
          p > 1 &&
          Number.isFinite(end) &&
          end >= t &&
          end <= m.kickoff * 1000,
      ),
    );
  }
  return index;
}

export function chartPoints(active: Move, rows: Move[], history: RunPoint[] | undefined) {
  type Tick = { t: number; price: number; joined: boolean };
  const points: Tick[] = [];
  for (const [t, price, end, joined] of history ?? []) {
    points.push({ t, price, joined: joined === 1 });
    if (end > t) points.push({ t: end, price, joined: true });
  }
  // The imported pilot may retain a change receipt even where the old
  // observation ledger kept only a later repeat of that same provider tick.
  // Include the actual change. Do not bridge either edge of an unknown gap.
  const recorded = new Set(points.map((p) => p.t));
  const isolated = new Set<number>();
  const id = seriesOf(active);
  for (const m of rows) {
    if (m.kind !== "price" || seriesOf(m) !== id) continue;
    const t = Math.round(m.received * 1000);
    const price = Number(m.new);
    if (
      recorded.has(t) ||
      !Number.isFinite(price) ||
      price <= 1 ||
      !Number.isFinite(t) ||
      m.received >= m.kickoff
    )
      continue;
    points.push({ t, price, joined: false });
    recorded.add(t);
    isolated.add(t);
  }
  points.sort((a, b) => a.t - b.t);
  for (let i = 1; i < points.length; i++) if (isolated.has(points[i - 1].t)) points[i].joined = false;
  return points;
}
