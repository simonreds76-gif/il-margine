import Link from "next/link";
import { signedRoi } from "@/lib/atlas-player-links.mjs";
import type { PlayerReturns } from "@/lib/tennis-matchday.mjs";
import styles from "./PlayerReturnsLinks.module.css";

/** Links each named player to his returns page. A player without a page is left out, never sent to a list. */
export default function PlayerReturnsLinks({ players, label = "Betting record", className = "" }: { players: (PlayerReturns | null | undefined)[]; label?: string; className?: string }) {
  const known = players.filter((player): player is PlayerReturns => Boolean(player));
  if (!known.length) return null;
  return <nav className={`${styles.root} ${className}`} aria-label={`${label}: ${known.map(player => player.name).join(" and ")}`}>
    <span className={styles.label}><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 17h14M3 13l4-5 4 3 6-8m-4 0h4v4" /></svg>{label}</span>
    <ul>{known.map(player => <li key={player.href}><Link href={player.href} prefetch={false} aria-label={`${player.name} betting record, ${signedRoi(player.roi)} ROI from ${player.bets} ATP matches`}>
      <span>{player.name}</span><b data-up={player.roi > 0}>{signedRoi(player.roi)}</b></Link></li>)}</ul>
  </nav>;
}
