import assert from "node:assert/strict";
import test from "node:test";

import { gradeOf, ladderOf, middleNote, positionLine, readSnapshot, rowsFor, shownNames } from "./picks.ts";

const read = "2026-12-26T10:00:00Z";
const pick = (id, chance, odds, extra = {}) => {
  const list = Object.entries(odds).map(([book, o]) => ({ book, odds: o, read, old: false }));
  const best = Math.max(...Object.values(odds));
  const ev = best * chance - 1;
  return { id, match: "m1", pid: id, player: id, club: "Everton", market: "shots", line: 0.5, boost: false, best, books: list.filter((o) => o.odds === best).map((o) => o.book), odds: list, chance, fair: 1 / chance, ev, grade: gradeOf(ev, best), take: 1.05 / chance, start: 0.9, expected: 1, matchup: 2, zone: 5, rate: 1, mins: 80, first: { at: read, odds: best }, ...extra };
};
const all = { grade: "all", match: "all", market: "all", book: "all", search: "" };
const snapshot = {
  version: 1, at: read, made: read, tested: {}, reads: { Grosvenor: read, Bet365: read },
  matches: [{ id: "m1", kickoff: "2026-12-26T15:00:00Z", league: "Premier League", home: "Everton", away: "Sunderland", teams: "expected", priced: [] }],
  picks: [pick("small", 0.5, { Grosvenor: 2.12 }), pick("big", 0.5, { Grosvenor: 2.5, Bet365: 2.12 }), pick("boosted", 0.5, { Grosvenor: 2.3, Bet365: 2.6 }, { boost: true, best: 2.3, books: ["Grosvenor"], ev: 0.15, grade: "B" })],
};

import { bookmakerFor, categoryFor, oddsAt, postedTip, readForm, selectionFor, unitsFor } from "./post.ts";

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

test("a signal becomes a tip in the site's wording, with odds that follow the bookmaker", () => {
  const books = [{ id: 1, name: "bet365" }, { id: 5, name: "Betfair" }, { id: 21, name: "Grosvenor Sport" }, { id: 12, name: "BetVictor" }];
  assert.equal(selectionFor({ market: "shots_on_target", line: 1.5 }), "Over 1.5 Shots on Target");
  assert.equal(selectionFor({ market: "fouls_committed", line: 0.5 }), "Over 0.5 Fouls");
  assert.deepEqual(["A", "B", "C"].map(unitsFor), ["0.75", "0.5", "0.25"]);
  assert.deepEqual(["Premier League", "Cup"].map(categoryFor), ["pl", "other"]);
  assert.deepEqual(["Bet365", "Betfair Sportsbook", "Grosvenor", "LiveScore Bet"].map((b) => bookmakerFor(books, b)?.id), [1, 5, 21, undefined]);
  const p = { boost: false, best: 3, odds: [{ book: "Bet365", odds: 3, old: false }, { book: "BetVictor", odds: 2.5, old: true }] };
  assert.deepEqual(["1", "12", "5"].map((id) => oddsAt(p, books, id)), [3, undefined, undefined]);
});

test("a tip that is up is found with or without accents, and bad numbers cannot be posted", () => {
  const base = { event: "A vs B", player: "Joško Gvardiol", category: "pl", date: "2026-12-26", known: true };
  const up = [{ event: "A vs B", player: "Josko Gvardiol", selection: "Over 1.5 Fouls ", odds: 3.25, stake: 0.75, match_date: "2026-12-26" }];
  assert.equal(postedTip(up, base, "Over 1.5 Fouls"), up[0]);
  assert.equal(postedTip(up, base, "Over 0.5 Shots"), undefined);
  assert.equal(postedTip(up, { ...base, date: "2026-12-27" }, "Over 1.5 Fouls"), undefined);
  assert.deepEqual(readForm("3,25", "0.5", "12"), { odds: 3.25, stake: 0.5, bookmaker_id: 12 });
  for (const bad of [["", "0.5", "1"], ["1", "0.5", "1"], ["3", "0", "1"], ["3", "50", "1"], ["3", "0.5", ""], ["x", "1", "1"]]) assert.equal(readForm(...bad), null);
});

test("5% of value is a B at 2.00 or shorter, and a C above that", () => {
  assert.deepEqual([gradeOf(0.05, 1.4), gradeOf(0.05, 2), gradeOf(0.05, 2.01), gradeOf(0.1, 3), gradeOf(0.2, 1.8)], ["B", "B", "C", "B", "A"]);
});

test("a line he rarely beats is never an A, at any bookmaker", () => {
  assert.deepEqual([gradeOf(0.3, 4, true), gradeOf(0.12, 4, true), gradeOf(0.06, 4, true), gradeOf(0.06, 1.9, true), gradeOf(0.3, 4)], ["B", "B", "C", "B", "A"]);
  const s = { ...snapshot, picks: [pick("few", 0.5, { Bet365: 2.6 }, { rare: true, landed: [4, 20], grade: "B" }), pick("often", 0.5, { Bet365: 2.6 }, { rare: false, landed: [9, 20] })] };
  assert.deepEqual(rowsFor(s, { ...all, book: "Bet365" }).map((r) => [r.id, r.shownGrade]), [["few", "B"], ["often", "A"]]);
  assert.deepEqual(rowsFor(s, { ...all, grade: "A" }).map((r) => r.id), ["often"]);
});

test("shots and shots on target of one player are one tip, also at a chosen bookmaker", () => {
  const sot = { pid: "x", market: "shots_on_target" };
  const s = { ...snapshot, picks: [
    pick("shots", 0.5, { Bet365: 2.6, Grosvenor: 2.3 }, { pid: "x" }),
    pick("sot", 0.5, { Bet365: 2.4, Grosvenor: 2.5 }, { ...sot, grade: "C", second: true }),
    pick("fouls", 0.5, { Bet365: 2.5 }, { pid: "x", market: "fouls_committed" }),
  ] };
  const grades = (f) => rowsFor(s, { ...all, ...f }).map((r) => [r.id, r.shownGrade, !!r.second]);
  assert.deepEqual(grades({}), [["shots", "A", false], ["sot", "C", true], ["fouls", "A", false]]);
  assert.deepEqual(grades({ grade: "AB" }), [["shots", "A", false], ["fouls", "A", false]]);
  assert.deepEqual(grades({ book: "Grosvenor" }), [["sot", "A", false], ["shots", "C", true]], "there the other one has more value");
  assert.deepEqual(grades({ book: "Grosvenor", market: "shots" }), [["shots", "C", true]], "a filter never brings the second one back");
  const only = { ...s, picks: [pick("shots", 0.5, { Bet365: 2.6 }, { pid: "x" }), pick("sot", 0.5, { Grosvenor: 2.5 }, { ...sot, grade: "C", second: true })] };
  assert.deepEqual(rowsFor(only, { ...all, book: "Grosvenor" }).map((r) => [r.id, r.shownGrade]), [["sot", "A"]], "alone at this bookmaker it is a tip");
});

test("a player who may not start is no better than a B at any bookmaker", () => {
  const s = { ...snapshot, picks: [pick("maybe", 0.5, { Bet365: 2.6 }, { doubt: true, grade: "B" })] };
  assert.deepEqual(rowsFor(s, { ...all, book: "Bet365" }).map((r) => r.shownGrade), ["B"]);
});

test("tonight's position comes with his own record there", () => {
  const role = { name: "left back or wing back", moved: true, last: [4, 6, 2], over: 2 };
  assert.equal(positionLine(role), "Position tonight: left back or wing back, not his usual one. There he beat this line in 2 of 3 starts: 4, 6, 2.");
  assert.equal(positionLine({ name: "striker", moved: false, last: [], over: 0 }), "Position tonight: striker. No starts there in our team sheets yet.");
  const s = readSnapshot(JSON.stringify({ ...snapshot, picks: [pick("a", 0.5, { Bet365: 2.6 }, { role })] }));
  assert.deepEqual(rowsFor(s, all)[0].role, role);
});

test("a price checked by hand says when it was checked", () => {
  const [row] = rowsFor({ ...snapshot, picks: [pick("x", 0.5, { Bet365: 2.6, Coral: 2.6 })] }, all);
  row.odds[0].checked = true;
  assert.equal(shownNames(row, () => "16:46"), "Bet365 (checked 16:46), Coral");
});

test("the middle price of the others is shown with the gap to the price we name", () => {
  const p = { mid: 3.6, mids: 9 };
  assert.equal(middleNote({ ...p, shownOdds: 5.25 }), "Others 3.60 in the middle (9), ours 46% higher");
  assert.equal(middleNote({ ...p, shownOdds: 3.4 }), "Others 3.60 in the middle (9)");
  // Fewer than three others, or a file saved before the middle price existed.
  assert.equal(middleNote({ mid: null, mids: 2, shownOdds: 5 }), null);
  assert.equal(middleNote({ shownOdds: 5 }), null);
});
