import assert from 'node:assert/strict';
import test from 'node:test';
import { sameMoveEvent } from './desk.ts';

const start = '2026-12-14T04:00:00Z';
const move = { event_id: 1, fixture: 'hash-from-short-league', start, player: 'Parth Aggarwal', opponent: 'S D Prajwal Dev' };
const event = { id: 1, fixture: 'hash-from-full-league', start, home: 'S D Prajwal Dev', away: 'Parth Aggarwal' };

test('a saved drop still matches its event after the feed renames the tournament', () => {
  assert.equal(sameMoveEvent(move, event), true);
  assert.equal(sameMoveEvent(move, { ...event, fixture: move.fixture }), true);
});

test('a different start, player pair or missing game contract never matches', () => {
  assert.equal(sameMoveEvent(move, { ...event, start: '2026-12-14T05:00:00Z' }), false);
  assert.equal(sameMoveEvent(move, { ...event, away: 'Someone Else' }), false);
  assert.equal(sameMoveEvent({ ...move, contract: 'games_over_21.5' }, event), false);
  assert.equal(sameMoveEvent({ ...move, contract: 'games_over_21.5' }, { ...event, contracts: { 'games_over_21.5': {} } }), true);
  assert.equal(sameMoveEvent(move, undefined), false);
});
