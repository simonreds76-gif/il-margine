import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { listedRecord, recordGroups, withEarlier } from '../../src/lib/listed-record.mjs';
import { RECORD_QUESTIONS } from '../../src/lib/record-questions.mjs';

const bet = (id, date, match, odds, stake, won, category = 'pl', market = 'props') =>
  ({id, date, match, odds, stake, status: won ? 'won' : 'lost', profit: won ? stake * (odds - 1) : -stake, category, market});
const rows = [
  bet(1, '2026-02-04', 'A v B', 2.5, 1, true), bet(2, '2026-02-04', 'A v B', 2, 1, false),
  bet(3, '2026-02-05', 'C v D', 4, 0.5, false), bet(4, '2026-02-07', 'E v F', 2, 1, false),
  bet(5, '2026-02-09', 'G v H', 3, 1, true, 'atp', 'tennis'),
];

test('profit, ROI, strike rate and break-even come from the settled bets only', () => {
  const r = listedRecord([...rows, {...bet(6, '2026-02-10', 'I v J', 2, 1, true), status: 'void', profit: 0}, {...bet(7, '2026-02-11', 'K v L', 2, 1, true), status: 'pending', profit: null}]);
  assert.deepEqual([r.bets, r.wins, r.losses, r.staked, r.from, r.to], [5, 2, 3, 4.5, '2026-02-04', '2026-02-09']);
  assert.ok(Math.abs(r.profit - 1) < 1e-9); assert.ok(Math.abs(r.roi - 100 / 4.5) < 1e-9);
  assert.equal(r.strikeRate, 40);
  assert.ok(Math.abs(r.breakEven - (1 / 2.5 + 1 / 2 + 1 / 4 + 1 / 2 + 1 / 3) / 5 * 100) < 1e-9, 'the strike rate these odds need');
  assert.ok(Math.abs(r.averageOdds - 2.7) < 1e-9); assert.equal(r.averageStake, 0.9);
});

test('drawdown is the biggest fall from a high at the end of a day, and the losing run counts bets', () => {
  const r = listedRecord(rows);
  assert.deepEqual(r.curve.map(p => [p.date, +p.total.toFixed(2), p.bets]), [['2026-02-04', 0.5, 2], ['2026-02-05', 0, 1], ['2026-02-07', -1, 1], ['2026-02-09', 1, 1]]);
  assert.deepEqual([r.drawdown.units, r.drawdown.from, r.drawdown.to], [1.5, '2026-02-04', '2026-02-07']);
  assert.equal(r.losingRun, 3);
  const down = listedRecord([bet(1, '2026-02-04', 'A v B', 2, 1, false)]);
  assert.equal(down.drawdown.units, 1, 'a record that starts with a loss falls from zero');
});

test('the variance range treats bets on one match together and never gets narrower for it', () => {
  const apart = listedRecord(Array.from({length: 40}, (_, i) => bet(i, '2026-03-01', `match ${i}`, 2, 1, i % 2 === 0)));
  const together = listedRecord(Array.from({length: 40}, (_, i) => bet(i, '2026-03-01', `match ${Math.floor(i / 4)}`, 2, 1, i % 8 < 4)));
  assert.ok(Math.abs(apart.range.high - 196 / Math.sqrt(40)) < 0.01); assert.equal(apart.range.low, -apart.range.high);
  assert.ok(together.range.high > apart.range.high * 1.9);
  assert.equal(apart.position, 'inside');
  assert.equal(listedRecord([]), null);
});

test('groups add up to the whole record', () => {
  const groups = recordGroups(rows);
  assert.deepEqual(groups.map(g => [g.market, g.bets, g.competitions.map(c => c.category)]), [['props', 4, ['pl']], ['tennis', 1, ['atp']]]);
  assert.ok(Math.abs(groups.reduce((s, g) => s + g.profit, 0) - listedRecord(rows).profit) < 1e-9);
});

test('the total joins listed bets and the earlier summary, and stays the sum of both', () => {
  const total = withEarlier({bets: 1390, staked: 916.2, profit: 76.91}, {total_bets: 1227, total_stake: 1227, total_profit: 233.442});
  assert.equal(total.bets, 2617); assert.equal(+total.profit.toFixed(2), 310.35); assert.equal(+total.roi.toFixed(1), 14.5);
});

test('the page says what is listed and what is only a summary, and its answers keep to it', () => {
  const page = fs.readFileSync(new URL('../../src/app/track-record/page.tsx', import.meta.url), 'utf8');
  const layout = fs.readFileSync(new URL('../../src/app/track-record/layout.tsx', import.meta.url), 'utf8');
  assert.match(page, /Earlier summary/); assert.match(page, /id="record-method"/); assert.match(page, /id="monthly"/);
  assert.doesNotMatch(layout + page, /verified/i, 'part of the record is a summary, so the page does not call itself verified');
  const answers = RECORD_QUESTIONS.flatMap(group => group.items);
  assert.equal(new Set(answers.map(item => item.q)).size, answers.length);
  const all = answers.map(item => `${item.q} ${item.a}`).join(' ');
  for (const word of ['yield', 'strike rate', 'break-even', 'drawdown', 'variance', 'closing line value', 'void', 'level stakes', 'Kelly', 'limit']) assert.match(all, new RegExp(word, 'i'), word);
  assert.doesNotMatch(all, /—|–|guarantee/); assert.doesNotMatch(page, /—/);
});
