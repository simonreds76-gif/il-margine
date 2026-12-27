// The calculators, guides, FAQ and tools pages: every link works, old addresses still lead somewhere, the wording stays plain.
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import ts from 'typescript';

const root = new URL('../../', import.meta.url), read = file => readFileSync(new URL(file, root), 'utf8');
async function load(file, swap = []) {
  let source = read(file);
  for (const [from, to] of swap) source = source.replace(from, to);
  const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 } });
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`);
}
const { CALCULATORS } = await load('src/lib/calculators.ts');
const { parseFaqMd, questionSlug } = await load('src/lib/parse-faq.ts');
const { RESOURCE_GUIDES } = await load('src/lib/resource-guides.ts');
const { ODDS_VALUE_GUIDE } = await load('src/lib/odds-value-guide.ts');
const { SPORT_TOOLS } = await import('../../src/lib/sport-tools.mjs');
const math = await load('src/lib/calculator/math.ts');
const sections = parseFaqMd(read('docs/faq-content.md')), items = sections.flatMap(section => section.items);
const pageFor = href => { const path = href.split(/[?#]/)[0]; return path === '/' || ['page.tsx', 'route.ts'].some(file => existsSync(new URL(`src/app${path}/${file}`, root))) || /^\/return-atlas\/players\/[a-z-]+$/.test(path); };

test('every calculator has its own page, title and place in the sitemap', () => {
  assert.deepEqual(CALCULATORS.map(tool => tool.key), ['football', 'handicap', 'devig', 'kelly', 'closing', 'returns']);
  for (const tool of CALCULATORS) {
    const page = read(`src/app${tool.href}/page.tsx`), title = /const title = "([^"]+)"/.exec(page)[1], description = /const description = "([^"]+)"/.exec(page)[1];
    assert.ok(title.length <= 70, `${title} ${title.length}`); assert.ok(description.length >= 110 && description.length <= 175, `${tool.key} ${description.length}`);
    assert.match(page, new RegExp(`active="${tool.key}"`));
  }
  assert.match(read('src/app/sitemap.ts'), /CALCULATORS\.map/);
});

test('the football calculator and the fair odds guide keep the titles that already bring visits', () => {
  assert.match(read('src/app/calculator/football/page.tsx'), /"Double Chance & Draw No Bet Fair Odds Calculator \| Il Margine"/);
  assert.equal(RESOURCE_GUIDES['fair-odds-lab-explained'].title, 'Fair odds and value: what does the price tell you?');
});

test('the old calculator tabs lead to the new pages', () => {
  const config = read('next.config.ts');
  for (const [tab, page] of Object.entries({ kelly: 'kelly', clv: 'closing-line', margin: 'no-vig', returns: 'returns' })) {
    assert.match(config, new RegExp(`${tab}: "${page}"`)); assert.ok(existsSync(new URL(`src/app/calculator/${page}/page.tsx`, root)));
  }
  for (const file of readdirSync(new URL('src/', root), { recursive: true }).filter(name => /\.(tsx?|mjs)$/.test(name))) assert.doesNotMatch(read(`src/${file}`), /calculator\?tool=/, file);
});

test('the example answers on the calculator cards are the real ones', () => {
  const chances = math.devig([1.95, 3.5, 4.2], 'proportional').probabilities, answer = key => CALCULATORS.find(tool => tool.key === key).example[2];
  assert.equal(((chances[0] + chances[2]) / chances[0]).toFixed(2), answer('football'));
  assert.equal(`£${(5 * 1.95 + 5).toFixed(2)}`, answer('handicap'));
  assert.equal(math.devig([1.9, 1.9], 'shin').fairOdds[0].toFixed(2), answer('devig'));
  assert.equal(`£${(1000 * math.kellyFraction(2.1, 0.5) / 4).toFixed(2)}`, answer('kelly'));
  assert.equal(`+${math.closingLineValue(2.1, 1.95, 1.95, 'shin').expectedValuePct.toFixed(1)}%`, answer('closing'));
});

test('every link in the FAQ, the guides and the tools list has a page', () => {
  const guides = [...Object.values(RESOURCE_GUIDES), ODDS_VALUE_GUIDE];
  const links = [...items.flatMap(item => [...item.a.matchAll(/\]\((\/[^)]*)\)/g)].map(match => match[1])), ...guides.flatMap(guide => guide.sections.flatMap(section => section.links ?? [])).map(([, href]) => href).filter(href => href.startsWith('/')),
    ...[...read('src/lib/betting-tools.ts').matchAll(/href: "([^"]+)"/g)].map(match => match[1]), ...SPORT_TOOLS.map(tool => tool.href)];
  assert.ok(links.length > 30);
  for (const href of links) assert.ok(pageFor(href), href);
});

test('old FAQ links still land on an answer', () => {
  const anchors = JSON.parse(read('src/data/faq-legacy-anchors.json')), ids = new Set(sections.flatMap(section => [section.id, ...section.items.map(item => questionSlug(item.q))]));
  for (const [section, old] of Object.entries(anchors)) { assert.ok(ids.has(section), section); for (const id of old) assert.ok(!ids.has(id), id); }
  const all = Object.values(anchors).flat();
  assert.equal(new Set(all).size, all.length);
  for (const id of ['getting-started', 'what-is-expected-value-ev', 'tennis-matchup-lab', 'what-do-wins-vs-expected-and-the-luck-range-mean']) assert.ok(all.includes(id), id);
  assert.ok(ids.has('return-atlas'));
});

test('answers are short, start with the answer and use plain punctuation', () => {
  assert.ok(items.length >= 40); assert.equal(new Set(items.map(item => item.q)).size, items.length);
  for (const { q, a } of items) { assert.ok(a.split(/\s+/).length <= 95, `${q} ${a.split(/\s+/).length}`); assert.match(q, /\?$/); }
  for (const text of [read('docs/faq-content.md'), JSON.stringify(RESOURCE_GUIDES), JSON.stringify(ODDS_VALUE_GUIDE), ...CALCULATORS.map(tool => read(`src/app${tool.href}/page.tsx`)), read('src/app/contact/page.tsx'), read('src/app/the-edge/page.tsx'), read('src/lib/betting-tools.ts'), JSON.stringify(SPORT_TOOLS)])
    assert.doesNotMatch(text, /—|luck range|within luck/i);
});

test('the contact page never talks about accounts or balances: readers have none here', () => {
  assert.doesNotMatch(read('src/app/contact/page.tsx'), /account number|balance|hold about you|send ID/i);
});
