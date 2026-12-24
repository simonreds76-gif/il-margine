import assert from 'node:assert/strict';
import test from 'node:test';
import { clubRefreshSeconds, lineupWatch } from '../../src/lib/club-refresh.ts';

const kickoff = '2026-12-26T15:00:00Z';
const at = clock => Date.parse(`2026-12-26T${clock}:00Z`);

test('a club page rebuilds at most every 3 hours when no match is near', () => {
  assert.equal(clubRefreshSeconds([], at('09:00')), 10800);
  assert.equal(clubRefreshSeconds([kickoff], Date.parse('2026-12-24T09:00:00Z')), 10800);
});

test('it goes back to 10 minutes from 2 hours before kick-off until 15 minutes after', () => {
  for (const clock of ['13:00', '14:05', '15:00', '15:15']) assert.equal(clubRefreshSeconds([kickoff], at(clock)), 600, clock);
  assert.equal(clubRefreshSeconds([kickoff], at('15:16')), 10800);
});

test('a slow page never sleeps through the start of the line-up window', () => {
  assert.equal(clubRefreshSeconds([kickoff], at('11:30')), 5400);
  assert.equal(clubRefreshSeconds([kickoff], at('12:58')), 600);
});

test('the nearest match decides, whatever the order, and past or unreadable times are ignored', () => {
  assert.equal(clubRefreshSeconds(['2026-12-30T15:00:00Z', 'soon', kickoff, '2026-12-20T15:00:00Z'], at('14:00')), 600);
  assert.equal(clubRefreshSeconds(['soon', '2026-12-20T15:00:00Z'], at('14:00')), 10800);
});

test('open tabs only look for a new line-up while one can still arrive', () => {
  assert.equal(lineupWatch(kickoff, at('09:00')), false);
  assert.equal(lineupWatch(kickoff, at('14:00')), true);
  assert.equal(lineupWatch(kickoff, at('16:00')), false);
  assert.equal(lineupWatch('soon', at('14:00')), false);
});
