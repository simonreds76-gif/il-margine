const assert = require('node:assert/strict');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {test} = require('node:test');
const {captureDue, readFixture, slotFor, weekReport} = require('../statshub-opening-props.cjs');

const hour = 3_600_000;
const kickoff = Date.parse('2026-12-19T15:00:00Z');
const fixture = {id: '123', start: kickoff / 1000, tournamentId: 1};
const key = (market, price = 2, eventId = fixture.id) => ({
  eventId, playerId: 77, playerName: 'Test Player', teamName: 'Test Team', statType: market,
  line: 1.5, oddsType: 'over', allBookmakerOdds: [{bookmakerName: 'Bet365', oddsValue: price}],
});
const response = (at, rows, count = rows.length, pages = 1) => ({
  at, data: {data: rows, pagination: {totalCount: count, totalPages: pages}},
});
const clock = hours => () => kickoff - hours * hour;

function folder(t) {
  const dir = mkdtempSync(join(tmpdir(), 'statshub-opening-'));
  t.after(() => rmSync(dir, {recursive: true, force: true}));
  return dir;
}

test('opening window has 20 independent slots and ends at T-48h', () => {
  assert.equal(slotFor(fixture, kickoff - 168 * hour - 1), null);
  assert.equal(slotFor(fixture, kickoff - 168 * hour).offsetHours, -168);
  assert.equal(slotFor(fixture, kickoff - 53 * hour).offsetHours, -54);
  assert.equal(slotFor(fixture, kickoff - 48 * hour), null);
  assert.equal(slotFor({...fixture, tournamentId: 999}, kickoff - 100 * hour), null);
});

test('wake catchup reads the current slot once with actual time and preserves opening price', async t => {
  const dir = folder(t);
  const run = (hours, price) => captureDue(null, [fixture], dir, {
    now: clock(hours), pause: async () => {},
    request: async () => response(clock(hours)(), [key(50921, price),
      {...key(50921, 3.1), oddsType: 'under'}]),
  });
  await run(162, 2);
  await run(160, 2.8);
  await run(143, 2.6);
  const records = readFixture(dir, fixture);
  assert.equal(records.slots.length, 2);
  assert.equal(records.quotes.length, 4);
  assert.equal(records.quotes[0].first_seen_at, new Date(clock(162)()).toISOString());
  assert.equal(records.quotes[2].first_seen_price, 2);
  assert.equal(records.quotes[2].price, 2.6);
  assert.equal(records.quotes[2].captured_at, new Date(clock(143)()).toISOString());
  assert.equal(records.quotes[3].first_seen_price, 3.1);
  const report = weekReport(dir, clock(162)());
  assert.equal(report.reads, 2);
  assert.equal(report.coverage.fixtures, 1);
  assert.equal(report.coverage.book_lines, 2);
});

test('verified filtered single-page reads are serial and use their own capture times', async t => {
  const at = clock(100)();
  const calls = [];
  let active = 0;
  let waits = 0;
  const result = await captureDue(null, [fixture], folder(t), {
    now: () => at + 10, pause: async () => { waits++; }, filterParam: 'markets',
    request: async (_page, url) => {
      assert.equal(active++, 0);
      const market = new URL(url, 'https://example.invalid').searchParams.get('markets');
      calls.push(market);
      await Promise.resolve();
      active--;
      return response(at + calls.length, [key(market)]);
    },
  });
  assert.deepEqual(calls, ['shots', 'onTargetScoringAttempt', 'fouls', 'wasFouled']);
  assert.equal(result.reads, 4);
  assert.equal(waits, 3);
});

test('an ignored filter falls back to the complete paged unfiltered read', async t => {
  const at = clock(126)();
  const dir = folder(t);
  const calls = [];
  await captureDue(null, [fixture], dir, {
    now: clock(126), pause: async () => {}, filterParam: 'ignored',
    request: async (_page, url) => {
      const p = new URL(url, 'https://example.invalid').searchParams;
      calls.push([p.get('ignored'), p.get('page')]);
      if (p.has('ignored')) return response(at, [key(50538)]);
      return response(at, [key(p.get('page') === '1' ? 50921 : 50538)], 2, 2);
    },
  });
  assert.deepEqual(calls, [['shots', '1'], [null, '1'], [null, '2']]);
  assert.deepEqual(readFixture(dir, fixture).quotes.map(row => row.market), ['shots', 'shots_on_target']);
});

test('429 stops the batch, honours retry-after and resumes in-window', async t => {
  let at = clock(100)();
  const dir = folder(t);
  let calls = 0;
  const opts = {
    now: () => at, pause: async () => {}, filterParam: 'markets',
    request: async (_page, url) => {
      const market = new URL(url, 'https://example.invalid').searchParams.get('markets');
      calls++;
      if (calls === 2) return {error: 'RATE_LIMIT', retrySeconds: 200, at};
      return response(at, [{...key(market), eventId: new URL(url, 'https://example.invalid').searchParams.get('games')}]);
    },
  };
  const other = {...fixture, id: '456'};
  const first = await captureDue(null, [fixture, other], dir, opts);
  assert.equal(first.error, 'RATE_LIMIT');
  assert.equal(calls, 2);
  at += 199_000;
  await captureDue(null, [fixture], dir, opts);
  assert.equal(calls, 2);
  at += 2_000;
  await captureDue(null, [fixture], dir, opts);
  assert.equal(calls, 5);
  assert.equal(readFixture(dir, fixture).quotes.length, 4);
});

test('a mixed-fixture response is rejected without recording its quotes', async t => {
  const dir = folder(t);
  await captureDue(null, [fixture], dir, {
    now: clock(100), pause: async () => {},
    request: async () => response(clock(100)(), [key(50921, 2, '999')]),
  });
  assert.deepEqual(readFixture(dir, fixture).quotes, []);
});

test('discovers the three European cups without adding other competitions', async t => {
  const dir = folder(t);
  const at = clock(100)();
  const calls = [];
  const summary = await captureDue(null, [], dir, {
    now: clock(100), pause: async () => {}, discoverCups: true,
    request: async (_page, url, body) => {
      calls.push(url);
      if (body) {
        assert.equal(body.days, 7);
        assert.equal(body.uniqueTournamentIds.length, 1);
        return {at, data: {data: body.uniqueTournamentIds[0] === 17015 ? [
          {id: '123', startTime: kickoff / 1000, status: 'notstarted', tournamentId: 138316},
          {id: '234', startTime: kickoff / 1000, status: 'notstarted', tournamentId: 999, uniqueTournamentId: 999},
        ] : []}};
      }
      return response(at, [key('shots')]);
    },
  });
  assert.equal(calls.length, 4);
  assert.equal(summary.fixtures, 1);
  assert.equal(readFixture(dir, fixture).fixture.tournamentId, 17015);
  assert.equal(readFixture(dir, fixture).fixture.stageId, 138316);
});

test('stops on 403 without fetching a fallback or another fixture', async t => {
  const at = clock(100)();
  const dir = folder(t);
  let calls = 0;
  const summary = await captureDue(null, [fixture, {...fixture, id: '456'}], dir, {
    now: clock(100), pause: async () => {}, filterParam: 'statTypes',
    request: async () => {calls++; return {error: 'ACCESS_DENIED', at};},
  });
  assert.equal(summary.error, 'ACCESS_DENIED');
  assert.equal(calls, 1);
});

test('all empty filtered pages are compared with the unfiltered endpoint before accepting no prices', async t => {
  const at = clock(100)();
  const dir = folder(t);
  const result = await captureDue(null, [fixture], dir, {
    now: clock(100), pause: async () => {}, filterParam: 'statTypes',
    request: async (_page, url) => {
      const params = new URL(url, 'https://example.invalid').searchParams;
      return params.has('statTypes') ? response(at, []) : response(at, [key('fouls')]);
    },
  });
  assert.equal(result.reads, 5);
  assert.equal(readFixture(dir, fixture).quotes.length, 1);
});

test('discards a quote whose read crossed the T-48h handoff', async t => {
  const dir = folder(t);
  const boundary = kickoff - 48 * hour;
  const result = await captureDue(null, [fixture], dir, {
    now: () => boundary - 1,
    request: async () => response(boundary, [key('shots')]),
  });
  assert.equal(result.reads, 1);
  assert.equal(result.error, 'WINDOW_EXPIRED');
  assert.deepEqual(readFixture(dir, fixture).quotes, []);
});

test('a changed kickoff gets a new capture even when the six-hour slot time is identical', async t => {
  const dir = folder(t);
  const at = clock(100)();
  const options = {now: clock(100), request: async () => response(at, [key('shots')])};
  await captureDue(null, [fixture], dir, options);
  const moved = {...fixture, start: fixture.start + 6 * 3600};
  await captureDue(null, [moved], dir, options);
  assert.equal(readFixture(dir, fixture).quotes.length, 1);
  assert.equal(readFixture(dir, moved).quotes.length, 1);
});
