import assert from 'node:assert/strict';
import test from 'node:test';
import { nextScanCheck } from './scan-poll.ts';

const min = 60_000, scan = Date.parse('2026-12-13T21:07:15Z');

test('waits quietly until the next scan is due', () => {
  assert.equal(nextScanCheck(scan + 5 * min, scan), scan + 15 * min + 20_000);
});

test('checks every minute once a scan is due, until it arrives', () => {
  const due = scan + 15 * min + 20_000;
  assert.equal(nextScanCheck(due, scan), due + min);
  assert.equal(nextScanCheck(due + 4 * min, scan), due + 5 * min);
  assert.equal(nextScanCheck(due + 9 * min, scan), due + 10 * min);
});

test('a scan several minutes late is still picked up within a minute', () => {
  const late = scan + 22 * min;
  assert.ok(nextScanCheck(late, scan) - late <= min);
});

test('slows to every five minutes when scans have stopped', () => {
  const stopped = scan + 15 * min + 20_000 + 11 * min;
  assert.equal(nextScanCheck(stopped, scan), stopped + 5 * min);
});

test('with no scan yet, checks again in a minute', () => {
  assert.equal(nextScanCheck(scan, 0), scan + min);
});
