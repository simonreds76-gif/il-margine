import assert from 'node:assert/strict';
import { test } from 'node:test';
import { betsTitle, modelWarning, newBets, progress, readReport } from '../../src/lib/tennis-2027-report.ts';

const record = { id: 'ad1-player', label: 'Player double faults', kind: 'live', note: '', bets: 3, settled: 2, wins: 1, losses: 1, pending: 1, void: 0, other: 0, profit: 1, roi: 50, expected_wins: .9, average_odds: 3, tournaments: 1, range: null, word: 'RUNNING', target: { bets: 300, tournaments: 20, date: '2027-07-31' }, days: [{ date: '2027-01-05', profit: 1, cumulative: 1, settled: 2 }] };
const model = { id: 'ad1', name: 'AD1', what: 'Double faults', problem: null, note: '', records: [record], forecast: { state: 'CURRENT', checked_at: '2027-01-20T10:10:00Z', pairs: 4, listed_matches: 2 } };
const bet = { model: 'ad1', record: 'ad1-player', label: 'Player double faults', kind: 'live', start: '2027-01-05T03:00:00Z', status: 'win', profit: 2, odds: 3, chance: .4, match: 'A v B', pick: 'A over 2.5', count: 4, later: 2.8, seen: '2027-01-04T10:40:00+00:00' };
const report = { version: 'tennis-2027-1', at: '2027-01-20T10:40:00Z', starts: '2027-01-04', models: [model], bets: [bet] };
const now = Date.parse('2027-01-20T12:00:00Z');

test('a good report is read as written', () => assert.deepEqual(readReport(report), report));
test('another version, a broken figure or a mixed kind is refused', () => {
  assert.equal(readReport({ ...report, version: 'x' }), null);
  assert.equal(readReport({ ...report, models: [{ ...model, records: [{ ...record, profit: null }] }] }), null);
  assert.equal(readReport({ ...report, models: [{ ...model, records: [{ ...record, kind: 'both' }] }] }), null);
  assert.equal(readReport({ ...report, bets: [{ ...bet, odds: 'x' }] }), null);
  assert.equal(readReport({ ...report, bets: [{ ...bet, seen: '' }] }), null);
  assert.equal(readReport(null), null);
});
test('the list says when it holds only the newest bets', () => {
  assert.equal(betsTitle('2027 bets', 5, 5), '2027 bets (5)');
  assert.equal(betsTitle('2027 bets', 200, 5231), '2027 bets (the newest 200 of 5,231)');
});
test('new bets are the waiting ones and those first seen in the last day, for AD1, H2 and the women (W1, T1), waiting ones on top', () => {
  const b = (model, match, start, status, seen) => ({ ...bet, model, match, start, status, seen });
  const bets = [b('h2', 'later', '2027-01-21T09:00:00Z', 'pending', '2027-01-17T10:00:00Z'), b('ad1', 'next', '2027-01-20T18:00:00Z', 'pending', '2027-01-20T10:00:00Z'),
    b('ad1', 'just settled', '2027-01-20T03:00:00Z', 'win', '2027-01-19T22:40:00Z'), b('ad1', 'old', '2027-01-15T03:00:00Z', 'loss', '2027-01-14T10:00:00Z'), b('f1', 'not here', '2027-01-20T18:00:00Z', 'pending', '2027-01-20T10:00:00Z')];
  assert.deepEqual(newBets({ ...report, bets }, now).map(x => x.match), ['next', 'later', 'just settled']);
  const women = [b('w1', 'women match odds', '2027-01-20T20:00:00Z', 'pending', '2027-01-20T10:00:00Z'), b('t1', 'women total', '2027-01-20T02:00:00Z', 'loss', '2027-01-19T22:40:00Z'),
    b('t1', 'women old', '2027-01-15T03:00:00Z', 'win', '2027-01-14T10:00:00Z')];
  assert.deepEqual(newBets({ ...report, bets: [...bets, ...women] }, now).map(x => x.match), ['next', 'women match odds', 'later', 'just settled', 'women total']);
  const derived = [b('ht1', 'market-derived handicap', '2027-01-20T19:00:00Z', 'pending', '2027-01-20T10:00:00Z')];
  assert.deepEqual(newBets({ ...report, bets: [...bets, ...derived] }, now).map(x => x.match), ['next', 'market-derived handicap', 'later', 'just settled']);
});
test('progress to the verdict in plain words', () => {
  assert.equal(progress(record), '2 of 300 bets, 1 of 20 tournaments. Verdict then, or on 31 Jul 2027.');
  assert.equal(progress({ ...record, target: null }), null);
});
test('a model warns when it was not scored, its forecast failed or its forecast is old', () => {
  assert.equal(modelWarning(model, now), null);
  assert.equal(modelWarning({ ...model, problem: 'TimeoutError' }, now), 'Not scored on the last run. The figures below are the last good ones.');
  assert.equal(modelWarning({ ...model, forecast: { ...model.forecast, state: 'FAILED' } }, now), 'The last forecast run failed.');
  assert.equal(modelWarning({ ...model, forecast: { ...model.forecast, checked_at: '2027-01-18T10:00:00Z' } }, now), 'No forecast run in the last 30 hours.');
  assert.equal(modelWarning({ ...model, forecast: null }, now), 'No forecast run seen yet.');
});
