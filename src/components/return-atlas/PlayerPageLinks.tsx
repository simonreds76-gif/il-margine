import Link from "next/link";
import { readAtlasArchive } from "@/lib/atlas-player-archive.mjs";
import { PAGE_MINIMUM, playerDirectory } from "@/lib/atlas-player-pages.mjs";
import styles from "./player-pages.module.css";

/** The ranking above needs JavaScript. These plain links lead readers and search engines to each player. */
export default function PlayerPageLinks() {
  const players = playerDirectory(readAtlasArchive());
  const newest = players.reduce((day, player) => player.last > day ? player.last : day, "");
  const active = players.filter(player => player.last.slice(0, 4) === newest.slice(0, 4))
    .toSorted((a, b) => b.bets - a.bets).slice(0, 24).toSorted((a, b) => a.name.localeCompare(b.name, "en-GB"));
  return <section className={styles.links} aria-labelledby="player-pages-title">
    <h2 id="player-pages-title">Betting record by player</h2>
    <p>One page for every player still on tour with {PAGE_MINIMUM} or more priced ATP main-draw matches since 2021: returns by surface, season, opponent, tournament and price.</p>
    <ul>{active.map(player => <li key={player.slug}><Link href={`/return-atlas/players/${player.slug}`} prefetch={false}>{player.name}</Link></li>)}</ul>
    <Link className={styles.more} href="/return-atlas/players" prefetch={false}>Every active player with {PAGE_MINIMUM}+ matches, A to Z →</Link>
  </section>;
}
