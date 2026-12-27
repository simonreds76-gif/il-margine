const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const ts = require('typescript');
function load(file, deps = {}) {
  const module = { exports: {} };
  new Function('module', 'exports', 'require', ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText)(module, module.exports, name => deps[name] ?? require(name));
  return module.exports;
}
const math = load('src/lib/calculator/math.ts');
const { footballFairPrices, footballExpectedValue } = load('src/lib/calculator/football.ts', { './math': math });
const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-8, `${actual} != ${expected}`);

test('equal three-way probabilities yield DC 1.5 and DNB 2.0', () => {
  for (const method of ['proportional', 'shin', 'oddsRatio']) {
    const { markets } = footballFairPrices([2.8, 2.8, 2.8], method);
    for (const key of ['homeDraw', 'homeAway', 'drawAway']) near(markets[key].fairOdds, 1.5);
    for (const key of ['homeDnb', 'awayDnb']) near(markets[key].fairOdds, 2);
  }
});
test('worked example refunds draws and measures EV on the original stake', () => {
  const result = footballFairPrices([2, 1 / .3, 5]);
  near(result.markets.homeDraw.fairOdds, 1.25);
  near(result.markets.homeDnb.fairOdds, 1.4);
  near(result.markets.homeDnb.refund, .3);
  near(footballExpectedValue(result.markets.homeDnb, 1.5), .05);
  near(footballExpectedValue(result.markets.homeDnb, 1.3), -.05);
  near(footballExpectedValue(result.markets.homeDraw, 1.3), .04);
});
test('settlement probabilities sum to one and every fair price has zero EV', () => {
  for (const prices of [[1.15, 8, 18], [2.1, 3.4, 3.6], [4, 4, 4], [1000, 1.01, 500]]) {
    for (const method of ['proportional', 'shin', 'oddsRatio']) {
      const result = footballFairPrices(prices, method);
      assert.ok(result);
      for (const market of Object.values(result.markets)) {
        near(market.win + market.refund + market.lose, 1);
        near(footballExpectedValue(market, market.fairOdds), 0);
        assert.ok(market.fairOdds > 1 && Number.isFinite(market.fairOdds));
      }
    }
  }
});
test('home-away swap preserves the corresponding market prices', () => {
  const a = footballFairPrices([1.7, 4, 5]);
  const b = footballFairPrices([5, 4, 1.7]);
  near(a.markets.homeDnb.fairOdds, b.markets.awayDnb.fairOdds);
  near(a.markets.homeDraw.fairOdds, b.markets.drawAway.fairOdds);
});
test('incomplete, impossible and non-finite inputs cannot create a result', () => {
  for (const prices of [[], [2, 3], [2, 3, 4, 5], [1, 3, 4], [0, 3, 4], [-2, 3, 4], [NaN, 3, 4], [Infinity, 3, 4], [1001, 3, 4]]) assert.equal(footballFairPrices(prices), null);
});

const { readOdds, showOdds, splitBet, oddsFromHash, oddsHash, footballVerdict } = load('src/lib/calculator/football.ts', { './math': math });
test('odds can be typed as decimal, fractional or American', () => {
  near(readOdds('1.95', 'decimal'), 1.95); near(readOdds('1,95', 'decimal'), 1.95);
  near(readOdds('6/4', 'fractional'), 2.5); near(readOdds('evens', 'fractional'), 2); near(readOdds(' 10 / 11 ', 'fractional'), 1 + 10 / 11);
  near(readOdds('+150', 'american'), 2.5); near(readOdds('150', 'american'), 2.5); near(readOdds('-200', 'american'), 1.5); near(readOdds('−200', 'american'), 1.5);
  // A slash or a plus sign is clear in any setting.
  near(readOdds('6/4', 'decimal'), 2.5); near(readOdds('+150', 'decimal'), 2.5);
  for (const [text, format] of [['', 'decimal'], ['abc', 'decimal'], ['1', 'decimal'], ['0.5', 'decimal'], ['1001', 'decimal'], ['5/0', 'fractional'], ['/', 'fractional'], ['1/2/3', 'fractional'], ['50', 'american'], ['-50', 'american'], ['2.1x', 'decimal']]) assert.equal(readOdds(text, format), null, `${text} ${format}`);
});
test('odds are shown in the chosen style', () => {
  assert.equal(showOdds(1.4636, 'decimal'), '1.46'); assert.equal(showOdds(2.5, 'fractional'), '3/2'); assert.equal(showOdds(2.5, 'american'), '+150'); assert.equal(showOdds(1.5, 'american'), '−200');
});
test('a double chance made from the 1X2 odds pays the same whichever result comes in', () => {
  const split = splitBet([1.95, 3.5, 4.2], 'homeDraw', 10);
  near(split.odds, 1 / (1 / 1.95 + 1 / 3.5)); assert.deepEqual(split.parts.map(p => p.side), [0, 1]);
  assert.equal(split.parts.reduce((sum, p) => sum + p.stake, 0).toFixed(2), '10.00');
  for (const part of split.parts) assert.ok(Math.abs(part.stake * [1.95, 3.5, 4.2][part.side] - split.odds * 10) < .03);
});
test('a draw no bet made from the 1X2 odds gives the stake back on a draw', () => {
  const split = splitBet([1.95, 3.5, 4.2], 'homeDnb', 10), draw = split.parts.find(p => p.side === 1), home = split.parts.find(p => p.side === 0);
  assert.ok(Math.abs(draw.stake * 3.5 - 10) < .03); near(split.odds, 1.95 * (1 - 1 / 3.5)); assert.ok(Math.abs(home.stake * 1.95 - split.odds * 10) < .03);
  assert.deepEqual(splitBet([1.95, 3.5, 4.2], 'awayDnb', 10).parts.map(p => p.side), [2, 1]);
});
test('making the bet yourself never beats the fair odds when the bookmaker has a margin', () => {
  for (const prices of [[1.95, 3.5, 4.2], [1.3, 5.2, 9], [6, 4.2, 1.5]]) { const fair = footballFairPrices(prices); for (const key of Object.keys(fair.markets)) { const split = splitBet(prices, key, 10); if (split) assert.ok(split.odds < fair.markets[key].fairOdds, `${prices} ${key}`); } }
});
test('no split is offered when it could not make money, or without a stake', () => {
  assert.equal(splitBet([1.02, 15, 40], 'homeDraw', 10), null); assert.equal(splitBet([1.02, 15, 40], 'homeDnb', 10), null);
  for (const stake of [0, -5, NaN, Infinity]) assert.equal(splitBet([1.95, 3.5, 4.2], 'homeDraw', stake), null);
});
test('a match page can hand its three odds to the calculator', () => {
  assert.equal(oddsHash([1.95, 3.5, 4.2]), '#odds=1.95,3.5,4.2'); assert.deepEqual(oddsFromHash('#odds=1.95,3.5,4.2'), [1.95, 3.5, 4.2]);
  for (const hash of ['', '#', '#odds=', '#odds=1.95,3.5', '#odds=1,2,3', '#odds=a,b,c', '#odds=1.95,3.5,4.2,5', '#other=1.95,3.5,4.2']) assert.equal(oddsFromHash(hash), null, hash);
});
test('the verdict compares the offer with the fair odds and with making it yourself', () => {
  assert.equal(footballVerdict(1.42, 1.464, 1.393), 'offer-low'); assert.equal(footballVerdict(1.5, 1.464, 1.393), 'offer-good'); assert.equal(footballVerdict(1.36, 1.464, 1.393), 'split-better');
  assert.equal(footballVerdict(1.36, 1.464, null), 'offer-low'); assert.equal(footballVerdict(1.55, 1.464, 1.6), 'split-better');
});
test('the page keeps what already ranks and says the new things', () => {
  const page = fs.readFileSync('src/app/calculator/football/page.tsx', 'utf8'), tool = fs.readFileSync('src/components/calculator/FootballPrices.tsx', 'utf8'), tab = fs.readFileSync('src/components/football-atlas/fixtures/MatchTabs.tsx', 'utf8');
  assert.match(page, /heading="1X2, double chance and draw no bet calculator"/); assert.match(page, /Free 1X2 odds calculator\. Enter home, draw and away odds/);
  for (const question of ['What does 1X2 mean in betting?', 'How do you work out double chance odds from 1X2?', 'How do you work out draw no bet odds?', 'What do 1X, X2 and 12 mean?', 'Is draw no bet the same as a 0 handicap?', 'Why are the bookmaker’s odds lower than the fair odds?', 'How do you turn football odds into a win probability?', 'How do you work out fair draw odds?', 'Can you make your own double chance or draw no bet?']) assert.ok(page.includes(question), question);
  assert.match(tool, /oddsFromHash/); assert.match(tab, /\/calculator\/football\$\{oddsHash/);
});
