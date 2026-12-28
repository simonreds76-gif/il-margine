import Link from "next/link";
import { clubRecords, leagueNames, signed } from "@/lib/club-records";
import { seasonReturns } from "@/lib/season-returns.mjs";
import styles from "./season-returns.module.css";

/** The best club to back in each league this season, with the way to the full table. */
export default function SeasonLeaders() {
  const { season, clubs } = seasonReturns(clubRecords);
  return <section className={styles.leaders} aria-labelledby="season-leaders">
    <h2 id="season-leaders" className={styles.leadersTitle}>Most profitable in {season}</h2>
    <ul>{Object.keys(leagueNames).map(league => clubs.find(club => club.league === league)).map(club => club && <li key={club.name}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {club.crest && <img src={club.crest} alt="" width={24} height={24} />}<span>{club.name}</span> <b>{signed(club.now.profit, 2)}u</b></li>)}</ul>
    <Link href="/football-atlas/most-profitable-teams" prefetch={false}>See all {clubs.length} clubs</Link>
  </section>;
}
