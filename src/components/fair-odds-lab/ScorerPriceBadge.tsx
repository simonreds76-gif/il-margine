"use client";

import Image from "next/image";
import { useId } from "react";
import { ukFootballBookLogo, ukFootballBookName } from "@/lib/football-uk-prices";
import { useScorerClock } from "./ScorerPricingClock";
import { evTone, isScorerKeeper, reviewEvPercent, scorerComparison, signedMetric, type ScorerProfile } from "./scorer-comparison";
import styles from "./tactical-pitch.module.css";

const clock = new Intl.DateTimeFormat("en-GB", { day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", timeZone:"Europe/London" });
const historyDay = new Intl.DateTimeFormat("en-GB", { day:"numeric", month:"short", year:"numeric", timeZone:"UTC" });
function checked(stamp?: string | null) {
  return stamp && Number.isFinite(Date.parse(stamp)) ? clock.format(new Date(stamp)) + " UK" : "Unavailable";
}

export function ScorerPriceBadge({ player }: { player: ScorerProfile & { name: string; role?: string | null } }) {
  const id = useId();
  const time = useScorerClock();
  if (!time || isScorerKeeper(player.role)) return null;
  const { displayFair, quote, edge, reason, priceFresh, historyBehind, historyUnverified } = scorerComparison(player, time);
  const odds = quote?.decimal.toFixed(2);
  const logo = quote && ukFootballBookLogo(quote.bookmaker);
  const bookName = quote ? ukFootballBookName(quote.bookmaker) : null;
  const fairText = displayFair == null ? "—" : displayFair.toFixed(2);
  const held = historyBehind || historyUnverified;
  const ev = edge && signedMetric(edge.ev, "%");
  const positive = edge != null && edge.ev > 1e-9;
  const review = edge != null && edge.ev >= reviewEvPercent;
  const historyAt = Date.parse(player.inputThrough ?? "");
  const historyDays = Math.floor((time.now - historyAt) / 86_400_000);
  const oldHistory = historyDays >= 30;
  const old = quote && !priceFresh && time.now < time.kickoff;
  const label = [player.name, quote ? bookName + " " + odds : "No UK odds", "Our fair " + fairText,
    ev ? "estimated EV " + ev + (review ? ", check this large edge" : "") : reason,
    old ? "Recorded bookmaker odds need rechecking" : null].filter(Boolean).join(", ");
  return <>
    <button type="button" className={styles.atg} popoverTarget={id} title={label} aria-label={label + ". Show scorer comparison"}
      data-value={positive || undefined} data-tone={evTone(edge?.ev)} data-review={review || undefined} data-unpriced={!quote && !displayFair || undefined}
      data-attention={held || player.limited || old || undefined} data-stale={old || undefined}>
      <span className={styles.bookLine}>{quote ? <>{logo && <span className={styles.bookMark} data-brand={bookName}>
        {bookName === "Betfair" ? <svg viewBox="409 55 317 251" aria-hidden="true" focusable="false">
          <image href="/bookmakers/betfair-official.png" width="2000" height="359"/>
        </svg> : <Image unoptimized src={logo} width={30} height={18} alt="" />}
      </span>}<b>{odds}</b></> : "No UK odds"}</span>
      {old && <span className={styles.evLine}>Recorded</span>}
      {displayFair !== null && <span className={styles.fairLine}>Our fair <b>{fairText}</b></span>}
      {ev && <span className={styles.evLine}>{review && <span className={styles.reviewMark}>⚠ </span>}<span className={styles.evLabel}>EV </span>{ev}</span>}
    </button>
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
        {displayFair !== null && <div data-review={oldHistory || undefined}><dt>Latest league match in model</dt><dd>{Number.isFinite(historyAt) && !historyUnverified ? <time dateTime={player.inputThrough ?? undefined}>{historyDay.format(historyAt)}</time> : "Unverified"}</dd></div>}
        {held && player.latestLeagueAppearance && <div><dt>Latest league appearance</dt><dd><time dateTime={player.latestLeagueAppearance}>{historyDay.format(Date.parse(player.latestLeagueAppearance))}</time></dd></div>}
      </dl>
      {reason && <p className={styles.priceReason}>{reason}</p>}
      {old && reason !== "Bookmaker odds need rechecking" && <p className={styles.priceReason}>Bookmaker odds need rechecking.</p>}
      {review && <p className={styles.largeEdge}>Large model edge. Recheck the odds and expected start.</p>}
      {quote && <small>Bookmaker odds checked <time dateTime={quote.capturedAt}>{checked(quote.capturedAt)}</time></small>}
      {displayFair !== null && <small>Model priced <time dateTime={player.fairAt ?? undefined}>{checked(player.fairAt)}</time> · assumes a start</small>}
    </div>
  </>;
}
