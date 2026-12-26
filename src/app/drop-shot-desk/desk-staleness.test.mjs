import assert from 'node:assert/strict';
import test from 'node:test';
import { isOpen, isUpcomingListing, verifiedPreMatchReference } from './desk.ts';

const seen = '2026-12-10T16:52:00Z';
const start = '2026-12-10T18:00:00Z';
const expires = '2026-12-10T17:12:00Z';
const scan = { start, activeUntil: expires, referenceUntil: verifiedPreMatchReference(start, undefined, seen) };

test('fresh scan is actionable, but a missed scan keeps the verified row only as a reference', () => {
  assert.equal(isOpen(scan, Date.parse(expires) - 1), true);
  assert.equal(isUpcomingListing(scan, Date.parse(expires), false), false);
  assert.equal(isUpcomingListing(scan, Date.parse(expires), true), true);
  assert.equal(isOpen(scan, Date.parse(expires)), false);
  assert.equal(isUpcomingListing({start, referenceUntil:scan.referenceUntil}, Date.parse(expires), true), true);
});

test('stale listings disappear at scheduled start and never revive settled records', () => {
  assert.equal(isUpcomingListing(scan, Date.parse(start) - 1, true), true);
  assert.equal(isUpcomingListing(scan, Date.parse(start), true), false);
  assert.equal(isUpcomingListing({...scan, result:'Won'}, Date.parse(expires), true), false);
  assert.equal(isUpcomingListing({...scan, start:'invalid'}, Date.parse(expires), true), false);
});

test('invalid or already expired verification and absent confirmation never become stale listings', () => {
  assert.equal(verifiedPreMatchReference(start, seen, seen), undefined);
  assert.equal(verifiedPreMatchReference(start, undefined, start), undefined);
  assert.equal(verifiedPreMatchReference(start, 'unknown', seen), undefined);
  assert.equal(verifiedPreMatchReference('unknown', undefined, seen), undefined);
  assert.equal(isUpcomingListing({start}, Date.parse(expires), true), false);
});
