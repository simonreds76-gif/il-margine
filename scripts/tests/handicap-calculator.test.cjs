const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const ts = require('typescript');
function load(file, deps = {}) {
  const module = { exports: {} };
  new Function('module', 'exports', 'require', ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: 'ES2022' } }).outputText)(module, module.exports, name => deps[name] ?? require(name));
  return module.exports;
}
const math = load('src/lib/calculator/math.ts');
const { footballFairPrices } = load('src/lib/calculator/football.ts', { './math': math });
const H = load('src/lib/calculator/handicap.ts', { './math': math });
const near = (actual, expected, by = 1e-6) => assert.ok(Math.abs(actual - expected) < by, `${actual} != ${expected}`);
const { settleHandicap, scoreGrid, handicapPrice, handicapGroups, handicapReturn, handicapValue, fairChances, mainLine, splitLine, showLine } = H;

test('every kind of line settles as bookmakers settle it', () => {
  const rows = [
    [0, { 1: 'win', 0: 'refund', '-1': 'lose' }], [-0.25, { 1: 'win', 0: 'halfLose', '-1': 'lose' }], [0.25, { 1: 'win', 0: 'halfWin', '-1': 'lose' }],
    [-0.5, { 1: 'win', 0: 'lose' }], [0.5, { 0: 'win', '-1': 'lose' }], [-0.75, { 2: 'win', 1: 'halfWin', 0: 'lose' }], [0.75, { 0: 'win', '-1': 'halfLose', '-2': 'lose' }],
    [-1, { 2: 'win', 1: 'refund', 0: 'lose' }], [1, { 0: 'win', '-1': 'refund', '-2': 'lose' }], [-1.25, { 2: 'win', 1: 'halfLose', 0: 'lose' }], [1.25, { 0: 'win', '-1': 'halfWin', '-2': 'lose' }],
    [-1.5, { 2: 'win', 1: 'lose' }], [-1.75, { 3: 'win', 2: 'halfWin', 1: 'lose' }], [2.25, { '-1': 'win', '-2': 'halfWin', '-3': 'lose' }],
  ];
  for (const [line, results] of rows) for (const [margin, outcome] of Object.entries(results)) assert.equal(settleHandicap(line, Number(margin)), outcome, `${line} at ${margin}`);
});
test('the two sides of a line are always opposites', () => {
  const other = { win: 'lose', halfWin: 'halfLose', refund: 'refund', halfLose: 'halfWin', lose: 'win' };
  for (let line = -3; line <= 3; line += 0.25) for (let margin = -5; margin <= 5; margin++) assert.equal(settleHandicap(-line, -margin), other[settleHandicap(line, margin)]);
});
test('a £10 stake at 1.95 returns the right money', () => {
  const back = outcome => handicapReturn(outcome, 1.95, 10);
  near(back('win'), 19.5); near(back('halfWin'), 14.75); near(back('refund'), 10); near(back('halfLose'), 5); near(back('lose'), 0);
});
test('the score chances give back the match odds, from close games to very one-sided ones', () => {
  for (const odds of [[1.95, 3.5, 4.2], [2.7, 3.2, 2.8], [1.12, 9, 21], [15, 7, 1.18], [2.9, 2.6, 3.1]]) {
    const [home, , away] = fairChances(odds), cells = scoreGrid(home, away);
    assert.ok(cells, String(odds));
    near(cells.flat().reduce((a, b) => a + b, 0), 1, 1e-9);
    near(handicapPrice(cells, 'home', -0.5).win, home); near(handicapPrice(cells, 'away', -0.5).win, away);
  }
  assert.equal(scoreGrid(0.6, 0.5), null);
});
test('lines that are the same bet as 1X2, draw no bet and double chance have the same fair odds', () => {
  const odds = [1.95, 3.5, 4.2], { markets } = footballFairPrices(odds), [home, , away] = fairChances(odds), cells = scoreGrid(home, away);
  const fair = (side, line) => handicapPrice(cells, side, line).fairOdds;
  near(fair('home', 0), markets.homeDnb.fairOdds, 1e-4); near(fair('away', 0), markets.awayDnb.fairOdds, 1e-4);
  near(fair('home', 0.5), markets.homeDraw.fairOdds, 1e-4); near(fair('away', 0.5), markets.drawAway.fairOdds, 1e-4); near(fair('home', -0.5), 1 / home, 1e-4);
});
test('fair odds have no value either way, fall as the start grows, and both sides add up to 100%', () => {
  const [home, , away] = fairChances([1.7, 3.8, 5]), cells = scoreGrid(home, away);
  let last = Infinity;
  for (let line = -3; line <= 3; line += 0.25) {
    const price = handicapPrice(cells, 'home', line), other = handicapPrice(cells, 'away', -line);
    near(handicapValue(price, price.fairOdds), 0); near(1 / price.fairOdds + 1 / other.fairOdds, 1); assert.ok(price.fairOdds < last); last = price.fairOdds;
  }
});
test('real Bet365 closing odds: the fair price of the main line is close to the bookmaker without his margin', () => {
  // Liverpool v Bournemouth, 15 August 2025: 1.29, 6.25, 9.00 and handicap odds 2.03 and 1.78.
  const [home, , away] = fairChances([1.29, 6.25, 9]), cells = scoreGrid(home, away), [side] = fairChances([2.03, 1.78]);
  near(1 / handicapPrice(cells, 'home', -1.75).fairOdds, side, 0.03);
});
test('results that pay the same are told as one, in plain words', () => {
  const said = line => handicapGroups(line).map(g => `${g.label}: ${g.outcome}`);
  assert.deepEqual(said(-0.75), ['Win by 2 or more: win', 'Win by 1: halfWin', 'Draw or lose: lose']);
  assert.deepEqual(said(0), ['Win by any score: win', 'Draw: refund', 'Lose by any score: lose']);
  assert.deepEqual(said(0.25), ['Win by any score: win', 'Draw: halfWin', 'Lose by any score: lose']);
  assert.deepEqual(said(1), ['Win or draw: win', 'Lose by 1: refund', 'Lose by 2 or more: lose']);
  assert.deepEqual(said(-1.5), ['Win by 2 or more: win', 'Lose, draw or win by 1: lose']);
  assert.deepEqual(said(1.25), ['Win or draw: win', 'Lose by 1: halfWin', 'Lose by 2 or more: lose']);
  assert.deepEqual(said(-2), ['Win by 3 or more: win', 'Win by 2: refund', 'Lose, draw or win by 1: lose']);
  assert.deepEqual(said(2.5), ['Win, draw or lose by up to 2: win', 'Lose by 3 or more: lose']);
});
test('lines are written the way bookmakers write them', () => {
  assert.deepEqual([0, -0.75, 1.25].map(showLine), ['0', '−0.75', '+1.25']);
  assert.deepEqual([-0.25, -0.75, 1.25, -1].map(splitLine), ['0, −0.5', '−0.5, −1', '+1, +1.5', null]);
});
test('the main line is the one nearest to even money', () => {
  const at = odds => { const [home, , away] = fairChances(odds); return mainLine(scoreGrid(home, away)); };
  assert.equal(at([2.7, 3.3, 2.7]), 0); assert.ok(at([1.3, 5.5, 10]) <= -1.25); assert.ok(at([10, 5.5, 1.3]) >= 1.25);
});
test('the page has its own address and title, answers the usual questions and sits with the other calculators', () => {
  const page = fs.readFileSync('src/app/calculator/asian-handicap/page.tsx', 'utf8');
  assert.match(page, /"Asian Handicap Calculator: Payouts & Fair Odds \| Il Margine"/);
  assert.doesNotMatch(page + fs.readFileSync('src/components/calculator/HandicapLab.tsx', 'utf8'), /—|uppercase|font-mono/);
  assert.ok((page.match(/question:/g) ?? []).length >= 7);
});
