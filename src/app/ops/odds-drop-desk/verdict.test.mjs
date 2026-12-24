import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fair, GRACE, lastScan, marketAt, opportunity, round, standing, V3_EDGE, verdict, waves } from "./verdict.ts";

// Inputs and answers of the lab's own Python functions. See docs/odds-drop-desk.md.
const lab = JSON.parse(readFileSync(new URL("./verdict-cases.json", import.meta.url), "utf8"));
// Same shape, same words, and numbers equal to the last few digits a computer keeps.
function same(got, want, where) {
  if (typeof want === "number") return assert.ok(Math.abs(got - want) <= 1e-9 * Math.max(1, Math.abs(want)), where + ": " + got + " is not " + want);
  if (want === null || typeof want !== "object") return assert.equal(got, want, where);
  assert.deepEqual(Object.keys(got).sort(), Object.keys(want).sort(), where);
  for (const k of Object.keys(want)) same(got[k], want[k], where + "." + k);
}
const run = {
  fair: ([prices, method]) => fair(prices, method),
  last_scan: ([scans, t]) => lastScan(scans, t),
  standing: ([runs, t, seen]) => standing(runs, t, GRACE, seen),
  market_at: ([books, market, side, t, scans]) => marketAt(books, market, side, t, GRACE, scans),
  opportunity: (offers) => opportunity(offers),
  verdict: ([opp, period, seconds, moved, bar]) => verdict(opp, period, seconds, moved, bar),
  waves: (moves) => waves(moves).map((w) => ({ ...w, books: w.books.map((b) => [b.book, b.after, b.change, b.price]) })),
  board: ([books, market, side, period, kickoff, t, moved, scans, bar]) => {
    const o = opportunity(marketAt(books, market, side, t, GRACE, scans));
    return o && { ...verdict(o, period, kickoff - t, moved, bar), book: o.book, odds: o.odds, books: o.books };
  },
};
for (const [kind, answer] of Object.entries(run))
  test(kind + ": the same answer as the lab's Python at " + lab.commit + " on every case", () => {
    assert.ok(lab[kind].length >= 5);
    lab[kind].forEach((c, i) => same(answer(c.in), c.out, `${kind} ${i} (${c.name})`));
  });
test("the cases cover every verdict, every grade and the lab's own tests", () => {
  assert.equal(lab.commit, "2c86745");
  const calls = new Set(lab.verdict.map((c) => c.out.verdict + c.out.grade));
  assert.deepEqual([...calls].sort(), ["BetA", "BetB", "SkipD", "WatchC"]);
  for (const [kind, name] of [["fair", "FairTests"], ["standing", "BoardTests"], ["market_at", "BoardTests"], ["opportunity", "BoardTests"], ["verdict", "VerdictTests"], ["last_scan", "OnTheLineTests"], ["standing", "OnTheLineTests"], ["market_at", "OnTheLineTests"], ["board", "OnTheLineTests v3"], ["board", "ThinTests v3"]])
    assert.ok(lab[kind].some((c) => c.name.startsWith(name)), kind);
});
test("v2 drops the Bet that v1 called on a line the best book had left", () => {
  const at = (rule) => lab.board.find((c) => c.name === `OnTheLineTests ${rule}: 60 seconds after the move`);
  assert.deepEqual([at("v1").out.verdict, at("v1").out.book], ["Bet", "hkjc"]);
  assert.deepEqual([at("v2").out.verdict, at("v2").out.books], ["Skip", 3]);
});
test("v3 needs 2% above fair where v2 needed 1%, and changes nothing else", () => {
  assert.equal(V3_EDGE, 0.02);
  const at = (rule) => lab.board.find((c) => c.name === `ThinTests ${rule}: 60 seconds after the move`).out;
  const { verdict: was, grade: g2, minimum: m2, reason: r2, ...before } = at("v2");
  const { verdict: is, grade: g3, minimum: m3, reason: r3, ...after } = at("v3");
  assert.deepEqual([was, g2, is, g3], ["Bet", "B", "Watch", "C"]);
  assert.deepEqual(after, before);
  assert.ok(after.edge > 1 && after.edge < 2 && m3 > m2 && r2 !== r3);
  assert.match(r3, /^Best odds are under 2% above fair\. Bet only at /);
});
test("rounding follows Python: an exact half goes to the even digit", () => {
  for (const [x, digits, want] of [[0.25, 1, 0.2], [0.75, 1, 0.8], [-0.25, 1, -0.2], [2.5, 0, 2], [3.5, 0, 4], [0.0625, 3, 0.062], [2.675, 2, 2.67], [1.005, 2, 1], [6.25, 1, 6.2]])
    assert.equal(round(x, digits), want, x + "");
});
test("no reason says quote", () => {
  for (const c of lab.verdict) assert.doesNotMatch(verdict(...c.in).reason, /quote/i);
});
