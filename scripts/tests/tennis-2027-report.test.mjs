import assert from 'node:assert/strict';
import { test } from 'node:test';
import { modelWarning, progress, readReport } from '../../src/lib/tennis-2027-report.ts';

const record = { id: 'ad1-player', label: 'Player double faults', kind: 'live', note: '', bets: 3, settled: 2, wins: 1, losses: 1, pending: 1, void: 0, other: 0, profit: 1, roi: 50, expected_wins: .9, average_odds: 3, tournaments: 1, range: null, word: 'RUNNING', target: { bets: 300, tournaments: 20, date: '2027-07-31' }, days: [{ date: '2027-01-05', profit: 1, cumulative: 1, settled: 2 }] };
const model = { id: 'ad1', name: 'AD1', what: 'Double faults', problem: null, note: '', records: [record], forecast: { state: 'CURRENT', checked_at: '2027-01-20T10:10:00Z', pairs: 4, listed_matches: 2 } };
const bet = { model: 'ad1', record: 'ad1-player', label: 'Player double faults', kind: 'live', start: '2027-01-05T03:00:00Z', status: 'win', profit: 2, odds: 3, chance: .4, match: 'A v B', pick: 'A over 2.5', count: 4, later: 2.8 };
const report = { version: 'tennis-2027-1', at: '2027-01-20T10:40:00Z', starts: '2027-01-04', models: [model], bets: [bet] };
const now = Date.parse('2027-01-20T12:00:00Z');

test('a good report is read as written', () => assert.deepEqual(readReport(report), report));
test('another version, a broken figure or a mixed kind is refused', () => {
  assert.equal(readReport({ ...report, version: 'x' }), null);
  assert.equal(readReport({ ...report, models: [{ ...model, records: [{ ...record, profit: null }] }] }), null);
  assert.equal(readReport({ ...report, models: [{ ...model, records: [{ ...record, kind: 'both' }] }] }), null);
  assert.equal(readReport({ ...report, bets: [{ ...bet, odds: 'x' }] }), null);
  assert.equal(readReport(null), null);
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
