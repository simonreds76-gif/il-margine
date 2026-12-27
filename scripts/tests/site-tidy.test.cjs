const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const read = file => fs.readFileSync(file, 'utf8');
const words = file => read(file).replace(/\{\/\*[\s\S]*?\*\/\}|\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, '');

const home = ['src/app/HomepageClient.tsx', 'src/components/TodaysEdge.tsx', 'src/components/HomePerformanceRecord.tsx', 'src/components/MonthlyResultCards.tsx', 'src/components/HomeFixtures.tsx'];
const shared = ['src/components/Footer.tsx', 'src/components/GlobalNav.tsx', 'src/components/ComplianceBar.tsx', 'src/components/InfoPage.tsx'];
const styles = ['src/app/home-refine.css', 'src/components/home-fixtures.css', 'src/components/home-performance-record.css', 'src/components/monthly-performance.css', 'src/components/TodaysEdge.module.css', 'src/components/Footer.module.css'];

test('the homepage, menu and footer have no text arrows, capital labels or long dashes', () => {
  for (const file of [...home, ...shared]) assert.doesNotMatch(words(file), /[↗→↓—]|-&gt;|&#8594;|\buppercase\b|tracking-\[|font-mono|hf-eyebrow/, file);
  for (const file of styles) assert.doesNotMatch(read(file), /uppercase/, file);
});

test('no text on the homepage or in the footer is under 13px', () => {
  for (const file of styles) for (const [, size] of read(file).matchAll(/font-size:\s*([\d.]+)px/g)) assert.ok(Number(size) >= 13, `${file} ${size}px`);
  for (const file of [...home, ...shared]) assert.doesNotMatch(read(file), /text-xs|text-\[(9|10|11|12)px\]/, file);
});

test('the homepage shows the record as one record, with no notes on how it was put together', () => {
  for (const file of home) assert.doesNotMatch(read(file), /aggregate|summary, not|Earlier results|earlier summary|one-unit-per-bet|estimate/i, file);
  assert.match(read('src/components/MonthlyResultCards.tsx'), /Oct 2024 to Jan 2026/);
});

test('settled tips on the homepage use the same row as the tips pages', () => {
  assert.match(read('src/app/HomepageClient.tsx'), /<TipRow /);
  assert.doesNotMatch(read('src/app/HomepageClient.tsx'), /PublicBetsTable|BetMobileMeta/);
});

test('each information page has an icon of its own', () => {
  const icons = ['disclaimer', 'privacy-policy', 'cookies-policy'].map(page => read(`src/app/${page}/page.tsx`).match(/<InfoPage[^>]* icon="([a-z-]+)"/)[1]);
  assert.equal(new Set(icons).size, 3);
  for (const icon of icons) assert.ok(read('src/components/ToolEmblem.tsx').includes(`name === "${icon}"`), icon);
  for (const page of ['players', 'wta/players', 'wta/tournaments', 'credits']) assert.match(read(`src/app/return-atlas/${page}/page.tsx`), /<PageHeading[^>]* icon="/, page);
});

const atlasStyles = ['atlas-record', 'atlas-redesign', 'profit-chart', 'return-atlas-consistency', 'return-atlas', 'tour-controls'].map(name => `src/app/return-atlas/${name}.css`);
const labStyles = ['lab-board.css', 'FixtureResearchView.css', 'recorded-player-markets.css'].map(name => `src/components/fair-odds-lab/${name}`);
const toolText = ['src/app/return-atlas/page.tsx', 'src/app/return-atlas/wta/page.tsx', 'src/components/return-atlas/ReturnAtlasClient.tsx', 'src/components/return-atlas/PlayerPageLinks.tsx',
  'src/components/fair-odds-lab/DailyPitchBoard.tsx', 'src/components/fair-odds-lab/FixtureResearchView.tsx', 'src/components/fair-odds-lab/PenaltyPanel.tsx', 'src/components/fair-odds-lab/ClubFixturePitch.tsx', 'src/app/not-found.tsx'];

test('Return Atlas and Fair Odds Lab have no capital labels and no text under 13px', () => {
  for (const file of [...atlasStyles, ...labStyles, 'src/components/fair-odds-lab/tactical-pitch.module.css']) assert.doesNotMatch(read(file), /uppercase/, file);
  // The small badges (P, P2) and the names on the phone pitch are the only exceptions, and live elsewhere or are named here.
  for (const file of [...atlasStyles, ...labStyles]) for (const [, selector, body] of read(file).matchAll(/([^{}]*)\{([^{}]*)\}/g)) {
    if (/\.lb-p\b/.test(selector)) continue;
    for (const [, size] of body.matchAll(/font-size:\s*([\d.]+)px/g)) assert.ok(Number(size) >= 13, `${file} ${selector.trim()} ${size}px`);
  }
});

test('Return Atlas and Fair Odds Lab use no arrows in their text', () => {
  for (const file of toolText) assert.doesNotMatch(words(file), /[↗→↓]/, file);
  const ui = read('src/components/return-atlas/atlas-ui.mjs');
  assert.doesNotMatch(ui, /View record ↗|Open a record ↗|SELECTED PLAYERS|PLAYER RECORD|01 \/ CHANGE/);
});

test('the Lab says "not compared" in one way and never points readers to internal files', () => {
  const board = read('src/components/fair-odds-lab/DailyPitchBoard.tsx');
  assert.match(board, /Not compared/);
  assert.doesNotMatch(board, />Held<|signal file|promotion cover|Comparison held/);
});

test('every link inside a menu has a mark, and the desktop bar stays words only', () => {
  const nav = read('src/components/GlobalNav.tsx'), list = name => new RegExp(`const ${name}: MenuLink\\[\\] = \\[([\\s\\S]*?)\\n\\];`).exec(nav)[1].trim().split('\n');
  for (const name of ['TIP_LINKS', 'PRIMARY_LINKS', 'RESOURCE_LINKS']) for (const line of list(name)) { assert.match(line, /mark: "/, line); assert.match(line, /label: "[^"]+"/, line); }
  for (const [bar] of nav.matchAll(/PRIMARY_LINKS\.slice\([^)]*\)\.map[^\n]*/g)) assert.doesNotMatch(bar, /ToolEmblem/);
});
