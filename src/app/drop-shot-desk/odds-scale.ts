/** Vertical distance represents the same implied-probability change at any starting odds. */
export function oddsScale(prices: readonly number[]) {
  let low = Infinity;
  let high = -Infinity;
  for (const odds of prices) {
    if (!Number.isFinite(odds) || odds < 1) continue;
    const probability = 100 / odds;
    low = Math.min(low, probability);
    high = Math.max(high, probability);
  }
  if (low > high) low = high = 50;

  const span = Math.min(100, Math.max(20, (high - low) * 1.15));
  const lowerProbability = Math.max(0, Math.min(100 - span, (high + low - span) / 2));
  return {
    low: lowerProbability,
    high: lowerProbability + span,
    // SVG y grows downwards. Shortening odds must descend.
    fraction: (odds: number) => (100 / odds - lowerProbability) / span,
  };
}
