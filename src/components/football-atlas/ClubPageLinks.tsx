import Image from "next/image";
import Link from "next/link";
import { clubRecords, leagueNames, signed } from "@/lib/club-records";
import { researchClubSlug } from "@/lib/football-research-links";
import styles from "./ClubPageLinks.module.css";

/** The table above needs JavaScript. These plain links lead readers and search engines to each club's page. */
export default function ClubPageLinks() {
  return <section className={styles.links} aria-labelledby="club-pages-title">
    <h2 id="club-pages-title">Every club&apos;s own page</h2>
    <p>Betting record by season, form, xG, line-ups and player stats.</p>
    {Object.entries(leagueNames).map(([league, label], index) => <details key={league} open={index === 0}><summary><Image src={`/league-logos/${league === "premier-league" ? "epl" : league}.png`} alt="" width={26} height={26} unoptimized />{label}</summary>
      <ul>{clubRecords.filter(record => record.league === league).map(record => {
        const slug = researchClubSlug(league, record.name);
        return slug && <li key={slug}><Link href={`/football-atlas/clubs/${slug}`} prefetch={false}>{record.crest && <Image src={record.crest} alt="" width={26} height={26} loading="lazy" unoptimized />}<span>{record.name}</span>{record.bets >= 30 && <small data-up={record.roi >= 0}>{signed(record.roi)}%</small>}</Link></li>;
      })}</ul></details>)}
  </section>;
}
