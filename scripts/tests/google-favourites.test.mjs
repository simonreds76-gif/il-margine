// "Add us to your Google favourites": Google's own link for readers who want to see a site more often.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const footer = fs.readFileSync(new URL('../../src/components/Footer.tsx', import.meta.url), 'utf8');

test('the footer links to our entry in Google favourites, by domain', () => {
  assert.match(footer, /href="https:\/\/www\.google\.com\/preferences\/favorites\?q=ilmargine\.bet"/);
});
test("the link is Google's own button picture, logo included, and says where it goes", () => {
  assert.match(footer, /src="\/images\/google-add-to-favorites\.png"/);
  assert.match(footer, /alt="Add Il Margine to your favorites on Google \(opens in a new tab\)"/);
  const picture = fs.readFileSync(new URL('../../public/images/google-add-to-favorites.png', import.meta.url));
  assert.equal(picture.readUInt32BE(16), 453);
  assert.equal(picture.readUInt32BE(20), 110);
  assert.ok(picture.length < 12000, 'small, because it is on every page');
});
test("a plain link: none of Google's button script on our pages", () => {
  assert.doesNotMatch(footer, /publisher\.js|favorites-btn|preferred-source/);
});
