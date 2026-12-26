import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { HELD_BACK, confirmed, validMargins } from '../build-bookmaker-margins.mjs';

const row = (book, margin, matches = 9) => ({book, margin, best: 20, matches});
const file = (extra = {}) => ({schema: 1, checkedAt: '2026-12-26T18:00:00Z', first: '2026-12-26', last: '2026-12-27', groups: {all: {matches: 9, books: [row('A', 5), row('B', 6), row('C', 7)]}}, ...extra});

test('only a complete, sorted file with sane margins is copied into the site', () => {
  assert.equal(validMargins(file()), true);
  assert.equal(validMargins(null), false);
  assert.equal(validMargins(file({groups: {}})), false, 'too few matches: no table at all');
  assert.equal(validMargins(file({checkedAt: 'soon'})), false);
  for (const books of [[row('A', 6), row('B', 5), row('C', 7)], [row('A', 5), row('B', 6)], [row('A', -1), row('B', 6), row('C', 7)], [row('A', 5), row('B', 6), row('C', 40)], [row('A', 5), row('B', 6), row('C', 7, 10)]])
    assert.equal(validMargins(file({groups: {all: {matches: 9, books}}})), false, JSON.stringify(books));
});

test('the committed file is valid and holds no odds from before the 24 hour rule', () => {
  const held = JSON.parse(fs.readFileSync(new URL('../../src/data/bookmaker-margins.json', import.meta.url), 'utf8'));
  assert.equal(validMargins(held), true);
  assert.ok(held.checkedAt >= '2026-12-26', 'the 24 December file used early odds');
});

test('a bookmaker whose odds we could not confirm is left out of every table, and the page says so', () => {
  const books = [row('A', 5), row('B', 6), row('C', 7), row('BetVictor', 12.6)];
  const out = confirmed(file({groups: {all: {matches: 9, books}, 'premier-league': {matches: 9, books}}}));
  for (const group of Object.values(out.groups)) assert.deepEqual(group.books.map(b => b.book), ['A', 'B', 'C']);
  assert.equal(confirmed(null), null);
  const held = JSON.parse(fs.readFileSync(new URL('../../src/data/bookmaker-margins.json', import.meta.url), 'utf8'));
  const page = fs.readFileSync(new URL('../../src/app/bookmakers/page.tsx', import.meta.url), 'utf8');
  for (const name of HELD_BACK) { assert.doesNotMatch(JSON.stringify(held), new RegExp(name)); assert.match(page, new RegExp(name)); }
});

test('partner links stay apart from the order, and the page never promises a best bookmaker', () => {
  const page = fs.readFileSync(new URL('../../src/app/bookmakers/page.tsx', import.meta.url), 'utf8');
  assert.match(page, /rel="sponsored nofollow"/); assert.match(page, /They do not change the order/); assert.match(page, /18\+/);
  assert.doesNotMatch(page, /—|guarantee/);
});
