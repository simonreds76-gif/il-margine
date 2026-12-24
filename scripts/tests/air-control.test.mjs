import assert from 'node:assert/strict';
import { test } from 'node:test';
import { airStale, byChance, fairOdds, heightLanes, heights, likeliest, percent, pitchPoint, readAirBoard, upcomingAir } from '../../src/lib/air-control.ts';

const now = Date.parse('2026-12-26T10:00:00Z');
const player = (n, c, cm = 185, pos = 'CB') => ({ n, pos, cm, img: null, c, on: c && c / 3, r: 1, m: 9, won: 5, met: 9, last: [] });
const side = (club, best = .4) => ({ club, shape: '', xh: 2.5, games: 10, head: 2, allowed: 2, corners: 5, crosses: 17, found: 4, setpiece: 1, duels: .5, mapped: 6, shots: [], faced: [],
  players: [{ n: 'Keeper', pos: 'GK', cm: 200, img: null }, player('Best', best, 195), player('New', null, null), ...Array.from({ length: 8 }, (_, i) => player(`P${i}`, .1 + i / 100, 176 + i))] });
const match = (id, kickoff, home, away) => ({ id, league: 'serie-a', kickoff, status: 'expected', seen: null, sides: [side(home, .4 + id / 100), side(away, .3)] });
const board = { schema: 2, checkedAt: '2026-12-26T09:30:00Z', through: '2026-12-21', average: [5, 17, 4, 2.4, 1.4], matches: [match(1, '2026-12-26T09:00:00Z', 'A', 'B'), match(2, '2026-12-27T15:00:00Z', 'A', 'C'), match(3, '2026-12-30T15:00:00Z', 'A', 'D')] };

test('a broken or old file is refused, and one broken match does not hide the others', () => {
  assert.equal(readAirBoard({ ...board, schema: 1 }), null);
  assert.equal(readAirBoard(null), null);
  const broken = structuredClone(board); broken.matches[1].sides[0].players.pop();
  assert.deepEqual(readAirBoard(broken).matches.map(m => m.id), [1, 3]);
  const wrong = structuredClone(board); wrong.matches[0].sides[0].players[1].c = 1.4;
  assert.deepEqual(readAirBoard(wrong).matches.map(m => m.id), [2, 3]);
});
test('started matches leave the list and an old file is called old', () => {
  assert.deepEqual(upcomingAir(board, now).map(m => m.id), [2, 3]);
  assert.equal(airStale(board, now), false);
  assert.equal(airStale(board, now + 4 * 3600000), true);
});
test('the likeliest list counts each club once, in its next match', () => {
  const picks = likeliest(upcomingAir(board, now), 3);
  assert.deepEqual([picks[0].match.id, picks[0].player.n], [2, 'Best']);
  assert.equal(likeliest(upcomingAir(board, now), 99).filter(p => p.match.sides[p.side].club === 'A' && p.player.n === 'Best').length, 1);
});
test('players run from likeliest to least, with no figure last and no keeper', () => {
  const names = byChance(side('A')).map(p => p.n);
  assert.equal(names[0], 'Best'); assert.equal(names.at(-1), 'New'); assert.equal(names.includes('Keeper'), false);
});
test('heights leave out the keeper and need eight known players', () => {
  const s = side('A'); assert.equal(heights(s).known, 9); assert.equal(heights(s).tall, 1);
  s.players[3].cm = s.players[4].cm = null; assert.equal(heights(s).mean, null);
});
test('faces on the height line never overlap', () => {
  const lanes = {}; for (const { player: p, lane } of heightLanes(side('A').players, 4.2)) (lanes[lane] ??= []).push(p.cm);
  for (const list of Object.values(lanes)) list.forEach((cm, i) => i && assert.ok(cm - list[i - 1] >= 4.2));
});
test('odds, percentages and pitch metres', () => {
  assert.equal(fairOdds(.4), '2.50'); assert.equal(fairOdds(.05), '20.0'); assert.equal(percent(.004), '<1%'); assert.equal(percent(.466), '47%');
  assert.deepEqual(pitchPoint([10, 50, .1, 'g', 0, '']), { x: 0, y: 10.5 });
});
