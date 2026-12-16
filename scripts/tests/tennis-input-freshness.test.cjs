const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');

function load(file) {
  const exports = {};
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2021}}).outputText;
  vm.runInNewContext(code, {exports, require: id => { throw new Error(id); }});
  return exports;
}
const f = load('src/lib/tennis-input-freshness.ts');

test('problems come first and are counted', () => {
  const r = f.parseFreshness({checked_at: '2026-12-15T11:20:00Z', inputs: [
    {id: 'a', label: 'OnCourt exports', state: 'CURRENT', tools: ['Match odds'], writer: 'x.py', last_update: '2026-12-15T10:07:00Z'},
    {id: 'b', label: 'Live Elo ratings', state: 'NO_WRITER', tools: ['Match odds'], writer: null, last_update: '2026-02-27T21:08:00Z'},
  ], db_newest_rows: {player_elo: '2026-02-27T21:08:25+00:00', player_venue_stats: null}});
  assert.equal(r.rows[0].id, 'b');
  assert.equal(r.problems, 1);
  assert.equal(r.rows[0].writer, null);
  assert.equal(r.dbNewest.player_elo, '2026-02-27T21:08:25+00:00');
  assert.equal(r.dbNewest.player_venue_stats, null);
});

test('unknown payload is unavailable, never an all-clear', () => {
  assert.equal(f.parseFreshness(null), null);
  assert.equal(f.parseFreshness({inputs: 'x'}), null);
});

test('rows without an id are dropped and a missing state is a problem', () => {
  const r = f.parseFreshness({inputs: [{label: 'no id'}, {id: 'c', label: 'Thing'}]});
  assert.equal(r.rows.length, 1);
  assert.equal(r.rows[0].state, 'MISSING');
  assert.equal(r.problems, 1);
});

test('panel wording: no date reads as not uploaded yet, times as UK', () => {
  const src = fs.readFileSync('src/components/model-monitor/TennisInputFreshnessPanel.tsx', 'utf8');
  assert.ok(src.includes('"Not uploaded yet"'));
  assert.ok(!src.includes('"Never"'));
  assert.ok(src.includes('timeZone: "Europe/London"'));
});

test('frozen on purpose is shown but never counted as a problem', () => {
  assert.equal(f.isProblem('FROZEN'), false);
  const r = f.parseFreshness({checked_at: '2026-12-16T11:40:00Z', inputs: [
    {id: 'v', label: 'Venue serve averages', state: 'FROZEN', tools: ['Match odds'], writer: null, last_update: '2026-02-27T00:00:00Z'},
  ], db_newest_rows: {}});
  assert.equal(r.problems, 0);
  const panel = fs.readFileSync('src/components/model-monitor/TennisInputFreshnessPanel.tsx', 'utf8');
  assert.match(panel, /FROZEN: "Frozen on purpose"/);
});
