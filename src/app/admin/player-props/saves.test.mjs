import assert from "node:assert/strict";
import test from "node:test";

import { rowsFor, savesRecord, withSaves } from "./picks.ts";
import { selectionFor, unitsFor } from "./post.ts";

const now = Date.parse("2026-12-29T10:10:00Z");
const row = (extra) => ({
  generated_at: "2026-12-29T10:00:30Z", event_id: "7", match_date: "2026-12-29", kickoff_at: "2026-12-29T19:30:00Z", league: "epl",
  home_team: "Hull City", away_team: "Leeds United", team: "Leeds United", opponent: "Hull City", goalkeeper: "James Trafford", bookmaker: "Grosvenor",
  line: "2.5", side: "over", odds_decimal: "2.1000", model_mean: "2.7449", model_probability: "0.5028", fair_odds: "1.989", edge: "0.0559",
  lineup_status: "predicted_starter", captured_at: "2026-12-29T09:59:09+00:00", candidate_status: "eligible_shadow", blockers: "", strongest_for_fixture: "yes", ...extra,
});
const base = () => ({
  version: 1, at: "2026-12-29T09:39:00Z", made: null, tested: {}, reads: { Grosvenor: "2026-12-29T09:38:00Z" }, picks: [], ladders: { "9|1": [] },
  matches: [{ id: "9", kickoff: "2026-12-29T19:30:00Z", league: "Premier League", home: "Hull City", away: "Leeds United", teams: "expected", priced: [] }],
});
const all = { grade: "all", match: "all", market: "all", book: "all", search: "" };
const same = (a, b) => a === b;

test("a saves pick joins the list in the same match, graded by the same rule", () => {
  const s = withSaves(base(), [row(), row({ line: "1.5", odds_decimal: "1.38", model_probability: "0.7337", candidate_status: "value_ladder", strongest_for_fixture: "no" })], [], now, same);
  assert.equal(s.matches.length, 1);
  const [r] = rowsFor(s, all);
  assert.deepEqual([r.match, r.player, r.club, r.market, r.line, r.shownOdds, r.shownGrade, r.start], ["9", "James Trafford", "Leeds United", "saves", 2.5, 2.1, "C", null]);
  assert.ok(Math.abs(r.shownEv - (2.1 * 0.5028 - 1)) < 1e-9);
  assert.equal(selectionFor(r), "Over 2.5 Saves");
  assert.deepEqual(["A", "B", "C"].map((g) => unitsFor(g, "saves")), ["0.5", "0.5", ""], "an A in saves has not earned a bigger stake");
  assert.deepEqual(s.ladders[`9|${r.pid}`].map((x) => x.line), [1.5, 2.5]);
  assert.ok(s.ladders["9|1"], "the other players keep their lines");
  assert.equal(rowsFor(s, { ...all, market: "saves" }).length, 1);
});

test("the best odds come from every bookmaker on that line, and grades follow them", () => {
  const s = withSaves(base(), [row(), row({ bookmaker: "Unibet", odds_decimal: "2.45", strongest_for_fixture: "no" })], [], now, same);
  const [r] = rowsFor(s, all);
  assert.deepEqual([r.shownOdds, r.shownBooks, r.shownGrade], [2.45, ["Unibet"], "A"]);
  assert.deepEqual(rowsFor(s, { ...all, book: "Grosvenor" }).map((x) => x.shownGrade), ["C"]);
});

test("odds read more than three hours ago are shown as old and never lead the pick", () => {
  const s = withSaves(base(), [row(), row({ bookmaker: "Unibet", odds_decimal: "2.45", captured_at: "2026-12-29T04:00:00Z", strongest_for_fixture: "no" })], [], now, same);
  const [r] = rowsFor(s, all);
  assert.deepEqual([r.shownOdds, r.odds.find((o) => o.book === "Unibet").old], [2.1, true]);
  assert.deepEqual(withSaves(base(), [row({ captured_at: "2026-12-29T04:00:00Z" })], [], now, same).picks, []);
});

test("blocked, started, under or weak rows are never offered", () => {
  for (const bad of [{ candidate_status: "blocked" }, { candidate_status: "value_ladder" }, { kickoff_at: "2026-12-29T10:00:00Z" }, { side: "under" }, { strongest_for_fixture: "no" }, { model_probability: "" }, { odds_decimal: "2.05" }])
    assert.deepEqual(withSaves(base(), [row(bad)], [], now, same).picks, [], JSON.stringify(bad));
});

test("once the model has its bet in a match, only that bet is shown", () => {
  const held = { event_id: "7", goalkeeper: "James Trafford", line: "2.5", odds_decimal: "2.1700", created_at: "2026-12-28T11:54:34Z", status: "pending" };
  const other = row({ line: "3.5", odds_decimal: "2.9", model_probability: "0.40" });
  const s = withSaves(base(), [other, row({ strongest_for_fixture: "no" })], [held], now, same);
  assert.deepEqual(s.picks.map((p) => [p.line, p.first.odds]), [[2.5, 2.17]]);
  assert.deepEqual(withSaves(base(), [other], [held], now, same).picks, []);
});

test("a match we do not have yet is added, with a confirmed keeper marked as starting", () => {
  const s = withSaves({ ...base(), matches: [] }, [row({ lineup_status: "confirmed_starter" })], [], now, same);
  assert.deepEqual([s.matches[0].home, s.matches[0].league, s.matches[0].kickoff, s.picks[0].start], ["Hull City", "Premier League", "2026-12-29T19:30:00Z", 1]);
  assert.equal(s.picks[0].match, s.matches[0].id);
});

test("the record by grade counts settled bets only, at the odds they were taken", () => {
  const bet = (status, odds, edge, extra = {}) => ({ selection_policy: "near_even_value_v2", status, odds_decimal: String(odds), edge: String(edge), quarantine_reason: "", ...extra });
  const r = savesRecord([bet("won", 2.5, 0.25), bet("lost", 2.5, 0.21), bet("won", 1.9, 0.06), bet("lost", 2.4, 0.06), bet("void", 2.4, 0.06), bet("pending", 2.4, 0.3), bet("won", 9, 0.3, { quarantine_reason: "x" }), bet("won", 9, 0.3, { selection_policy: "max_edge_tail_v1" })]);
  assert.deepEqual([r.A.bets, r.B.bets, r.C.bets], [2, 1, 1]);
  assert.ok(Math.abs(r.A.roi - 25) < 1e-9 && Math.abs(r.B.roi - 90) < 1e-9 && r.C.roi === -100);
});
