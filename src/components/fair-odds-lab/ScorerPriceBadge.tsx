"use client";

import Image from "next/image";
import { useId } from "react";
import { ukFootballBookLogo, ukFootballBookName } from "@/lib/football-uk-prices";
import { useScorerClock } from "./ScorerPricingClock";
import { reviewEvPercent, scorerComparison, signedMetric, type ScorerProfile } from "./scorer-comparison";
import styles from "./tactical-pitch.module.css";

const shortBook: Record<string, string> = {
  "BetMGM UK": "BetMGM", "Grosvenor Sport": "Grosvenor",
};
const clock = new Intl.DateTimeFormat("en-GB", { day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", timeZone:"Europe/London" });
const historyDay = new Intl.DateTimeFormat("en-GB", { day:"numeric", month:"short", year:"numeric", timeZone:"UTC" });
function checked(stamp?: string | null) {
  return stamp && Number.isFinite(Date.parse(stamp)) ? clock.format(new Date(stamp)) + " UK" : "Unavailable";
}

export function ScorerPriceBadge({ player }: { player: ScorerProfile & { name: string } }) {
  const id = useId();
  const time = useScorerClock();
  if (!time) return null;
  const { fair, quote, edge, reason, priceFresh } = scorerComparison(player, time);
  const odds = quote?.decimal.toFixed(2);
  const logo = quote && ukFootballBookLogo(quote.bookmaker);
  const bookName = quote ? ukFootballBookName(quote.bookmaker) : null;
  const fairText = fair == null ? "—" : (player.limited ? "~" : "") + fair.toFixed(2);
  const ev = edge && signedMetric(edge.ev, "%");
  const positive = edge != null && edge.ev > 1e-9;
  const review = edge != null && edge.ev >= reviewEvPercent;
  const historyAt = Date.parse(player.inputThrough ?? "");
  const historyDays = Math.floor((time.now - historyAt) / 86_400_000);
  const oldHistory = historyDays >= 30;
  const old = quote && !priceFresh && time.now < time.kickoff;
  const label = [player.name, quote ? bookName + " " + odds : "No UK odds", "our fair odds " + fairText,
    ev ? "estimated EV " + ev + (review ? ", check this large edge" : "") : reason].join(", ");
  return <>
    <button type="button" className={styles.atg} popoverTarget={id} title={label} aria-label={label + ". Show scorer comparison"}
      data-value={positive || undefined} data-review={review || undefined} data-unpriced={!quote && !fair || undefined} data-stale={old || undefined}>
      <span className={styles.bookLine}>{quote ? <><span>{shortBook[quote.bookmaker] ?? bookName}</span><b>{odds}</b></> : "No UK odds"}</span>
      <span className={styles.fairLine}>Fair <b>{fairText}</b></span>
      {ev && <span className={styles.evLine}>{review && <span className={styles.reviewMark}>⚠ </span>}<span className={styles.evLabel}>EV </span>{ev}</span>}
      {!ev && fair !== null && player.limited && <span className={styles.savedLine}>EV n/a</span>}
      {old && <span className={styles.savedLine}>Recheck odds</span>}
    </button>
    <div popover="auto" className={styles.quoteCard} id={id} role="dialog" aria-label={player.name + " scorer comparison"}>
      <header><strong>{player.name}</strong><button type="button" popoverTarget={id} popoverTargetAction="hide" aria-label="Close price details">×</button></header>
      <p>Anytime goalscorer</p>
      <dl className={styles.priceFigures}>
        <div><dt>{logo && <Image unoptimized width={32} height={20} src={logo} alt="" />}{bookName ?? "UK bookmaker odds"}</dt><dd>{odds ?? "—"}</dd></div>
        <div><dt>Our fair odds</dt><dd>{fairText}</dd></div>
        {fair !== null && <div><dt>Model scoring chance</dt><dd>{(100 / fair).toFixed(1)}%</dd></div>}
        {quote && <div><dt>Bookmaker implied chance</dt><dd>{(100 / quote.decimal).toFixed(1)}%</dd></div>}
        {edge && <><div><dt>Probability edge</dt><dd>{signedMetric(edge.gap, " pp")}</dd></div>
          <div data-value={positive || undefined} data-review={review || undefined}><dt>Estimated EV</dt><dd>{ev}</dd></div></>}
        {fair !== null && Number.isFinite(historyAt) && <div data-review={oldHistory || undefined}><dt>Latest player match used</dt><dd><time dateTime={player.inputThrough ?? undefined}>{historyDay.format(historyAt)}</time>{oldHistory && <small>{historyDays} days ago</small>}</dd></div>}
      </dl>
      {reason && <p className={styles.priceReason}>{reason}</p>}
      {review && <p className={styles.largeEdge}>Large model edge. Recheck the odds and expected start.</p>}
      {quote && <small>Bookmaker odds checked <time dateTime={quote.capturedAt}>{checked(quote.capturedAt)}</time></small>}
      {fair !== null && <small>Model priced <time dateTime={player.fairAt ?? undefined}>{checked(player.fairAt)}</time> · assumes a start</small>}
    </div>
  </>;
}
