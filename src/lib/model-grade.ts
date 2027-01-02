/** One grade for every model, worked out from its live record alone (Simone, 2 January 2027). It changes no stake, tip or model. */
export type Grade = "A" | "B" | "C" | "D";
export type Graded = { grade: Grade; why: string };
type Live = { settled: number | null; profit: number | null; stake: number | null; days: { profit: number; settled: number }[] };

export const gradeRules: [Grade, string][] = [
  ["A", "300 or more live bets, in profit, and the whole likely range above zero."],
  ["B", "100 or more live bets in profit but not proven, or a passed hidden test with fewer than 100 live bets."],
  ["C", "Too early, or about level."],
  ["D", "100 or more live bets and losing more than 3%, or the whole likely range below zero. Stop it or rebuild it."],
];

/** The likely range (95%) of the ROI in %, treating each day as one event. Left out under 10 days, or when the days do not cover every bet. */
function range({ settled, profit, stake, days }: { settled: number; profit: number; stake: number; days: Live["days"] }): [number, number] | null {
  const n = days.length;
  if (n < 10 || !stake || days.reduce((t, d) => t + d.settled, 0) !== settled) return null;
  const roi = profit / stake, each = stake / settled;
  const error = Math.sqrt((n / (n - 1)) * days.reduce((t, d) => t + (d.profit - roi * d.settled * each) ** 2, 0)) / stake;
  return [100 * (roi - 1.96 * error), 100 * (roi + 1.96 * error)];
}

/** `hidden`: what the model passed before it went live, in words. It only counts until there are 100 live bets. */
export function modelGrade(live: Live, hidden?: string): Graded | null {
  const { settled, profit } = live;
  if (settled === null || profit === null) return null;
  const stake = live.stake || settled, roi = settled ? 100 * profit / stake : 0, r = settled ? range({ settled, profit, stake, days: live.days }) : null;
  const bets = `${settled} live bet${settled === 1 ? "" : "s"}`;
  if (settled < 100) return hidden ? { grade: "B", why: `Passed a hidden test (${hidden}). ${bets} so far, the live record decides from 100.` } : { grade: "C", why: `Too early: ${bets}, 100 needed.` };
  if (roi < -3 || r && r[1] < 0) return { grade: "D", why: `Losing ${Math.abs(roi).toFixed(1)}% on ${bets}. Stop it or rebuild it.` };
  if (profit <= 0) return { grade: "C", why: `About level on ${bets}.` };
  if (settled >= 300 && r && r[0] > 0) return { grade: "A", why: `In profit on ${bets}, and the whole likely range is above zero.` };
  return { grade: "B", why: `In profit on ${bets}, not proven yet.` };
}
