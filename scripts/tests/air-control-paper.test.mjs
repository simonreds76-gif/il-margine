import assert from 'node:assert/strict';
import { test } from 'node:test';
import { betProfit, nextReview, readPaperReport } from '../../src/lib/air-control-paper.ts';

const arm = { bets: 3, settled: 2, wins: 1, losses: 1, voids: 0, pending: 1, review: 0, overdue: 0, matches: 2, profit: 7, roi: 350, average_odds: 9, expected_wins: .3, forecasts: 60, scored: 40, hits: 2, expected_hits: 2.2, log_loss: .2, bet365_log_loss: .21 };
const bet = { arm: 'first', kickoff: '2026-12-26T15:00:00Z', match: 'A v B', player: 'P', p: .15, odds: 9, read: '2026-12-26T07:00:00Z', at: '2026-12-26T07:05:00Z', result: 'win' };
const report = { version: 'air-control-paper-1', at: '2026-12-26T18:00:00Z', started: '2026-12-24T18:00:00Z', rule: { chance: .08, ev: .1, low: 1.5, high: 20, minutes: 60 }, reviews: [100, 300, 1000], arms: { first: arm, late: { ...arm, roi: null, settled: 0 } }, bets: [bet], bets_total: 1 };

test('a good report is read as written', () => assert.deepEqual(readPaperReport(report), report));
test('another version or a broken figure is refused', () => {
  assert.equal(readPaperReport({ ...report, version: 'skyline-v1' }), null);
  assert.equal(readPaperReport({ ...report, arms: { ...report.arms, first: { ...arm, profit: null } } }), null);
  assert.equal(readPaperReport({ ...report, bets: [{ ...bet, odds: 'x' }] }), null);
  assert.equal(readPaperReport(null), null);
});
test('profit per bet: only a win or a loss counts', () => {
  assert.equal(betProfit(bet), 8); assert.equal(betProfit({ ...bet, result: 'loss' }), -1);
  for (const result of [null, 'void', 'review']) assert.equal(betProfit({ ...bet, result }), null);
});
test('the next look moves on as bets settle', () => {
  assert.equal(nextReview(report), 100);
  assert.equal(nextReview({ ...report, arms: { ...report.arms, first: { ...arm, settled: 1000 } } }), null);
});
