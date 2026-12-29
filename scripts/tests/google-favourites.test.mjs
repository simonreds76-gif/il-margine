// "Add us to your Google favourites": Google's own link for readers who want to see a site more often.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const footer = fs.readFileSync(new URL('../../src/components/Footer.tsx', import.meta.url), 'utf8');

test('the footer links to our entry in Google favourites, by domain', () => {
  assert.match(footer, /href="https:\/\/www\.google\.com\/preferences\/favorites\?q=ilmargine\.bet"/);
  assert.match(footer, /Add us to your Google favourites/);
});
test("a plain link: none of Google's button script on our pages", () => {
  assert.doesNotMatch(footer, /publisher\.js|favorites-btn|preferred-source/);
});
