/** Shorter odds are lower on the screen in either unit. */
export function oddsHeightFraction(decimalOdds: number) {
  return 1 / decimalOdds;
}

export type AxisMode = "odds" | "chance" | "full";

/** Fit once to the complete odds history. A time zoom never rescales a move. */
export function priceAxis(prices: number[], mode: AxisMode = "odds") {
  let min = Infinity, max = -Infinity;
  for (const p of prices) if (Number.isFinite(p) && p >= 1) {
    min = Math.min(min, p);
    max = Math.max(max, p);
  }
  if (!Number.isFinite(min)) min = max = 2;
  if (mode !== "odds") {
    const pMin = 1 / max, pMax = 1 / min;
    const span = mode === "full" || pMax - pMin > 0.4 ? 1 : 0.4;
    const lower = Math.max(0, pMax - span), upper = Math.min(1 - span, pMin);
    const centre = Math.round(((pMax + pMin - span) / 2) * 10) / 10;
    const low = Math.min(upper, Math.max(lower, centre));
    const fraction = (price: number) => (1 / price - low) / span;
    const ticks = Array.from({length: 5}, (_, i) => ({
      position: i / 4, label: Number(((low + span * i / 4) * 100).toFixed(1)) + "%",
    }));
    return { fraction, ticks, unit: "Implied chance", full: span === 1 };
  }

  // Five ordinary decimal intervals. Give a quiet market enough headroom so
  // two adjacent prices cannot fill the plot; widen for the actual history.
  const first = prices.find(p => Number.isFinite(p) && p >= 1) ?? 2;
  const target = Math.max(max - min, Math.min(first, 0.4 * first ** 2)) / 5;
  const power = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 2.5, 5, 10].map(n => n * power).reduce((a,b) =>
    Math.abs(Math.log(a / target)) <= Math.abs(Math.log(b / target)) ? a : b);
  const bottom = Math.max(1, Math.min(Math.floor(min / step), Math.round(first / step - 2.5)) * step);
  const top = Math.max(bottom + 5 * step, Math.ceil(max / step) * step);
  const fraction = (price: number) => (top - price) / (top - bottom);
  const ticks = [];
  for (let i = Math.ceil(bottom / step - 1e-9); i * step <= top + step * 1e-9; i++) {
    const value = i * step;
    ticks.push({position: fraction(value), label: value.toFixed(Number.isInteger(step) ? 0 : (step >= 1 ? 1 : 2))});
  }
  return { fraction, ticks, unit: "Decimal odds", full: false };
}

/** Limit readings can start hours before the first pair of odds. Keep those
 * readings available on the full timeline without squeezing the odds together. */
export function oddsHistoryWindow(first: number, last: number, full: [number, number]) {
  const duration = last - first;
  if (!(duration > 0) || duration >= (full[1] - full[0]) / 2) return null;
  const pad = duration * 0.1;
  return { name: "prices", from: Math.max(full[0], first - pad), to: Math.min(full[1], last + pad) };
}
