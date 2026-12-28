// The Morocco page bot (22 Dec 2026): one program opens that page every ten minutes through rented proxies, always
// straight in with no referrer. It must not count as visitors, and real readers of the page must.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { isMoroccoBot } from '../../src/lib/visit-filter.mjs';

const site = 'https://ilmargine.bet', page = `${site}/penalty-takers/world-cup-2026/morocco`;

test('a visit that lands straight on the page with no referrer is not counted', () => {
  assert.equal(isMoroccoBot({ url: page, landing: page, referrer: '' }), true);
  assert.equal(isMoroccoBot({ url: `${page}/?x=1`, landing: `${page}/?x=1`, referrer: '' }), true);
});
test('people from Google, from another site or from our own pages are counted', () => {
  assert.equal(isMoroccoBot({ url: page, landing: page, referrer: 'https://www.google.com/' }), false);
  assert.equal(isMoroccoBot({ url: page, landing: page, referrer: `${site}/penalty-takers` }), false);
  assert.equal(isMoroccoBot({ url: page, landing: `${site}/`, referrer: '' }), false);
});
test('every other page is counted, however people arrive', () => {
  for (const path of ['/', '/penalty-takers', '/penalty-takers/world-cup-2026', '/penalty-takers/world-cup-2026/moroccos', '/penalty-takers/world-cup-2026/spain'])
    assert.equal(isMoroccoBot({ url: site + path, landing: site + path, referrer: '' }), false, path);
});
test('odd or missing values never drop a visit', () => {
  for (const visit of [{ url: 'not a url', landing: page, referrer: '' }, { url: page, landing: undefined, referrer: '' }, { url: page, landing: page, referrer: undefined }])
    assert.equal(isMoroccoBot(visit), false);
});
test('the site sends its visits through the filter', () => {
  const read = p => fs.readFileSync(new URL(`../../${p}`, import.meta.url), 'utf8');
  assert.match(read('src/components/AnalyticsClient.tsx'), /isMoroccoBot/);
  assert.match(read('src/app/layout.tsx'), /<AnalyticsClient \/>/);
  assert.doesNotMatch(read('src/app/layout.tsx'), /<Analytics \/>/);
});
