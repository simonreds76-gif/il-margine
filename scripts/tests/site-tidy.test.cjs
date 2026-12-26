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
