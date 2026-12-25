export type ListedBet = { id: number; date: string | null; market: string; category: string; match: string; odds: number | null; stake: number; status: string; profit: number | null };
export type RecordTotals = { bets: number; wins: number; losses: number; staked: number; profit: number; roi: number };
export type CurveDay = { date: string; total: number; bets: number };
export type ListedRecord = RecordTotals & {
  from: string; to: string; strikeRate: number; breakEven: number | null; averageOdds: number | null; averageStake: number;
  drawdown: { units: number; from: string; to: string }; losingRun: number; curve: CurveDay[];
  range: { low: number; high: number }; position: "above" | "inside" | "below";
};
export type RecordGroup = RecordTotals & { market: string; competitions: (RecordTotals & { category: string })[] };
export function listedRecord(rows: ListedBet[]): ListedRecord | null;
export function recordGroups(rows: ListedBet[]): RecordGroup[];
export function withEarlier(listed: { bets: number; staked: number; profit: number } | null, earlier: { total_bets: number; total_stake: number; total_profit: number }): { bets: number; staked: number; profit: number; roi: number };
