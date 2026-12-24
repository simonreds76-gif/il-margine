import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { biggestMove, currentOdds, moveOf, readMatchOdds, wholeChances } from '../../src/lib/match-odds.ts';
import { brandTiles, oddsMarks } from '../../src/lib/bookmaker-tiles.ts';
import { matchdayForm } from '../build-matchday-form.mjs';

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');
const now = Date.parse('2026-12-26T10:00:00Z');
const match = { league: 'serie-a', home: 'c-a', away: 'c-b', kickoff: '2026-12-26T15:00:00Z', readAt: '2026-12-26T09:00:00Z', books: 9,
  top: [[{ odds: 2.2, book: 'Bet365' }], [{ odds: 3.5, book: 'Unibet' }], [{ odds: 3.4, book: 'Betfair' }]], chance: [.44, .27, .29], move: [-4.3, 1.2, 9.4] };
const fixture = { league: 'serie-a', home: 'c-a', away: 'c-b', kickoff: '2026-12-26T15:00:00Z' };
const board = extra => readMatchOdds({ schema: 1, checkedAt: '2026-12-26T09:50:00Z', matches: [{ ...match, ...extra }] });

test('odds show only on their own fixture, before kick-off and while fresh', () => {
  assert.equal(currentOdds(board(), fixture, now).books, 9);
  assert.equal(currentOdds(board(), { ...fixture, home: 'c-b', away: 'c-a' }, now), null);
  assert.equal(currentOdds(board(), fixture, Date.parse(match.kickoff)), null);
  assert.equal(currentOdds(board(), fixture, now + 3 * 3600000), null, 'three hours old on match day is too old');
  assert.equal(currentOdds(board({ kickoff: '2027-03-01T15:00:00Z' }), fixture, now), null, 'the same pairing months later is another match');
  assert.equal(currentOdds(null, fixture, now), null);
});
test('a broken file or a broken match is ignored, not shown', () => {
  for (const bad of [null, {}, { schema: 2, checkedAt: match.readAt, matches: [] }, { schema: 1, checkedAt: 'x', matches: [] }]) assert.equal(readMatchOdds(bad), null);
  for (const extra of [{ top: [[], [], []] }, { chance: [1] }, { top: [[{ odds: 0, book: 'Bet365' }], match.top[1], match.top[2]] }, { kickoff: '' }]) assert.equal(board(extra).matches.length, 0);
});
test('small moves are not news and chances add up to 100', () => {
  assert.deepEqual([0, 1, 2].map(i => moveOf(match, i)), [-4.3, 0, 9.4]);
  assert.equal(biggestMove(match), 9.4);
  assert.equal(biggestMove({ ...match, move: null }), -1);
  for (const chance of [[1 / 3, 1 / 3, 1 / 3], [.4418, .2712, .287], [.005, .005, .99]]) assert.equal(wholeChances(chance).reduce((a, b) => a + b), 100);
});
test('every bookmaker the job can publish has a mark on the site', () => {
  const names = ['Bet365', 'William Hill', 'Sky Bet', 'Ladbrokes', 'Paddy Power', 'Betfred', 'Unibet', 'BetVictor', 'Grosvenor', '888sport', 'Betfair'];
  for (const name of names) {
    const mark = oddsMarks[name];
    assert.ok(mark, name); assert.ok(read('public/bookmakers/' + mark.file).length > 100, name);
  }
});
test('see-through bookmaker marks sit on the brand colour', () => {
  for (const [name, mark] of Object.entries(oddsMarks)) {
    // The comparison marks are white cut-outs: without a tile they lose the colour people know them by.
    if (/^comparison\//.test(mark.file) || mark.file === 'grosvenor.svg') assert.match(mark.tile ?? '', /^#[0-9a-f]{6}$/, name);
  }
  assert.equal(oddsMarks.Ladbrokes.tile, brandTiles.ladbrokes); assert.equal(oddsMarks.Bet365.tile, brandTiles.bet365);
  assert.match(read('src/components/match-odds/MatchOdds.tsx'), /oddsMarks\[book\]/);
  assert.match(read('src/components/bookmakers/BookmakerMark.tsx'), /brandTiles\[key\]/);
});
test('meetings and season are read from today’s home side, and match the board', () => {
  const form = matchdayForm(), fixtures = JSON.parse(read('src/data/atlas-fixtures.json')).fixtures;
  for (const f of fixtures) {
    const meetings = form.fixtures[f.id];
    assert.equal(meetings?.n ?? 0, f.clubs.meetings);
    if (meetings && meetings.n <= 5) assert.deepEqual(['W', 'D', 'L'].map(r => [...meetings.last].filter(x => x === r).length), f.clubs.results);
  }
  for (const team of Object.values(form.season.teams)) { assert.equal(team.all.p, team.home.p + team.away.p); assert.equal(team.all.p, team.all.w + team.all.d + team.all.l); }
  assert.match(read('package.json'), /build-matchday-form\.mjs/);
});
test('Matchday and the homepage never call odds value or a tip', () => {
  for (const file of ['src/components/match-odds/MatchOdds.tsx', 'src/components/football-atlas/fixtures/FixtureBoard.tsx', 'src/components/HomeFixtures.tsx'])
    assert.doesNotMatch(read(file), /value bet|\bEV\b|our tip|recommended/i, file);
});
