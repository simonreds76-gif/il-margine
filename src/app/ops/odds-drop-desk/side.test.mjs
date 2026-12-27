import assert from "node:assert/strict";
import test from "node:test";
import { sideLeague } from "./leagues.ts";
import { bookIds, leadOf, pickOf, sideItems, stakeOf, ticksOf } from "./side.ts";

const line = (over = {}) => ({
  line: 9.5, opened: 100, seen: 900, changed: 500, current: true,
  open: [2.1, 1.75], now: [1.9, 1.92], fair: [0.454, 0.503],
  books: { paddypower: { over: [[400, 2.0]] }, pinnacle: { over: [[100, 2.1], [500, 1.9]], under: [[100, 1.75], [500, 1.92]] } },
  ...over,
});
const row = (over = {}) => ({
  id: "p1", home: "Inter", away: "Roma", league: "Italy - Serie A", kickoff: 5000, market: "corners",
  opened: 100, seen: 900, main: [9.5, 10], lead: 9.5, max: 500, lines: [line({ line: 9, fair: [0.6, 0.6] }), line()], ...over,
});
const all = { market: "", sort: "largest", upcoming: true, query: "", league: "", least: 0 };

test("the headline is the side that got shorter on the lead line, with its drop in % and pp", () => {
  const over = leadOf(row());
  assert.deepEqual([over.side, over.line.line, over.open, over.now], ["over", 9.5, 2.1, 1.9]);
  assert.equal(over.drop.toFixed(1), "9.5");
  assert.equal(over.pp.toFixed(1), "4.9");
  const under = leadOf(row({ lines: [line({ open: [1.9, 1.92], now: [2.1, 1.75], fair: [0.503, 0.454] })] }));
  assert.deepEqual([under.side, under.now, under.pp.toFixed(1)], ["under", 1.75, "4.9"]);
  assert.ok(pickOf(line(), "under").drop < 0);
});
test("filters and order", () => {
  const rows = [
    row(),
    row({ id: "p2", market: "cards", kickoff: 2000, league: "Spain - La Liga", home: "Betis" }),
    row({ id: "p3", kickoff: 50 }),
    row({ id: "p4", kickoff: 9000, lines: [line({ fair: [0.5, 0.505], changed: 800 })] }),
  ];
  const ids = (f, now = 1000) => sideItems(rows, { ...all, ...f }, now).map((r) => r.id);
  assert.deepEqual(ids({}), ["p2", "p1", "p4"]);
  assert.deepEqual(ids({ sort: "newest" }), ["p4", "p2", "p1"]);
  assert.deepEqual(ids({ sort: "soonest" }), ["p2", "p1", "p4"]);
  assert.deepEqual(ids({ least: 1 }), ["p2", "p1"]);
  assert.deepEqual(ids({ market: "cards" }), ["p2"]);
  assert.deepEqual(ids({ query: "la liga" }), ["p2"]);
  assert.deepEqual(ids({ league: "Italy - Serie A", upcoming: false }), ["p3", "p1", "p4"]);
});
test("the graph holds the odds to the last reading", () => {
  assert.deepEqual(ticksOf([[100, 2.1], [500, 1.9]], 900), [
    { t: 100000, price: 2.1, joined: false }, { t: 500000, price: 1.9, joined: true }, { t: 900000, price: 1.9, joined: true },
  ]);
  assert.equal(ticksOf([[100, 2.1]], 0).length, 1);
  assert.deepEqual(ticksOf(undefined, 900), []);
});
test("Pinnacle comes first", () => assert.deepEqual(bookIds(line()), ["pinnacle", "paddypower"]));
test("a league with its country's flag, or as it came", () => {
  assert.deepEqual(sideLeague("Italy - Serie B"), { flags: ["it"], label: "Italy · Serie B" });
  assert.deepEqual(sideLeague("Turkey - Super League"), { flags: ["tr"], label: "Turkey · Super League" });
  assert.deepEqual(sideLeague("Premier League"), { flags: [], label: "Premier League" });
  assert.deepEqual(sideLeague("AFC - Champions League Elite").flags, []);
});
test("the biggest stake, with the opening one when it changed", () => {
  assert.deepEqual(stakeOf(row()), { was: null, now: "500", up: false });
  assert.deepEqual(stakeOf(row({ max: 2500, currency: "USD", stakes: [[100, 500], [500, 2500]] })), { was: "$500", now: "$2,500", up: true });
  assert.deepEqual(stakeOf(row({ max: 100, currency: "SEK", stakes: [[100, 250], [500, 100]] })), { was: "SEK 250", now: "SEK 100", up: false });
  assert.equal(stakeOf(row({ max: null })), null);
});
