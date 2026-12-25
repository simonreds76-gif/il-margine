import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fullRecord, listedRecord, marketRecord } from '../../src/lib/listed-record.mjs';
import { RECORD_QUESTIONS } from '../../src/lib/record-questions.mjs';

const bet = (id, date, match, odds, stake, won, category = 'pl', market = 'props') =>
  ({id, date, match, odds, stake, status: won ? 'won' : 'lost', profit: won ? stake * (odds - 1) : -stake, category, market});
const rows = [
  bet(1, '2026-02-04', 'A v B', 2.5, 1, true), bet(2, '2026-02-04', 'A v B', 2, 1, false),
  bet(3, '2026-02-05', 'C v D', 4, 0.5, false), bet(4, '2026-02-07', 'E v F', 2, 1, false),
  bet(5, '2026-02-09', 'G v H', 3, 1, true, 'atp', 'tennis'),
];

test('profit and ROI come from the settled bets only', () => {
  const r = listedRecord([...rows, {...bet(6, '2026-02-10', 'I v J', 2, 1, true), status: 'void', profit: 0}, {...bet(7, '2026-02-11', 'K v L', 2, 1, true), status: 'pending', profit: null}]);
  assert.deepEqual([r.bets, r.wins, r.losses, r.staked, r.from, r.to], [5, 2, 3, 4.5, '2026-02-04', '2026-02-09']);
  assert.ok(Math.abs(r.profit - 1) < 1e-9); assert.ok(Math.abs(r.roi - 100 / 4.5) < 1e-9);
});

test('drawdown is the biggest fall from a high at the end of a day, and the losing run counts bets', () => {
  const r = listedRecord(rows);
  assert.deepEqual(r.curve.map(p => [p.date, +p.total.toFixed(2), p.bets]), [['2026-02-04', 0.5, 2], ['2026-02-05', 0, 1], ['2026-02-07', -1, 1], ['2026-02-09', 1, 1]]);
  assert.deepEqual([r.drawdown.units, r.drawdown.from, r.drawdown.to], [1.5, '2026-02-04', '2026-02-07']);
  assert.equal(r.losingRun, 3);
  const down = listedRecord([bet(1, '2026-02-04', 'A v B', 2, 1, false)]);
  assert.equal(down.drawdown.units, 1, 'a record that starts with a loss falls from zero');
});

test('the two sports add up to the listed bets', () => {
  const props = marketRecord(rows, 'props'), tennis = marketRecord(rows, 'tennis');
  assert.deepEqual([props.bets, tennis.bets, marketRecord([], 'props'), listedRecord([])], [4, 1, null, null]);
  assert.ok(Math.abs(props.profit + tennis.profit - listedRecord(rows).profit) < 1e-9);
});

test('the full record is the earlier totals plus the listed bets, the same as the homepage', () => {
  const all = fullRecord({bets: 1390, wins: 664, losses: 726, staked: 916.2, profit: 76.91, roi: 8.39}, {total_bets: 1227, wins: 693, total_stake: 1227, total_profit: 233.442});
  assert.deepEqual([all.bets, all.wins, all.losses], [2617, 1357, 1260]);
  assert.equal(+all.profit.toFixed(2), 310.35); assert.equal(+all.roi.toFixed(1), 14.5); assert.equal(+all.winRate.toFixed(1), 51.9);
});

test('the page leads with the full record, never a second ROI, and says why the first bets are totals', () => {
  const page = fs.readFileSync(new URL('../../src/app/track-record/page.tsx', import.meta.url), 'utf8');
  const layout = fs.readFileSync(new URL('../../src/app/track-record/layout.tsx', import.meta.url), 'utf8');
  assert.match(page, /percent\(all\.roi\)/); assert.doesNotMatch(page, /listed\.roi|listed\.profit/, 'one ROI and one profit for the whole record');
  assert.match(page, /Telegram channel/); assert.match(page, /id="record-method"/); assert.match(page, /id="monthly"/);
  assert.doesNotMatch(layout + page, /verified/i, 'part of the record is a summary, so the page does not call itself verified');
  const answers = RECORD_QUESTIONS.flatMap(group => group.items);
  assert.equal(new Set(answers.map(item => item.q)).size, answers.length);
  const all = answers.map(item => `${item.q} ${item.a}`).join(' ');
  for (const word of ['yield', 'strike rate', 'break-even', 'drawdown', 'variance', 'closing line value', 'void', 'level stakes', 'Kelly', 'limit']) assert.match(all, new RegExp(word, 'i'), word);
  assert.doesNotMatch(all, /—|–|guarantee/); assert.doesNotMatch(page, /—/);
});
