const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const file = path.resolve(__dirname, '../../src/lib/tip-page-copy.ts');
const mod = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { exports: mod.exports, module: mod });
const { buildTipPageCopy, breakEven, serializeTipSchema } = mod.exports;
const bet = { event: 'Genoa vs Frosinone', market: 'props', category: 'seriea', match_date: '2026-09-12', player: 'Masini', selection: 'Over 1.5 Fouls', odds: 1.85, status: 'won' };

test('copy identifies the actual match, market, date and completed record', () => {
  const copy = buildTipPageCopy(bet, [bet], '12 September 2026');
  for (const text of ['Genoa vs Frosinone', 'Serie A', '12 September 2026', 'Masini - Over 1.5 Fouls']) assert.ok(copy.introduction.includes(text));
  assert.match(copy.statusCopy, /All settled/);
  assert.match(copy.metaDescription, /results/);
  assert.doesNotMatch(copy.introduction, /guaranteed|proven|before the match|positive EV/);
});
test('mixed ledger counts pending accurately without implying prices remain available', () => {
  const copy = buildTipPageCopy(bet, [bet, { ...bet, status: 'pending' }], '12 September 2026');
  assert.match(copy.statusCopy, /^1 tip is waiting/);
  assert.match(copy.statusCopy, /may offer something else now/);
});
test('published ML stays on the card and its meaning is explained separately', () => {
  const tennis = { ...bet, market: 'tennis', category: 'usopen', event: 'Sinner vs Alcaraz', selection: 'ML', player: 'Sinner' };
  const copy = buildTipPageCopy(tennis, [tennis], '13 September 2026');
  assert.match(copy.introduction, /US Open/);
  assert.match(copy.introduction, /Sinner ML\./);
  assert.match(copy.introduction, /ML means moneyline/);
  assert.match(copy.metaDescription, /Sinner ML/);
  assert.equal(mod.exports.tipSelectionLabel({...tennis, player:'Prizmic'}),'Prizmic ML');
  assert.equal(mod.exports.tipSelectionLabel({...tennis, selection:'Moneyline'}),'Sinner Moneyline');
  assert.ok(buildTipPageCopy({ ...bet, event: 'Very long team name '.repeat(20) }, [bet], '12 September 2026').metaDescription.length <= 170);
});
test('the break-even rate comes from the odds alone; invalid prices are left out', () => {
  assert.equal(breakEven(2.5), '40.0%');
  assert.equal(breakEven(1.85), '54.1%');
  for (const value of [0, 1, -3, NaN, Infinity]) assert.equal(breakEven(value), null);
  assert.match(fs.readFileSync(path.resolve(__dirname, '../../src/app/betting-tips/[slugId]/page.tsx'), 'utf8'), /not our forecast/);
});
test('tennis selections retain the signed line', () => {
  const label = (player, selection) => mod.exports.tipSelectionLabel({ market: 'tennis', player, selection });
  assert.equal(label('Martinez', '-3.5 Games'), 'Martinez -3.5 Games');
  assert.equal(label('Donald', '+3.5 Games'), 'Donald +3.5 Games');
  assert.equal(label(null, 'Over 22.5 Games'), 'Over 22.5 Games');
});

test('structured data cannot be terminated by a name containing script markup', () => {
  const input = { name: '</script><script>alert(1)</script>' };
  const serialized = serializeTipSchema(input);
  assert.ok(!serialized.includes('<'));
  assert.deepEqual(JSON.parse(serialized), input);
});
