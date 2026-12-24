import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
registerHooks({
  resolve: (name, context, next) => name === '@/data/club-colours.json' ? { url: new URL('../../src/data/club-colours.json', import.meta.url).href, shortCircuit: true, importAttributes: { type: 'json' } } : next(name, context),
  load: (url, context, next) => url.endsWith('club-colours.json') ? { format: 'json', source: readFileSync(new URL(url), 'utf8'), shortCircuit: true } : next(url, context),
});
const { matchColours } = await import('../../src/lib/club-colours.ts');
const { clubColours } = await import('../build-club-colours.mjs');

const read = path => readFileSync(new URL('../../' + path, import.meta.url), 'utf8');
const fixtures = JSON.parse(read('src/data/atlas-fixtures.json')).fixtures;
const light = hex => [1, 3, 5].reduce((sum, i, k) => sum + parseInt(hex.slice(i, i + 2), 16) * [.3, .59, .11][k], 0);
const apart = (a, b) => Math.hypot(...[1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16)));

test('every club on the board has colours, and the two sides never look the same', async () => {
  const book = await clubColours();
  for (const f of fixtures) {
    for (const club of [f.home, f.away]) assert.equal(book[club.name]?.length, 2, club.name);
    const [a, b] = matchColours(f.home.name, f.away.name, book);
    assert.ok(apart(a, b) > 110, `${f.home.name} ${a} v ${f.away.name} ${b}`);
    for (const c of [a, b]) { assert.match(c, /^#[0-9a-f]{6}$/); assert.ok(light(c) > 78, `${c} is too dark for the page`); }
  }
  assert.equal(matchColours('Nobody', 'No one', {}).length, 2);
  assert.match(read('package.json'), /build-club-colours\.mjs/);
});
test('penalty takers are listed in order, never described', () => {
  const tabs = read('src/components/football-atlas/fixtures/MatchTabs.tsx');
  assert.match(tabs, /'Listed first'/);
  assert.doesNotMatch(tabs, /first choice|regular taker|usual taker|undisputed/i);
});
test('a return from under three meetings is never painted as a profit or a loss', () => {
  assert.match(read('src/components/football-atlas/fixtures/MatchTabs.tsx'), /record\.count < 3 \? 'short'/);
});
test('Matchday pages end with one guide and a few links, not the old tools list', () => {
  for (const page of ['src/app/football-atlas/fixtures/page.tsx', 'src/app/tennis-matchday/page.tsx']) assert.doesNotMatch(read(page), /ResearchToolNav/);
  const page = read('src/app/football-atlas/fixtures/page.tsx');
  assert.equal((page.match(/<MatchdayGuide/g) ?? []).length, 1);
  assert.match(page, /'@type': 'FAQPage'/);
});
test('adding Championship meetings keeps the opened match open', () => {
  // The wider history is a new board version. A row keyed by version would be rebuilt closed.
  const row = read('src/components/football-atlas/fixtures/FixtureBoard.tsx').match(/<MatchRow key=\{([^}]*\}[^`]*`)/)[1];
  assert.doesNotMatch(row, /version/);
});
test('a copied link keeps the searched club or manager', () => {
  for (const file of ['src/components/football-atlas/FootballAtlasClient.tsx', 'src/app/manager-atlas/ManagerClient.tsx']) {
    assert.match(read(file), /withSearch\(\w+ViewToQuery\(view\), search\)/, file);
    assert.match(read(file), /setSearch\(searchFromQuery\(window\.location\.search\)\)/, file);
  }
});
