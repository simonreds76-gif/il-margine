const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const file = path.resolve(__dirname, '../../src/components/fair-odds-lab/empty-board-copy.ts');
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { exports: mod.exports, module: mod });
const { emptyBoardMessage } = mod.exports;

test('no fixtures at all explains the top five league scope', () => {
  const text = emptyBoardMessage({ totalFixtures: 0, search: '', xiOnly: false, league: 'all' });
  for (const league of ['Premier League', 'Serie A', 'La Liga', 'Bundesliga', 'Ligue 1']) assert.ok(text.includes(league), league);
  assert.match(text, /no league matches/i);
});

test('filters that hide fixtures keep their own wording', () => {
  assert.equal(emptyBoardMessage({ totalFixtures: 4, search: 'kane', xiOnly: false, league: 'all' }), 'No team or player matches that search on this date.');
  assert.equal(emptyBoardMessage({ totalFixtures: 4, search: '', xiOnly: true, league: 'all' }), 'No line-ups are in for this selection yet.');
  assert.equal(emptyBoardMessage({ totalFixtures: 4, search: '', xiOnly: false, league: 'epl' }), 'No fixtures in this selection.');
});

test('between-rounds card text names the five leagues and stays short', () => {
  const text = mod.exports.BETWEEN_ROUNDS_TEXT;
  assert.equal(typeof text, 'string');
  for (const league of ['Premier League', 'Serie A', 'La Liga', 'Bundesliga', 'Ligue 1']) assert.ok(text.includes(league), league);
  assert.ok(text.length < 200, 'one short paragraph');
  assert.doesNotMatch(text, /—/);
});
