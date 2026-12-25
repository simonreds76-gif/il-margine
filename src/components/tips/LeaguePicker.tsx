"use client";

import { useId } from "react";
import Image from "next/image";
import { tone } from "@/lib/tip-words";
import styles from "./tips.module.css";

export type League = { id: string; name: string; logoPath: string; logo?: "light" | "invert" };
export type LeagueStats = { total_bets: number; roi: number };
const SMALL = 50;
const percent = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;

/** Filters the whole page: the open tips, the record and the results. Cards on a wide screen, one menu on a phone. */
export default function LeaguePicker({ leagues, value, onChange, stats, label }: {
  leagues: readonly League[]; value: string; onChange: (id: string) => void; stats: (id: string) => LeagueStats; label: string;
}) {
  const id = useId(), chosen = stats(value);
  // A grey ROI and "only": too few bets to say much.
  const summary = (row: LeagueStats) => !row.total_bets ? "No settled bets yet" : `${row.total_bets < SMALL ? "Only " : ""}${row.total_bets.toLocaleString("en-GB")} bets`;
  return <section id="competition-filter" className={styles.picker} aria-label={label}>
    <div className={styles.menu}>
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={event => onChange(event.target.value)} aria-controls="picks competition-record recent-results">
        {leagues.map(league => <option key={league.id} value={league.id}>{league.name}</option>)}
      </select>
      <p>{summary(chosen)}{chosen.total_bets > 0 && <>, <b data-tone={chosen.total_bets < SMALL ? undefined : tone(chosen.roi)}>{percent(chosen.roi)} ROI</b></>}</p>
    </div>
    <div className={styles.leagues}>{leagues.map(league => {
      const row = stats(league.id), small = row.total_bets < SMALL;
      return <button key={league.id} type="button" aria-pressed={league.id === value} aria-controls="picks competition-record recent-results" onClick={() => onChange(league.id)}>
        <span className={styles.leagueLogo} data-logo={league.logo}><Image src={league.logoPath} alt="" width={34} height={34} unoptimized /></span>
        <span><strong>{league.name}</strong><small>{summary(row)}</small></span>
        {row.total_bets > 0 && <b data-tone={small ? undefined : tone(row.roi)}>{percent(row.roi)}</b>}
      </button>;
    })}</div>
  </section>;
}
