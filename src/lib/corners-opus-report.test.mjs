import test from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

registerHooks({ resolve: (id, context, next) => next(/^\.\.?\/[\w-]+$/.test(id) ? `${id}.ts` : id, context) });
const { cornersOpusModel, openBets, readCornersOpus } = await import("./corners-opus-report.ts");
const { monitorFamilies } = await import("./monitor-families.ts");

const bet = { match: "AS Roma v Genoa", competition: "Serie A", kickoff: "2027-02-08T20:00:00Z", bet: "Over 10.5 corners", label: "Over 10 at Bet365", odds: 2.6, best: 2.75, best_book: "Grosvenor", p: .5, taken: "2027-02-06T11:10:00Z", later: 2.5, last: 2.4, state: "won", count: 11, units: 1.6 };
const report = (over = {}) => ({ version: "corners-opus-1", at: "2027-02-09T09:00:00Z", started: "2027-01-02T11:30:00Z", record: { bets: 3, settled: 2, wins: 1, losses: 1, pending: 1, void: 0, profit: .6, roi: 30, profit_best: .75, range: null, expected_wins: 1, fair_wins: .8 },
  days: [{ date: "2027-02-08", profit: 1.6, cumulative: 1.6, settled: 1 }, { date: "2027-02-09", profit: -1, cumulative: .6, settled: 1 }], bets: [bet, { ...bet, match: "E v F", kickoff: "2027-02-12T20:00:00Z", state: "open", count: null, units: null }], unknown_clubs: [], accuracy: {}, ...over });

test("the record becomes a normal model card with its graph, under Corners", () => {
  const m = cornersOpusModel(readCornersOpus(JSON.stringify(report())));
  assert.deepEqual([m.row.id, m.row.name, m.row.settled, m.row.pending, m.row.wins, m.row.losses, m.row.profit, m.row.roi, m.row.stake], ["corners_opus", "Corners Opus 5.6", 2, 1, 1, 1, .6, 30, 2]);
  assert.equal(m.history.days.length, 2); assert.equal(m.history.message, undefined);
  assert.deepEqual(monitorFamilies([m.row]).find(f => f.id === "corners").rows.map(r => r.id), ["corners_opus"]);
  assert.match(m.row.lines.join(" "), /expected 1\.0/i); assert.match(m.row.lines.join(" "), /\+0\.75u/);
});
test("before the first result it is an empty record, not a broken one", () => {
  const m = cornersOpusModel(readCornersOpus(JSON.stringify(report({ record: { ...report().record, bets: 0, settled: 0, wins: 0, losses: 0, pending: 0, profit: 0, roi: null, profit_best: null, expected_wins: 0, fair_wins: 0 }, days: [], bets: [] }))));
  assert.equal(m.row.roi, null); assert.equal(m.history.message, undefined); assert.equal(m.history.days.length, 0);
});
test("a graph that does not add up is withheld", () => assert.ok(cornersOpusModel(report({ days: [] })).history.message));
test("a wrong or broken file is refused", () => {
  for (const bad of [{ version: "x" }, { at: "never" }, { bets: [{ ...bet, odds: "2.6" }] }, { record: {} }, { days: null }]) assert.throws(() => readCornersOpus(JSON.stringify(report(bad))));
});
test("open bets come first match first", () => assert.deepEqual(openBets(report({ bets: [{ ...bet, state: "open", kickoff: "2027-02-12T20:00:00Z" }, bet, { ...bet, state: "open", match: "first", kickoff: "2027-02-11T20:00:00Z" }] })).map(b => b.match), ["first", "AS Roma v Genoa"]));
