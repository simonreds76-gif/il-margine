import type { Limit, LimitRun, Quote } from "./types";

type Source = { before?: string; after: string; old: number; new: number; quotes: Quote[]; limitRuns?: LimitRun[]; detectionLimit?: Limit };
export type AfterStep = { time: string; from: number; to: number; limit?: Limit };
export type AfterMove = {
  steps: AfterStep[]; last: string; now: number; low: number; high: number;
  /** Share of the rise in implied chance still there: 1 is all of it, over 1 went further, 0 or less came all the way back. */
  held: number | null;
  limitThen?: Limit; limitNow?: Limit;
  /** Some changes were left out of this copy of the history, so the steps are not a full count. */
  partial: boolean;
};

/** What the same selection did after the move was observed: every later change with the max bet at that moment. */
export function afterMove(m: Source): AfterMove | null {
  const seen = Date.parse(m.after);
  if (!Number.isFinite(seen)) return null;
  const limitAt = (q: { time: string; limit?: Limit }): Limit | undefined => {
    if (q.limit) return q.limit;
    const t = Date.parse(q.time);
    const run = m.limitRuns?.find(r => t >= Date.parse(r.start) && t <= Date.parse(r.end));
    return run && { amount: run.amount, currency: run.currency };
  };
  const later = m.quotes
    .filter(q => Date.parse(q.time) > seen && Number.isFinite(q.price) && q.price > 1)
    .sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
  const limitThen = m.detectionLimit ?? limitAt({ time: m.after });
  if (!later.length) return null;
  const steps: AfterStep[] = [];
  let price = m.new, low = m.new, high = m.new;
  for (const q of later) {
    if (q.price !== price) steps.push({ time: q.time, from: price, to: q.price, limit: limitAt(q) });
    price = q.price;
    low = Math.min(low, price);
    high = Math.max(high, price);
  }
  const last = later[later.length - 1];
  const rise = 1 / m.new - 1 / m.old;
  return {
    steps, last: last.time, now: price, low, high, limitThen, limitNow: limitAt(last),
    held: rise > 0 ? (1 / price - 1 / m.old) / rise : null,
    partial: later.some(q => q.omittedChanges === true),
  };
}

/** The same in a few plain words. */
export function heldText(held: number) {
  const share = Math.round(held * 100);
  if (share > 100) return "Went further";
  if (share === 100) return "All of it";
  return share <= 0 ? "None, all given back" : share + "%";
}
