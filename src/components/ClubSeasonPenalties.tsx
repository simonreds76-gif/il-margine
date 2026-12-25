import Link from "next/link";
import { newsDate } from "@/lib/penalty-news";
import { seasonPenaltyOutcome, type SeasonPenalty } from "@/lib/club-season-penalties";
import styles from "./penalty-pages.module.css";

/** The season's league penalties, newest first. Facts only: they never change the order beside them. */
export default function ClubSeasonPenalties({ penalties, season, recordedTo }: { penalties: SeasonPenalty[]; season: string; recordedTo: string }) {
  const scored = penalties.filter(row => row.outcome === "scored").length;
  return <section aria-labelledby="season-penalties" className={styles.panel}>
    <div className={styles.panelHead}><h2 id="season-penalties">League penalties {season}</h2>
      {penalties.length ? <p><b>{scored}</b> scored from <b>{penalties.length}</b></p> : null}</div>
    {penalties.length ? <ol className={styles.taken}>{penalties.map((row, index) => {
      const good = row.outcome === "scored";
      const line = <><svg viewBox="0 0 24 24" data-good={good || undefined} fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{good ? <path d="m7 12.5 3.4 3.4L17 9" /> : <path d="m8 8 8 8m0-8-8 8" />}</svg>
        <span><strong>{row.player}</strong> v {row.opponent}</span>
        <span><b data-good={good || undefined}>{seasonPenaltyOutcome[row.outcome] ?? "Taken"}</b><time dateTime={row.date}>{newsDate(row.date)}</time></span></>;
      return <li key={`${row.date}-${index}`}>{row.slug ? <Link href={`/penalty-news/${row.slug}`} prefetch={false}>{line}</Link> : <div>{line}</div>}</li>;
    })}</ol> : <p className={styles.quiet}>No league penalty taken yet this season.</p>}
    <p className={styles.foot}>League penalties recorded to <time dateTime={recordedTo}>{newsDate(recordedTo)}</time></p>
  </section>;
}
