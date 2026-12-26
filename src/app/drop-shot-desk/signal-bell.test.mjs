import assert from 'node:assert/strict';
import test from 'node:test';
import { bigMoves, freshSignals, SIGNAL_POINTS } from './signal-bell.ts';

const move = (player, old, now, extra = {}) => ({
  tour: 'ATP', league: 'ATP Brisbane', player, opponent: 'Rival', start: '2026-12-16T09:00:00Z',
  before: '2026-12-16T08:00:00Z', after: '2026-12-16T08:15:00Z', old, new: now, quotes: [], result: '', notified: false, ...extra,
});

test('only moves with a rise above four percentage points ring, whatever the limit or start time', () => {
  assert.equal(SIGNAL_POINTS, 4);
  const rows = [
    move('Big', 2.0, 1.8),              // 50.0% -> 55.6%: +5.6 pp
    move('Small', 2.0, 1.9),            // +2.6 pp
    move('Exactly four', 1.25, 1.0 / (0.8 + 0.04)), // +4.0 pp, not above
    move('Late', 3.0, 2.5, { start: '2026-12-16T08:20:00Z' }), // final-hour, +6.7 pp
  ];
  const out = bigMoves(rows);
  assert.deepEqual(out.map(s => s.player), ['Big', 'Late']);
  assert.match(out[0].text, /^ATP · Big 2\.00 → 1\.80 \(\+5\.6 pp\)$/);
});

test('a signal rings once: the first check only learns what is already on the board', () => {
  const first = bigMoves([move('Big', 2.0, 1.8)]);
  const seen = new Set();
  assert.deepEqual(freshSignals(first, seen, true), []);
  assert.deepEqual(freshSignals(first, seen, false), []);
  const later = bigMoves([move('Big', 2.0, 1.8), move('New', 2.2, 1.9)]);
  assert.deepEqual(freshSignals(later, seen, false).map(s => s.player), ['New']);
  assert.deepEqual(freshSignals(later, seen, false), []);
});

test('the bell is private: its route answers only an admin session, and the public page never mounts it', async () => {
  const { readFile } = await import('node:fs/promises');
  const route = await readFile(new URL('../api/drop-shot-desk/signals/route.ts', import.meta.url), 'utf8');
  assert.match(route, /if \(!\(await isAdminSession\(\)\)\) return new Response\(null, \{ status: 404 \}\)/);
  const page = await readFile(new URL('./page.tsx', import.meta.url), 'utf8');
  assert.match(page, /\{fullBoard && <SignalBell\/>\}/);
});
