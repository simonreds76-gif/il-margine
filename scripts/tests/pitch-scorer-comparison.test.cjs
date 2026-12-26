const test = require("node:test");
const assert = require("node:assert/strict");
const { scorerComparison, signedMetric, evTone, isScorerKeeper } = require("../../src/components/fair-odds-lab/scorer-comparison.ts");

const at = hhmm => "2026-12-03T" + hhmm + ":00Z";
const time = { now:Date.parse(at("15:00")), kickoff:Date.parse(at("19:30")), changed:Date.parse(at("13:00")) };
const price = (decimal, stamp, bookmaker="Bet365") => ({ bookmaker, decimal, capturedAt:at(stamp) });
const model = { inputThrough:"2026-11-29", latestLeagueAppearance:"2026-11-29", historyVerifiedAt:at("13:00"), fair:4, fairAt:at("14:25"), fairSnapshotAt:at("14:30"), limited:false, atgPrices:[price(5,"14:48")] };

test("ATG value compares unrounded model probability with the same bookmaker price", () => {
  const { edge } = scorerComparison(model,time);
  assert.equal(signedMetric(edge.gap," pp"),"+5.0 pp");
  assert.equal(signedMetric(edge.ev,"%"),"+25.0%");
  assert.equal(scorerComparison(model,time,price(3,"14:50")).edge.ev,-25);
  assert.equal(scorerComparison(model,time,price(4,"14:50")).edge.ev,0);
});
test("use the best fresh book; keep historical odds visible when every book is stale", () => {
  // "old" was collected before the XI changed at 13:00, so it no longer counts.
  const old = price(6,"12:59"), fresh = price(5,"13:55","Sky Bet");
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

test("show both recorded odds when a newer appearance is missing, without a value signal", () => {
  const lateHistory = {...model, inputThrough:"2026-10-31",latestLeagueAppearance:"2026-11-29T14:00:00Z"};
  for (const book of [undefined, price(3,"14:50","Betfair")]) {
    const result = scorerComparison(lateHistory,time,book);
    assert.equal(result.historyBehind,true);
    assert.equal(result.fair,null);
    assert.equal(result.displayFair,4);
    assert.equal(result.edge,null);
    assert.deepEqual(result.quote,book ?? model.atgPrices[0]);
  }
  const repaired = scorerComparison({...lateHistory,inputThrough:"2026-11-29"},time);
  assert.equal(repaired.fair,4);
  assert.equal(repaired.edge.ev,25);
});

test("retain estimates with unverified or limited history, without using them for EV", () => {
  const unverified = scorerComparison({...model,inputThrough:null,latestLeagueAppearance:"2026-11-29"},time);
  assert.equal(unverified.historyUnverified,true);
  assert.equal(unverified.fair,null);
  assert.equal(unverified.displayFair,4);
  assert.equal(scorerComparison({...model,limited:true},time).displayFair,4);
  assert.equal(scorerComparison({...model,inputThrough:"2027-01-01",latestLeagueAppearance:"2026-11-29"},time).fair,null);
  assert.equal(scorerComparison({...model,limited:true},time).fair,null);
  assert.equal(scorerComparison({...model,latestLeagueAppearance:"2026-12-04"},time).fair,null);
});

test("a missing, future or superseded forecast cannot supply displayed odds for the new XI", () => {
  for (const change of [{fair:null}, {fair:0}, {fairAt:null}, {fairAt:at("15:20")}, {fairAt:at("12:59")}]) {
    assert.equal(scorerComparison({...model,...change},time).displayFair,null);
  }
  assert.equal(scorerComparison(model,time).displayFair,4);
});

test("fresh offers and republished boards cannot revive an unverified record or an old forecast", () => {
  for (const since of [null,"2026-12-01T00:00:00Z",at("15:01")]) {
    const result=scorerComparison({...model,historyVerifiedAt:since},time);
    assert.equal(result.edge,null);
    assert.equal(result.displayFair,4);
  }
  assert.equal(scorerComparison({...model,fairAt:at("13:00"),fairSnapshotAt:at("14:59")},time).edge,null);
});

test("keeper positions and EV signs have consistent presentation", () => {
  for (const role of ["GK","Goalkeeper","keeper","g"]) assert.equal(isScorerKeeper(role),true);
  assert.equal(isScorerKeeper("AMR"),false);
  assert.equal(evTone(-1),"negative");
  assert.equal(evTone(51),"positive");
  assert.equal(evTone(0),undefined);
  assert.equal(evTone(undefined),undefined);
});

test("a goalscorer price collected after the XI was set stays usable for up to 36 hours before kickoff", () => {
  const day = (d, hhmm) => "2026-12-0" + d + "T" + hhmm + ":00Z";
  const t = { now:Date.parse(day(3,"15:00")), kickoff:Date.parse(day(3,"19:30")), changed:Date.parse(day(2,"01:00")) };
  const held = { bookmaker:"Bet365", decimal:5, capturedAt:day(3,"06:08") };          // 9 hours old
  const r = scorerComparison({...model, atgPrices:[held]}, t);
  assert.equal(r.priceFresh, true);
  assert.equal(r.edge.ev, 25);
  const dayOld = { bookmaker:"Bet365", decimal:5, capturedAt:day(2,"03:00") };        // 36 hours old
  assert.equal(scorerComparison({...model, atgPrices:[dayOld]}, t).priceFresh, true);
  const tooOld = { bookmaker:"Bet365", decimal:5, capturedAt:day(2,"02:59") };        // just over 36 hours
  assert.equal(scorerComparison({...model, atgPrices:[tooOld]}, t).priceFresh, false);
  const beforeXi = { bookmaker:"Bet365", decimal:5, capturedAt:day(2,"00:59") };      // before the XI changed
  assert.equal(scorerComparison({...model, atgPrices:[beforeXi]}, t).priceFresh, false);
});

test("no value gap of any kind is shown when the best price is above 10.00", () => {
  const { valueMaxOdds, scorerVerdict } = require("../../src/components/fair-odds-lab/scorer-comparison.ts");
  assert.equal(valueMaxOdds, 10);
  const longShot = {...model, fair:8};
  // Exactly 10.00 is still compared: 10 / 8 - 1 = +25%.
  assert.equal(scorerComparison({...longShot, atgPrices:[price(10,"14:48")]}, time).edge.ev, 25);
  const held = scorerComparison({...longShot, atgPrices:[price(10.5,"14:48")]}, time);
  assert.equal(held.edge, null);
  assert.equal(held.priceGap, null);                       // not even the descriptive gap
  assert.match(held.reason, /above 10\.00/);
  assert.equal(held.quote.decimal, 10.5);                  // both numbers stay on show
  assert.equal(held.displayFair, 8);
  assert.equal(scorerVerdict(held).tier, "none");
  // The same rule for one bookmaker's own row.
  assert.equal(scorerComparison(longShot, time, price(12,"14:50","Paddy Power")).edge, null);
  // The comparison is with the best price: one book above 10.00 holds it even when another is below.
  const two = scorerComparison({...longShot, atgPrices:[price(11,"14:48","Paddy Power"), price(9.5,"14:48")]}, time);
  assert.equal(two.edge, null);
  assert.equal(two.quote.decimal, 11);
  // A stale price above 10.00 shows no descriptive gap either.
  assert.equal(scorerComparison({...longShot, atgPrices:[price(11,"12:59")]}, time).priceGap, null);
});

test("no value gap of any kind is shown when our fair odds are above 10.00", () => {
  const { scorerVerdict } = require("../../src/components/fair-odds-lab/scorer-comparison.ts");
  // Our fair 13.30, Ladbrokes 8.00: both numbers stay, no EV and no descriptive gap.
  const r = scorerComparison({...model, fair:13.3, atgPrices:[price(8,"14:48","Ladbrokes")]}, time);
  assert.equal(r.edge, null);
  assert.equal(r.priceGap, null);
  assert.match(r.reason, /above 10\.00/);
  assert.equal(r.displayFair, 13.3);
  assert.equal(r.quote.decimal, 8);
  assert.equal(scorerVerdict(r).tier, "none");
  // Exactly 10.00 on our side is still compared: 12 / 10 - 1 = +20%.
  assert.equal(scorerComparison({...model, fair:10, atgPrices:[price(12,"14:48")]}, time).edge, null);  // book above 10
  assert.equal(Math.round(scorerComparison({...model, fair:10, atgPrices:[price(9,"14:48")]}, time).edge.ev), -10);
  // One bookmaker's own row follows the same rule.
  assert.equal(scorerComparison({...model, fair:13.3}, time, price(8,"14:50","Paddy Power")).edge, null);
});
