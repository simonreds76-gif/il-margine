import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {buildPlayerLinks, formerPlayers} from '../build-atlas-player-links.mjs';
import {readAtlasArchive} from '../../src/lib/atlas-player-archive.mjs';
import {playerDirectory, playerPage} from '../../src/lib/atlas-player-pages.mjs';
import {playerReturns, signedRoi} from '../../src/lib/atlas-player-links.mjs';
import {playerIdFor, tipPlayers, withPlayerReturns} from '../../src/lib/atlas-player-names.mjs';

const root = new URL('../../', import.meta.url);
const read = file => fs.readFileSync(new URL(file, root), 'utf8');
const SINNER = 'vbt-22691';
const slugs = tip => tipPlayers({market:'tennis', category:'atp', ...tip}).map(p => p.href.split('/').at(-1));

test('the small lists carry the same figures as the pages they link to', () => {
  const data = readAtlasArchive(), directory = playerDirectory(data), {links, popular} = buildPlayerLinks();
  assert.equal(Object.keys(links).length, directory.length);
  for (const {slug, roi, bets, low, high, luck, name} of popular.players) {
    const entry = directory.find(p => p.slug === slug), {all} = playerPage(data, entry.id);
    assert.deepEqual([name, bets, luck], [entry.name, all.bets, all.luck.position]);
    for (const [mine, theirs] of [[roi, all.roi], [low, all.luck.low], [high, all.luck.high]]) assert.ok(Math.abs(mine - theirs) <= .0501, slug);
  }
});

test('the way in says who is on the list, not a bare number', () => {
  const {popular} = buildPlayerLinks();
  assert.deepEqual([popular.minimum, popular.since], [30, 2021]);
  assert.match(read('src/components/PopularPlayers.tsx'), /Every active player with \{popular\.minimum\}\+ matches/);
  for (const file of ['src/components/PopularPlayers.tsx', 'src/components/return-atlas/PlayerPageLinks.tsx']) assert.doesNotMatch(read(file), /[Aa]ll \{[a-z.]+\} players/, file);
});

test('every saved link points at a page that exists', () => {
  const pages = new Set(playerDirectory(readAtlasArchive()).map(p => p.slug));
  for (const [slug] of Object.values(JSON.parse(read('src/data/atlas-player-links.json')))) assert.ok(pages.has(slug), slug);
  assert.equal(playerReturns(SINNER).href, '/return-atlas/players/jannik-sinner');
  for (const missing of [null, undefined, '', 'nobody', 'constructor']) assert.equal(playerReturns(missing), null);
  assert.deepEqual([signedRoi(4.4), signedRoi(-2), signedRoi(0)], ['+4.4%', '-2.0%', '0.0%']);
});

test('tips link to the players they name, however the name is written', () => {
  assert.deepEqual(slugs({event:'Medvedev vs Alcaraz'}), ['daniil-medvedev', 'carlos-alcaraz']);
  assert.deepEqual(slugs({event:'Djokovic v De Minaur'}), ['novak-djokovic', 'alex-de-minaur']);
  assert.deepEqual(slugs({event:'Rinderknech vs Cerundolo F.'}), ['arthur-rinderknech', 'francisco-cerundolo']);
  assert.deepEqual(slugs({event:'Zverev vs Bublik'}), ['alexander-zverev', 'alexander-bublik']);
  assert.deepEqual(slugs({event:'Navone vs Carreno Busta'}), ['mariano-navone', 'pablo-carreno-busta']);
});

test('a name that could be somebody else gets no link', () => {
  // Francisco and Juan Manuel Cerundolo both play on tour.
  assert.deepEqual(slugs({event:'Cerundolo vs Rune'}).filter(s => s.includes('cerundolo')), []);
  assert.deepEqual(slugs({event:'Great Britain vs Spain'}), []);
  // On lower tours a bare surname is not enough, a full name or initial is.
  assert.deepEqual(slugs({category:'challenger', event:'Paul vs Wong'}), []);
  assert.deepEqual(slugs({category:'other', event:'Fery vs Zverev A.'}), ['alexander-zverev']);
  assert.deepEqual(slugs({market:'props', event:'Paul vs Rune'}), []);
  assert.equal(playerIdFor('Sinner'), null);
  assert.equal(playerIdFor(''), null);
});

test('the Matchday board links upcoming and finished matches', () => {
  const board = withPlayerReturns({stale:false, fixtures:[{id:'f', players:[{id:SINNER, name:'Jannik Sinner'}, {id:null, name:'Nobody Known'}]}],
    results:{from:'x', matches:[{id:'r', players:['Carlos Alcaraz', 'Nobody Known']}]}});
  assert.equal(board.fixtures[0].players[0].returns.name, 'Jannik Sinner');
  assert.equal(board.fixtures[0].players[1].returns, null);
  assert.deepEqual(board.results.matches[0].returns.map(r => r?.name ?? null), ['Carlos Alcaraz', null]);
  assert.equal(withPlayerReturns({fixtures:[], results:null}).results, null);
});

test('each place that names a player shows the link', () => {
  for (const file of ['src/components/HomeFixtures.tsx', 'src/app/tennis-matchday/TennisMatchdayClient.tsx', 'src/app/tennis-tips/TennisTipsClient.tsx']) assert.match(read(file), /<PlayerReturnsLinks /, file);
  for (const file of ['src/app/tips/[slugId]/page.tsx', 'src/app/betting-tips/[slugId]/page.tsx']) assert.match(read(file), /players=\{tipPlayers\(/, file);
  assert.match(read('src/app/tennis-matchup/MatchupClient.tsx'), /playerReturns\(player\.id\)/);
  assert.match(read('src/app/tennis-matchday/MatchdayResults.tsx'), /<PlayerName /);
  assert.match(read('package.json'), /build-atlas-player-links\.mjs/);
});

test('the full name list and the archive never reach the browser', () => {
  const client = ['src/components/HomeFixtures.tsx', 'src/components/PopularPlayers.tsx', 'src/components/PlayerReturnsLinks.tsx', 'src/components/TipOnward.tsx', 'src/lib/home-fixtures.ts',
    'src/app/tennis-matchday/TennisMatchdayClient.tsx', 'src/app/tennis-matchday/MatchdayResults.tsx', 'src/app/tennis-tips/TennisTipsClient.tsx', 'src/app/tennis-matchup/MatchupClient.tsx'];
  for (const file of client) assert.doesNotMatch(read(file), /atlas-player-names|atlas-player-archive|atlas-player-pages/, file);
});

test('a page that stops sends readers to the list, and is never linked', () => {
  const former = formerPlayers(), links = new Set(Object.values(buildPlayerLinks().links).map(row => row[0]));
  assert.ok(former.includes('rafael-nadal') && !former.some(slug => links.has(slug)));
  assert.match(read('next.config.ts'), /atlas-former-players\.json/);
  assert.deepEqual(slugs({event:'Goffin vs Rune'}), ['holger-rune']);
});

test('small icons use the bold marks and big headings keep the illustrations', () => {
  const emblem = read('src/components/ToolEmblem.tsx'), marks = read('src/components/small-marks.tsx');
  for (const name of ['football', 'tennis', 'matchup', 'penalty']) { assert.match(marks, new RegExp(`${name}: mint`)); assert.match(emblem, new RegExp(`${name}: "/`)); }
  for (const file of ['src/app/HomepageClient.tsx', 'src/components/HomeFixtures.tsx', 'src/components/TipOnward.tsx', 'src/components/RelatedLinks.tsx', 'src/components/GlobalNav.tsx']) assert.match(read(file), /<ToolEmblem small /, file);
  assert.doesNotMatch(read('src/components/PageHeading.tsx'), /<ToolEmblem small/);
});
