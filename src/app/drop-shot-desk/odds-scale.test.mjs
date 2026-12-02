import assert from "node:assert/strict";
import test from "node:test";
import { oddsScale } from "./odds-scale.ts";

function close(actual, expected) {
  assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} differs from ${expected}`);
}

test("Kozlov -3 uses about five percent of the plot for a 1.06 pp move", () => {
  const scale = oddsScale([1.581, 1.555]);
  const change = scale.fraction(1.555) - scale.fraction(1.581);
  assert.ok(change > 0.052 && change < 0.054);
});

test("same probability change has consistent height for favourites and longshots", () => {
  for (const start of [1, 20, 50, 70, 95]) {
    const odds = [100 / start, 100 / (start + 4)];
    const scale = oddsScale(odds);
    close(scale.fraction(odds[1]) - scale.fraction(odds[0]), 0.2);
    close(scale.fraction(odds[0]) - scale.fraction(odds[1]), -0.2);
  }
});

test("flat, empty and wide histories keep finite bounds and preserve extremes", () => {
  for (const prices of [[], [2], [2, 2], [1.001, 1.01], [40, 1000], [1, 2, 1000], [0, NaN, Infinity]]) {
    const scale = oddsScale(prices);
    assert.ok(scale.high - scale.low >= 20 - 1e-9 && scale.low >= 0 && scale.high <= 100);
    for (const price of prices.filter(p => Number.isFinite(p) && p >= 1)) {
      assert.ok(scale.fraction(price) >= -1e-9 && scale.fraction(price) <= 1 + 1e-9);
    }
  }
  close(oddsScale([2, 2]).fraction(2), 0.5);
  assert.ok(oddsScale([1.25, 4]).fraction(1.25) - oddsScale([1.25, 4]).fraction(4) > 0.8);
});
