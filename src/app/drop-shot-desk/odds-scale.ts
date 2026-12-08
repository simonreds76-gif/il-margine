/** Shorter odds are lower on the screen in either unit. */
export function oddsHeightFraction(decimalOdds: number) {
  return 1 / decimalOdds;
}

export type AxisMode = "odds" | "chance" | "full";

/** Use full-history coordinates across the row preview, plot, navigator and export. */
export function priceAxis(prices: number[], mode: AxisMode = "odds") {
  const valid = prices.filter(p => Number.isFinite(p) && p >= 1);
  let min = valid[0] ?? 2, max = min;
  for (const price of valid) {
    min = Math.min(min, price);
    max = Math.max(max, price);
  }
  if (mode !== "odds") {
    const least = 100 / max, most = 100 / min;
    const span = mode === "full" ? 100 : [10, 20, 40, 100].find(width => most - least <= 0.6 * width) ?? 100;
    const step = span === 10 ? 2 : span === 20 ? 5 : span === 40 ? 10 : 25;
    const low = Math.max(0, Math.min(100 - span, step * Math.round(((least + most - span) / 2) / step)));
    const high = low + span;
    const fraction = (price: number) => (high - 100 / price) / span;
    const ticks = Array.from({length: span / step + 1}, (_, i) => ({
      position: i * step / span, label: (high - i * step) + "%",
    }));
    return { fraction, ticks, unit: "Implied chance", interval: step + " pp", full: span === 100 };
  }

  // At even money the minimum window is about 0.48 decimal odds (~12 pp).
  // The cap keeps longshot charts useful, where reciprocal odds become steep.
  const first = valid[0] ?? 2;
  const minimumSpan = first * Math.min(0.12 * first, 0.45);
  const targetSpan = Math.max(minimumSpan, (max - min) * 1.5);
  const rough = targetSpan / 5;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map(n => n * power).reduce((a, b) =>
    Math.abs(Math.log(a / rough)) <= Math.abs(Math.log(b / rough)) ? a : b);
  const headroom = targetSpan * 0.10;
  const desiredLow = Math.max(1, Math.min(min - headroom,
    Math.max(max + headroom - targetSpan, first - targetSpan / 2)));
  const desiredHigh = desiredLow + targetSpan;
  const firstTick = Math.ceil(Math.max(1, Math.floor(desiredLow / step + 1e-9) * step) / step - 1e-9);
  const lastTick = Math.ceil(desiredHigh / step - 1e-9);
  // Decimal odds have a physical lower bound of 1. A coarse step need not divide 1.
  const low = Math.max(1, Math.floor(desiredLow / step + 1e-9) * step);
  const high = lastTick * step;
  const fraction = (price: number) => (high - price) / (high - low);
  const decimals = Number.isInteger(step) ? 0 : Math.max(2, step.toFixed(6).replace(/0+$/, "").split(".")[1].length);
  const ticks = Array.from({length: lastTick - firstTick + 1}, (_, i) => {
    const value = (lastTick - i) * step;
    return {position: fraction(value), label: value.toFixed(decimals)};
  });
  return { fraction, ticks, unit: "Decimal odds", interval: step.toFixed(decimals), full: false };
}

/** Limit readings can start hours before the first pair of odds. Keep those
 * readings available on the full timeline without squeezing the odds together. */
export function oddsHistoryWindow(first: number, last: number, full: [number, number]) {
  const duration = last - first;
  if (!(duration > 0) || duration >= (full[1] - full[0]) / 2) return null;
  const pad = duration * 0.1;
  return { name: "prices", from: Math.max(full[0], first - pad), to: Math.min(full[1], last + pad) };
}
