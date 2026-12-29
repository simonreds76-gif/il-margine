import assert from "node:assert/strict";
import test from "node:test";
import { sequenceIndex, ordered, keyOf, groupByFixture, checkAt, afterSignal, flickerOf } from "./moves.ts";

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

import { chartIndex, chartPoints, seriesOf } from "./moves.ts";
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

import { feed, lateMove, selectionLabel, bookOrder, nowOf, valueAt, coverage, timeScale, timeTicks } from "./moves.ts";

test("Newest leads each match with its latest drop and still knows the biggest", () => {
  const early = { ...a, market: "1x2", side: "home", line: "", drop: 13, quoted: 90 };
  const later = { ...a, book: "hkjc", poll: 600, received: 618, quoted: 500, drop: 5 };
  const wave = { ...later, book: "macau", quoted: 450, drop: 7 };
  const other = { ...a, event: "e2", kickoff: 2000, quoted: 300, drop: 11 };
  const rise = { ...a, drop: -2, quoted: 800 };
  const rows = [early, later, wave, other, rise];
  const newest = feed(rows, { view: "review", cutoff: 5, order: "newest" });
  assert.deepEqual(newest.map((e) => e.lead), [wave, other]);
  assert.equal(newest[0].latest, later);
  assert.equal(newest[0].biggest, early);
  assert.deepEqual(newest[0].moves, [later, wave, early]);
  const largest = feed(rows, { view: "review", cutoff: 5, order: "largest" });
  assert.deepEqual(largest.map((e) => e.lead), [early, other]);
  const soonest = feed(rows, { view: "review", cutoff: 5, order: "soonest" });
  assert.deepEqual(soonest.map((e) => e.lead), [other, early]);
  assert.deepEqual(feed(rows, { view: "review", cutoff: 12, order: "newest" }).map((e) => e.lead), [early]);
  assert.equal(feed(rows, { view: "all", cutoff: 5, order: "newest" })[0].lead, rise);
  assert.deepEqual(feed([b, { ...c, drop: -10 }], { view: "drops", cutoff: 5, order: "largest" })[0].moves, [b]);
});

test("the feed can skip final-minute drops and ask for two or more books", () => {
  const late = { ...a, event: "late", kickoff: 400, received: 300, drop: 20 };
  const single = { ...a, event: "single", drop: 12 };
  const pair = { ...a, event: "pair", drop: 6 };
  const rows = [late, single, pair];
  assert.equal(lateMove(late), true);
  const books = (m) => (m.event === "pair" ? 2 : 1);
  const o = { view: "review", cutoff: 5, order: "largest" };
  assert.deepEqual(feed(rows, o).map((e) => e.lead.event), ["late", "single", "pair"]);
  assert.deepEqual(feed(rows, { ...o, hideLate: true }).map((e) => e.lead.event), ["single", "pair"]);
  assert.deepEqual(feed(rows, { ...o, minBooks: 2, books }).map((e) => e.lead.event), ["pair"]);
});

test("selections read in betting words", () => {
  assert.equal(selectionLabel({ market: "1x2", side: "away", line: "" }), "Away win");
  assert.equal(selectionLabel({ market: "1x2", side: "draw", line: "" }), "Draw");
  assert.equal(selectionLabel({ market: "asian_handicap", side: "home", line: "-0.25" }), "Home -0.25");
  assert.equal(selectionLabel({ market: "totals", side: "under", line: "2.75" }), "Under 2.75");
  // One line per market, from the home side: the away side flips the sign.
  assert.equal(selectionLabel({ market: "asian_handicap", side: "away", line: "-0.75" }), "Away +0.75");
  assert.equal(selectionLabel({ market: "asian_handicap", side: "away", line: "0.75" }), "Away -0.75");
  assert.equal(selectionLabel({ market: "asian_handicap", side: "home", line: "0.75" }), "Home +0.75");
  assert.equal(selectionLabel({ market: "asian_handicap", side: "home", line: "0" }), "Home 0");
  assert.equal(selectionLabel({ market: "asian_handicap", side: "away", line: "0" }), "Away 0");
});

test("book order follows the provider's change time, one entry per book", () => {
  const again = { ...a, poll: 200, received: 211, quoted: 170, drop: 2 };
  const steps = sequenceIndex([a, b, again, c]).get(a);
  assert.deepEqual(
    bookOrder(steps).map((s) => [s.book, s.after]),
    [["sbobet", 0], ["crown", 5], ["hkjc", 415]],
  );
  assert.deepEqual(bookOrder(undefined), []);
});

test("latest odds are judged against the move", () => {
  const m = { ...a, old: "2.00", new: "1.80" };
  const at = (price) => nowOf(m, [{ t: 1, price: 2, joined: false }, { t: 2, price, joined: true }]).state;
  assert.deepEqual([at(1.8), at(1.7), at(1.9), at(2), at(2.1)], ["held", "shorter", "drifted", "reversed", "reversed"]);
  assert.equal(nowOf(m, []), null);
});

test("a series has a value only where its record is continuous", () => {
  const points = [
    { t: 10, price: 2, joined: false },
    { t: 20, price: 2, joined: true },
    { t: 20, price: 1.8, joined: true },
    { t: 50, price: 1.9, joined: false },
  ];
  assert.equal(valueAt(points, 15), 2);
  assert.equal(valueAt(points, 20), 1.8);
  assert.equal(valueAt(points, 30), null);
  assert.equal(valueAt(points, 50), 1.9);
  assert.equal(valueAt(points, 5), null);
  assert.deepEqual(coverage([points, [{ t: 15, price: 3, joined: false }, { t: 30, price: 3, joined: true }]]), [
    [10, 30],
    [50, 50],
  ]);
});

test("the time axis folds long gaps and keeps short ones", () => {
  const hour = 3600000;
  const cover = [
    [0, 2 * hour],
    [2.1 * hour, 3 * hour],
    [11 * hour, 12 * hour],
  ];
  const s = timeScale(cover, 0, 12 * hour);
  assert.equal(s.gaps.length, 1);
  assert.deepEqual([s.gaps[0].from, s.gaps[0].to], [3 * hour, 11 * hour]);
  assert.ok(Math.abs(s.gaps[0].x1 - s.gaps[0].x0 - 0.04) < 1e-9);
  assert.equal(s.x(0), 0);
  assert.ok(Math.abs(s.x(12 * hour) - 1) < 1e-9);
  assert.ok(Math.abs(s.x(2 * hour) - 0.48) < 1e-9);
  assert.ok(Math.abs(s.t(s.x(11.5 * hour)) - 11.5 * hour) < 1);
  let last = -1;
  for (let t = 0; t <= 12 * hour; t += hour / 4) {
    assert.ok(s.x(t) >= last);
    last = s.x(t);
  }
  const ticks = timeTicks(s, 0, 12 * hour);
  assert.ok(ticks.length >= 3 && ticks.every((k) => !(k.t > 3 * hour && k.t < 11 * hour)));
  const none = timeScale([], 0, hour);
  assert.equal(none.x(hour / 2), 0.5);
});

import { context } from "./moves.ts";
test("a drop is judged against the record: new low, plain drop or pullback", () => {
  const min = 60000;
  // 1.93 falls to 1.32, climbs to 2.15, then steps down to 2.04.
  const points = [
    { t: 0, price: 1.93, joined: false },
    { t: 30 * min, price: 1.32, joined: true },
    { t: 80 * min, price: 2.15, joined: true },
    { t: 100 * min, price: 2.04, joined: true },
  ];
  const move = (at, from, to) => ({ ...a, received: (at * min) / 1000, old: String(from), new: String(to), drop: (100 * (from - to)) / from });
  assert.equal(context(move(30, 1.93, 1.32), points).kind, "low");
  const back = context(move(100, 2.15, 2.04), points);
  assert.deepEqual([back.kind, back.earlier, back.first], ["pullback", 1.32, 1.93]);
  // Still below the level of an hour before, but not a new low.
  const mid = [...points.slice(0, 2), { t: 50 * min, price: 1.6, joined: true }, { t: 55 * min, price: 1.5, joined: true }];
  assert.equal(context(move(55, 1.6, 1.5), mid).kind, "drop");
  assert.equal(context(move(0, 2, 1.93), points), null);
  assert.equal(context({ ...move(30, 1.2, 1.32), drop: -10 }, points), null);
  const rows = [move(30, 1.93, 1.32), { ...move(100, 2.15, 2.04), event: "late-step" }];
  const pullback = (m) => context(m, points)?.kind === "pullback";
  assert.deepEqual(feed(rows, { view: "review", cutoff: 5, order: "newest", skip: pullback }).map((e) => e.lead.event), ["e1"]);
  assert.equal(feed(rows, { view: "drops", cutoff: 5, order: "newest", skip: pullback }).length, 2);
});

import { marketTag } from "./moves.ts";
test("half-time markets carry an HT tag", () => {
  assert.equal(marketTag("football", "1x2"), "1X2");
  assert.equal(marketTag("football", "1x2", "half_time"), "HT 1X2");
  assert.equal(marketTag("football", "asian_handicap", "half_time"), "HT AH");
  assert.equal(marketTag("basketball", "asian_handicap", "half_time"), "HT Spread");
  assert.equal(marketTag("basketball", "totals", "full_time"), "O/U");
});

import { reversedIn, outOfLine } from "./moves.ts";
test("a drop undone within minutes at the same book is a blip", () => {
  const s = 1000;
  // Macau on Bilbao: 1.85, 1.65 at 19:21:04, back to 1.81 58s later.
  const move = { ...a, book: "macau", received: 100, old: "1.85", new: "1.65", drop: 10.81 };
  const back = [
    { t: 0, price: 1.85, joined: false },
    { t: 100 * s, price: 1.65, joined: true },
    { t: 158 * s, price: 1.81, joined: true },
  ];
  assert.equal(reversedIn(move, back), 58);
  // Holds, or only gives back a little: not a blip.
  assert.equal(reversedIn(move, back.slice(0, 2)), null);
  assert.equal(reversedIn(move, [...back.slice(0, 2), { t: 158 * s, price: 1.7, joined: true }]), null);
  // Undone only after the window: a real move that later reversed.
  assert.equal(reversedIn(move, [...back.slice(0, 2), { t: 1000 * s, price: 1.84, joined: true }]), null);
  // A rise is never a blip.
  assert.equal(reversedIn({ ...move, drop: -3 }, back), null);
});

test("a drop far below every other book at that moment is out of line", () => {
  const s = 1000;
  const move = { ...a, book: "macau", received: 100, old: "1.85", new: "1.65", drop: 10.81 };
  const flat = (price) => [{ t: 0, price, joined: false }, { t: 200 * s, price, joined: true }];
  assert.equal(outOfLine(move, [flat(1.84), flat(1.87), flat(1.83)]), 9.8);
  assert.equal(outOfLine(move, [flat(1.66), flat(1.87)]), null);
  // One other book is not enough to call it.
  assert.equal(outOfLine(move, [flat(1.84)]), null);
  // Books with no record at that moment do not count.
  assert.equal(outOfLine(move, [flat(1.84), [{ t: 500 * s, price: 1.9, joined: false }]]), null);
});

test("the feed leaves out moves the caller marks to skip, in Drops only", () => {
  const blip = { ...a, event: "blip", drop: 11 };
  const real = { ...a, event: "real", drop: 6 };
  const skip = (m) => m.event === "blip";
  assert.deepEqual(feed([blip, real], { view: "review", cutoff: 5, order: "largest", skip }).map((e) => e.lead.event), ["real"]);
  assert.equal(feed([blip, real], { view: "all", cutoff: 5, order: "largest", skip }).length, 2);
});

import { steams } from "./moves.ts";
test("several books shortening together inside 15 minutes is one consensus move", () => {
  const min = 60;
  const base = { ...a, market: "1x2", line: "", side: "home", kickoff: 100000 };
  const step = (book, at, from, to, quoted = at - 5) => ({
    ...base,
    book,
    poll: at,
    received: at,
    quoted,
    old: String(from),
    new: String(to),
    drop: (100 * (from - to)) / from,
  });
  // Bilbao-like: four books from about 1.94 to 1.84 in five minutes, in small steps.
  const plan = {
    macau: [[0, 1.93, 1.88], [2 * min, 1.88, 1.84]],
    crown: [[1.7 * min, 1.91, 1.87], [3 * min, 1.87, 1.83]],
    sbobet: [[2.4 * min, 1.94, 1.87], [4.5 * min, 1.87, 1.84]],
    nova88: [[2.3 * min, 1.94, 1.91], [4 * min, 1.91, 1.85]],
    hkjc: [],
  };
  const t0 = 10000;
  const moves = [];
  const series = {};
  for (const [book, steps] of Object.entries(plan)) {
    const first = steps[0]?.[1] ?? 1.8;
    series[book] = [{ t: (t0 - 1800) * 1000, price: first, joined: false }];
    for (const [at, from, to] of steps) {
      moves.push(step(book, t0 + at, from, to));
      series[book].push({ t: (t0 + at) * 1000, price: to, joined: true });
    }
    series[book].push({ t: (t0 + 30 * min) * 1000, price: series[book].at(-1).price, joined: true });
  }
  const pointsOf = (_m, book) => series[book] ?? [];
  const found = steams(moves, pointsOf);
  assert.equal(found.length, 1);
  const s = found[0];
  assert.deepEqual(s.books.map((b) => b.book).sort(), ["crown", "macau", "nova88", "sbobet"]);
  assert.equal(s.first.book, "macau");
  assert.ok(s.median > 3.5 && s.median < 5.5, String(s.median));
  assert.equal(s.end, (t0 + 4.5 * min) * 1000);

  // One book alone, however big, is not a consensus move.
  assert.equal(steams([step("macau", t0, 1.85, 1.65)], (_m, b) => (b === "macau" ? [{ t: (t0 - 1800) * 1000, price: 1.85, joined: false }, { t: t0 * 1000, price: 1.65, joined: true }] : [])).length, 0);

  // Three books each down only 1% is noise.
  const small = ["macau", "crown", "sbobet"].map((b, i) => step(b, t0 + i * 30, 2.0, 1.98));
  const flat = () => [{ t: (t0 - 1800) * 1000, price: 2.0, joined: false }, { t: (t0 + 60) * 1000, price: 1.98, joined: true }];
  assert.equal(steams(small, () => flat()).length, 0);
});

test("two waves an hour apart are two consensus moves", () => {
  const base = { ...a, market: "1x2", line: "", side: "home", kickoff: 100000 };
  const moves = [];
  const series = {};
  for (const book of ["macau", "crown", "sbobet"]) series[book] = [{ t: 0, price: 2.2, joined: false }];
  for (const [t, from, to] of [[1000, 2.2, 2.05], [4600, 2.05, 1.9]])
    for (const [i, book] of ["macau", "crown", "sbobet"].entries()) {
      const at = t + i * 40;
      moves.push({ ...base, book, poll: at, received: at, quoted: at, old: String(from), new: String(to), drop: (100 * (from - to)) / from });
      series[book].push({ t: at * 1000, price: to, joined: true });
    }
  const found = steams(moves, (_m, b) => series[b] ?? []);
  assert.equal(found.length, 2);
  assert.ok(found.every((s) => s.books.length === 3));
});

import { tallyOf } from "./moves.ts";
test("the first-mover tally counts leads, follows and the typical delay", () => {
  const wave = (lead, rest) => ({
    books: [
      { book: lead, first: { quoted: 100 } },
      ...rest.map(([book, after]) => ({ book, first: { quoted: 100 + after } })),
    ],
    first: { quoted: 100 },
  });
  const t = tallyOf([wave("macau", [["crown", 20], ["m8bet", 60]]), wave("macau", [["crown", 40], ["nova88", 10]]), wave("crown", [["macau", 30], ["m8bet", 90]])]);
  assert.equal(t.waves, 3);
  assert.deepEqual(t.books[0], { book: "macau", led: 2, followed: 1, lag: 30 });
  assert.deepEqual(t.books[1], { book: "crown", led: 1, followed: 2, lag: 30 });
  assert.deepEqual(t.books.find((b) => b.book === "m8bet"), { book: "m8bet", led: 0, followed: 2, lag: 75 });
});

test("After a signal: every book's odds then and now, and what moved since", () => {
  const signal = { ...a, book: "m8bet", received: 1000, quoted: 900, old: "2.69", new: "2.37", kickoff: 9000 };
  const at = (t, price, joined = true) => ({ t: t * 1000, price, joined });
  const series = [
    { book: "m8bet", points: [at(100, 2.69, false), at(1000, 2.37), at(1400, 2.37)] },
    { book: "nova88", points: [at(100, 2.72, false), at(1100, 2.6), at(1200, 2.5), at(1300, 2.65), at(1400, 2.65)] },
    // Changed after the signal, and both came in with the same scan.
    { book: "sbobet", points: [at(100, 2.6, false), at(1000, 2.5), at(1400, 2.5)] },
    // Changed before the signal, and only the next scan brought it.
    { book: "macau", points: [at(100, 2.8, false), at(1100, 2.4), at(1400, 2.4)] },
    // Not on the line yet when the signal came.
    { book: "hkjc", points: [at(1200, 2.4, false), at(1400, 2.4)] },
    { book: "crown", points: [] },
  ];
  const nova = { ...signal, book: "nova88", received: 1100, quoted: 1090, old: "2.72", new: "2.6" };
  const moves = [
    signal,
    { ...signal, book: "sbobet", quoted: 930, old: "2.6", new: "2.5" },
    { ...signal, book: "macau", quoted: 880, received: 1100, old: "2.8", new: "2.4" },
    nova,
    { ...nova, received: 1200, quoted: 1190, old: "2.6", new: "2.5" },
    { ...nova, received: 1300, quoted: 1290, old: "2.5", new: "2.65" },
    { ...nova, line: "3", received: 1250, quoted: 1240 },
    { ...nova, line: "3", received: 900, quoted: 890 },
  ];
  const after = afterSignal(signal, series, moves);
  assert.equal(after.until, 1400000);
  assert.deepEqual(after.books, [
    { book: "m8bet", then: 2.37, now: 2.37, low: 2.37, high: 2.37, moves: 0 },
    { book: "nova88", then: 2.72, now: 2.65, low: 2.5, high: 2.72, moves: 3 },
    { book: "sbobet", then: 2.6, now: 2.5, low: 2.5, high: 2.6, moves: 1 },
    { book: "macau", then: 2.4, now: 2.4, low: 2.4, high: 2.4, moves: 0 },
    { book: "hkjc", then: null, now: 2.4, low: 2.4, high: 2.4, moves: 0 },
  ]);
  assert.equal(after.own, 4);
  assert.equal(after.other, 1);
  assert.deepEqual(after.list.map((m) => m.quoted), [1290, 1240, 1190, 1090, 930]);
  assert.equal(afterSignal({ ...signal, kind: "shift" }, series, moves), null);
});

test("A drop that only returns to odds the book had minutes ago is a flicker", () => {
  const drop = { ...a, book: "m8bet", received: 1000, old: "2.69", new: "2.37", drop: 11.9 };
  const at = (t, price, joined = true) => ({ t: t * 1000, price, joined });
  const flick = [at(100, 2.37, false), at(940, 2.37), at(945, 2.72), at(1000, 2.37)];
  assert.equal(flickerOf(drop, flick), 60);
  // The same odds an hour ago are not a flicker, nor are lower ones now.
  assert.equal(flickerOf(drop, [at(100, 2.37, false), at(200, 2.72), at(1000, 2.37)]), null);
  assert.equal(flickerOf(drop, [at(100, 2.72, false), at(900, 2.6), at(1000, 2.37)]), null);
  assert.equal(flickerOf({ ...drop, drop: -11.9 }, flick), null);
  assert.equal(flickerOf(drop, undefined), null);
});
