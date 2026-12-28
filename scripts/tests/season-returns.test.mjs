// Most profitable teams this season, and the season ranking on the tennis player list.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { clubRecords, nextSeason } from '../build-club-records.mjs';
import { seasonReturns } from '../../src/lib/season-returns.mjs';
import { seasonRanking, playerDirectory, PAGE_MINIMUM } from '../../src/lib/atlas-player-pages.mjs';
import { readAtlasArchive } from '../../src/lib/atlas-player-archive.mjs';

const text = p => fs.readFileSync(new URL(`../../${p}`, import.meta.url), 'utf8'), read = p => JSON.parse(text(p));
const archive = read(`public${read('src/data/football-atlas-release.json').indexUrl}`), records = clubRecords(archive);
const page = 'src/app/football-atlas/most-profitable-teams/page.tsx';

test('this season is the newest season, every club once, best profit first', () => {
  const { season, clubs } = seasonReturns(records), newest = [...archive.seasons].sort().at(-1);
  assert.equal(season, `${newest.slice(0, 4)}/${newest.slice(-2)}`);
  assert.equal(clubs.length, records.length);
  assert.equal(new Set(clubs.map(c => c.name)).size, clubs.length);
  for (let i = 1; i < clubs.length; i++) assert.ok(clubs[i - 1].now.profit >= clubs[i].now.profit);
});

test('the figures match a plain count of the same matches', () => {
  const at = archive.seasons.indexOf([...archive.seasons].sort().at(-1));
  for (const club of seasonReturns(records).clubs) {
    const id = archive.teams.indexOf(club.name), own = archive.fixtures.filter(f => f[3] === at && f[8] !== null && (f[4] === id || f[5] === id));
    let profit = 0, wins = 0, home = 0;
    for (const f of own) { const h = f[4] === id, won = h ? f[6] > f[7] : f[7] > f[6], p = won ? (h ? f[8] : f[10]) - 1 : -1; profit += p; wins += won; if (h) home += p; }
    assert.equal(club.now.bets, own.length, club.name);
    assert.equal(club.now.wins, wins, club.name);
    assert.ok(Math.abs(club.now.profit - profit) < .006, club.name);
    assert.ok(Math.abs(club.home.profit - home) < .006, club.name);
    assert.equal(club.home.bets + club.away.bets, club.now.bets, club.name);
  }
});

test('a club that has not played this season is not in the ranking', () => {
  const line = (label, profit, bets = 1) => ({ label, bets, wins: 0, profit, roi: 0 });
  const club = (name, ...seasons) => ({ name, seasons, home: line('At home', 0), away: line('Away', 0) });
  const out = seasonReturns([club('Old', line('2025/26', 9)), club('Zed', line('2026/27', 1)), club('Abe', line('2026/27', 1)), club('None')]);
  assert.deepEqual([out.season, out.clubs.map(c => c.name)], ['2026/27', ['Abe', 'Zed']]);
});

test('what the best clubs did next is counted from finished seasons only', () => {
  const teams = ['a', 'b', 'c', 'd'], match = (season, home, away, hg, ag) => [`${season}${home}${away}`, `${2020 + season}-09-01`, 0, season, home, away, hg, ag, 2, 3, 4, 1];
  const small = { teams, leagues: ['x'], seasons: ['2020-2021', '2021-2022', '2022-2023'], fixtures: [
    match(0, 0, 1, 1, 0), match(0, 2, 3, 0, 0), // a wins 1u, the rest lose
    match(1, 0, 1, 0, 0), match(1, 2, 3, 1, 0), // a loses 1u the season after
    match(2, 0, 1, 5, 0)] }; // still being played: never used
  assert.deepEqual(nextSeason(small, 1), { best: 1, clubs: 1, inProfit: 0, bets: 1, roi: -100, before: 100, from: '2020/21' });
  const real = nextSeason(archive);
  assert.ok(real.clubs > 150 && real.bets > 5000 && real.before > 0 && real.inProfit < real.clubs);
});

test('the new page has its own title, answers in the page itself, and can be found', () => {
  const source = text(page);
  assert.match(source, /Most Profitable Teams to Bet On/);
  assert.doesNotMatch(source, /use client|—/);
  assert.match(source, /ItemList/);
  for (const file of ['src/app/sitemap.ts', 'src/components/Footer.tsx', 'src/app/football-atlas/page.tsx', 'src/components/football-atlas/ClubRecordPanel.tsx', 'src/components/football-atlas/SeasonLeaders.tsx'])
    if (file !== 'src/app/football-atlas/page.tsx') assert.ok(text(file).includes('/football-atlas/most-profitable-teams'), file);
  assert.match(text('src/app/football-atlas/page.tsx'), /<SeasonLeaders \/>/);
});

test('tennis: the newest year with enough players, only players with 30 or more matches', () => {
  const data = readAtlasArchive(process.cwd()), { year, players } = seasonRanking(data), listed = new Set(playerDirectory(data).map(p => p.slug));
  assert.ok(data.years.includes(year) && players.length >= 20);
  for (const [i, p] of players.entries()) {
    assert.ok(p.season.bets >= PAGE_MINIMUM && listed.has(p.slug), p.name);
    assert.ok(p.season.luck, p.name);
    if (i) assert.ok(players[i - 1].season.profit >= p.season.profit);
    const own = data.matches.filter(m => m.date.startsWith(String(year)) && [m.p1, m.p2].includes(p.id));
    assert.ok(p.season.bets <= own.length, p.name);
  }
});

test('tennis: in January the ranking stays on last year', () => {
  const data = readAtlasArchive(process.cwd()), { year } = seasonRanking(data);
  const next = { ...data, years: [...data.years, year + 1], matches: [...data.matches, { ...data.matches.at(-1), id: 'new', date: `${year + 1}-01-02` }] };
  assert.equal(seasonRanking(next).year, year);
});

test('tennis: the player list answers the question and still lists everyone', () => {
  const source = text('src/app/return-atlas/players/page.tsx');
  for (const words of ['Most Profitable ATP Players to Bet On', 'Every player, A to Z', 'seasonRanking']) assert.ok(source.includes(words), words);
});
