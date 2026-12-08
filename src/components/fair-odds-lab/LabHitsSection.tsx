import Image from "next/image";
import Link from "next/link";
import { ukFootballBookLogo, ukFootballBookName } from "@/lib/football-uk-prices";
import { BookMark } from "./PitchOdds";
import { priceGapPercent, signedMetric } from "./scorer-comparison";
import type { LabHighlight } from "./types";

/** Counts published with the winners, so the strip can be reconciled against the settlement ledger. */
export type HitsRecord = {
  settled: number; positiveEvSettled: number; positiveEvWon: number; superSubWins: number;
  firstDate: string | null; lastDate: string | null; lastSettledAt: string | null;
};

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "Europe/London" });
const date = (value?: string | null) => value && Number.isFinite(Date.parse(value)) ? day.format(new Date(value)) : null;

/**
 * Settled winning calls from the existing settlement publication, newest first. Winners only by design:
 * it sits below the fixtures and the price check, and states the size of the record it is drawn from.
 */
export function LabHitsSection({ highlights, record, publishedAt }: { highlights: LabHighlight[]; record: HitsRecord | null; publishedAt: string | null }) {
  const latest = date(highlights[0]?.kickoff ?? highlights[0]?.date);
  return <section id="lab-hits" aria-labelledby="lab-hits-title">
    <header><h2 id="lab-hits-title">Latest settled winners</h2>
      <p>Winning goalscorer prices recorded above our fair. A signal label identifies a published pick.</p></header>
    {highlights.length > 0 ? <ol>{highlights.map(h => {
      const book = ukFootballBookName(h.bestBookmaker), logo = ukFootballBookLogo(h.bestBookmaker);
      const row = <>
        <span className="lh-face">{h.playerPhotoUrl && <Image unoptimized src={h.playerPhotoUrl} width={36} height={36} alt="" />}</span>
        <b>{h.player}</b>
        <span className="lh-ev">{signedMetric(priceGapPercent(h.bestOdds, h.fairOdds), "%")}</span>
        <small>{h.match} · {date(h.kickoff ?? h.date) ?? h.date}{h.kind === "issued_call" ? " · Published signal" : h.kind === "price_comparison" ? " · Tracked price comparison" : ""}</small>
        <span className="lh-price" title={book}>{logo ? <><BookMark bookName={book} logo={logo} /><span className="lb-sr">{book}</span></> : book}
          <b>{h.bestOdds.toFixed(2)}</b><i>fair {h.fairOdds.toFixed(2)}</i></span>
        {h.superSubWin && <small className="lh-sub">Bet365 Super Sub: {h.superSubReplacement} scored after replacing {h.player}, who did not score.</small>}
      </>;
      return <li key={h.id}>{h.href
        ? <Link prefetch={false} className="lh-row" href={h.href} title={`${h.player}: shots, goals and match log`}>{row}</Link>
        : <div className="lh-row">{row}</div>}
    </li>; })}</ol> : <p className="lh-rec">No settled winning call is in the current settlement publication.</p>}
    <p className="lh-rec">{record
      ? <>Settlement record behind this list: {record.positiveEvSettled} settled {record.positiveEvSettled === 1 ? "call" : "calls"} priced above our fair{record.firstDate && record.lastDate ? `, ${date(record.firstDate)} to ${date(record.lastDate)}` : ""}; {record.positiveEvWon} won{record.superSubWins > 0 ? `, ${record.superSubWins} of them through Bet365 Super Sub` : ""} and {record.positiveEvSettled - record.positiveEvWon} lost or were void. {record.settled} calls settled in total{date(record.lastSettledAt) ? `; last settlement ${date(record.lastSettledAt)}` : ""}.</>
      : <>{latest ? `Most recent winner listed: ${latest}. ` : ""}This settlement publication{date(publishedAt) ? `, issued ${date(publishedAt)},` : ""} does not carry reconciliation counts yet, so the size of the full record is not shown.</>}</p>
  </section>;
}
