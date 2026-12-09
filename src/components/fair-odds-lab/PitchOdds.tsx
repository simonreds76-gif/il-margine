import Image from "next/image";
import { evTone, signedMetric } from "./scorer-comparison";
import styles from "./tactical-pitch.module.css";

/** The bookmaker's own mark, unboxed. Shared by both pitches, the list view and the player panel. */
export function BookMark({ bookName, logo }: { bookName: string | null; logo: string | null }) {
  if (!logo) return null;
  return <span className={styles.bookMark} data-brand={bookName}>
    {bookName === "Betfair" ? <svg viewBox="409 55 317 251" aria-hidden="true" focusable="false">
      <image href="/bookmakers/betfair-official.png" width="2000" height="359"/>
    </svg> : <Image unoptimized src={logo} width={30} height={18} alt="" />}
  </span>;
}

/** Sits ABOVE the portrait: UK bookmaker mark and decimal odds. */
export function PitchBookLine({ bookName, logo, odds }: { bookName: string | null; logo: string | null; odds: number | null }) {
  return <span className={styles.bookLine} data-empty={odds === null || undefined}>
    {odds === null ? <span className={styles.noPrice}>No UK price</span> : <>
      <BookMark bookName={bookName} logo={logo}/>
      {!logo && bookName && <span className={styles.bookText}>{bookName}</span>}
      <b>{odds.toFixed(2)}</b>
    </>}
  </span>;
}

/** Sits BELOW the name: our fair odds, then a signed EV only when the comparison is valid and current. */
export function PitchFairLine({ fair, ev }: { fair: number | null; ev: number | null }) {
  return <span className={styles.below}>
    <span className={styles.fairLine}><span className={styles.fairLabel}><span className={styles.fairOur}>Our </span>fair</span> <b>{fair === null ? "—" : fair.toFixed(2)}</b></span>
    {ev !== null && <span className={styles.evLine} data-tone={evTone(ev)}>{signedMetric(ev, "%")}</span>}
  </span>;
}
