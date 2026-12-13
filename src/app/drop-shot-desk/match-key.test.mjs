import assert from 'node:assert/strict';
import test from 'node:test';
import { groupDrops, isQualifying, markQualifyingMatches, matchKey } from './desk.ts';

const start = '2026-12-14T04:30:00Z';
const full = { tour: 'Challenger', league: 'ATP Challenger Nonthaburi - Qualifiers', fixtureRef: 'hash-full', start,
  player: 'Kunanan Pantaratorn', opponent: 'Jesse Delaney', after: '2026-12-13T19:07:11Z' };
const short = { ...full, league: 'ATP Challenger', fixtureRef: 'hash-short', after: '2026-12-13T19:37:11Z' };

test('one match is one card when the feed renames its tournament', () => {
  assert.equal(matchKey(full), matchKey(short));
  assert.equal(matchKey(full), matchKey({ ...short, player: 'Jesse Delaney', opponent: 'Kunanan Pantaratorn' }));
  assert.equal(matchKey(full), matchKey({ ...short, start: '2026-12-14T04:30:00.000+00:00' }));
  assert.equal(groupDrops([short, full]).length, 1);
});

test('a different start or a different pair is still a different card', () => {
  assert.notEqual(matchKey(full), matchKey({ ...full, start: '2026-12-14T06:00:00Z' }));
  assert.notEqual(matchKey(full), matchKey({ ...full, opponent: 'Yasutaka Uchiyama' }));
});

test('game markets group by the match, not by the selection', () => {
  const games = { ...short, market: 'total_games', fixtureLabel: 'Kunanan Pantaratorn vs Jesse Delaney', player: 'Over 21.5', opponent: 'Under 21.5' };
  assert.equal(matchKey(games), matchKey(full));
});

test('a qualifying name on any drop marks every drop of that match as qualifying', () => {
  const rows = markQualifyingMatches([short, full]);
  assert.equal(rows.every(isQualifying), true);
  const other = { ...short, player: 'Parth Aggarwal', opponent: 'S D Prajwal Dev' };
  assert.equal(isQualifying(markQualifyingMatches([other, full])[0]), false);
});
