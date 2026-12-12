// A move seen on an earlier day must show its date, not just a time (12 Dec 2026).
import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {observedStamp} from '../../src/app/drop-shot-desk/desk.ts';

const now = Date.parse('2026-12-12T10:44:00Z');
test('same day shows the time only',()=>{
  assert.equal(observedStamp('2026-12-12T09:05:07Z', now, true), '09:05:07 UTC');
});
test('an earlier day shows the date too',()=>{
  assert.equal(observedStamp('2026-12-11T20:07:31Z', now, true), '11 Dec · 20:07:31 UTC');
});
test('unknown now shows the full stamp',()=>{
  assert.equal(observedStamp('2026-12-11T20:52:00Z', null), '11 Dec · 20:52 UTC');
});
test('the board row uses it',()=>{
  const board = fs.readFileSync(new URL('../../src/app/drop-shot-desk/Board.tsx', import.meta.url), 'utf8');
  assert.match(board, /observedStamp\(r\.after, at, true\)/);
  assert.match(board, /sent " \+ observedStamp\(m\.alertedAt, at, true\)/);
});
