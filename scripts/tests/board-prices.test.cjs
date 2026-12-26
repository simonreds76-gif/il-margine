const test = require("node:test");
const assert = require("node:assert/strict");
const { boardOffers } = require("../../src/lib/board-prices.ts");

const fixture = { kickoffUtc: "2026-12-05T19:45:00Z", teams: [{ name: "RC Lens" }, { name: "Le Havre" }] };
const at = "2026-12-05T14:25:47Z";

test("every bookmaker price on the board becomes an anytime-goalscorer offer for this fixture", () => {
  const offers = boardOffers({ bookmakerOdds: null, priceCapturedAt: null,
    atgPrices: [{ bookmaker: "Grosvenor", decimal: 5, capturedAt: at }, { bookmaker: "Paddy Power", decimal: 4.5, capturedAt: at }] }, fixture);
  assert.deepEqual(offers.map(o => [o.bookmaker, o.decimal, o.capturedAt]), [["Grosvenor", 5, at], ["Paddy Power", 4.5, at]]);
  assert.ok(offers.every(o => o.market === "Anytime goalscorer" && o.side === "To score" && o.line === null &&
    o.kickoff === fixture.kickoffUtc && o.fixture === "RC Lens v Le Havre"));
});

test("the single reference price is still read as Bet365", () => {
  const offers = boardOffers({ bookmakerOdds: 4, priceCapturedAt: at }, fixture);
  assert.deepEqual(offers.map(o => [o.bookmaker, o.decimal]), [["Bet365", 4]]);
});

test("a board without the price list, or with malformed entries, yields no invented offer", () => {
  assert.deepEqual(boardOffers({ bookmakerOdds: null, priceCapturedAt: null }, fixture), []);
  const offers = boardOffers({ bookmakerOdds: null, priceCapturedAt: null, atgPrices: [
    { bookmaker: 7, decimal: 5, capturedAt: at }, { bookmaker: "Paddy Power", decimal: "5", capturedAt: at },
    { bookmaker: "Paddy Power", decimal: 1, capturedAt: at }, { bookmaker: "Paddy Power", decimal: 5, capturedAt: "soon" },
    null, { bookmaker: "Grosvenor", decimal: 6, capturedAt: at }] }, fixture);
  assert.deepEqual(offers.map(o => o.bookmaker), ["Grosvenor"]);
  assert.deepEqual(boardOffers({ bookmakerOdds: null, priceCapturedAt: null, atgPrices: "none" }, fixture), []);
});
