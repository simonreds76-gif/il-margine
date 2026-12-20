import assert from "node:assert/strict";
import test from "node:test";
import { sequenceIndex, ordered, keyOf, groupByFixture, checkAt } from "./moves.ts";

const a = {
  sport: "football",
  event: "e1",
  kickoff: 3000,
  market: "totals",
  period: "full_time",
  side: "over",
  line: "2.25",
  kind: "price",
  poll: 100,
  received: 110,
  quoted: 90,
  book: "crown",
  drop: 8,
};
const b = { ...a, book: "sbobet", drop: 3, quoted: 85 };
const c = { ...a, book: "hkjc", poll: 600, received: 618, quoted: 500, drop: 5 };
const d = { ...c, event: "e2", kickoff: 2000, drop: 2 };

test("Newest uses the detection scan and breaks ties by largest drop", () => {
  const x = [a, d, c, b];
  assert.deepEqual(ordered(x, "newest"), [c, d, a, b]);
  assert.deepEqual(ordered(x, "largest"), [a, c, b, d]);
  assert.deepEqual(ordered(x, "soonest"), [d, a, c, b]);
  assert.deepEqual(x, [a, d, c, b]);
  assert.deepEqual(groupByFixture(ordered(x, "newest")), [[c, a, b], [d]]);
  assert.notEqual(keyOf(a), keyOf(b));
  assert.notEqual(keyOf(a), keyOf({ ...a, line: "2.5" }));
});
test("same scan ties, then a repeat and a new book, no sliding window", () => {
  const again = { ...a, poll: 200, received: 211, quoted: 170, drop: 2 };
  const end = { ...c, poll: 700, received: 716, book: "macau" };
  const next = { ...end, poll: 701, received: 719 };
  const idx = sequenceIndex([next, end, c, again, a, b]);
  const series = idx.get(c);
  assert.deepEqual(
    series.map((s) => s.move),
    [b, a, again, c, end],
  );
  assert.deepEqual(
    series.map((s) => s.role),
    ["Joint first", "Joint first", "Further drop", "Confirmed", "Confirmed"],
  );
  assert.deepEqual(
    series.map((s) => s.lag),
    [0, 0, 101, 508, 606],
  );
  assert.equal(idx.get(next).length, 1);
});
test("price increases, other selections and other periods cannot confirm a drop", () => {
  const rows = [
    a,
    ...Object.entries({
      market: "spread",
      period: "half",
      event: "other",
      kickoff: 3010,
      sport: "basketball",
      line: "2",
      side: "under",
      kind: "shift",
      drop: -3,
    }).map(([k, v]) => ({ ...b, [k]: v })),
  ];
  assert.equal(sequenceIndex(rows).get(a).length, 1);
  assert.equal(sequenceIndex(rows).get(rows.at(-1)), undefined);
});
test("check after save, retry when late and back off for stopped collectors", () => {
  assert.equal(checkAt(100, 200), 230);
  assert.equal(checkAt(240, 200), 300);
  assert.equal(checkAt(1000, 200), 1300);
  assert.equal(checkAt(150, null), 210);
});
