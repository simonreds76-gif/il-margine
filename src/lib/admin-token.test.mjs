import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import test from 'node:test';
import { ADMIN_LOGIN_DAYS, makeAdminToken, validAdminToken } from './admin-token.ts';

const now = Date.UTC(2026, 11, 26, 18), day = 24 * 60 * 60 * 1000;

test('a login lasts 30 days and the server itself ends it', () => {
  const token = makeAdminToken('pw', now);
  assert.equal(ADMIN_LOGIN_DAYS, 30);
  assert.equal(validAdminToken('pw', token, now), true);
  assert.equal(validAdminToken('pw', token, now + 30 * day - 1000), true);
  assert.equal(validAdminToken('pw', token, now + 30 * day), false);
});
test('the end date cannot be moved, and a new password ends every login', () => {
  const token = makeAdminToken('pw', now), [end, sign] = token.split('.');
  assert.equal(validAdminToken('pw', `${Number(end) + day}.${sign}`, now), false);
  assert.equal(validAdminToken('new', token, now), false);
});
test('the old endless token, junk and a missing password are refused', () => {
  const old = createHmac('sha256', 'pw').update('admin_session').digest('base64url');
  for (const bad of [old, undefined, '', '.', 'x.y', `${now + day}.`, `${now + day}`, `${makeAdminToken('pw', now)}.x`])
    assert.equal(validAdminToken('pw', bad, now), false);
  assert.equal(validAdminToken('', makeAdminToken('pw', now), now), false);
  assert.equal(validAdminToken(undefined, makeAdminToken('pw', now), now), false);
  const far = now + 400 * day;
  const signed = `${far}.${createHmac('sha256', 'pw').update(`admin_session:${far}`).digest('base64url')}`;
  assert.equal(validAdminToken('pw', signed, now), false);
});
