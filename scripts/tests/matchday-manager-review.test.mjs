import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';
import board from '../../src/data/atlas-fixtures.json' with { type: 'json' };
import reviews from '../../src/data/matchday-manager-review.json' with { type: 'json' };
import { applyReviewedFixtureCoaches, managerRowsForMode } from '../../src/components/football-atlas/fixtures/reviewed-coaches.ts';

const summary = { count: 4, meetings: 5, results: [2, 1, 2], outcomes: [], firstDate: null, lastDate: null };
const manager = (id, name) => ({ id, name, portrait: null, status: 'verified', checkedAt: '2026-12-10' });
const fixture = {
  id: 'fixture', kickoff: '2026-12-13T15:00:00Z', clubs: summary, managers: summary, shared: 2, alignment: [0],
  home: { providerId: 'home', name: 'Home', crest: null, manager: manager('mgr-a', 'Edin Terzic') },
  away: { providerId: 'away', name: 'Away', crest: null, manager: manager('mgr-b', 'Archived Manager') },
};
const review = {
  checkedAt: '2026-12-12T12:00:00Z',
  clubs: {
    home: { name: 'Edin Terzić', id: 'mgr-a', source: 'https://example.org/home', secondarySource: 'https://league.example/home', appointedOn: '2026-12-11' },
    away: { name: 'Archived Manager', id: 'mgr-b', source: 'https://example.org/away', secondarySource: 'https://league.example/away', appointedOn: '2026-12-11' },
  },
};
const render = (item, data = review) => applyReviewedFixtureCoaches(
  { fixtures: [item], checkedAt: '2026-12-10T00:00:00Z' }, data
).fixtures[0];

test('verified spelling alias preserves the exact archived pair and club data', () => {
  const reviewed = render(fixture);
  assert.equal(reviewed.home.manager.name, 'Edin Terzić');
  assert.equal(reviewed.home.managerReview, 'alias');
  assert.equal(reviewed.managerHistory, 'matched');
  assert.equal(reviewed.managers, fixture.managers);
  assert.equal(reviewed.clubs, fixture.clubs);
});

test('a filled but stale name cannot inherit the archived record', () => {
  const data = { ...review, clubs: { ...review.clubs, away: { ...review.clubs.away, name: 'New Manager', id: 'mgr-c' } } };
  const reviewed = render(fixture, data);
  assert.equal(reviewed.away.manager.name, 'New Manager');
  assert.equal(reviewed.away.managerReview, 'archive-mismatch');
  assert.equal(reviewed.managerHistory, 'archive-mismatch');
  assert.equal(reviewed.managers.count, 0);
  assert.equal(reviewed.shared, 0);
  assert.deepEqual(reviewed.alignment, []);
  assert.equal(reviewed.clubs, fixture.clubs);
});

test('a missing source name can be filled officially while its history stays pending', () => {
  const reviewed = render({ ...fixture, away: { ...fixture.away, manager: null } });
  assert.equal(reviewed.away.manager.name, 'Archived Manager');
  assert.equal(reviewed.away.managerReview, 'missing-source-data');
  assert.equal(reviewed.managerHistory, 'archive-mismatch');
});

test('uncorroborated names and a same-manager pair cannot expose history', () => {
  const missing = render(fixture, { ...review, clubs: { home: review.clubs.home } });
  assert.equal(missing.away.manager, null);
  assert.equal(missing.away.managerReview, 'source-unconfirmed');
  assert.equal(missing.managerHistory, 'source-unconfirmed');
  const shared = { ...fixture, away: { ...fixture.away, manager: fixture.home.manager } };
  assert.equal(render(shared, { ...review, clubs: { ...review.clubs, away: review.clubs.home } }).managerHistory, 'archive-mismatch');
});

test('only trusted archived odds appear in the manager returns ledger', () => {
  const priced = { odds: [2, 3, 4], basis: 'closing' };
  const unpriced = { odds: null, basis: null };
  const invalid = { odds: [2, 3, 1], basis: 'closing' };
  const unverified = { odds: [2, 3, 4], basis: 'live' };
  const rows = [unpriced, priced, invalid, unverified];
  assert.deepEqual(managerRowsForMode(rows, 'returns'), [priced]);
  assert.equal(managerRowsForMode(rows, 'results'), rows);
});

test('the official review covers both sides of every upcoming golden card and never rewrites club ROI', () => {
  const result = applyReviewedFixtureCoaches(board);
  for (const [index, card] of result.fixtures.entries()) {
    const original = board.fixtures[index];
    assert.equal(card.clubs, original.clubs);
    assert.equal(card.additionalClubMeetings, original.additionalClubMeetings);
    if (card.kickoff >= '2026-12-12') {
      assert.ok(Object.hasOwn(reviews.clubs, card.home.providerId), card.home.name);
      assert.ok(Object.hasOwn(reviews.clubs, card.away.providerId), card.away.name);
    }
    if (card.managerHistory === 'matched') {
      assert.deepEqual([card.home.manager.id, card.away.manager.id], [original.home.manager.id, original.away.manager.id]);
    }
  }
});

test('the approved fixture ledgers agree with the archive IDs, orientation and priced sample', () => {
  const evidence = JSON.parse(readFileSync(new URL('../..' + '/public' + board.evidenceUrl, import.meta.url)));
  const archive = JSON.parse(readFileSync(new URL('../../public/manager-atlas/index-' + board.managerVersion + '.json', import.meta.url)));
  const matches = new Map(archive.rows.map(row => [row[0], Object.fromEntries(archive.columns.map((column, i) => [column, row[i]]))]));
  const audited = applyReviewedFixtureCoaches(board).fixtures.filter(card => card.managerHistory === 'matched');
  assert.ok(audited.length > 0);
  for (const card of audited) {
    const rows = evidence.fixtures[card.id].managers;
    assert.equal(card.managers.meetings, rows.length, card.id);
    const priced = managerRowsForMode(rows, 'returns');
    assert.equal(card.managers.count, priced.length, card.id);
    for (const row of rows) {
      const past = matches.get(row.id);
      assert.ok(past, row.id);
      assert.deepEqual(
        row.firstWasHome ? [past.homeManager, past.awayManager] : [past.awayManager, past.homeManager],
        [card.home.manager.id, card.away.manager.id], row.id,
      );
      if (priced.includes(row)) {
        assert.equal(past.basis, row.basis, row.id);
        assert.deepEqual(row.odds, row.firstWasHome ? past.odds : [...past.odds].reverse(), row.id);
      }
    }
  }
});

test('Palace shows the two-source appointment and approved Thomas Frank portrait on its cards', () => {
  const result = applyReviewedFixtureCoaches(board);
  const sides = result.fixtures.flatMap(card => [card.home, card.away]);
  const palace = sides.filter(club => club.name === 'Crystal Palace');
  assert.ok(palace.length > 0);
  for (const club of palace) {
    const appointment = reviews.clubs[club.providerId];
    assert.equal(appointment.appointedOn, '2026-11-16');
    assert.equal(new URL(appointment.source).hostname, 'www.cpfc.co.uk');
    assert.equal(new URL(appointment.secondarySource).hostname, 'www.premierleague.com');
    assert.equal(club.manager.name, 'Thomas Frank');
    assert.equal(club.manager.portrait, '/manager-atlas/portraits/mgr-0619.webp');
  }
});

test('Hull and Newcastle matchday portraits have approved attribution and local image bytes', () => {
  const manifest = JSON.parse(readFileSync(new URL('../../public/manager-atlas/portraits.json', import.meta.url)));
  const sides = applyReviewedFixtureCoaches(board).fixtures.flatMap(card => [card.home, card.away]);
  for (const id of ['mgr-0677', 'mgr-0678']) {
    const entry = manifest[id];
    assert.ok(entry, id);
    assert.equal(new URL(entry.source).hostname, 'commons.wikimedia.org');
    assert.ok(entry.license, id);
    assert.ok(readFileSync(new URL('../../public' + entry.file, import.meta.url)).length > 0, id);
    const displayed = sides.filter(club => club.manager?.id === id);
    assert.ok(displayed.length > 0, id);
    assert.ok(displayed.every(club => club.manager.portrait === entry.file), id);
  }
});

test('an appointment requires two distinct hosts and an effective date at kickoff', () => {
  for (const fields of [
    { secondarySource: undefined },
    { secondarySource: 'https://www.example.org/also-club' },
    { effectiveOn: '2026-12-14' },
  ]) {
    const data = { ...review, clubs: { ...review.clubs, home: { ...review.clubs.home, ...fields } } };
    assert.equal(render(fixture, data).home.manager, null);
  }
});

test('all current appointments carry dated club and independent evidence, including the saved Palace cards', () => {
  assert.equal(Object.keys(reviews.clubs).length, 96);
  for (const row of Object.values(reviews.clubs)) {
    assert.match(row.appointedOn, /^\d{4}-\d{2}-\d{2}$/);
    assert.notEqual(new URL(row.source).hostname, new URL(row.secondarySource).hostname);
    assert.ok(row.rosterClub && row.rosterName, row.club);
  }
  const palace = board.fixtures.flatMap(f => [f.home, f.away]).filter(c => c.name === 'Crystal Palace');
  assert.ok(palace.length > 0);
  assert.ok(palace.every(c => c.manager.name === 'Thomas Frank'));
});

test('13 December unblocks all four verified coaches and computes the three exact archive matchups', () => {
  const release = JSON.parse(readFileSync(new URL('../../src/data/manager-atlas-release.json', import.meta.url)));
  const archive = JSON.parse(readFileSync(new URL('../../public' + release.indexUrl, import.meta.url)));
  const evidence = JSON.parse(readFileSync(new URL('../../public' + board.evidenceUrl, import.meta.url))).fixtures;
  const expected = [
    ['Crystal Palace', 'Manchester United', 'Thomas Frank', 'Mauricio Pochettino', 2],
    ['Rennes', 'Monaco', 'Sébastien Tambouret', 'Filipe Luís', 0],
    ['Lyon', 'Marseille', 'Carlos Vicens', 'Bruno Génésio', 0],
  ];
  const cards = applyReviewedFixtureCoaches(board).fixtures.filter(f => f.kickoff.slice(0, 10) === '2026-12-13');
  assert.deepEqual(cards.flatMap(f => [f.home, f.away]).filter(c =>
    c.managerReview === 'archive-mismatch' || c.manager?.status === 'unmatched').map(c => c.name), []);
  for (const [home, away, hn, an, count] of expected) {
    const card = cards.find(f => f.home.name === home && f.away.name === away);
    assert.ok(card, home + ' v ' + away);
    assert.deepEqual([card.home.manager.name, card.away.manager.name], [hn, an]);
    assert.ok([card.home, card.away].every(c => archive.managers.some(m => m.id === c.manager.id)));
    assert.equal(card.managerHistory, 'matched');
    assert.equal(card.managers.meetings, count);
    assert.equal(evidence[card.id].managers.length, count);
  }
  const palace = cards.find(f => f.home.name === 'Crystal Palace');
  assert.deepEqual(palace.managers.results, [1, 1, 0]);
  assert.equal(palace.managers.count, 2);
  assert.deepEqual(evidence[palace.id].managers.map(r => r.date), ['2024-03-02', '2023-10-28']);
});

test('Rennes keeps Tambouret before 14 December and uses Regragui thereafter', () => {
  const oldFixture = board.fixtures.find(card => card.home.name === 'Rennes' && card.kickoff.startsWith('2026-12-13'));
  assert.ok(oldFixture);
  assert.equal(render(oldFixture, reviews).home.manager.name, 'Sébastien Tambouret');
  const current = render({ ...oldFixture, kickoff: '2026-12-14T19:00:00Z' }, reviews);
  assert.equal(current.home.manager.name, 'Walid Regragui');
  assert.equal(current.home.manager.id, null);
  assert.equal(current.managerHistory, 'archive-mismatch');
  assert.equal(current.clubs, oldFixture.clubs);
});

test('the Ipswich and Rennes coaches show their own credited photo on every coming match', () => {
  const manifest = JSON.parse(readFileSync(new URL('../../public/manager-atlas/portraits.json', import.meta.url)));
  for (const [providerId, name, key] of [['c-b7391d07d03577618695a71f', 'Sone Aluko (interim)', 'coach-sone-aluko'], ['c-d2f3d8e9f5f61b8e5927ef43', 'Walid Regragui', 'coach-walid-regragui']]) {
    const entry = manifest[key], appointment = reviews.clubs[providerId];
    // Once somebody else is in charge this check no longer applies.
    if (appointment.name !== name) continue;
    assert.equal(appointment.portraitId, key);
    assert.match(entry.source, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:/); assert.match(entry.license, /^CC BY-SA/); assert.ok(entry.credit);
    const bytes = readFileSync(new URL(`../../public${entry.file}`, import.meta.url));
    assert.equal(bytes.subarray(8, 12).toString(), 'WEBP');
    const board = { fixtures: [{ kickoff: '2026-12-30T20:15:00+00:00', home: { name: 'x', providerId, manager: null }, away: { name: 'y', providerId, manager: null } }] };
    assert.equal(applyReviewedFixtureCoaches(board).fixtures[0].home.manager.portrait, entry.file);
  }
});
