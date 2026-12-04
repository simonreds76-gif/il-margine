import Image from "next/image";
import styles from "./tactical-pitch.module.css";

type PitchOddsProps = {
  bookName: string | null;
  logo: string | null;
  odds: number | null;
  fair: number | null;
};

export function PitchOdds({ bookName, logo, odds, fair }: PitchOddsProps) {
  if (odds === null && fair === null) return null;
  return <span className={styles.pitchOdds}>
    {odds !== null && <span className={styles.bookLine}>
      {logo && <span className={styles.bookMark} data-brand={bookName}>
        {bookName === "Betfair" ? <svg viewBox="409 55 317 251" aria-hidden="true" focusable="false">
          <image href="/bookmakers/betfair-official.png" width="2000" height="359"/>
        </svg> : <Image unoptimized src={logo} width={30} height={18} alt="" />}
      </span>}
      <b>{odds.toFixed(2)}</b>
    </span>}
    {fair !== null && <span className={styles.fairLine}>Our fair <b>{fair.toFixed(2)}</b></span>}
  </span>;
}
