import Link from "next/link";
import players from "@/data/atlas-popular-players.json";
import styles from "./PopularPlayers.module.css";

/** Plain links to the Return Atlas player pages. The names are checked against the archive in the tests. */
export default function PopularPlayers() {
  return <nav className={styles.root} aria-labelledby="popular-players">
    <h3 id="popular-players">Which tennis players are profitable to bet on?</h3>
    <p>ROI, luck range and results for 200+ ATP players, one page each.</p>
    <ul>{players.map(player => <li key={player.slug}><Link href={`/return-atlas/players/${player.slug}`} prefetch={false}>{player.name}</Link></li>)}
      <li><Link href="/return-atlas/players" prefetch={false} className={styles.all}>All players, A to Z</Link></li></ul>
  </nav>;
}
