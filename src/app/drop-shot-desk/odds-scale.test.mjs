import assert from "node:assert/strict";
import test from "node:test";
import { oddsHeightFraction, oddsHistoryWindow, priceAxis } from "./odds-scale.ts";
import { publicMove } from "./public-view.ts";

test("every tour and market uses a linear decimal scale with room for small changes and drift", () => {
  for (const odds of [[2.06, 1.781, 1.925], [2.51,2.36], [1.581,1.555], [1.001,1.007],
    [1,500], [40,80,118], [1.2,1.2], [22.5,25], [5.12,1.32,8.9]]) {
    for (const mode of ["odds", "chance", "full"]) {
      const axis = priceAxis(odds, mode);
      assert.ok(odds.every(o => axis.fraction(o) >= -1e-9 && axis.fraction(o) <= 1 + 1e-9));
      assert.ok(axis.ticks.length >= 4);
      assert.equal(new Set(axis.ticks.map(t => t.label)).size, axis.ticks.length);
      for (const tick of axis.ticks) {
        if (mode === "odds") assert.ok(Math.abs(axis.fraction(Number(tick.label)) - tick.position) < 1e-9);
        else if (parseFloat(tick.label) > 0)
          assert.ok(Math.abs(axis.fraction(100 / parseFloat(tick.label)) - tick.position) < 1e-9);
      }
      assert.deepEqual(axis.ticks.map(tick => parseFloat(tick.label)), axis.ticks.map(tick => parseFloat(tick.label)).sort((a,b) => b-a));
      if (mode === "odds") {
        const mid = (odds[0] + odds[1]) / 2;
        assert.ok(Math.abs(axis.fraction(mid) - (axis.fraction(odds[0]) + axis.fraction(odds[1])) / 2) < 1e-9);
      }
    }
  }
  const height = (a,b) => { const axis = priceAxis([a,b]); return 240 * (axis.fraction(b) - axis.fraction(a)); };
  assert.ok(height(2.06,1.781) > 70 && height(2.06,1.781) < 140);
  assert.ok(height(1.581,1.555) > 7 && height(1.581,1.555) < 25);
  assert.ok(height(2.51,2.36) > 24 && height(2.51,2.36) < 65);
  assert.ok(height(8,7) > 30 && height(8,7) < 85);
  for (const mode of ["chance", "full"]) {
    const axis = priceAxis([2.06, 1.781], mode);
    assert.ok(axis.fraction(1.781) < axis.fraction(2.06));
  }
  for (const first of [1.02, 1.58, 2.51, 15, 51]) {
    assert.deepEqual(priceAxis([first]).ticks, priceAxis([first, first * 1.015, first * 1.025]).ticks);
  }
});

test("public chart preserves a long plateau, successive drops, a missing hour and a reversal", () => {
  const start = Date.parse("2026-12-03T01:22:14Z");
  const prices = [...Array(18).fill(2.06), 1.98, 1.781, 1.83, 1.925, 1.925];
  const quotes = prices.map((price, i) => ({
    time: new Date(start + (i * 15 + (i >= 20 ? 45 : 0)) * 60000).toISOString(),
    price, other: 1.5, gap: i === 20,
  }));
  const published = publicMove({before: quotes[0].time, after: quotes[19].time, quotes});
  const times = published.quotes.map(q => q.time);
  for (const i of [0,17,18,19,20,21,22]) assert.ok(times.includes(quotes[i].time));
  assert.deepEqual(published.quotes.filter(q => q.gap).map(q => q.time), [quotes[20].time]);
  assert.ok(published.quotes.every(q => !("other" in q)));
});

test("all axis tiers contain favourites, extreme prices, reversals and flat markets", () => {
  for (let base = 1; base < 1001; base *= 1.093) {
    for (const change of [0, 0.001, 0.03, 0.12, 0.45, 0.98, 4]) {
      const prices = [base, Math.max(1, base * (1 - change)), base * (1 + change)];
      for (const mode of ["odds", "chance", "full"]) {
        const axis = priceAxis(prices, mode);
        assert.ok(axis.ticks.length >= 3 && axis.ticks.length <= 10);
        for (const price of prices) assert.ok(axis.fraction(price) >= -1e-9 && axis.fraction(price) <= 1 + 1e-9);
        const top = prices.at(-1), bottom = prices[1];
        if (top > bottom) assert.equal(axis.fraction(top) < axis.fraction(bottom), mode === "odds");
      }
    }
  }
});

test("a late three-tick change never becomes five hours of invented drift", () => {
  const start = Date.parse("2026-12-03T01:00:00Z");
  const rows = prices => prices.map((price, i) => ({
    time: new Date(start + i * 15 * 60000).toISOString(), price, other: 2,
  }));
  const qs = rows([1.699, ...Array(20).fill(1.68), 1.683]);
  const result = publicMove({quotes:qs, before:qs[0].time, after:qs[1].time});
  assert.equal(result.captureCount, 22);
  assert.deepEqual(result.quotes.map(q=>q.time), [qs[0],qs[1],qs[20],qs[21]].map(q=>q.time));
  const busy = rows(Array.from({length:240}, (_,i)=>1.7+(i%11)/1000));
  const outline = publicMove({quotes:busy, before:busy[0].time, after:busy[1].time});
  assert.ok(outline.quotes.length < busy.length);
  assert.equal(outline.captureCount,busy.length);
  for (let i=1; i<outline.quotes.length; i++) {
    const prev=outline.quotes[i-1], q=outline.quotes[i];
    if (Date.parse(q.time) - Date.parse(prev.time) > 15*60000)
      assert.equal(q.omittedChanges, true);
    assert.ok(!q.gap);
    assert.ok(!("other" in q));
  }
});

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
