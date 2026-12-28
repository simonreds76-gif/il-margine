import Link from "next/link";
import { leagueNames, signed, type ClubLine, type ClubRecord } from "@/lib/club-records";
import { researchClubSlug } from "@/lib/football-research-links";
import styles from "./season-returns.module.css";

const tone = (value: number) => value >= 0 ? "up" : "down";
export type SeasonClub = ClubRecord & { now: ClubLine };

/** One row per club, plain HTML. `part` swaps this season's record for its home or away half. */
export default function SeasonReturnsTable({ label, clubs, from, first = 1, league = false, part = "now" }: {
  label: string; clubs: SeasonClub[]; /** First season of the long record. */ from?: string; first?: number; /** Say which league each club plays in. */ league?: boolean; part?: "now" | "home" | "away";
}) {
  return <div className={styles.frame}><table className={styles.table} aria-label={label}>
    <thead><tr><th scope="col"><span className="sr-only">Place</span></th><th scope="col">Club</th><th scope="col" className={styles.wide}>Bets</th><th scope="col" className={styles.wide}>Won</th><th scope="col">Profit</th><th scope="col" className={from && styles.wide}>ROI</th>{from && <th scope="col">Since {from}</th>}</tr></thead>
    <tbody>{clubs.map((club, i) => {
      const row = club[part], slug = researchClubSlug(club.league, club.name);
      return <tr key={club.name}><td>{first + i}</td><th scope="row"><span className={styles.club}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {club.crest ? <img src={club.crest} alt="" width={30} height={30} loading="lazy" /> : <i />}
        <span>{slug ? <Link href={`/football-atlas/clubs/${slug}`} prefetch={false}>{club.name}</Link> : club.name}<small>{league && <span>{leagueNames[club.league]}</span>}<span className={styles.narrow}>{row.wins} won from {row.bets}</span></small></span></span></th>
        <td className={styles.wide}>{row.bets}</td><td className={styles.wide}>{row.wins}</td><td data-tone={tone(row.profit)}>{signed(row.profit, 2)}u</td><td className={from && styles.wide} data-tone={tone(row.roi)}>{signed(row.roi)}%</td>
        {from && <td><b data-tone={tone(club.roi)}>{signed(club.roi)}%</b><small>{club.bets} bets</small></td>}</tr>;
    })}</tbody>
  </table></div>;
}
