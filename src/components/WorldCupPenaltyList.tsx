import Link from "next/link";
import { inSentence, worldCupOutcome, worldCupTeamName, type WorldCupPenalty, type WorldCupTeam } from "@/lib/world-cup-penalties";
import styles from "./penalty-pages.module.css";

const day = (date: string) => new Date(`${date}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const RANK = ["", "Our first choice", "Our second choice"];

/** Penalties from the matches themselves. Teams given: every row links to its country. */
export default function WorldCupPenaltyList({ rows, teams, first }: { rows: WorldCupPenalty[]; teams?: WorldCupTeam[]; /** Our first choice, on a country's own page. */ first?: string }) {
  return <ol className={`${styles.taken} ${teams ? styles.takenAll : ""}`}>{rows.map((row, index) => {
    const good = row.outcome === "scored", team = teams?.find(item => item.key === row.team);
    const line = <><svg viewBox="0 0 24 24" data-good={good || undefined} fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{good ? <path d="m7 12.5 3.4 3.4L17 9" /> : <path d="m8 8 8 8m0-8-8 8" />}</svg>
      <span><strong>{row.taker}</strong>{team ? `, ${team.name}` : ""} v {inSentence(worldCupTeamName(row.opponent))}
        <small>{row.round}, {row.minute}&rsquo;{row.rank !== 1 || !first ? `. ${[RANK[row.rank], row.note].filter(Boolean).join(", ")}` : ""}</small></span>
      <span><b data-good={good || undefined}>{worldCupOutcome[row.outcome]}</b><time dateTime={row.date}>{day(row.date)}</time></span></>;
    return <li key={index}>{team ? <Link href={team.url} prefetch={false}>{line}</Link> : <div>{line}</div>}</li>;
  })}</ol>;
}
