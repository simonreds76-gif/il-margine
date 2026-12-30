import assert from 'node:assert/strict';
import test from 'node:test';
import { hostCountry } from './host-country.ts';
import { hostOf } from './tournament-labels.ts';
import { circuitOf, inCircuit } from './types.ts';
import { bigMoves } from './signal-bell.ts';

const row = (tour, name, country, date = '2027-01-04') => ({ tour, name, country, date });
const saved = { schema: 1, tournaments: [
  row('ITF Men', 'M15 Bali 5', 'INA'), row('ITF Women', 'W35 Pune', 'IND'), row('ITF Men', 'M25+H Sharm ElSheikh 2', 'EGY'),
  row('ATP', 'Brisbane International - Brisbane', 'AUS'), row('Challenger', 'Oeiras 2 Challenger', 'POR'), row('WTA', 'United Cup - Australia', 'AUS', '2027-01-01'),
  row('Challenger', 'San Jose Challenger', 'USA'), row('Challenger', 'San Jose 2 Challenger', 'CRC'), row('ITF Men', 'M15 Nowhere', 'ZZZ'),
] };
const code = (league, tour, day = '2027-01-06') => hostCountry(saved, hostOf(league), tour, day)?.code ?? null;

test('the flag is the country the tournament is played in', () => {
  assert.equal(code('ITF Men Bali - R16', 'ITF Men'), 'id');
  assert.equal(code('ITF Women Pune - QF', 'ITF Women'), 'in');
  assert.equal(code('ITF Men Sharm El Sheikh - R1', 'ITF Men'), 'eg');
  assert.equal(code('ATP Brisbane - R1', 'ATP'), 'au');
  assert.equal(code('ATP Challenger Oeiras - Qualifiers', 'Challenger', '2027-01-03'), 'pt');
  assert.equal(code('United Cup Men Singles - Round Robin', 'ATP', '2027-01-02'), 'au');
  assert.deepEqual(hostCountry(saved, 'Bali', 'ITF Men', '2027-01-06'), { code: 'id', name: 'Indonesia', flag: '/flags/id.png', short: 'INA' });
});

test('no flag rather than a wrong one', () => {
  assert.equal(code('ITF Women Bali - R16', 'ITF Women'), null);
  assert.equal(code('ATP Challenger San Jose - R1', 'Challenger'), null);
  assert.equal(code('ITF Men Bali - R16', 'ITF Men', '2027-02-01'), null);
  assert.equal(code('ITF Men Nowhere - R16', 'ITF Men'), null);
  assert.equal(hostCountry(null, 'Bali', 'ITF Men', '2027-01-06'), null);
});

test('ITF has its own board and never shows on the other two', () => {
  assert.deepEqual(['itf', 'WTA', 'atp', 'x', undefined].map(circuitOf), ['ITF', 'WTA', 'ATP', 'ATP', 'ATP']);
  for (const tour of ['ITF Men', 'ITF Women']) assert.deepEqual(['ATP', 'WTA', 'ITF'].map(c => inCircuit(tour, c)), [false, false, true]);
  for (const tour of ['ATP', 'Challenger', 'WTA', 'WTA 125']) assert.equal(inCircuit(tour, 'ITF'), false);
});

test('the bell rings for ITF only from a 500 dollar max bet', () => {
  const move = { tour: 'ITF Men', league: 'ITF Men Bali - R16', player: 'A', opponent: 'B', start: 's', after: 'a', old: 2, new: 1.8 };
  const rings = m => bigMoves([m]).length;
  assert.deepEqual([rings(move), rings({ ...move, detectionLimit: { amount: 450, currency: 'USD' } }), rings({ ...move, detectionLimit: { amount: 500, currency: 'USD' } })], [0, 0, 1]);
  assert.equal(rings({ ...move, tour: 'ATP' }), 1);
});
