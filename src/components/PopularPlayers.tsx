import Link from "next/link";
import popular from "@/data/atlas-popular-players.json";
import { signedRoi } from "@/lib/atlas-player-links.mjs";
import FixturePhoto from "./FixturePhoto";
import LuckBar from "./LuckBar";
import ToolEmblem from "./ToolEmblem";
import styles from "./PopularPlayers.module.css";

const Person = <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 22v-4c0-6 16-6 16 0v4" /></svg>;
const verdict: Record<string, string> = { inside: "Within luck", above: "Above luck", below: "Below luck" };

/** Entrance to the player returns pages. Figures are written by scripts/build-atlas-player-links.mjs with each site build. */
export default function PopularPlayers() {
  return <nav className={styles.root} aria-labelledby="popular-players">
    <div className={styles.head}>
      <ToolEmblem name="players" className={styles.emblem} />
      <div><h3 id="popular-players">Which tennis players are profitable to bet on?</h3>
        <p>ROI from backing each player in all his ATP matches since {popular.since}.</p></div>
    </div>
    <p className={styles.key}><span className={styles.keyBand} aria-hidden="true" />Range luck alone explains <span className={styles.keyDot} aria-hidden="true" />His ROI</p>
    <ul className={styles.grid}>{popular.players.map(player => <li key={player.slug}>
      <Link href={`/return-atlas/players/${player.slug}`} prefetch={false} className={styles.card}>
        <span className={styles.who}><FixturePhoto src={player.photo} className={styles.photo} size={44} fallback={Person} /><strong>{player.name}</strong></span>
        <span className={styles.figures}><b data-up={player.roi > 0}>{signedRoi(player.roi)}</b><small>{player.bets} matches</small></span>
        <LuckBar low={player.low} high={player.high} roi={player.roi} />
        <small className={styles.verdict} data-luck={player.luck}>{verdict[player.luck]}</small>
      </Link></li>)}</ul>
    <div className={styles.more}>
      <Link href="/return-atlas/players" prefetch={false} className={styles.all}>Every active player with {popular.minimum}+ matches</Link>
      <Link href="/return-atlas" prefetch={false}>Compare in Return Atlas</Link>
    </div>
  </nav>;
}
