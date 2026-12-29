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
// What a list row and the sorting need. The full move adds the extras that
// only the open match shows.
export type Base = Omit<Move, "books" | "leaders" | "lag" | "uk">;
export type Order = "largest" | "newest" | "soonest";
export type Step = {
  move: Move;
  lag: number;
  quoteLag: number;
  role: "First" | "Joint first" | "Confirmed" | "Further drop";
};

const priority = ["crown", "sbobet", "macau", "m8bet", "nova88", "hkjc"];
export const fixture = (m: Pick<Move, "sport" | "event" | "kickoff">) => [m.sport, m.event, m.kickoff].join("/");
export const selection = (m: Base) => [fixture(m), m.market, m.period, m.line, m.side].join("/");
export const keyOf = (m: Base) => [selection(m), m.kind, m.poll, m.book].join("/");

// "Newest" means when the odds moved (the provider's change time), not
// when our scan happened to pick the move up.
export function ordered<T extends Base>(rows: T[], order: Order) {
  return [...rows].sort((a, b) => {
    const size = Number(b.drop) - Number(a.drop);
    const latest = b.quoted - a.quoted || b.received - a.received;
    const start = order === "soonest" ? a.kickoff - b.kickoff : 0;
    return (
      start ||
      (order === "newest" ? latest || size : size || latest) ||
      priority.indexOf(a.book) - priority.indexOf(b.book) ||
      keyOf(a).localeCompare(keyOf(b), "en")
    );
  });
}

export function groupByFixture<T extends Base>(rows: T[]) {
  const groups = new Map<string, T[]>();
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

// Drops this close to kick-off are mostly closing or in-play transitions.
export const FINAL_SECONDS = 300;
export const lateMove = (m: Base) => m.kickoff - m.received < FINAL_SECONDS;

export type View = "review" | "steam" | "drops" | "all" | "shift";
export type FeedOptions<T extends Base = Move> = {
  view: View;
  cutoff: number;
  order: Order;
  minBooks?: number;
  hideLate?: boolean;
  // Distinct books that dropped the same selection in one sequence.
  books?: (m: T) => number;
  // Drops to leave out of the main list: pullbacks, blips.
  skip?: (m: T) => boolean;
};
// One match in the feed. `lead` is the move the row shows. `latest` and
// `biggest` let the row name the other one when they differ.
export type Entry<T extends Base = Move> = { id: string; lead: T; latest: T; biggest: T; moves: T[] };

// Moves that land within this many seconds of a match's latest move count
// as the same wave, so "Newest" can show the biggest drop of that wave.
export const WAVE_SECONDS = 120;

export function feed<T extends Base>(rows: T[], o: FeedOptions<T>): Entry<T>[] {
  const drops = o.view === "review" || o.view === "drops";
  const scope = (m: T) =>
    o.view === "shift" ? m.kind === "shift" : m.kind === "price" && (!drops || Number(m.drop) > 0);
  const hit = (m: T) =>
    scope(m) &&
    (o.view !== "review" || Number(m.drop) >= o.cutoff) &&
    !(o.hideLate && lateMove(m)) &&
    !(drops && (o.minBooks ?? 1) > 1 && (o.books?.(m) ?? 1) < (o.minBooks ?? 1)) &&
    !(o.view === "review" && o.skip?.(m));
  const size = (m: T) => Number(m.drop) || 0;
  const entries: Entry<T>[] = [];
  for (const group of groupByFixture(rows.filter(scope))) {
    const hits = group.filter(hit);
    if (!hits.length) continue;
    const byTime = ordered(hits, "newest");
    const latest = byTime[0];
    const biggest = ordered(hits, "largest")[0];
    const wave = byTime.filter((m) => latest.quoted - m.quoted <= WAVE_SECONDS);
    const lead = o.order === "newest" ? ordered(wave, "largest")[0] : biggest;
    entries.push({
      id: fixture(lead),
      lead,
      latest,
      biggest,
      moves: ordered(group, o.order === "newest" ? "newest" : "largest"),
    });
  }
  return entries.sort(
    (a, b) =>
      (o.order === "soonest" ? a.lead.kickoff - b.lead.kickoff : 0) ||
      (o.order === "newest" ? b.latest.quoted - a.latest.quoted : 0) ||
      size(b.biggest) - size(a.biggest) ||
      a.id.localeCompare(b.id, "en"),
  );
}

// Plain betting words for a selection.
export function selectionLabel(m: Pick<Move, "market" | "side" | "line">) {
  if (m.market === "1x2") return m.side === "home" ? "Home win" : m.side === "away" ? "Away win" : "Draw";
  if (m.market === "totals") return (m.side === "over" ? "Over " : "Under ") + m.line;
  return (m.side === "home" ? "Home " : "Away ") + handicap(m.line, m.side);
}
// The feed gives one handicap per market, from the home side. The away
// side takes the opposite sign: line -0.75 is Home -0.75 and Away +0.75.
export function handicap(line: string, side: string) {
  const n = Number(line) * (side === "away" ? -1 : 1);
  if (!Number.isFinite(n)) return line;
  return n === 0 ? "0" : (n > 0 ? "+" : "") + n;
}
export const marketTag = (sport: string, market: string, period = "full_time") =>
  (period === "half_time" ? "HT " : "") +
  (market === "1x2" ? "1X2" : market === "totals" ? "O/U" : sport === "basketball" ? "Spread" : "AH");

// Who moved first, by the provider's change time. One line per book.
export function bookOrder(steps: Step[] | undefined) {
  const first = new Map<string, Step>();
  for (const s of steps ?? []) {
    const seen = first.get(s.move.book);
    if (!seen || s.move.quoted < seen.move.quoted) first.set(s.move.book, s);
  }
  const rows = [...first.values()].sort(
    (a, b) => a.move.quoted - b.move.quoted || priority.indexOf(a.move.book) - priority.indexOf(b.move.book),
  );
  const start = rows[0]?.move.quoted ?? 0;
  return rows.map((s) => ({ book: s.move.book, move: s.move, after: Math.round(s.move.quoted - start) }));
}

export type RunPoint = [number, number, number, number];
export type History = Record<string, RunPoint[]>;
export const seriesOf = (m: Base) => [selection(m), m.book].join("/");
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

export type Tick = { t: number; price: number; joined: boolean };

// Where the odds are now, against the move's new price.
export function nowOf(m: Move, points: Tick[] | undefined) {
  const last = points?.at(-1);
  const price = Number(m.new);
  if (!last || m.kind !== "price" || !Number.isFinite(price)) return null;
  const state =
    last.price < price - 0.0005
      ? "shorter"
      : last.price <= price + 0.0005
        ? "held"
        : last.price >= Number(m.old) - 0.0005
          ? "reversed"
          : "drifted";
  return { price: last.price, t: last.t, state } as const;
}

// The odds of a series at time t, or null where we have no continuous record.
export function valueAt(points: Tick[], t: number) {
  let lo = 0;
  let hi = points.length - 1;
  if (hi < 0 || t < points[0].t || t > points[hi].t) return null;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (points[mid].t <= t) lo = mid;
    else hi = mid - 1;
  }
  const p = points[lo];
  if (p.t === t || points[lo + 1]?.joined) return p.price;
  return null;
}

// Stretches of time with a continuous record in at least one series.
export function coverage(series: Tick[][]) {
  const spans: [number, number][] = [];
  for (const points of series)
    for (let i = 0; i < points.length; i++)
      spans.push(i && points[i].joined ? [points[i - 1].t, points[i].t] : [points[i].t, points[i].t]);
  spans.sort((a, b) => a[0] - b[0]);
  const merged: [number, number][] = [];
  for (const [a, b] of spans) {
    const last = merged.at(-1);
    if (last && a <= last[1]) last[1] = Math.max(last[1], b);
    else merged.push([a, b]);
  }
  return merged;
}

// A time axis that folds long stretches with no record (overnight, a
// stopped collector) into a narrow band, so the recorded moves keep the room.
export function timeScale(cover: [number, number][], from: number, to: number, minGap = 20 * 60000, band = 0.04) {
  type Part = { from: number; to: number; gap: boolean; x0: number; x1: number };
  const parts: Part[] = [];
  let at = from;
  const push = (a: number, b: number, gap: boolean) => {
    if (b <= a) return;
    const last = parts.at(-1);
    if (last && last.gap === gap) last.to = b;
    else parts.push({ from: a, to: b, gap, x0: 0, x1: 0 });
  };
  for (const [a, b] of cover) {
    if (b < from || a > to) continue;
    const start = Math.max(a, from);
    push(at, start, start - at > minGap);
    push(start, Math.min(b, to), false);
    at = Math.max(at, Math.min(b, to));
  }
  push(at, to, to - at > minGap);
  const gaps = parts.filter((p) => p.gap);
  const live = parts.reduce((n, p) => n + (p.gap ? 0 : p.to - p.from), 0);
  const each = live > 0 ? Math.min(band, 0.3 / Math.max(1, gaps.length)) : 1 / Math.max(1, gaps.length);
  const room = 1 - each * gaps.length;
  let x = 0;
  for (const p of parts) {
    p.x0 = x;
    x += p.gap ? each : live > 0 ? (room * (p.to - p.from)) / live : 0;
    p.x1 = x;
  }
  const find = (pick: (p: Part) => boolean) => parts.find(pick) ?? parts.at(-1);
  return {
    gaps,
    live,
    x(t: number) {
      const p = find((q) => t <= q.to);
      if (!p || p.to === p.from) return p ? p.x0 : 0;
      return p.x0 + ((Math.min(Math.max(t, p.from), p.to) - p.from) / (p.to - p.from)) * (p.x1 - p.x0);
    },
    t(x: number) {
      const p = find((q) => x <= q.x1);
      if (!p || p.x1 === p.x0) return p ? p.from : from;
      return p.from + ((Math.min(Math.max(x, p.x0), p.x1) - p.x0) / (p.x1 - p.x0)) * (p.to - p.from);
    },
  };
}

// Round clock times for the axis, never inside a folded gap.
export function timeTicks(scale: ReturnType<typeof timeScale>, from: number, to: number, most = 6) {
  const minutes = [1, 2, 5, 10, 15, 30, 60, 120, 180, 360, 720];
  const step = (minutes.find((m) => scale.live / (m * 60000) <= most) ?? 1440) * 60000;
  const ticks: { t: number; x: number }[] = [];
  for (let t = Math.ceil(from / step) * step; t <= to; t += step) {
    if (scale.gaps.some((g) => t > g.from && t < g.to)) continue;
    const x = scale.x(t);
    if (!ticks.length || x - ticks.at(-1)!.x > 0.09) ticks.push({ t, x });
  }
  return ticks;
}

// What a drop means against the book's own record, not just its last odds.
// "low": below everything recorded before. "pullback": a step down that
// still leaves the odds above where they stood an hour earlier, so the
// selection is drifting overall. "drop": anything in between.
export function context(m: Move, points: Tick[] | undefined, window = 3600000) {
  const price = Number(m.new);
  if (m.kind !== "price" || !(Number(m.drop) > 0) || !Number.isFinite(price)) return null;
  const at = Math.round(m.received * 1000);
  const before = (points ?? []).filter((p) => p.t < at - 1000);
  if (!before.length) return null;
  let earlier = before[0].price;
  for (const p of before) {
    if (p.t > at - window) break;
    earlier = p.price;
  }
  const low = Math.min(...before.map((p) => p.price));
  const kind = price < low - 0.0005 ? "low" : price > earlier + 0.0005 ? "pullback" : "drop";
  return { kind, earlier, first: before[0].price } as const;
}

// Seconds until a drop was undone at the same book: the odds came back at
// least three quarters of the way within ten minutes. A book correcting an
// error or an overreaction, not a move to follow. Null when it held.
export function reversedIn(m: Move, points: Tick[] | undefined, window = 600000, share = 0.75) {
  const from = Number(m.old);
  const to = Number(m.new);
  if (m.kind !== "price" || !(Number(m.drop) > 0) || !(from > to)) return null;
  const at = Math.round(m.received * 1000);
  const back = to + share * (from - to) - 0.0005;
  const hit = (points ?? []).find((p) => p.t > at && p.t <= at + window && p.price >= back);
  return hit ? Math.round((hit.t - at) / 1000) : null;
}

// Seconds since the same book last had these odds or lower, when that was
// within ten minutes of the drop. The feed jumping up and back again, which
// reads as a big drop but is not one. Null for a real step down.
export function flickerOf(m: Move, points: Tick[] | undefined, window = 600000) {
  const price = Number(m.new);
  if (m.kind !== "price" || !(Number(m.drop) > 0) || !(price > 1)) return null;
  const at = Math.round(m.received * 1000);
  const had = (points ?? []).findLast((p) => p.t < at && p.t >= at - window && p.price <= price + 0.0005);
  return had ? Math.round((at - had.t) / 1000) : null;
}

// What happened after a move, by the books' own change times, which the desk
// shows everywhere: each book's odds then and at the latest scan, and every
// odds move of the match since. One scan can bring moves from both sides of
// the signal, so the order is never taken from when we recorded them.
export type AfterBook = {
  book: string;
  then: number | null;
  now: number;
  low: number;
  high: number;
  moves: number;
};
export function afterSignal(signal: Move, series: { book: string; points: Tick[] }[], moves: Move[]) {
  if (signal.kind !== "price") return null;
  const at = Math.round(signal.received * 1000);
  const id = selection(signal);
  const list = moves
    .filter((m) => m.kind === "price" && m.quoted > signal.quoted)
    .sort((a, b) => b.quoted - a.quoted || b.received - a.received);
  const own = list.filter((m) => selection(m) === id);
  const books = series.flatMap(({ book, points }): AfterBook[] => {
    const last = points.at(-1);
    if (!last) return [];
    const since = own.filter((m) => m.book === book);
    // A change from before the signal that only a later scan brought in.
    const late = moves
      .filter((m) => m.book === book && selection(m) === id && m.kind === "price")
      .filter((m) => m.quoted <= signal.quoted && m.received > signal.received)
      .sort((a, b) => b.quoted - a.quoted)[0];
    const then =
      book === signal.book
        ? Number(signal.new)
        : since.length
          ? Number(since.at(-1)!.old)
          : late
            ? Number(late.new)
            : standing(points, at);
    const from = late ? Math.round(late.received * 1000) : at;
    const seen = [
      ...(then == null ? [] : [then]),
      ...since.map((m) => Number(m.new)),
      ...points.filter((p) => p.t > from).map((p) => p.price),
      last.price,
    ];
    return [{ book, then, now: last.price, low: Math.min(...seen), high: Math.max(...seen), moves: since.length }];
  });
  const until = Math.max(at, ...series.map((x) => x.points.at(-1)?.t ?? 0));
  return { at, until, books, own: own.length, other: list.length - own.length, list };
}

// How far below the lowest of the other books the new odds were at that
// moment, in %. Needs two or more other books with a record then. Null when
// the move is in line with the market.
export function outOfLine(m: Move, others: Tick[][], gap = 5) {
  const at = Math.round(m.received * 1000);
  const prices = others.map((points) => valueAt(points, at)).filter((p): p is number => p != null);
  if (m.kind !== "price" || prices.length < 2) return null;
  const low = Math.min(...prices);
  const below = (100 * (low - Number(m.new))) / low;
  return below >= gap ? Math.round(below * 10) / 10 : null;
}

// A consensus move: three or more books shortening the same selection by
// MIN_EACH % or more within WINDOW. Each book is measured from its own odds
// WINDOW before the end of the move to its odds at the end, so a run of
// small steps counts, and one book's blip cannot make it on its own.
export const STEAM = { window: 15 * 60000, minBooks: 3, minEach: 2 };
export type SteamBook = { book: string; before: number; after: number; change: number; first: Move };
export type Steam = {
  id: string;
  sel: string;
  first: Move;
  moves: Move[];
  books: SteamBook[];
  median: number;
  end: number;
};

const median = (xs: number[]) => {
  const v = [...xs].sort((a, b) => a - b);
  const mid = v.length >> 1;
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
};

// The odds standing at time t, joined or not: the last record at or before t.
function standing(points: Tick[], t: number) {
  let found: number | null = null;
  for (const p of points) {
    if (p.t > t) break;
    found = p.price;
  }
  return found;
}

export function steams(rows: Move[], pointsOf: (m: Move, book: string) => Tick[], o = STEAM): Steam[] {
  const bySel = new Map<string, Move[]>();
  for (const m of rows) {
    if (m.kind !== "price" || !(Number(m.drop) > 0)) continue;
    const id = selection(m);
    if (!bySel.has(id)) bySel.set(id, []);
    bySel.get(id)!.push(m);
  }
  const out: Steam[] = [];
  for (const [sel, drops] of bySel) {
    if (new Set(drops.map((m) => m.book)).size < o.minBooks) continue;
    drops.sort((x, y) => x.received - y.received);
    const books = [...new Set(drops.map((m) => m.book))];
    const series = new Map(books.map((b) => [b, pointsOf(drops[0], b)]));
    let wave: Steam | null = null;
    for (const end of drops) {
      const t = Math.round(end.received * 1000);
      const inside = drops.filter((m) => m.received * 1000 > t - o.window && m.received * 1000 <= t);
      const moved: SteamBook[] = [];
      for (const book of new Set(inside.map((m) => m.book))) {
        const points = series.get(book) ?? [];
        const before = standing(points, t - o.window) ?? Number(inside.find((m) => m.book === book)!.old);
        const after = standing(points, t);
        if (after == null || !(before > 1)) continue;
        const change = (100 * (before - after)) / before;
        if (change >= o.minEach)
          moved.push({
            book,
            before,
            after,
            change,
            first: inside.filter((m) => m.book === book).sort((x, y) => x.quoted - y.quoted)[0],
          });
      }
      if (moved.length < o.minBooks) continue;
      const found: Steam = {
        id: sel + "/" + t,
        sel,
        first: moved.map((b) => b.first).sort((x, y) => x.quoted - y.quoted)[0],
        moves: inside,
        books: moved.sort((x, y) => x.first.quoted - y.first.quoted),
        median: Math.round(median(moved.map((b) => b.change)) * 10) / 10,
        end: t,
      };
      // Windows that overlap belong to one wave. Keep its strongest reading.
      if (wave && t - wave.end <= o.window) {
        if (found.books.length > wave.books.length || (found.books.length === wave.books.length && found.median >= wave.median))
          out[out.length - 1] = wave = found;
        continue;
      }
      out.push((wave = found));
    }
  }
  return out;
}

// Who moved first in consensus moves. The collector keeps this for good;
// the desk works out the last 24h itself until that tally arrives.
// How a group of consensus moves did: odds kept shortening to kick-off
// (beat the close), and results settled at the post-move odds.
export type Judged = {
  waves: number;
  closed: number;
  beat: number;
  clv: number | null;
  settled: number;
  won: number;
  profit: number;
  roi: number | null;
};
export type LeaderRow = { book: string; led: number; followed: number; lag: number | null; when_led?: Judged };
export type SplitKey = "market" | "period" | "size" | "timing" | "books";
export type LeaderPeriod = {
  waves: number;
  books: LeaderRow[];
  overall?: Judged;
  splits?: Record<SplitKey, (Judged & { key: string })[]>;
};
export type Leaders = { since: number | null; periods: { day: LeaderPeriod; week: LeaderPeriod; all: LeaderPeriod } };

export function tallyOf(waves: Pick<Steam, "books" | "first">[]): LeaderPeriod {
  const rows = new Map<string, LeaderRow & { lags: number[] }>();
  for (const w of waves) {
    const lead = w.first.quoted;
    for (const b of w.books) {
      if (!rows.has(b.book)) rows.set(b.book, { book: b.book, led: 0, followed: 0, lag: null, lags: [] });
      const row = rows.get(b.book)!;
      const after = Math.round(b.first.quoted - lead);
      if (after <= 0) row.led++;
      else {
        row.followed++;
        row.lags.push(after);
      }
    }
  }
  const books = [...rows.values()].map(({ lags, ...row }) => ({
    ...row,
    lag: lags.length ? Math.round(median(lags)) : null,
  }));
  books.sort((x, y) => y.led - x.led || x.followed - y.followed || x.book.localeCompare(y.book));
  return { waves: waves.length, books };
}
