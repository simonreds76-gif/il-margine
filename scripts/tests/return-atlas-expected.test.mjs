import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {decodeAtlas} from '../../src/components/return-atlas/decode.mjs';
import {challengerData} from '../../src/components/return-atlas/tour-data.mjs';
import {fairProbability, observations, summarise, leaderboard, luckBand, priceMoves, addOpening, featuredMinimum, seasonSurfaceGrid} from '../../src/components/return-atlas/returns-core.mjs';
import {timeTicks} from '../../src/components/return-atlas/profit-chart.mjs';
import {linkedFilters, readAtlasResearch} from '../../src/components/return-atlas/research-links.mjs';

const near = (a,b,e=1e-6) => assert.ok(Math.abs(a-b) < e, `${a} is not ${b}`);
const fixture = (i, o1, o2, won, extra={}) => ({id:String(i).padStart(4,'0'), date:'2025-05-01', level:'ATP-main', status:'completed',
  surface:'clay', p1:'p', p2:'q', o1, o2, winner:won?'p':'q', ...extra});
const repeat = (n, make) => Array.from({length:n}, (_,i) => make(i));

test('fair chances add up to one and are even at equal prices', () => {
  near(fairProbability(1.95,1.95), .5);
  for (const [a,b] of [[1.2,5],[1.01,21],[3.4,1.35],[2.05,2.05]]) near(fairProbability(a,b)+fairProbability(b,a), 1);
});

test('the margin comes mostly off the outsider, not off both sides equally', () => {
  const proportional = (1/1.1)/(1/1.1+1/8);
  assert.ok(fairProbability(1.1,8) > proportional);
  assert.ok(fairProbability(1.1,8) < 1);
});

test('expected wins are the sum of the fair chances of the side being backed', () => {
  const matches = repeat(40, i => fixture(i, 1.95, 1.95, i < 25));
  const on = summarise(observations(matches,'p')), against = summarise(observations(matches,'p',{side:'opponent'}));
  near(on.expectedWins, 20); near(on.winsAbove, 5);
  near(against.expectedWins, 20); near(against.winsAbove, -5);
});

test('the luck range is what flat stakes would return around the fair price, 95 times in 100', () => {
  const s = summarise(observations(repeat(30, i => fixture(i, 2, 2, i % 2)),'p'));
  near(s.luck.low, -100*1.96/Math.sqrt(30)); near(s.luck.high, 100*1.96/Math.sqrt(30));
  assert.equal(s.luck.position, 'inside');
  assert.equal(summarise(observations(repeat(30, i => fixture(i, 2, 2, i < 25)),'p')).luck.position, 'above');
  assert.equal(summarise(observations(repeat(30, i => fixture(i, 2, 2, i < 4)),'p')).luck.position, 'below');
});

test('fewer than 30 bets gives no luck range instead of a misleading one', () => {
  assert.equal(summarise(observations(repeat(29, i => fixture(i, 2, 2, true)),'p')).luck, null);
  assert.equal(summarise([]).luck, null);
  assert.equal(summarise([]).expectedWins, 0);
});

test('the luck range never claims a loss bigger than the stakes', () => {
  const rows = observations(repeat(30, i => fixture(i, 26, 1.02, false)),'p'), s = summarise(rows);
  assert.equal(s.luck.low, -100); assert.equal(s.luck.position, 'inside');
  assert.ok(luckBand(rows).every((b,i) => b.low >= -(i+1)));
});

test('the chart band ends exactly at the luck range of the whole record', () => {
  const rows = observations(repeat(50, i => fixture(i, 1.6, 2.5, i % 3)),'p'), s = summarise(rows), band = luckBand(rows);
  assert.equal(band.length, 50);
  near(band.at(-1).low/50*100, s.luck.low); near(band.at(-1).high/50*100, s.luck.high);
});

test('rankings can be sorted by wins above expected, so size counts as well as luck', () => {
  const matches = [fixture(1, 6, 1.1, true), ...repeat(60, i => ({...fixture(100+i, 1.95, 1.95, i < 40), p1:'r', winner: i < 40 ? 'r' : 'q'}))];
  const players = [{id:'p',name:'Lucky'},{id:'r',name:'Steady'}];
  assert.equal(leaderboard(matches, players, {minimum:0})[0].id, 'p');
  assert.equal(leaderboard(matches, players, {minimum:0, sort:'winsAbove'})[0].id, 'r');
});

test('price moves are described from the named player and paid at both prices', () => {
  const matches = addOpening([
    fixture(1, 1.8, 2.1, true), fixture(2, 2.4, 1.6, false), fixture(3, 1.95, 1.95, true), fixture(4, 1.5, 2.6, true), fixture(5, 2, 1.9, true),
  ], [['0001', 2.2, 1.7], ['0002', 1.9, 2], ['0003', 1.95, 1.95], ['0004', 1.52, 2.55]]);
  const moves = Object.fromEntries(priceMoves(observations(matches,'p')).groups.map(g => [g.id,g]));
  assert.equal(moves.shorter.bets, 1); near(moves.shorter.roiOpening, 120); near(moves.shorter.roiClosing, 80);
  assert.equal(moves.longer.bets, 1); near(moves.longer.roiOpening, -100);
  assert.equal(moves.steady.bets, 2);            // under one percentage point counts as steady
  assert.equal(moves.toFavourite.bets, 1); assert.equal(moves.toUnderdog.bets, 1);
  const against = Object.fromEntries(priceMoves(observations(matches,'p',{side:'opponent'})).groups.map(g => [g.id,g]));
  assert.equal(against.shorter.bets, 1); near(against.shorter.roiOpening, -100); near(against.longer.roiOpening, 100);
  assert.equal(priceMoves(observations(matches,'p')).covered, 4);
});

test('an opening price for an unknown match never breaks the page or the other prices', () => {
  const [match] = addOpening([fixture(1,2,2,true)], [['zzz',2,2],['0001',2.1,1.9]]);
  assert.equal(match.open1, 2.1);
});

test('the season by surface grid holds every bet once', () => {
  const matches = [fixture(1,2,2,true), fixture(2,2,2,true,{surface:'grass',date:'2024-06-01'}), fixture(3,2,2,false,{date:'2024-05-01'})];
  const grid = seasonSurfaceGrid(observations(matches,'p'), [2024,2025], ['clay','grass']);
  assert.deepEqual(grid.map(r => [r.year, r.all.bets, ...r.cells.map(c => c.bets)]), [[2024,2,1,1],[2025,1,1,0]]);
  const [total] = seasonSurfaceGrid(observations(matches,'p'), ['all'], ['clay','grass']);
  assert.deepEqual([total.all.bets, ...total.cells.map(c => c.bets)], [3,2,1]);
  assert.equal(grid[0].cells[1].roi, 100); assert.equal(grid[1].cells[1].roi, null);
});

test('featured players always have at least 30 bets', () => {
  assert.equal(featuredMinimum(0), 30); assert.equal(featuredMinimum('10'), 30); assert.equal(featuredMinimum(100), 100);
});

test('opening a player link leaves the ranking filters alone', () => {
  const link = readAtlasResearch('?player=p&surface=clay', [{id:'p'}]);
  assert.deepEqual(linkedFilters(link), {surface:'clay'});
  assert.deepEqual(linkedFilters(readAtlasResearch('', [{id:'p'}])), {});
});

const json = f => JSON.parse(fs.readFileSync(new URL('../../'+f, import.meta.url)));
test('saved opening prices belong to published matches and settle to the same results', () => {
  const pointer = json('src/data/return-atlas-opening.json');
  for (const [tour,file,decode] of [['atp','return-atlas-release.json',decodeAtlas],['challenger','challenger-atlas-release.json',challengerData]]) {
    const release = json('src/data/'+file), data = decode(json('public'+release.indexUrl), release.checkedAt);
    const opening = json('public'+pointer[tour].url).matches;
    assert.equal(opening.length, pointer[tour].matches);
    addOpening(data.matches, opening);
    const priced = data.matches.filter(m => m.open1);
    assert.equal(priced.length, opening.length);
    assert.ok(priced.length > .8 * data.matches.filter(m => m.date >= '2022').length);
    assert.ok(priced.every(m => m.date >= '2022' && m.open1 > 1 && m.open2 > 1));
  }
});

test('across the whole ATP archive the fair prices are neither too high nor too low', () => {
  const release = json('src/data/return-atlas-release.json'), data = decodeAtlas(json('public'+release.indexUrl), release.checkedAt);
  const favourites = data.matches.map(m => m.o1 < m.o2 ? [fairProbability(m.o1,m.o2), m.winner===m.p1] : [fairProbability(m.o2,m.o1), m.winner===m.p2]);
  const expected = favourites.reduce((n,[p]) => n+p, 0), won = favourites.filter(f => f[1]).length;
  assert.ok(Math.abs(expected-won)/favourites.length < .01, `${expected} expected, ${won} won`);
});

test('the profit chart marks years, or months inside one season, without crowding', () => {
  const at = (...dates) => dates.map(date => ({date}));
  const years = [...repeat(10,()=>'2022-05-01'),...repeat(10,()=>'2023-05-01'),'2024-05-01',...repeat(20,()=>'2025-05-01')];
  assert.deepEqual(timeTicks(at(...years)).map(t => t.label), ['2022','2023','2025']);   // one-bet 2024 has no room
  assert.deepEqual(timeTicks(at(...years)).map(t => t.index), [0,10,21]);
  assert.deepEqual(timeTicks(at('2025-01-05','2025-02-01','2025-02-08')).map(t => t.label), ['Jan','Feb']);
  assert.deepEqual(timeTicks([]), []);
});
