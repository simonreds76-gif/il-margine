import assert from 'node:assert/strict';
import test from 'node:test';
import { afterMove, heldText } from './after-move.ts';

const at = (m) => new Date(Date.UTC(2026, 11, 30, 10, m)).toISOString();
const usd = (amount) => ({ amount, currency: 'USD' });
const move = { before: at(0), after: at(15), old: 2, new: 1.8, detectionLimit: usd(500), quotes: [
  { time: at(0), price: 2 }, { time: at(15), price: 1.8 }, { time: at(30), price: 1.8, limit: usd(750) },
  { time: at(45), price: 1.75, limit: usd(1000) }, { time: at(60), price: 1.9, limit: usd(1000) },
] };

test('every change after the move, with the max bet at that moment', () => {
  const after = afterMove(move);
  assert.deepEqual(after.steps, [
    { time: at(45), from: 1.8, to: 1.75, limit: usd(1000) },
    { time: at(60), from: 1.75, to: 1.9, limit: usd(1000) },
  ]);
  assert.deepEqual([after.now, after.low, after.high, after.last], [1.9, 1.75, 1.9, at(60)]);
  assert.deepEqual([after.limitThen, after.limitNow], [usd(500), usd(1000)]);
  assert.equal(after.partial, false);
  assert.ok(Math.abs(after.held - (1 / 1.9 - 0.5) / (1 / 1.8 - 0.5)) < 1e-12);
});

test('scans with no change still say how long we have been watching', () => {
  const after = afterMove({ ...move, quotes: move.quotes.slice(0, 3) });
  assert.deepEqual([after.steps, after.last, after.held], [[], at(30), 1]);
});

test('nothing is claimed when the move is the last scan', () => {
  assert.equal(afterMove({ ...move, quotes: move.quotes.slice(0, 2) }), null);
  assert.equal(afterMove({ ...move, after: 'unknown' }), null);
});

test('the max bet falls back to the recorded stretch, and a shortened history says so', () => {
  const quotes = [{ time: at(15), price: 1.8 }, { time: at(45), price: 1.75, omittedChanges: true }];
  const after = afterMove({ ...move, quotes, detectionLimit: undefined, limitRuns: [{ ...usd(300), start: at(10), end: at(20) }, { ...usd(600), start: at(40), end: at(50) }] });
  assert.deepEqual([after.limitThen, after.limitNow, after.steps[0].limit], [usd(300), usd(600), usd(600)]);
  assert.equal(after.partial, true);
});

test('how much of the move is left, in words', () => {
  assert.deepEqual([1.3, 1, 0.624, 0, -0.4].map(heldText), ['Went further', 'All of it', '62%', 'None, all given back', 'None, all given back']);
});
