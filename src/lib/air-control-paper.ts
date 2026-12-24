/** The private Air Control paper record, as the "Air Control" job writes it. Read only: nothing is worked out again here. */
export type PaperArm = {
  bets: number; settled: number; wins: number; losses: number; voids: number; pending: number; review: number; overdue: number; matches: number;
  profit: number; roi: number | null; average_odds: number | null; expected_wins: number;
  forecasts: number; scored: number; hits: number; expected_hits: number; log_loss: number | null; bet365_log_loss: number | null;
};
export type PaperBet = { arm: 'first' | 'late'; kickoff: string; match: string; player: string; p: number; odds: number; read: string; at: string; result: 'win' | 'loss' | 'void' | 'review' | null };
export type PaperReport = { version: string; at: string; started: string; rule: { chance: number; ev: number; low: number; high: number; minutes: number }; reviews: number[]; arms: { first: PaperArm; late: PaperArm }; bets: PaperBet[]; bets_total: number };

export const PAPER_BUCKET = 'statshub-daily-private';
export const PAPER_PATH = 'football-evidence-v1/air-control-v1/paper-report.json';

const number = (v: unknown) => typeof v === 'number' && Number.isFinite(v);
const armOk = (a?: PaperArm) => !!a && [a.bets, a.settled, a.wins, a.losses, a.voids, a.pending, a.review, a.overdue, a.matches, a.profit, a.expected_wins, a.forecasts, a.scored, a.hits, a.expected_hits].every(number)
  && [a.roi, a.average_odds, a.log_loss, a.bet365_log_loss].every(v => v === null || number(v));
export function readPaperReport(data: unknown): PaperReport | null {
  const r = data as PaperReport;
  return r?.version === 'air-control-paper-1' && Number.isFinite(Date.parse(r.at)) && Number.isFinite(Date.parse(r.started)) && !!r.rule && Array.isArray(r.reviews)
    && armOk(r.arms?.first) && armOk(r.arms?.late) && Array.isArray(r.bets) && r.bets.every(b => number(b?.p) && number(b.odds) && Number.isFinite(Date.parse(b.kickoff))) ? r : null;
}
export const betProfit = (b: PaperBet) => b.result === 'win' ? b.odds - 1 : b.result === 'loss' ? -1 : null;
/** Bets settled so far against the next point at which we look properly. */
export const nextReview = (r: PaperReport) => r.reviews.find(n => n > r.arms.first.settled) ?? null;
