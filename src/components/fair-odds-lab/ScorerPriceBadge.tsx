"use client";

import Image from "next/image";
import { useId, type ReactNode } from "react";
import { PitchBookLine, PitchFairLine } from "./PitchOdds";
import { ukFootballBookLogo, ukFootballBookName } from "@/lib/football-uk-prices";
import { useScorerClock } from "./ScorerPricingClock";
import { evTone, isScorerKeeper, reviewEvPercent, scorerComparison, scorerVerdict, signedMetric, type ScorerProfile } from "./scorer-comparison";
import styles from "./tactical-pitch.module.css";

const clock = new Intl.DateTimeFormat("en-GB", { day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", timeZone:"Europe/London" });
const historyDay = new Intl.DateTimeFormat("en-GB", { day:"numeric", month:"short", year:"numeric", timeZone:"UTC" });
function checked(stamp?: string | null) {
  return stamp && Number.isFinite(Date.parse(stamp)) ? clock.format(new Date(stamp)) + " UK" : "Unavailable";
}

/**
 * One pitch player's prices. The bookmaker line renders above `children` (portrait and name) and
 * "Our fair" below them, so the two prices straddle the player on every pitch.
 */
export function ScorerPriceBadge({ player, children }: { player: ScorerProfile & { name: string; role?: string | null }; children: ReactNode }) {
  const id = useId();
  const time = useScorerClock();
  if (!time || isScorerKeeper(player.role)) return <>{children}</>;
  const result = scorerComparison(player, time);
  const { displayFair, quote, edge, reason, priceFresh, historyBehind, historyUnverified } = result;
  if (!quote && displayFair === null) return <>{children}</>;
  const verdict = scorerVerdict(result);
  const odds = quote?.decimal.toFixed(2);
  const logo = quote ? ukFootballBookLogo(quote.bookmaker) : null;
  const bookName = quote ? ukFootballBookName(quote.bookmaker) : null;
  const fairText = displayFair == null ? "—" : displayFair.toFixed(2);
  const held = historyBehind || historyUnverified;
  const ev = edge && signedMetric(edge.ev, "%");
  const review = edge != null && edge.ev >= reviewEvPercent;
  const historyAt = Date.parse(player.inputThrough ?? "");
  const oldHistory = Math.floor((time.now - historyAt) / 86_400_000) >= 30;
  const old = quote && !priceFresh && time.now < time.kickoff;
  const label = [player.name, quote ? bookName + " " + odds : "No UK odds", "Our fair " + fairText,
    ev ? "estimated EV " + ev + (review ? ", check this large edge" : "") : reason,
    old ? "Recorded bookmaker odds need rechecking" : null].filter(Boolean).join(", ");
  return <>
    <button type="button" className={styles.atg} popoverTarget={id} title={label} aria-label={label + ". Show scorer comparison"}>
      <PitchBookLine bookName={bookName} logo={logo} odds={quote?.decimal ?? null}/>
    </button>
    {children}
    <PitchFairLine fair={displayFair} ev={edge?.ev ?? null}/>
    <div popover="auto" className={styles.quoteCard} id={id} role="dialog" aria-label={player.name + " scorer comparison"}>
      <header><strong>{player.name}</strong><button type="button" popoverTarget={id} popoverTargetAction="hide" aria-label="Close price details">×</button></header>
      <p>Anytime goalscorer</p>
      <dl className={styles.priceFigures}>
        <div className={styles.marketOdds}><dt>{logo && <Image unoptimized width={32} height={20} src={logo} alt="" />}{bookName ?? "UK bookmaker odds"}</dt><dd>{odds ?? "—"}</dd></div>
        <div className={styles.modelOdds}><dt>Our fair</dt><dd>{fairText}</dd></div>
        {edge && displayFair !== null && <div><dt>Model scoring chance</dt><dd>{(100 / displayFair).toFixed(1)}%</dd></div>}
        {quote && <div><dt>Bookmaker implied chance</dt><dd>{(100 / quote.decimal).toFixed(1)}%</dd></div>}
        {edge && <><div><dt>Probability edge</dt><dd>{signedMetric(edge.gap, " pp")}</dd></div>
          <div data-tone={evTone(edge.ev)}><dt>Estimated EV</dt><dd>{ev}</dd></div></>}
        {verdict.tier === "descriptive" && <div className={styles.descriptive}><dt>Price gap · not a current comparison</dt><dd>{signedMetric(verdict.gap, "%")}</dd></div>}
        {displayFair !== null && <div data-review={oldHistory || undefined}><dt>Latest league match in model</dt><dd>{Number.isFinite(historyAt) && !historyUnverified ? <time dateTime={player.inputThrough ?? undefined}>{historyDay.format(historyAt)}</time> : "Unverified"}</dd></div>}
        {held && player.latestLeagueAppearance && <div><dt>Latest league appearance</dt><dd><time dateTime={player.latestLeagueAppearance}>{historyDay.format(Date.parse(player.latestLeagueAppearance))}</time></dd></div>}
      </dl>
      {reason && <p className={styles.priceReason}>{reason}</p>}
      {old && reason !== "Bookmaker odds need rechecking" && <p className={styles.priceReason}>Bookmaker odds need rechecking.</p>}
      {review && <p className={styles.largeEdge}>Large model edge. Recheck the odds and expected start.</p>}
      {player.signal && <p className={styles.priceReason}>Published signal: {ukFootballBookName(player.signal.bookmaker)} {player.signal.decimal.toFixed(2)} against our fair {player.signal.fair.toFixed(2)}, issued {checked(player.signal.issuedAt)}.</p>}
      {quote && <small>Bookmaker odds checked <time dateTime={quote.capturedAt}>{checked(quote.capturedAt)}</time></small>}
      {displayFair !== null && <small>Model priced <time dateTime={player.fairAt ?? undefined}>{checked(player.fairAt)}</time> · assumes a start</small>}
    </div>
  </>;
}
