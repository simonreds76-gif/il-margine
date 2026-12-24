import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { clubViewFromQuery, clubViewToQuery, leagues, observations, secondLeagues, defaults, RANKING, summary, luckSummary } from '../../src/components/football-atlas/football-core.ts';

const read = p => JSON.parse(fs.readFileSync(p, 'utf8')), release = read('src/data/second-divisions.json');
const files = id => ['history', 'current'].map(k => read('public' + release.leagues[id][k]));
const rows = id => files(id).flatMap(f => Object.entries(f.seasons).flatMap(([season, list]) => list.map(r => ({ season, date: r[0], home: f.teams[r[1]], away: f.teams[r[2]], hg: r[3], ag: r[4], odds: r[5] === null ? null : r.slice(5, 8) }))));
// Matches in a full double round robin; one French season was stopped, one club left Spain's half way.
const full = { 'serie-b': { 22: 462, 20: 380, 19: 342 }, segunda: { 22: 462 }, 'bundesliga-2': { 18: 306 }, 'ligue-2': { 20: 380, 18: 306 } };

test('every finished season is complete, and the totals match the release', () => {
  for (const [id, league] of Object.entries(release.leagues)) {
    const all = rows(id), seasons = Map.groupBy(all, r => r.season);
    assert.equal(all.length, league.matches); assert.equal(all.filter(r => r.odds).length, league.priced);
    assert.equal(all.reduce((d, r) => r.date > d ? r.date : d, ''), league.through);
    assert.ok(seasons.size >= 15 && league.priced / league.matches > .99, id);
    assert.equal(new Set(all.map(r => r.date + r.home + r.away)).size, all.length);
    for (const [season, list] of seasons) {
      if (season === [...seasons.keys()].at(-1)) continue;
      const clubs = new Set(list.flatMap(r => [r.home, r.away])).size, missing = full[id][clubs] - list.length;
      const known = { 'ligue-2 2019-2020': 100, 'segunda 2018-2019': 21, 'ligue-2 2023-2024': 1, 'ligue-2 2025-2026': 1 }[`${id} ${season}`] ?? 0;
      assert.equal(missing, known, `${id} ${season}`);
    }
  }
});
test('a second division never mixes with the top five', () => {
  assert.deepEqual(Object.keys(secondLeagues), ['championship', ...Object.keys(release.leagues)]);
  for (const id of Object.keys(secondLeagues)) {
    assert.ok(!(id in leagues));
    const view = { filters: { ...defaults, league: id }, ranking: RANKING, club: null };
    assert.deepEqual(clubViewFromQuery(`?${clubViewToQuery(view)}`), view);
  }
});
test('Palermo in Serie B, worked out by hand from the file', () => {
  const list = rows('serie-b').filter(r => r.odds && (r.home === 'Palermo' || r.away === 'Palermo'));
  const profit = list.reduce((n, r) => n + ((r.home === 'Palermo' ? r.hg > r.ag : r.ag > r.hg) ? r.odds[r.home === 'Palermo' ? 0 : 2] - 1 : -1), 0);
  const found = observations(rows('serie-b').map(r => ({ ...r, id: r.date + r.home, league: 'serie-b', basis: 'closing' })), 'Palermo', { ...defaults, league: 'serie-b' });
  assert.equal(found.length, list.length); assert.ok(Math.abs(summary(found).profit - profit) < 1e-9); assert.ok(luckSummary(found).luck);
});
test('every second-division club has a badge on our own site, and none comes from the retired source', () => {
  const top = read('public' + read('src/data/football-atlas-release.json').indexUrl).crests, championship = read('src/data/championship-crests.json'), without = [];
  for (const id of Object.keys(release.leagues)) {
    const crests = Object.assign({}, top, ...files(id).map(f => f.crests));
    for (const club of new Set(rows(id).flatMap(r => [r.home, r.away]))) { if (!crests[club]) without.push(club); else assert.ok(fs.existsSync('public' + crests[club]), club); }
  }
  assert.deepEqual([...new Set(without)].sort(), ['CA Bastia', 'Llagostera']);
  for (const path of Object.values(championship)) assert.ok(fs.existsSync('public' + path), path);
  for (const file of ['second-leagues.ts', 'FootballAtlasClient.tsx']) assert.doesNotMatch(fs.readFileSync('src/components/football-atlas/' + file, 'utf8'), /fotmob/i);
  for (const id of Object.keys(secondLeagues)) assert.ok(fs.existsSync(`public/league-logos/${id}.webp`), id);
});
