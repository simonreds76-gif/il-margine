/** Shorter decimal odds are lower on the chart. One implied percentage point
 * always occupies one hundredth of the odds plot, independent of the fixture. */
export function oddsHeightFraction(decimalOdds: number) {
  return 1 / decimalOdds;
}

/** Limit readings can start hours before the first pair of odds. Keep those
 * readings available on the full timeline without squeezing the odds together. */
export function oddsHistoryWindow(first: number, last: number, full: [number, number]) {
  const duration = last - first;
  if (!(duration > 0) || duration >= (full[1] - full[0]) / 2) return null;
  const pad = duration * 0.1;
  return { name: "prices", from: Math.max(full[0], first - pad), to: Math.min(full[1], last + pad) };
}
