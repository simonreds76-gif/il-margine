import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

registerHooks({ resolve: (id, context, next) => next(/^\.\.?\/[\w-]+$/.test(id) ? `${id}.ts` : id, context) });
const { inMarket, playerHistory, playerModels, readPlayerRecord, sums } = await import("./player-props-record.ts");

const pick = (extra = {}) => ({
  stage: "official", match: "m1", teams: "Everton v Sunderland", kickoff: "2026-12-26T15:00:00+00:00", league: "Premier League", player: "One",
  market: "shots", line: 0.5, boost: false, books: ["Bet365"], odds: 3, chance: 0.4, ev: 0.2, grade: "A", state: "settled", hit: 1, units: 2, ...extra,
});
const lost = { hit: 0, units: -1 };

test("profit, ROI and wins add up; void and waiting picks never count", () => {
  const s = sums([pick(), pick(lost), pick({ state: "void", hit: null, units: 0 }), pick({ state: "waiting", hit: null, units: null })]);
  assert.deepEqual([s.settled, s.won, s.units, s.roi, s.void, s.waiting, s.range], [2, 1, 1, 50, 1, 1, null]);
  assert.equal(sums([]).roi, null);
});

test("the range waits for 30 matches and holds the ROI", () => {
  const many = Array.from({ length: 30 }, (_, i) => pick({ match: `m${i}`, ...(i % 3 ? lost : {}) }));
  assert.equal(sums(many.slice(1)).range, null);
  const s = sums(many);
  assert.ok(s.range[0] < s.roi && s.roi < s.range[1]);
});

test("one graph point per UK match day, and the last one is the total", () => {
  const h = playerHistory([pick(), pick({ ...lost, kickoff: "2026-12-28T20:00:00+00:00" }), pick({ kickoff: "2026-12-26T20:00:00+00:00", ...lost })]);
  assert.deepEqual(h.days.map((d) => [d.date, d.profit, d.cumulative, d.settled]), [["2026-12-26", 1, 1, 2], ["2026-12-28", -1, 0, 1]]);
  assert.equal(h.message, undefined);
});

test("five cards: final signals of grades A and B only, late results counted", () => {
  const record = { version: 1, at: "2026-12-29T07:00:00+00:00", picks: [
    pick(), pick({ grade: "B", ...lost }), pick({ grade: "C", units: 9 }), pick({ stage: "expected", units: 9 }),
    pick({ market: "tackles", state: "waiting", hit: null, units: null }), pick({ boost: true, units: 5 }),
  ] };
  const models = playerModels(readPlayerRecord(JSON.stringify(record)), Date.parse("2026-12-29T16:00:00+00:00"));
  assert.deepEqual(models.map((m) => m.row.id), ["player_shots", "player_shots_on_target", "player_fouls_committed", "player_tackles", "player_boost"]);
  assert.deepEqual([models[0].row.settled, models[0].row.profit, models[0].row.roi, models[0].history.profit], [2, 1, 50, 1]);
  assert.deepEqual([models[3].row.pending, models[3].row.overdue, models[3].row.roi], [1, 1, null]);
  assert.deepEqual([models[4].row.settled, models[4].row.profit], [1, 5]); // Bench Boost never counts in a market's own card
  assert.match(models[0].row.lines[0], /Grade A: 1 settled, \+2\.00u, ROI \+200\.0%/);
});

test("the main record is his own count without tackles; the rest is apart", () => {
  const picks = [pick(), pick({ market: "tackles" }), pick({ boost: true }), pick({ market: "tackles", boost: true })];
  const kept = (market) => picks.flatMap((p, i) => (inMarket(p, market) ? [i] : []));
  assert.deepEqual(["main", "tackles", "boost", "shots", "all"].map(kept), [[0], [1], [2, 3], [0], [0, 1, 2, 3]]);
});

test("the cards test reads like the others and never reaches the model cards", () => {
  const card = (extra) => pick({ stage: "expected", market: "cards", grade: "C", odds: 5, chance: 0.22, books: ["Sky Bet"], ...extra });
  const record = readPlayerRecord(JSON.stringify({ version: 1, at: "2027-01-02T07:00:00Z", picks: [card({ units: 4 }), card(lost), card({ state: "waiting", hit: null, units: null })] }));
  const s = sums(record.picks);
  assert.deepEqual([s.settled, s.won, s.units, s.waiting], [2, 1, 3, 1]);
  assert.ok(playerModels(record).every((m) => m.row.settled === 0 && m.row.pending === 0));
});

test("a broken file is refused", () => {
  assert.throws(() => readPlayerRecord("{}"));
  assert.throws(() => readPlayerRecord(JSON.stringify({ version: 1, at: "2026-12-29T07:00:00Z", picks: [pick({ units: null })] })));
});
