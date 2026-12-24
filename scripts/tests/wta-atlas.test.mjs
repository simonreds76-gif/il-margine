// Women's Return Atlas: decoding, book switch, tournaments, price bands and the published files.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { decodeWta, WTA_TIERS, bookNote } from '../../src/components/return-atlas/wta-data.mjs';
import { observations, summarise } from '../../src/components/return-atlas/returns-core.mjs';
import { describeView, queryToView, RECORD_DEFAULTS, TIERS } from '../../src/components/return-atlas/atlas-view.mjs';
import { favouriteUnderdog, tournamentReturns } from '../../src/lib/wta-tournaments.mjs';
import { bandTable, sideTable, splitTables } from '../../src/lib/wta-odds.mjs';
import { playerDirectory, playerPage, pageCopy } from '../../src/lib/atlas-player-pages.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const read = (...parts) => JSON.parse(fs.readFileSync(path.join(root, ...parts), 'utf8'));

const release = read('src/data/wta-atlas-release.json');
const published = Object.fromEntries(Object.entries(release.tours).map(([kind, tour]) => [kind, read('public', tour.indexUrl)]));

const edition = (id, year, extra = {}) => ({id, event:'Miami Open - Miami', name:'Miami Open - Miami', family:'miami-open-miami--outdoor-hard', year,
  surface:'outdoor-hard', level:'w1000', first:`${year}-03-19`, last:`${year}-03-30`, completed:2, void:0, finalPlayed:true, ...extra});
// id, date, p1, p2, winner, edition, round, score, ps1, ps2, open1, open2, b1, b2, source
const sample = () => ({
  schema:1, tour:'WTA', surfaces:['outdoor-hard','clay','grass','indoor-hard'], levels:['slam','w1000','finals','tour','125'],
  sources:['Pinnacle closing price (Valuebetennis)','Pinnacle archived price (Tennis-Data, no clock time)'],
  players:[{id:'wta-10', name:'Aryna Sabalenka', country:'BLR', index:0, initials:'AS'}, {id:'wta-11', name:'Iga Swiatek', country:'POL', index:1, initials:'IS'}],
  editions:[edition('1', 2024), edition('2', 2025)], scores:['6-4 6-4','7-5 6-3'],
  matches:[
    ['w-a', '2024-03-22', 0, 1, 0, 0, 5, 0, 1.5, 2.7, 1.6, 2.45, 1.44, 2.75, 0],
    ['w-b', '2024-03-24', 0, 1, 1, 0, 9, 1, 1.8, 2.05, null, null, null, null, 1],
    ['w-c', '2025-03-22', 0, 1, 1, 1, 12, 0, null, null, null, null, 1.9, 1.9, null],
  ],
  eligible:[[0, 2024, 0, 2], [1, 2024, 0, 2], [0, 2025, 0, 1], [1, 2025, 0, 1]],
  metadata:{tour:'WTA', matches:3, players:2, years:[2024, 2025], through:'2025-03-22', resultsThrough:'2025-03-22',
    coverage:{2024:{completed:2, pinnacle:2, pinnacleClose:1, pinnacleArchive:1, bet365:1, void:0}, 2025:{completed:2, pinnacle:0, pinnacleClose:0, pinnacleArchive:0, bet365:1, void:1}},
    books:{pinnacle:{label:'Pinnacle', kind:'Closing price', source:'Valuebetennis', first:'2024-03-22', last:'2024-03-24', matches:2},
      bet365:{label:'Bet365', kind:'Closing price, with no clock time on the row', source:'Tennis-Data', first:'2024-03-22', last:'2025-03-22', matches:2}}},
});

test('Pinnacle view keeps only matches with a Pinnacle price and reads them in player order', () => {
  const data = decodeWta(sample(), 'pinnacle');
  assert.deepEqual(data.matches.map(m => m.id), ['w-a', 'w-b']);
  const [first] = data.matches;
  assert.deepEqual([first.p1, first.p2, first.o1, first.o2, first.winner], ['wta-10', 'wta-11', 1.5, 2.7, 'wta-10']);
  assert.deepEqual([first.level, first.tier, first.round, first.surface, first.score], ['WTA-main', 'w1000', 5, 'outdoor-hard', '6-4 6-4']);
  assert.equal(data.metadata.matches, 2);
  assert.equal(data.scope, 'WTA');
});

test('the check day comes from the release pointer, not from the data file', () => {
  assert.equal(decodeWta(sample(), 'pinnacle', '2025-12-31').metadata.checkedAt, '2025-12-31');
  assert.equal(published.main.metadata.checkedAt, undefined);
  assert.match(release.checkedAt, /^\d{4}-\d{2}-\d{2}$/);
});

test('opening prices ride only with a closing price from the same source', () => {
  const [close, archived] = decodeWta(sample(), 'pinnacle').matches;
  assert.deepEqual([close.open1, close.open2], [1.6, 2.45]);
  assert.equal(archived.open1, undefined);
  assert.equal(archived.source, 'Pinnacle archived price (Tennis-Data, no clock time)');
});

test('Bet365 view uses Bet365 prices only and never borrows a Pinnacle one', () => {
  const data = decodeWta(sample(), 'bet365');
  assert.deepEqual(data.matches.map(m => [m.id, m.o1, m.o2]), [['w-a', 1.44, 2.75], ['w-c', 1.9, 1.9]]);
  assert.ok(data.matches.every(m => m.open1 === undefined && m.source.startsWith('Bet365')));
});

test('a Bet365 price we recorded ourselves is never called a closing price', () => {
  const index = sample();
  index.matches[2].push(1);
  const [old, ours] = decodeWta(index, 'bet365').matches;
  assert.equal(old.source, 'Bet365 closing price (Tennis-Data, no clock time)');
  assert.equal(ours.source, 'Last Bet365 odds we recorded before the match');
});

test('no women’s page promises Bet365 closing prices', () => {
  for (const file of ['page.tsx', 'odds/page.tsx', 'tournaments/page.tsx']) {
    const source = fs.readFileSync(path.join(root, 'src/app/return-atlas/wta', file), 'utf8');
    assert.doesNotMatch(source, /Bet365 closing|at real closing prices/, file);
  }
});

test('cover per season counts priced matches against every finished match', () => {
  const cover = decodeWta(sample(), 'pinnacle').metadata.coverage;
  assert.deepEqual([cover[2024].accepted, cover[2024].archive_completed_main_draw_matches, cover[2024].archive_supplement], [2, 2, 1]);
  assert.deepEqual([cover[2025].accepted, cover[2025].archive_completed_main_draw_matches], [0, 2]);
});

test('a book that the file does not hold is refused, not swapped', () => {
  const index = sample();
  delete index.metadata.books.bet365;
  assert.throws(() => decodeWta(index, 'bet365'), /book/i);
});

test('the note for a book names the book, the kind of price and the dates', () => {
  const note = bookNote(sample().metadata.books.bet365);
  for (const part of ['Bet365', 'Closing price', 'Tennis-Data', '22 March 2024', '22 March 2025']) assert.ok(note.includes(part), part);
});

test('the shared return sums accept women’s matches', () => {
  const data = decodeWta(sample(), 'pinnacle');
  const record = summarise(observations(data.matches, 'wta-10'));
  assert.equal(record.bets, 2);
  assert.equal(record.wins, 1);
  assert.ok(Math.abs(record.profit - (-0.5)) < 1e-9);
});

test('Grand Slams are listed before WTA 1000', () => {
  assert.deepEqual(Object.values(WTA_TIERS), ['Grand Slams', 'WTA 1000', 'WTA Finals', 'WTA 250 and 500']);
});

test('level names in a view are the women’s when asked, and the men’s by default', () => {
  const view = {...RECORD_DEFAULTS, tier:'w1000'};
  assert.ok(describeView(view, {events:null, name:String, range:'2022–2026', tiers:WTA_TIERS}).includes('WTA 1000'));
  assert.equal(queryToView('?level=w1000', {players:new Set(), years:[2024], tiers:WTA_TIERS}).tier, 'w1000');
  assert.equal(queryToView('?level=w1000', {players:new Set(), years:[2024]}).tier, undefined);
  assert.equal(queryToView('?level=masters', {players:new Set(), years:[2024]}).tier, 'masters');
  assert.ok(describeView({...RECORD_DEFAULTS, tier:'masters'}, {events:null, name:String, range:'x'}).includes(TIERS.masters));
});

test('favourite and underdog are settled on the same matches, equal prices in neither', () => {
  const sums = favouriteUnderdog([{o1:1.5, o2:3, winner:0}, {o1:2.5, o2:1.7, winner:0}, {o1:1.9, o2:1.9, winner:1}]);
  assert.deepEqual([sums.paired, sums.pickems, sums.bettable], [3, 1, 2]);
  assert.deepEqual([sums.favourite.profit, sums.underdog.profit, sums.favourite.roi, sums.underdog.roi], [-0.5, 0.5, -25, 25]);
  assert.equal(favouriteUnderdog([]).favourite.roi, null);
});

test('a tournament pools only finished editions with 80% of matches priced', () => {
  const [family] = tournamentReturns(sample(), 'pinnacle', '2025-12-31');
  assert.equal(family.name, 'Miami Open - Miami');
  assert.deepEqual(family.editions.map(e => [e.year, e.status, e.priced, e.completed]), [[2024, 'included', 2, 2], [2025, 'excluded', 0, 2]]);
  assert.deepEqual(family.windows[3].years, [2024]);
  assert.equal(family.windows[3].pool.paired, 2);
  assert.equal(family.editions[1].reason, 'Fewer than 80% of matches priced');
});

test('an edition still being played is shown apart and never pooled', () => {
  const index = sample();
  index.editions[0] = edition('1', 2024, {finalPlayed:false, last:'2024-03-24'});
  const [family] = tournamentReturns(index, 'pinnacle', '2024-03-25');
  assert.equal(family.editions[0].status, 'running');
  assert.deepEqual(family.windows[3].years, []);
});

test('an edition whose final was a walkover counts as finished two weeks later', () => {
  const index = sample();
  index.editions[0] = edition('1', 2024, {finalPlayed:false});
  assert.equal(tournamentReturns(index, 'pinnacle', '2025-12-31')[0].editions[0].status, 'included');
});

test('two editions of one tournament in a year are shown but not pooled', () => {
  const index = sample();
  index.editions[1] = edition('2', 2024);
  index.matches[2] = ['w-c', '2024-09-22', 0, 1, 1, 1, 12, 0, 1.9, 1.95, null, null, null, null, 0];
  const [family] = tournamentReturns(index, 'pinnacle', '2025-12-31');
  assert.ok(family.editions.every(e => e.status === 'excluded' && e.reason === 'Two editions in one year'));
});

test('price bands count each player once, at her own price', () => {
  const data = decodeWta(sample(), 'pinnacle');
  const table = bandTable(data.matches);
  const row = id => table.find(band => band.id === id);
  assert.equal(table.reduce((n, band) => n + band.bets, 0), 4);
  assert.deepEqual([row('1.20-1.50').bets, row('1.50-1.80').bets, row('2.50-3.00').bets], [0, 1, 1]);
  assert.equal(row('1.50-1.80').wins, 1);
  assert.equal(row('2.00-2.20').wins, 1);
  assert.ok(Math.abs(row('2.00-2.20').profit - 1.05) < 1e-9);
});

test('favourite and underdog totals and the splits use the same matches', () => {
  const data = decodeWta(sample(), 'pinnacle');
  const sides = sideTable(data.matches);
  assert.deepEqual(sides.map(s => [s.id, s.bets, s.wins]), [['favourite', 2, 1], ['underdog', 2, 1]]);
  const splits = splitTables(data.matches, data.metadata.years);
  assert.deepEqual(Object.keys(splits), ['season', 'surface', 'level', 'round']);
  assert.deepEqual(splits.season.map(group => [group.label, group.sides[0].bets]), [['2024', 2]]);
});

test('player pages use the women’s words and levels', () => {
  const data = {...decodeWta(sample(), 'pinnacle'), years:[2024, 2025], checkedAt:'2025-12-31', minimum:1, tiers:WTA_TIERS, words:{tour:'WTA', her:'her', she:'She', hers:'her'}};
  const [entry] = playerDirectory(data);
  assert.equal(entry.slug, 'aryna-sabalenka');
  const page = playerPage(data, entry.id);
  assert.equal(page.roles[3].label, 'Betting against her');
  assert.deepEqual(page.levels.map(l => l.label), ['WTA 1000']);
});

test('page copy for a short record makes no claim about variance', () => {
  const data = {...decodeWta(sample(), 'pinnacle'), years:[2024, 2025], checkedAt:'2025-12-31', minimum:1, tiers:WTA_TIERS, words:{tour:'WTA', her:'her', she:'She', hers:'her'}};
  const copy = pageCopy(playerPage(data, 'wta-10'), data.words);
  assert.ok(copy.answer.includes('WTA main-draw') && copy.answer.includes('She won 1 and lost 1'));
  assert.ok(!/\bhis\b|\bhim\b|\bHe\b|ATP/.test(JSON.stringify(copy)));
});

// The published files themselves.

test('published: every player id is a women’s id and none is shared with the men’s files', () => {
  const mens = read('src/data/return-atlas-release.json'), lower = read('src/data/challenger-atlas-release.json');
  const men = new Set([...read('public', mens.indexUrl).players, ...read('public', lower.indexUrl).players].map(p => p.id));
  for (const index of Object.values(published)) for (const player of index.players) {
    assert.match(player.id, /^wta-\d+$/);
    assert.ok(!men.has(player.id));
  }
});

test('published: main tour and WTA 125 share no match and hold no team event or ITF event', () => {
  const ids = Object.values(published).flatMap(index => index.matches.map(m => m[0]));
  assert.equal(new Set(ids).size, ids.length);
  for (const index of Object.values(published)) for (const e of index.editions) {
    assert.doesNotMatch(e.event, /united cup|billie jean king|olympic|^W\d+\b|ITF/i);
    assert.equal(e.level === '125', index.tour === 'WTA 125');
  }
});

test('published: counts add up for every season and book', () => {
  for (const index of Object.values(published)) {
    assert.equal(index.matches.length, index.metadata.matches);
    for (const [year, cover] of Object.entries(index.metadata.coverage)) {
      const rows = index.matches.filter(m => m[1].startsWith(year));
      assert.equal(rows.filter(m => m[8] !== null).length, cover.pinnacle);
      assert.equal(rows.filter(m => m[12] !== null).length, cover.bet365);
      assert.equal(cover.pinnacleClose + cover.pinnacleArchive, cover.pinnacle);
      assert.ok(cover.pinnacle <= cover.completed && cover.bet365 <= cover.completed);
    }
    assert.equal(index.editions.reduce((n, e) => n + e.completed, 0), Object.values(index.metadata.coverage).reduce((n, c) => n + c.completed, 0));
  }
});

test('published: every price is a real pair and every book says its kind and dates', () => {
  for (const index of Object.values(published)) {
    for (const m of index.matches) for (const [a, b] of [[m[8], m[9]], [m[10], m[11]], [m[12], m[13]]]) {
      assert.equal(a === null, b === null);
      if (a !== null) assert.ok(a > 1 && b > 1 && a < 1001 && b < 1001);
    }
    for (const book of Object.values(index.metadata.books)) for (const key of ['label', 'kind', 'source', 'first', 'last']) assert.ok(book[key], key);
  }
  assert.equal(published['125'].metadata.books.bet365, undefined);
});

test('published: no model output and no name that must stay private', () => {
  const files = [...Object.values(release.tours).map(t => path.join('public', t.indexUrl)), 'src/data/wta-atlas-release.json', 'config/wta-tournament-families.json',
    'scripts/build_wta_returns.py', 'src/components/return-atlas/wta-data.mjs', 'src/lib/wta-tournaments.mjs', 'src/lib/wta-odds.mjs', 'src/lib/wta-archive.mjs'];
  // Private names are held as sha256 of the lower-case word, so this file does not spell them.
  const banned = new Set(['800684ad40e63f2f8bcffb35fc8984d1aa5d9a80d2d13677063628b371fe664a']);
  for (const file of files) {
    const text = fs.readFileSync(path.join(root, file), 'utf8');
    assert.doesNotMatch(text, /\belo\b|forecast|\bW1\b|\bT1\b/i, file);
    for (const word of new Set(text.toLowerCase().match(/[a-z]+/g))) assert.ok(!banned.has(createHash('sha256').update(word).digest('hex')), file);
  }
});
