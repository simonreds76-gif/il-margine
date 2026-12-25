import assert from "node:assert/strict";
import test from "node:test";

import { gradeOf, ladderOf, readSnapshot, rowsFor } from "./picks.ts";

const read = "2026-12-26T10:00:00Z";
const pick = (id, chance, odds, extra = {}) => {
  const list = Object.entries(odds).map(([book, o]) => ({ book, odds: o, read, old: false }));
  const best = Math.max(...Object.values(odds));
  const ev = best * chance - 1;
  return { id, match: "m1", pid: id, player: id, club: "Everton", market: "shots", line: 0.5, boost: false, best, books: list.filter((o) => o.odds === best).map((o) => o.book), odds: list, chance, fair: 1 / chance, ev, grade: gradeOf(ev), take: 1.05 / chance, start: 0.9, expected: 1, matchup: 2, zone: 5, rate: 1, mins: 80, first: { at: read, odds: best }, ...extra };
};
const all = { grade: "all", match: "all", market: "all", book: "all", search: "" };
const snapshot = {
  version: 1, at: read, made: read, tested: {}, reads: { Grosvenor: read, Bet365: read },
  matches: [{ id: "m1", kickoff: "2026-12-26T15:00:00Z", league: "Premier League", home: "Everton", away: "Sunderland", teams: "expected", priced: [] }],
  picks: [pick("small", 0.5, { Grosvenor: 2.12 }), pick("big", 0.5, { Grosvenor: 2.5, Bet365: 2.12 }), pick("boosted", 0.5, { Grosvenor: 2.3, Bet365: 2.6 }, { boost: true, best: 2.3, books: ["Grosvenor"], ev: 0.15, grade: "B" })],
};

test("best value first, and the default view hides small edges", () => {
  assert.deepEqual(rowsFor(snapshot, all).map((r) => r.id), ["big", "boosted", "small"]);
  assert.deepEqual(rowsFor(snapshot, { ...all, grade: "AB" }).map((r) => r.id), ["big", "boosted"]);
  assert.deepEqual(rowsFor(snapshot, { ...all, grade: "A" }).map((r) => r.id), ["big"]);
});

test("one bookmaker: value and grade are worked out again at its own odds", () => {
  const [row, ...rest] = rowsFor(snapshot, { ...all, book: "Bet365" });
  assert.equal(rest.length, 0, "a Bench Boost pick is never offered at another bookmaker");
  assert.deepEqual([row.id, row.shownOdds, row.shownGrade, row.shownBooks], ["big", 2.12, "C", ["Bet365"]]);
  assert.ok(Math.abs(row.shownEv - 0.06) < 1e-9);
});

test("odds that are too old are not used", () => {
  const old = { ...snapshot, picks: [pick("x", 0.5, { Bet365: 2.6 })] };
  old.picks[0].odds[0].old = true;
  assert.deepEqual(rowsFor(old, { ...all, book: "Bet365" }), []);
});

test("a broken file is an error, never an empty board", () => {
  assert.equal(readSnapshot(JSON.stringify(snapshot)).picks.length, 3);
  assert.throws(() => readSnapshot("{}"));
  assert.throws(() => readSnapshot(JSON.stringify({ ...snapshot, matches: [] })));
});

test("every line of a player: gaps stay visible, and old files simply have none", () => {
  const rung = (market, line, ev) => ({ market, line, chance: 0.5, fair: 2, best: 2, books: ["Bet365"], ev });
  const s = { ...snapshot, ladders: { "m1|big": [rung("tackles", 0.5, -0.3), rung("shots", 2.5, 0.1), rung("shots", 0.5, -0.1)] } };
  const lines = ladderOf(s, { match: "m1", pid: "big" });
  assert.deepEqual(lines.map((l) => [l.market, l.rungs.map((r) => r?.ev ?? null)]), [["shots", [-0.1, null, 0.1]], ["tackles", [-0.3]]]);
  assert.deepEqual(ladderOf(snapshot, { match: "m1", pid: "big" }), []);
});
