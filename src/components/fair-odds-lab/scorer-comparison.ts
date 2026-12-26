// Anytime-scorer odds rarely shorten fast: a price collected after the XI was set stays usable until kickoff, for up to 36 hours.
export const priceMaxAge = 36 * 60 * 60_000;
// Allow the daily match archive to finish its morning run.
export const historyMaxAge = 30 * 60 * 60_000;
export const snapshotMaxAge = 90 * 60_000;
// Presentation guidance only. All eligible odds still use the same EV calculation.
export const reviewEvPercent = 50;
// No value gap is shown when the bookmaker's price or our fair odds are above this. In the 10 Dec 2026 test against Paddy Power closing prices
// (docs/research/goalscorer-price-test-20261210.md) the model's gaps at longer odds lost clearly.
export const valueMaxOdds = 10;
export const unsupportedPenalty = "Our model gives him penalties, our penalty guide does not";
export const longOddsReason = "No value gap is shown at odds above 10.00";

export type ScorerOdds = { decimal: number; bookmaker: string; capturedAt: string };
/** A row of the signal publication, matched to this exact fixture and player. Never derived from a price gap. */
export type PublishedSignal = { bookmaker: string; decimal: number; fair: number; issuedAt: string };
export type ScorerProfile = {
  fair?: number | null; fairAt?: string | null; fairSnapshotAt?: string | null;
  limited?: boolean; inputThrough?: string | null; latestLeagueAppearance?: string | null;
  historyVerifiedAt?: string | null; fairStatus?: string; atg?: ScorerOdds | null; atgPrices?: ScorerOdds[];
  /** A reason the forecast cannot support a comparison, e.g. a penalty assumption the published guide contradicts. */
  heldReason?: string | null;
  signal?: PublishedSignal | null;
};
export type ComparisonTime = { now: number; kickoff: number; changed: number };

export function isScorerKeeper(role?: string | null) {
  return /^(?:g|gk|goalkeeper|keeper)$/i.test(role?.trim() ?? "");
}

export function evTone(ev?: number): "positive" | "negative" | undefined {
  if (ev == null || Math.abs(ev) < 1e-9) return undefined;
  return ev > 0 ? "positive" : "negative";
}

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
  const recordedFair = player.fair != null && Number.isFinite(player.fair) && player.fair > 1 ? player.fair : null;
  const latest = Date.parse(player.latestLeagueAppearance ?? "");
  const lastUsed = Date.parse(player.inputThrough ?? "");
  const forecastAt = Date.parse(player.fairAt ?? "");
  const hasAppearances = Number.isFinite(latest) && latest < time.kickoff && latest <= time.now;
  const verifiedCutoff = Number.isFinite(lastUsed) && lastUsed <= forecastAt && lastUsed < time.kickoff;
  const historyBehind = recordedFair !== null && !player.limited && hasAppearances &&
    verifiedCutoff && Math.floor(latest / 86_400_000) > Math.floor(lastUsed / 86_400_000);
  const historyChecked = Date.parse(player.historyVerifiedAt ?? "");
  const coverageCurrent = Number.isFinite(historyChecked) && historyChecked <= time.now &&
    time.now - historyChecked <= historyMaxAge;
  const historyUnverified = recordedFair !== null && !player.limited &&
    (!verifiedCutoff || !hasAppearances || !coverageCurrent);
  const snapshotAt = Date.parse(player.fairSnapshotAt ?? "");
  const matchesLineup = Number.isFinite(forecastAt) && forecastAt <= time.now && forecastAt < time.kickoff &&
    (!Number.isFinite(time.changed) || forecastAt >= time.changed);
  const displayFair = matchesLineup ? recordedFair : null;
  const fair = historyBehind || historyUnverified || player.limited ? null : displayFair;
  const snapshotCurrent = Number.isFinite(snapshotAt) && snapshotAt >= forecastAt &&
    time.now - forecastAt <= snapshotMaxAge &&
    snapshotAt <= time.now + 60_000 && time.now - snapshotAt <= snapshotMaxAge;
  let reason = "";
  if (time.now >= time.kickoff) reason = "Match started";
  else if (historyBehind) reason = "A newer league appearance is missing from this forecast";
  else if (historyUnverified) reason = !coverageCurrent ? "Player history is due for verification" :
    "The latest appearance used by the model is unverified";
  else if (player.limited) reason = "Limited player history";
  else if (recordedFair !== null && !matchesLineup) reason = "Awaiting a forecast for this XI";
  else if (fair === null) reason = player.fairStatus || "No model price for this XI";
  else if (player.heldReason) reason = player.heldReason;
  else if (!quote) reason = "No recorded UK odds";
  else if (quote.decimal > valueMaxOdds || fair > valueMaxOdds) reason = longOddsReason;
  else if (!fresh) reason = "Bookmaker odds need rechecking";
  else if (!snapshotCurrent) reason = "Model needs updating";
  const edge = !reason && quote && fair !== null ? scorerEdge(1 / fair, quote.decimal) : null;
  // Arithmetic only: the two displayed numbers, whether or not they are a valid current comparison.
  const priceGap = quote && quote.decimal <= valueMaxOdds && displayFair !== null && displayFair <= valueMaxOdds ? priceGapPercent(quote.decimal, displayFair) : null;
  return { quote, fair, displayFair, edge, reason, historyBehind, historyUnverified, priceFresh: Boolean(fresh), priceGap };
}

/** (decimal bookmaker odds / our fair odds - 1) × 100. Identical to scorerEdge(1 / fair, decimal).ev. */
export function priceGapPercent(decimal: number, fair: number) {
  return 100 * (decimal / fair - 1);
}

/**
 * Three different things, never merged:
 *  - "comparison": every timing and coverage check passed, so the EV is a valid current comparison;
 *  - "descriptive": both numbers exist but a check is held, so only the arithmetic gap can be described;
 *  - "none": one of the two numbers is missing.
 * A published signal is separate evidence carried on the profile; it is never inferred here.
 */
export function scorerVerdict(result: ReturnType<typeof scorerComparison>) {
  if (result.edge) return { tier: "comparison" as const, ev: result.edge.ev, gap: result.priceGap, reason: "" };
  if (result.priceGap !== null) return { tier: "descriptive" as const, ev: null, gap: result.priceGap, reason: result.reason };
  return { tier: "none" as const, ev: null, gap: null, reason: result.reason };
}

export function signedMetric(value: number, unit: "%" | " pp") {
  if (Math.abs(value) < 1e-9) return "0.0" + unit;
  const sign = value > 0 ? "+" : "−";
  return sign + (Math.abs(value) < .05 ? "<0.1" : Math.abs(value).toFixed(1)) + unit;
}
