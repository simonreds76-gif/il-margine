import test from 'node:test';
import { ATLAS_TOOLS } from '../../src/lib/sport-tools.mjs';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {playerSlug, playerDirectory, playerPage, pageCopy, KNOWN_AS, PAGE_MINIMUM} from '../../src/lib/atlas-player-pages.mjs';
import {readAtlasArchive, stillPlaying} from '../../src/lib/atlas-player-archive.mjs';

const player = (id, name, country='ITA') => ({id, name, country, initials:'X', index:0});
const match = (i, extra={}) => ({id:String(i).padStart(3,'0'), date:'2025-05-01', level:'ATP-main', status:'completed', surface:'clay',
  p1:'p', p2:'q', o1:2, o2:2, winner:i%2?'p':'q', tier:'masters', round:4, tournament:'rome', ...extra});
const many = (n, extra) => Array.from({length:n}, (_,i) => match(i+1, extra));
const small = (matches, players=[player('p','Jannik Sinner'), player('q','Félix Auger-Aliassime')]) =>
  ({players, matches, events:new Map([['rome','Rome · Internazionali']]), portraits:{}, years:[2025], checkedAt:'2025-12-31'});

test('addresses are plain, readable and never shared', () => {
  assert.equal(playerSlug('Félix Auger-Aliassime'), 'felix-auger-aliassime');
  assert.equal(playerSlug("Christopher O'Connell"), 'christopher-oconnell');
  assert.equal(playerSlug('Holger Vitus Nødskov Rune'), 'holger-vitus-nodskov-rune');
  const twins = [player('p','Jan Novak'), player('q','Jan Novák')];
  // The better-known player keeps the plain address, and a clash never stops the site from building.
  const data = small([...many(PAGE_MINIMUM), match(99, {p1:'q', p2:'r', winner:'q'})], twins.concat(player('r','Rare')));
  assert.deepEqual(playerDirectory(data).map(p => [p.id, p.slug]).sort(), [['p','jan-novak-p'], ['q','jan-novak']]);
});

test('only players with enough matches get a page, in name order', () => {
  const data = small([...many(PAGE_MINIMUM), match(99, {p2:'r'})], [player('p','Zed'), player('q','Abe'), player('r','Rare')]);
  assert.deepEqual(playerDirectory(data).map(p => [p.slug, p.bets, p.last]), [['abe',30,'2025-05-01'], ['zed',31,'2025-05-01']]);
});

test('every table adds up to the same record', () => {
  const data = small([...many(20), ...many(20,{surface:'grass', date:'2024-06-01'}).map(m => ({...m, id:'g'+m.id}))]);
  data.years = [2024, 2025];
  const page = playerPage(data, 'p');
  for (const rows of [page.surfaces, page.seasons, page.odds, page.levels, page.rounds, page.opponents]) assert.equal(rows.reduce((n,r) => n + r.bets, 0), 40);
  assert.equal(page.all.bets, 40);
  assert.deepEqual(page.roles.map(r => r.label), ['All matches', 'As favourite', 'As underdog', 'Betting against him']);
  assert.equal(page.latest.length, 10);
});

test('opponents link only to players who have a page', () => {
  const data = small([...many(30), ...many(6).map(m => ({...m, id:'r'+m.id, p2:'r', winner:'p'}))], [player('p','Pat'), player('q','Quin'), player('r','Rare')]);
  assert.deepEqual(playerPage(data, 'p').opponents.map(o => [o.label, o.bets, o.slug]), [['Quin',30,'quin'], ['Rare',6,null]]);
});

test('a single match names its own round', () => {
  const page = playerPage(small(many(30).map((m,i) => ({...m, round:[6,7,9,10,12][i%5]}))), 'p');
  assert.deepEqual([...new Set(page.latest.map(m => m.round))].sort(), ['Final', 'Fourth round', 'Quarter-final', 'Semi-final', 'Third round']);
});

test('the text states the result, the expectation and the variance range', () => {
  const copy = pageCopy(playerPage(small(many(30)), 'p'));
  assert.equal(copy.title, 'Jannik Sinner betting record: ROI and odds');
  assert.match(copy.answer, /^Backing Jannik Sinner with the same stake in all 30 ATP main-draw matches/);
  assert.match(copy.answer, /broke even/);
  assert.match(copy.luck, /within variance for these odds/);
  assert.ok(copy.description.length <= 160, String(copy.description.length));
  assert.doesNotMatch(Object.values(copy).join(' '), /—|undefined|NaN|null/);
});

test('the real archive gives every page complete, honest content', () => {
  const data = readAtlasArchive(process.cwd()), directory = playerDirectory(data);
  assert.ok(directory.length >= 140);
  assert.equal(new Set(directory.map(p => p.slug)).size, directory.length);
  const titles = new Set(), answers = new Set();
  for (const entry of directory) {
    const page = playerPage(data, entry.id), copy = pageCopy(page);
    assert.equal(page.all.bets, entry.bets);
    assert.ok(page.all.luck, entry.name);
    for (const rows of [page.surfaces, page.seasons, page.odds, page.levels, page.rounds]) assert.equal(rows.reduce((n,r) => n + r.bets, 0), page.all.bets, entry.name);
    assert.ok(copy.title.length <= 62 && copy.description.length <= 160, copy.title);
    assert.doesNotMatch(JSON.stringify(copy), /—|undefined|NaN|null/);
    titles.add(copy.title); answers.add(copy.answer);
  }
  assert.equal(titles.size, directory.length); assert.equal(answers.size, directory.length);
  const sinner = playerPage(data, 'vbt-22691');
  assert.deepEqual([sinner.player.name, sinner.slug, sinner.opponents[0].label], ['Jannik Sinner', 'jannik-sinner', 'Carlos Alcaraz']);
});

test('pages use the name people search for, not the one on the passport', () => {
  const data = readAtlasArchive(process.cwd()), bySlug = new Map(playerDirectory(data).map(p => [p.slug, p.name]));
  for (const [slug, name] of [['taylor-fritz','Taylor Fritz'], ['jaume-munar','Jaume Munar'], ['felix-auger-aliassime','Felix Auger-Aliassime'], ['alex-de-minaur','Alex de Minaur']]) assert.equal(bySlug.get(slug), name);
  const archive = new Set(data.players.map(p => p.name));
  assert.deepEqual(Object.keys(KNOWN_AS).filter(name => !archive.has(name)), []);
  assert.ok(playerPage(data, 'vbt-22691').opponents.every(o => !KNOWN_AS[o.label]));
});

test('only players still on tour are listed', () => {
  const played = new Map([['atp','2026-11-20'], ['challenger','2026-02-01'], ['stopped','2025-11-10'], ['retired','2026-10-20']]);
  assert.deepEqual([...stillPlaying(played, [{id:'retired'}])], ['atp', 'challenger']);
  const data = readAtlasArchive(process.cwd()), slugs = new Set(playerDirectory(data).map(p => p.slug));
  for (const slug of ['rafael-nadal', 'andy-murray', 'dominic-thiem', 'richard-gasquet', 'stan-wawrinka', 'gael-monfils', 'david-goffin']) assert.ok(!slugs.has(slug), slug);
  // Injured or down on the Challenger Tour is not retired.
  for (const slug of ['jannik-sinner', 'jordan-thompson', 'sebastian-korda', 'liam-broady']) assert.ok(slugs.has(slug), slug);
  const known = new Map(data.players.map(p => [p.id, p.name]));
  for (const {id, name, source} of JSON.parse(fs.readFileSync('src/data/tennis-retired-players.json', 'utf8'))) { assert.equal(known.get(id), name); assert.match(source, /^https:/); }
});

test('an active player\'s page never links to a player without one', () => {
  const data = readAtlasArchive(process.cwd()), slugs = new Set(playerDirectory(data).map(p => p.slug));
  const page = playerPage(data, 'vbt-625');
  for (const row of [...page.opponents, ...page.latest]) assert.ok(row.slug === null || slugs.has(row.slug), row.label ?? row.opponent);
});

test('the tennis tips emblem size does not depend on the order the styles load', () => {
  const css = fs.readFileSync(new URL('../../src/components/TipsHubIntro.module.css', import.meta.url), 'utf8');
  assert.match(css, /:global\(\.public-site\) \.research \.atlasEmblem \{ width: 38px/);
});

test('the FAQ says only active players have a page', () => {
  const faq = fs.readFileSync(new URL('../../docs/faq-content.md', import.meta.url), 'utf8');
  assert.doesNotMatch(faq, /Every ATP player with 30/);
  assert.match(faq, /Every active ATP player with 30 or more/);
});

test('readers can reach the pages from every tennis entrance', () => {
  const read = file => fs.readFileSync(new URL('../../' + file, import.meta.url), 'utf8');
  for (const file of ['src/components/HomeFixtures.tsx', 'src/app/tennis-tips/TennisTipsClient.tsx', 'src/app/tennis-matchday/page.tsx']) assert.match(read(file), /<PopularPlayers/, file);
  for (const file of ['src/components/PopularPlayers.tsx', 'src/lib/sport-tools.mjs', 'src/components/Footer.tsx', 'src/app/tennis-matchup/page.tsx', 'src/app/tennis-matchday/page.tsx', 'docs/faq-content.md'])
    assert.match(read(file), /\/return-atlas\/players/, file);
  assert.ok(ATLAS_TOOLS.some(tool => tool.href === '/return-atlas/players'), 'the top menu');
  const slugs = new Map(playerDirectory(readAtlasArchive(process.cwd())).map(p => [p.slug, p.name]));
  const popular = JSON.parse(read('src/data/atlas-popular-players.json')).players;
  assert.ok(popular.length >= 8);
  for (const {slug, name} of popular) assert.equal(slugs.get(slug), name);
  for (const [, slug] of read('docs/faq-content.md').matchAll(/\/return-atlas\/players\/([a-z-]+)/g)) assert.ok(slugs.has(slug), slug);
});
