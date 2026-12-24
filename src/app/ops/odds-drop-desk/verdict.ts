// The paper verdict on a consensus move, rule v3. A line by line port of
// scripts/odds_drop_lab.py and the wave rule in scripts/odds_drop_steam.py at
// 2c86745. The rule is registered in docs/research/odds-drop-verdict-v1.md on
// main, section "Rule v3", and frozen: do not change anything here without a
// new version there. The desk always passes the scans and the 2% bar, which is
// what makes it v3. With the 1% bar it is v2, and without the scans v1.
// verdict-cases.json holds the Python answers this file must repeat.
export const GRACE = 420; // a book's odds stand this long after their last receipt
export const WAIT = 120; // no bets from here to kick-off
const SIDES: Record<string, number> = { "1x2": 3, asian_handicap: 2, totals: 2 };
const METHODS = ["proportional", "power", "shin"] as const;
const MAIN = "power";
const BAND = [1.5, 4.0];
const MIN_EDGE = 0.01; // rules v1 and v2
export const V3_EDGE = 0.02; // a Bet needs the best odds this far above fair
const WINDOW = 15 * 60;
const MIN_BOOKS = 3;
const MIN_EACH = 2.0;

type Method = (typeof METHODS)[number];
type ByMethod = Record<Method, number>;
export type LineRun = [start: number, end: number, prices: Record<string, number>];
export type Offer = { book: string; odds: number; margin: number; fair: ByMethod };
export type Opportunity = { book: string; odds: number; margin: number; books: number; p: ByMethod; edge: ByMethod };
export type Verdict = {
  verdict: "Bet" | "Watch" | "Skip";
  grade: "A" | "B" | "C" | "D";
  fair: number;
  minimum: number;
  edge: number;
  reason: string;
};

const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);
const median = (xs: number[]) => {
  const v = [...xs].sort((a, b) => a - b);
  const mid = v.length >> 1;
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
};
// Python's round(): an exact half goes to the even digit, toFixed sends it up.
export function round(x: number, digits: number) {
  const up = Number(x.toFixed(digits));
  const halves = x * 2 ** (digits + 1);
  if (!Number.isInteger(halves) || halves % 2 === 0) return up;
  const last = Math.round(Math.abs(up) * 10 ** digits);
  return last % 2 ? (Math.sign(up) * (last - 1)) / 10 ** digits : up;
}
// Python writes a whole number of odds as 2.0.
const text = (x: number) => (Number.isInteger(x) ? x.toFixed(1) : String(x));

// Margin-free chances from one book's odds on every side of a market.
export function fair(prices: number[], method: Method = MAIN): number[] {
  const raw = prices.map((p) => 1 / p);
  const total = sum(raw);
  if (method === "proportional" || Math.abs(total - 1) < 1e-9) return raw.map((r) => r / total);
  let out: number[];
  if (method === "power") {
    let [lo, hi] = total > 1 ? [1.0, 8.0] : [0.05, 1.0];
    let k = lo;
    for (let i = 0; i < 60; i++) {
      k = (lo + hi) / 2;
      if (sum(raw.map((r) => r ** k)) > 1) lo = k;
      else hi = k;
    }
    out = raw.map((r) => r ** k);
  } else {
    if (total <= 1) return raw.map((r) => r / total);
    const chances = (z: number) =>
      raw.map((r) => (Math.sqrt(z * z + (4 * (1 - z) * r * r) / total) - z) / (2 * (1 - z)));
    let [lo, hi] = [0.0, 0.5];
    let z = lo;
    for (let i = 0; i < 60; i++) {
      z = (lo + hi) / 2;
      if (sum(chances(z)) > 1) lo = z;
      else hi = z;
    }
    out = chances(z);
  }
  const scale = sum(out);
  return out.map((x) => x / scale);
}

// The match's latest known receipt at or before t, from any book on any line.
export function lastScan(scans: number[] | null | undefined, t: number) {
  if (!scans) return null;
  let [lo, hi] = [0, scans.length];
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (scans[mid] <= t) lo = mid + 1;
    else hi = mid;
  }
  return lo ? scans[lo - 1] : null;
}

// A book's odds on a line at time t, or null if it was not offering any then.
// A book that was not on this line at the match's latest scan has left it,
// however recent its last receipt.
export function standing(runs: LineRun[], t: number, grace = GRACE, seen: number | null = null) {
  let at = -1;
  while (at + 1 < runs.length && runs[at + 1][0] <= t) at++;
  if (at < 0) return null;
  const [, end, prices] = runs[at];
  if (seen != null && end < seen - 1) return null;
  return t <= end + grace ? prices : null;
}

// Each book's odds on the side at t, with its margin and fair chance by method.
export function marketAt(
  books: Record<string, LineRun[]>,
  market: string,
  side: string,
  t: number,
  grace = GRACE,
  scans: number[] | null = null,
): Offer[] {
  const out: Offer[] = [];
  const seen = lastScan(scans, t);
  for (const book of Object.keys(books).sort()) {
    const prices = standing(books[book], t, grace, seen);
    if (!prices || Object.keys(prices).length !== SIDES[market] || !(side in prices)) continue;
    const names = Object.keys(prices).sort();
    const values = names.map((n) => prices[n]);
    if (Math.min(...values) <= 1) continue;
    const i = names.indexOf(side);
    out.push({
      book,
      odds: prices[side],
      margin: sum(values.map((v) => 1 / v)) - 1,
      fair: Object.fromEntries(METHODS.map((m) => [m, fair(values, m)[i]])) as ByMethod,
    });
  }
  return out;
}

// The best odds on offer against the fair chance taken from the OTHER books.
export function opportunity(offers: Offer[]): Opportunity | null {
  if (offers.length < 3) return null;
  const best = offers.reduce((a, b) => (b.odds > a.odds || (b.odds === a.odds && b.book > a.book) ? b : a));
  const others = offers.filter((q) => q !== best);
  const p = Object.fromEntries(METHODS.map((m) => [m, median(others.map((q) => q.fair[m]))])) as ByMethod;
  return {
    book: best.book,
    odds: best.odds,
    margin: best.margin,
    books: offers.length,
    p,
    edge: Object.fromEntries(METHODS.map((m) => [m, best.odds * p[m] - 1])) as ByMethod,
  };
}

// Bet, Watch or Skip for one consensus move from what the board shows now.
export function verdict(opp: Opportunity, period: string, toKickoff: number, moved: number, bar = MIN_EDGE): Verdict {
  const p = opp.p[MAIN];
  const edge = opp.edge[MAIN];
  const out = { fair: round(1 / p, 3), minimum: round((1 + bar) / p, 3), edge: round(100 * edge, 1) };
  const say = (call: Verdict["verdict"], grade: Verdict["grade"], reason: string): Verdict => ({
    ...out,
    verdict: call,
    grade,
    reason,
  });
  if (toKickoff < WAIT) return say("Skip", "D", "Under two minutes to kick-off.");
  if (!(BAND[0] <= opp.odds && opp.odds <= BAND[1]))
    return say("Skip", "D", "Best odds are outside 1.50 to 4.00, where fair odds are least reliable.");
  if (edge <= -MIN_EDGE)
    return say(
      "Skip",
      "D",
      `Best odds ${text(opp.odds)} are ${text(-out.edge)}% under fair odds ${text(out.fair)}: the move is already in the odds.`,
    );
  if (edge < bar || period !== "full_time") {
    const why =
      period !== "full_time"
        ? "Half-time market: judged on the close only."
        : edge < MIN_EDGE
          ? "Best odds are within 1% of fair."
          : `Best odds are under ${(100 * bar).toFixed(0)}% above fair.`;
    return say("Watch", "C", `${why} Bet only at ${text(out.minimum)} or better.`);
  }
  const strong = opp.margin < 0.06 && moved >= 4;
  return say(
    "Bet",
    strong ? "A" : "B",
    `${opp.book} still offers ${text(opp.odds)} against fair odds ${text(out.fair)} from the other books (${text(out.edge)}% above).` +
      (strong ? " Low margin and four or more books moved." : ""),
  );
}

export type WaveMove = { book: string; old: string; new: string; quoted: number; received: number };
export type Wave = {
  end: number;
  detected: number; // when it was first seen, for the lab's 60 second entry
  median: number;
  leaders: string[];
  // Seconds after the first book, how much shorter in %, and the odds before
  // (15 minutes earlier) and after.
  books: { book: string; after: number; change: number; was: number; price: number }[];
};

// The collector's consensus rule for one selection: three or more books each
// 2% shorter within 15 minutes. `moves` are that selection's odds changes, up
// and down, in the order they were received.
export function waves(moves: WaveMove[]): Wave[] {
  const drops = moves.filter((m) => 100 * (Number(m.old) - Number(m.new)) > 0);
  if (new Set(drops.map((m) => m.book)).size < MIN_BOOKS) return [];
  const series = new Map<string, WaveMove[]>();
  for (const m of moves) series.set(m.book, [...(series.get(m.book) ?? []), m]);
  // The last change at or before t, else the odds before the first change.
  const stood = (book: string, t: number) => {
    const own = series.get(book)!;
    let found = Number(own[0].old);
    for (const m of own) {
      if (m.received > t) break;
      found = Number(m.new);
    }
    return found;
  };
  const out: Wave[] = [];
  let wave: Wave | null = null;
  for (const last of drops) {
    const t = last.received;
    const inside = drops.filter((m) => m.received > t - WINDOW && m.received <= t);
    const moved: { book: string; quoted: number; change: number; was: number; price: number }[] = [];
    for (const book of new Set(inside.map((m) => m.book))) {
      const was = stood(book, t - WINDOW);
      const is = stood(book, t);
      if (!was || was <= 1) continue;
      const change = (100 * (was - is)) / was;
      if (change >= MIN_EACH)
        moved.push({
          book,
          quoted: Math.min(...inside.filter((m) => m.book === book).map((m) => m.quoted)),
          change,
          was,
          price: is,
        });
    }
    if (moved.length < MIN_BOOKS) continue;
    const lead = Math.min(...moved.map((m) => m.quoted));
    const found: Wave = {
      end: t,
      detected: t,
      median: round(median(moved.map((m) => m.change)), 1),
      leaders: moved
        .filter((m) => m.quoted === lead)
        .map((m) => m.book)
        .sort(),
      books: moved
        .map(({ quoted, change, ...b }) => ({ ...b, after: round(quoted - lead, 0), change: round(change, 1) }))
        .sort((a, b) => a.after - b.after || (a.book < b.book ? -1 : 1)),
    };
    // Overlapping windows are one move. The strongest reading is kept, with the
    // time it was first seen.
    if (wave && t - wave.end <= WINDOW) {
      if (
        found.books.length > wave.books.length ||
        (found.books.length === wave.books.length && found.median >= wave.median)
      ) {
        found.detected = wave.detected;
        out[out.length - 1] = wave = found;
      }
      continue;
    }
    out.push((wave = found));
  }
  return out;
}
