import type { Fixture, Move, Quote } from "./types";

// Publish analytical landmarks for a selection. The full two-sided tape stays on the server.
export function publicMove(move: Move): Move {
  const quotes = move.quotes;
  const landmarks = new Set<number>();
  let low = -1;
  let high = -1;
  const before = Date.parse(move.before);
  const detection = Date.parse(move.after);
  const times = quotes.map(q => Date.parse(q.time));
  const changes = new Set<number>();
  let overallLow = 0, overallHigh = 0;
  if (quotes.length) landmarks.add(0);
  for (const [i, quote] of quotes.entries()) {
    if (quote.price < quotes[overallLow].price) overallLow = i;
    if (quote.price > quotes[overallHigh].price) overallHigh = i;
    if (i && quote.price !== quotes[i - 1].price) {
      changes.add(i - 1);
      changes.add(i);
    }
    const t = times[i];
    if (t === before || t === detection) landmarks.add(i);
    if (t === detection && i > 0) landmarks.add(i - 1);
    if (t < detection) continue;
    if (low < 0 || quote.price < quotes[low].price) low = i;
    if (high < 0 || quote.price > quotes[high].price) high = i;
  }
  for (const i of [low, high, quotes.length - 1]) if (i >= 0) landmarks.add(i);
  if (quotes.length) {
    landmarks.add(overallLow);
    landmarks.add(overallHigh);
  }
  // Keep both sides of each actual change on ordinary histories. Identical
  // consecutive prices need only the ends of their plateau. Busy histories
  // use the bounded outline below, with omitted changes explicitly separated.
  if (changes.size <= 40) for (const i of changes) landmarks.add(i);
  if (landmarks.size > 0) {
    const first = Math.min(...landmarks);
    const last = Math.max(...landmarks);
    for (let i = first + 1; i <= last; i += 1) {
      if (quotes[i].gap === true) {
        landmarks.add(i - 1);
        landmarks.add(i);
      }
    }
  }

  // Keep a bounded one-sided outline. Choose the recorded price furthest from
  // the line a reader would otherwise see. This preserves plateaux and reversals
  // on both sides of detection without publishing the two-sided scan history.
  for (let extra = 0; extra < 12; extra++) {
    const selected = [...landmarks].sort((a,b) => a-b);
    let next = -1;
    let largestDeviation = 0.0015; // 0.15 percentage points of implied probability
    for (let j = 1; j < selected.length; j++) {
      const a = selected[j-1], b = selected[j];
      const span = times[b] - times[a];
      if (b === a + 1 || span <= 0 || quotes[b].gap) continue;
      const start = 1 / quotes[a].price, end = 1 / quotes[b].price;
      for (let i = a+1; i < b; i++) {
        const interpolated = start + (end-start) * ((times[i]-times[a])/span);
        const deviation = Math.abs(1 / quotes[i].price - interpolated);
        if (deviation > largestDeviation) {
          largestDeviation = deviation;
          next = i;
        }
      }
    }
    if (next === -1) break;
    landmarks.add(next);
  }

  const chart: Quote[] = [];
  let lastIndex = -1;
  for (const [i, quote] of quotes.entries()) {
    if (!landmarks.has(i)) continue;
    const omittedChanges = lastIndex >= 0 && i > lastIndex + 1 &&
      quotes.slice(lastIndex + 1, i + 1).some(q => q.price !== quotes[lastIndex].price);
    chart.push({ time:quote.time, price:quote.price, gap:chart.length > 0 && quote.gap === true,
      ...(omittedChanges ? {omittedChanges: true} : {}) });
    lastIndex = i;
  }
  return { ...move, quotes:chart, chartSummary:true, captureCount:quotes.length };
}

export function publicFixture({tour,league,displayLeague,tournamentCity,home,away,start,activeUntil,previousStart,playState,verifiedUntil,priced}: Fixture): Fixture {
  return {tour,league,displayLeague,tournamentCity,home,away,start,activeUntil,previousStart,playState,verifiedUntil,priced};
}
