import { settledRecordCount } from "@/lib/settled-record-count";
import { BASELINE_STATS, calculateROI } from "@/lib/baseline";
import type { RecordSummary } from "@/components/calculator/ReturnsLab";

export type RecordRow = {
  market: string; total_bets: number; wins: number; losses: number;
  total_profit: number; total_stake?: number;
};

/** Only bets listed one by one on the site. The earlier summary is used, and labelled, when they cannot be read. */
export function summarizeCalculatorRecord(rows: RecordRow[] | null): RecordSummary {
  if (rows === null) {
    const { total_bets, wins, losses, total_profit, total_stake } = BASELINE_STATS.overall;
    return { totalBets: total_bets, wins, losses, totalProfit: total_profit, totalStake: total_stake, roi: calculateROI(total_profit, total_stake), source: "fallback" };
  }
  const included = rows.filter(row => row.market === "props" || row.market === "tennis");
  const sum = (value: (row: RecordRow) => number) => included.reduce((total, row) => total + value(row), 0);
  const totalProfit = sum(row => Number(row.total_profit ?? 0)), totalStake = sum(row => Number(row.total_stake ?? row.total_bets));
  return {
    // The aggregates' total_bets includes pending and void entries, so count wins plus losses.
    totalBets: sum(row => settledRecordCount(row)),
    wins: sum(row => Number(row.wins ?? 0)), losses: sum(row => Number(row.losses ?? 0)),
    totalProfit, totalStake, roi: calculateROI(totalProfit, totalStake), source: "live",
  };
}
