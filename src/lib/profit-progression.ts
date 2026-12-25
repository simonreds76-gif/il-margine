import type { BaselineMarketStats } from "@/lib/baseline";

export type CategoryProgressionRow = {
  odds?: number | null; id: number; date: string | null; category: string; event: string;
  player: string; selection: string; status: string; stake: number; profit_loss: number;
};
export type ProgressionPoint = CategoryProgressionRow & {
  index: number; cumulative: number; x: number; y: number;
  isArchiveReconstruction?: boolean; isOriginPoint?: boolean; archiveStep?: number; archiveSteps?: number;
};
type Point = Omit<ProgressionPoint, "x" | "y">;

const round = (value: number) => Math.round((value + Number.EPSILON) * 100) / 100;

/** The running total after every bet. It opens from the total carried forward, as one point, never an invented sequence. */
export function buildProgressionPoints(rows: CategoryProgressionRow[], opening?: BaselineMarketStats | null): Point[] {
  const carried = Boolean(opening && (opening.total_bets > 0 || Math.abs(opening.total_profit) > 0.0001));
  const start = { date: null, player: "", status: "settled", stake: 0, profit_loss: 0, index: 0, event: "Starting total", selection: "" };
  const points: Point[] = [carried
    ? { ...start, id: -1000, category: "archive", cumulative: round(Number(opening!.total_profit) || 0), isArchiveReconstruction: true }
    : { ...start, id: -1, category: "origin", cumulative: 0, isOriginPoint: true }];
  let total = points[0].cumulative;
  for (const row of [...rows].sort((a, b) => (a.date || "").localeCompare(b.date || "") || a.id - b.id)) {
    total += Number(row.profit_loss) || 0;
    points.push({ ...row, index: points.length, cumulative: round(total) });
  }
  return points;
}

/** The highest total, the biggest fall from a high since the bets are listed, and the last ten. */
export function curveFigures(points: Point[]) {
  let high = points[0]?.cumulative ?? 0, fall = 0;
  const peak = points.reduce((most, point) => Math.max(most, point.cumulative), 0);
  const listed = points.filter(point => !point.isArchiveReconstruction && !point.isOriginPoint);
  for (const point of listed) { high = Math.max(high, point.cumulative); fall = Math.max(fall, high - point.cumulative); }
  return { total: points.at(-1)?.cumulative ?? 0, peak, fall: round(fall), lastTen: round(listed.slice(-10).reduce((sum, point) => sum + (Number(point.profit_loss) || 0), 0)), listed: listed.length };
}
