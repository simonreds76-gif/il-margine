const test = require("node:test");
const assert = require("node:assert/strict");
const { scorerComparison, signedMetric } = require("../../src/components/fair-odds-lab/scorer-comparison.ts");

const at = hhmm => "2026-12-03T" + hhmm + ":00Z";
const time = { now:Date.parse(at("15:00")), kickoff:Date.parse(at("19:30")), changed:Date.parse(at("13:00")) };
const price = (decimal, stamp, bookmaker="Bet365") => ({ bookmaker, decimal, capturedAt:at(stamp) });
const model = { fair:4, fairAt:at("14:25"), fairSnapshotAt:at("14:30"), limited:false, atgPrices:[price(5,"14:48")] };

test("ATG value compares unrounded model probability with the same bookmaker price", () => {
  const { edge } = scorerComparison(model,time);
  assert.equal(signedMetric(edge.gap," pp"),"+5.0 pp");
  assert.equal(signedMetric(edge.ev,"%"),"+25.0%");
  assert.equal(scorerComparison(model,time,price(3,"14:50")).edge.ev,-25);
  assert.equal(scorerComparison(model,time,price(4,"14:50")).edge.ev,0);
});
test("use the best fresh book; keep historical odds visible when every book is stale", () => {
  const old = price(6,"13:54"), fresh = price(5,"13:55","Sky Bet");
  assert.deepEqual(scorerComparison({...model,atgPrices:[old,fresh]},time).quote,fresh);
  const expired = scorerComparison({...model,atgPrices:[old]},time);
  assert.equal(expired.edge,null);
  assert.deepEqual(expired.quote,old);
});
test("a gap in the inputs, a changed XI, or kickoff suppresses the edge", () => {
  for (const edit of [{fair:null}, {fair:Infinity}, {limited:true}, {fairAt:null}, {fairAt:at("15:01")},
    {fairAt:at("12:00")}, {fairAt:at("13:00"),fairSnapshotAt:at("13:29")}, {fairSnapshotAt:null},
    {atgPrices:[]}, {atgPrices:[price(5,"15:01")]}, {atgPrices:[price(NaN,"14:45")]}]) {
    assert.equal(scorerComparison({...model,...edit},time).edge,null);
  }
  assert.equal(scorerComparison(model,{...time,now:time.kickoff}).edge,null);
  assert.equal(scorerComparison(model,{...time,changed:Date.parse(at("14:59"))}).edge,null);
});
