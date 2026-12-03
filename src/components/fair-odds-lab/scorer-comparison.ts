export const priceMaxAge = 65 * 60_000;
export const snapshotMaxAge = 90 * 60_000;
// Presentation guidance only. All eligible odds still use the same EV calculation.
export const reviewEvPercent = 50;

export type ScorerOdds = { decimal: number; bookmaker: string; capturedAt: string };
export type ScorerProfile = {
  fair?: number | null; fairAt?: string | null; fairSnapshotAt?: string | null;
  limited?: boolean; inputThrough?: string | null; fairStatus?: string; atg?: ScorerOdds | null; atgPrices?: ScorerOdds[];
};
export type ComparisonTime = { now: number; kickoff: number; changed: number };

export function scorerEdge(probability: number, decimal: number) {
  const implied = 1 / decimal;
  return { implied, gap: 100 * (probability - implied), ev: 100 * (probability * decimal - 1) };
}

function usablePrice(q: ScorerOdds, time: ComparisonTime) {
  const stamp = Date.parse(q.capturedAt);
  return Number.isFinite(q.decimal) && q.decimal > 1 && stamp < time.kickoff &&
    time.now >= stamp && time.now - stamp <= priceMaxAge && (!Number.isFinite(time.changed) || stamp >= time.changed);
}

export function scorerComparison(player: ScorerProfile, time: ComparisonTime, singleBook?: ScorerOdds) {
  const saved = singleBook ? [singleBook] : player.atgPrices ?? (player.atg ? [player.atg] : []);
  const candidates = saved.filter(q => {
    const stamp = Date.parse(q.capturedAt);
    return Number.isFinite(q.decimal) && q.decimal > 1 && stamp <= time.now && stamp < time.kickoff;
  });
  // The server has already kept the latest observation per book and sorted by decimal odds.
  const fresh = candidates.find(q => usablePrice(q, time));
  const quote = fresh ?? candidates[0] ?? null;
  const fair = player.fair != null && Number.isFinite(player.fair) && player.fair > 1 ? player.fair : null;
  const forecastAt = Date.parse(player.fairAt ?? "");
  const snapshotAt = Date.parse(player.fairSnapshotAt ?? "");
  let reason = "";
  if (time.now >= time.kickoff) reason = "Match started";
  else if (fair === null) reason = player.fairStatus || "No model price for this XI";
  else if (!quote) reason = "No recorded UK odds";
  else if (player.limited) reason = "Limited player history";
  else if (!fresh) reason = "Bookmaker odds need rechecking";
  else if (!Number.isFinite(forecastAt) || forecastAt > time.now || forecastAt >= time.kickoff ||
    (Number.isFinite(time.changed) && forecastAt < time.changed) || !Number.isFinite(snapshotAt) ||
    snapshotAt < forecastAt || snapshotAt > time.now + 60_000 || time.now - snapshotAt > snapshotMaxAge) reason = "Model needs updating";
  const edge = !reason && quote && fair !== null ? scorerEdge(1 / fair, quote.decimal) : null;
  return { quote, fair, edge, reason, priceFresh: Boolean(fresh) };
}

export function signedMetric(value: number, unit: "%" | " pp") {
  if (Math.abs(value) < 1e-9) return "0.0" + unit;
  const sign = value > 0 ? "+" : "−";
  return sign + (Math.abs(value) < .05 ? "<0.1" : Math.abs(value).toFixed(1)) + unit;
}
