import assert from "node:assert/strict";
import test from "node:test";
import { oddsHeightFraction, oddsHistoryWindow } from "./odds-scale.ts";

test("the full-scale odds chart gives the same height per point at every price", () => {
  for (const [earlier, detected, percent] of [[2.51, 2.36, 2.53224], [1.581, 1.555, 1.0576], [2, 1.25, 30], [2, 4, -25]]) {
    const movement = 100 * (oddsHeightFraction(detected) - oddsHeightFraction(earlier));
    assert.ok(Math.abs(movement - percent) < 0.002, String(movement));
  }
  assert.equal(oddsHeightFraction(1),1);
  assert.equal(oddsHeightFraction(2),0.5);
  assert.equal(oddsHeightFraction(1000),0.001);
});

test("Pridankina's 15 minutes of odds stay readable inside eleven hours of limits", () => {
  const stamp = time => Date.parse("2026-12-02T"+time+"Z");
  const full = [stamp("08:37:11"), stamp("20:00:00")];
  const first = stamp("18:07:11"), last = stamp("18:22:14");
  const window = oddsHistoryWindow(first,last,full);
  assert.ok(window.from <= first && window.to >= last);
  assert.ok((last-first)/(window.to-window.from) > 0.8);
  assert.ok(window.from >= full[0] && window.to <= full[1]);
  assert.equal(oddsHistoryWindow(first,first,full),null);
  assert.equal(oddsHistoryWindow(...full,full),null);
  assert.deepEqual(oddsHistoryWindow(full[0],full[0]+1000,full),
    {name:"prices",from:full[0],to:full[0]+1100});
});
