import test from "node:test";
import assert from "node:assert/strict";
import { modelGrade } from "./model-grade.ts";

/** n bets over d days: the same profit every day plus a swing that goes up one day and down the next. */
const record = (settled, profit, days, swing) => ({ settled, profit, stake: settled, days: Array.from({ length: days }, (_, i) => ({ profit: profit / days + (i % 2 ? swing : -swing), settled: settled / days })) });
const g = (...a) => modelGrade(record(...a)).grade;

test("A needs 300 bets, profit, and the whole likely range above zero", () => {
  assert.equal(g(300, 45, 30, 1), "A");
  assert.equal(g(290, 45, 29, 1), "B");      // not enough bets
  assert.equal(g(300, 5, 30, 3), "B");       // profit, but the range crosses zero
});
test("B is 100 or more bets in profit, or a passed hidden test while there are fewer", () => {
  assert.equal(g(100, 4, 20, 2), "B");
  assert.equal(g(99, 20, 11, 1), "C");
  assert.equal(modelGrade({ settled: 0, profit: 0, stake: 0, days: [] }, "604 hidden matches").grade, "B");
  assert.equal(modelGrade(record(120, -2, 20, 1), "604 hidden matches").grade, "C");   // live bets take over at 100
  assert.equal(modelGrade(record(120, -12, 20, 1), "604 hidden matches").grade, "D");
});
test("D is a clear loss on 100 or more bets; about level is a C", () => {
  assert.equal(g(100, -4, 20, 1), "D");
  assert.equal(g(100, -2, 20, 2), "C");
  assert.equal(g(59, -14, 15, 1), "C");      // too early to say
});
test("without dated results a model is never an A, and without figures there is no grade", () => {
  assert.equal(modelGrade({ settled: 400, profit: 60, stake: 400, days: [] }).grade, "B");
  assert.equal(modelGrade({ settled: null, profit: null, stake: null, days: [] }), null);
});
test("stakes other than one unit are respected", () => assert.equal(modelGrade({ settled: 120, profit: -2.4, stake: 60, days: [] }).grade, "D"));
test("every grade says why in plain words", () => {
  for (const x of [modelGrade(record(300, 45, 30, 1)), modelGrade(record(50, 1, 10, 1)), modelGrade(record(100, -9, 20, 1)), modelGrade({ settled: 3, profit: 1, stake: 3, days: [] }, "604 hidden matches")]) { assert.ok(x.why.length > 15); assert.ok(!x.why.includes("\u2014")); }
  assert.match(modelGrade({ settled: 3, profit: 1, stake: 3, days: [] }, "604 hidden matches").why, /604 hidden matches/);
});
