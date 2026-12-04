export const priceMaxAge = 65 * 60_000;
// Allow the daily match archive to finish its morning run.
export const historyMaxAge = 30 * 60 * 60_000;
export const snapshotMaxAge = 90 * 60_000;
// Presentation guidance only. All eligible odds still use the same EV calculation.
export const reviewEvPercent = 50;

export type ScorerOdds = { decimal: number; bookmaker: string; capturedAt: string };
export type ScorerProfile = {
  fair?: number | null; fairAt?: string | null; fairSnapshotAt?: string | null;
  limited?: boolean; inputThrough?: string | null; latestLeagueAppearance?: string | null;
  historyVerifiedAt?: string | null; fairStatus?: string; atg?: ScorerOdds | null; atgPrices?: ScorerOdds[];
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
  else if (!quote) reason = "No recorded UK odds";
  else if (!fresh) reason = "Bookmaker odds need rechecking";
  else if (!snapshotCurrent) reason = "Model needs updating";
  const edge = !reason && quote && fair !== null ? scorerEdge(1 / fair, quote.decimal) : null;
  return { quote, fair, displayFair, edge, reason, historyBehind, historyUnverified, priceFresh: Boolean(fresh) };
}

export function signedMetric(value: number, unit: "%" | " pp") {
  if (Math.abs(value) < 1e-9) return "0.0" + unit;
  const sign = value > 0 ? "+" : "−";
  return sign + (Math.abs(value) < .05 ? "<0.1" : Math.abs(value).toFixed(1)) + unit;
}
