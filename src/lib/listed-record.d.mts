export type ListedBet = { id: number; date: string | null; market: string; category: string; match: string; odds: number | null; stake: number; status: string; profit: number | null };
export type RecordTotals = { bets: number; wins: number; losses: number; staked: number; profit: number; roi: number };
export type CurveDay = { date: string; total: number; bets: number };
export type ListedRecord = RecordTotals & { from: string; to: string; drawdown: { units: number; from: string; to: string }; losingRun: number; curve: CurveDay[] };
export type EarlierTotals = { total_bets: number; wins: number; total_stake: number; total_profit: number };
export function listedRecord(rows: ListedBet[]): ListedRecord | null;
export function marketRecord(rows: ListedBet[], market: string): RecordTotals | null;
export function fullRecord(listed: RecordTotals | null, earlier: EarlierTotals): RecordTotals & { winRate: number };
