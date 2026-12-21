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
import { leagueInfo } from "./leagues.ts";
import { existsSync } from "node:fs";
test("flag labels stay league-specific, sport-specific and searchable", () => {
  const france = leagueInfo("football", "lg_T2X68DXK", "FraC");
  assert.equal(france.label, "France · Coupe de France");
  assert.deepEqual(france.flags, ["fr"]);
  assert.match(france.search, /FraC/);
  const nba = leagueInfo("basketball", "lg_CRYP3BPA", "NBA");
  assert.deepEqual(nba.flags, ["us", "ca"]);
  assert.ok(nba.flags.every((f) => existsSync("public/flags/" + f + ".png")));
  assert.equal(leagueInfo("football", "lg_WGY2R6XB", "FraU19").label, "France · U19");
  assert.equal(leagueInfo("football", "lg_CNBP3BPA", "Champions League").region, "Europe");
  for (const x of [
    leagueInfo("football", "lg_CRYP3BPA", "NBA"),
    leagueInfo("football", "lg_unknown", "NBA"),
    leagueInfo("football", "lg_T2X68DXK", "Other"),
  ]) {
    assert.deepEqual(x.flags, []);
    assert.equal(x.region, "");
  }
});
test("provider gaps are independent of observed ties and delayed arrivals", () => {
  const x = { ...c, quoted: 70 };
  const y = { ...c, book: "macau", quoted: 70 };
  const steps = sequenceIndex([a, b, x, y]).get(a);
  assert.deepEqual(
    steps.map((s) => s.quoteLag),
    [15, 20, 0, 0],
  );
  assert.deepEqual(
    steps.map((s) => s.lag),
    [0, 0, 508, 508],
  );
  assert.equal(steps[0].role, "Joint first");
  assert.equal(steps[2].role, "Confirmed");
});

import { matchGroups, chartIndex, chartPoints, seriesOf } from "./moves.ts";
test("newest match keeps its biggest drop, smaller markets expand under it", () => {
  const other = { ...d, poll: 400, drop: 11 };
  const win = { ...a, market: "1x2", side: "home", line: "", drop: 13 };
  const spread = { ...b, market: "asian_handicap", line: "-0.25", drop: 1 };
  const rise = { ...a, drop: -2, poll: 800 };
  const rows = [other, c, win, spread, rise];
  assert.deepEqual(matchGroups(rows, "review", 5, "newest"), [[win, c, spread], [other]]);
  assert.deepEqual(matchGroups(rows, "review", 12, "largest"), [[win, c, spread]]);
  assert.deepEqual(matchGroups(rows, "all", 5, "newest"), [[win, c, spread, rise], [other]]);
  assert.deepEqual(
    matchGroups([a, { ...a, kickoff: 3900 }, { ...a, sport: "basketball" }], "review", 5, "largest").length,
    3,
  );
});
test("charts preserve flats, drift and recovery, separate books and never bridge a gap", () => {
  const index = chartIndex([a, b], {
    0: [
      [1000, 2, 2000, 0],
      [3000, 1.8, 3000, 1],
      [4000, 1.95, 4000, 1],
      [5000, 1.65, 5000, 1],
      [7000, 2.1, 7000, 0],
      [4000000, 1.3, 4000000, 1],
    ],
  });
  const points = chartPoints(a, [], index.get(seriesOf(a)));
  assert.deepEqual(
    points.map((p) => p.price),
    [2, 2, 1.8, 1.95, 1.65, 2.1],
  );
  assert.deepEqual(
    points.map((p) => p.joined),
    [false, true, true, true, true, false],
  );
  for (const other of [b, { ...a, line: "2.5" }, { ...a, side: "under" }, { ...a, period: "half" }])
    assert.equal(index.has(seriesOf(other)), false);
  assert.deepEqual(chartPoints(a, [{ ...a, new: "2.05" }, b], undefined), [
    { t: 110000, price: 2.05, joined: false },
  ]);
});

test("missing pilot ticks are reinstated without joining through unknown periods", () => {
  const m = { ...a, received: 2, new: "1.90" };
  const points = chartPoints(
    m,
    [m, m],
    [
      [1000, 2, 1000, 0],
      [3000, 1.9, 3000, 1],
    ],
  );
  assert.deepEqual(
    points.map((p) => [p.t, p.price, p.joined]),
    [
      [1000, 2, false],
      [2000, 1.9, false],
      [3000, 1.9, false],
    ],
  );
});

test("All drops shows even small-only matches and excludes rises", () => {
  assert.deepEqual(matchGroups([b, d, { ...c, drop: -10 }], "drops", 5, "largest"), [[b], [d]]);
});

test("Review can hide final-minute drops and rank multi-book moves first", async () => {
  const { matchGroups, lateMove } = await import("./moves.ts");
  const late = { ...a, event: "late", kickoff: 400, received: 300, drop: 20 };
  const single = { ...a, event: "single", drop: 12 };
  const pair = [
    { ...a, event: "pair", drop: 6 },
    { ...a, event: "pair", book: "sbobet", poll: 400, received: 410, drop: 5 },
  ];
  const rows = [late, single, ...pair];
  assert.equal(lateMove(late), true);
  assert.equal(lateMove(single), false);
  const books = (m) => (m.event === "pair" ? 2 : 1);
  const plain = matchGroups(rows, "review", 5, "largest");
  assert.deepEqual(plain.map((g) => g[0].event), ["late", "single", "pair"]);
  const tuned = matchGroups(rows, "review", 5, "largest", { hideLate: true, books });
  assert.deepEqual(tuned.map((g) => g[0].event), ["pair", "single"]);
  // A hidden final-minute drop never leads a match that qualified earlier.
  const mixed = [{ ...pair[0], book: "hkjc", poll: 2890, received: 2900, drop: 20 }, ...pair];
  const lead = matchGroups(mixed, "review", 5, "largest", { hideLate: true, books })[0];
  assert.equal(lead[0].drop, 6);
  assert.equal(lead.length, 3);
});
