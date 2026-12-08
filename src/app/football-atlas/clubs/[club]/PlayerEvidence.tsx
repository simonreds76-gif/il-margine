import type { ResearchPlayerMatch } from "@/lib/football-research";
import styles from "./club.module.css";

type Stat = "shots" | "onTarget" | "assists" | "goals" | "xg" | "priorSeriesXg" | "tackles" | "fouls" | "foulsWon" | "saves";
const statLabels: Record<Stat, string> = {
  shots: "Shots", onTarget: "Shots on target", assists: "Assists", goals: "Goals", xg: "Expected goals",
  priorSeriesXg: "Expected goals · earlier series", tackles: "Tackles", fouls: "Fouls committed",
  foulsWon: "Fouls won", saves: "Saves",
};
const attack: Stat[] = ["shots", "onTarget", "goals", "assists"];
const goalkeeper: Stat[] = ["saves", "shots", "onTarget", "assists"];

function recordedStat(rows: ResearchPlayerMatch[], key: Stat) {
  const covered = rows.filter(m => typeof m[key] === "number");
  const minutes = covered.reduce((n, m) => n + m.minutes, 0);
  const sum = covered.reduce((n, m) => n + (m[key] ?? 0), 0);
  const decimals = key === "xg" || key === "priorSeriesXg" ? 2 : 0;
  return { total: covered.length ? sum.toFixed(decimals) : "—", rate: minutes ? (sum * 90 / minutes).toFixed(2) : "—", count: covered.length, minutes };
}

function StatIcon({ name }: { name: Stat }) {
  return <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {name === "shots" ? <><circle cx="16" cy="8" r="4.5"/><path d="M3 15h7m-6 4 6-2m-3-6 4-1"/></> :
      name === "onTarget" ? <><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.4"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4"/></> :
      name === "goals" ? <><path d="M2.5 19V6h19v13M3 15h18M7 6v9m5-9v9m5-9v9M3 10.5h18"/><circle cx="16" cy="17.5" r="2.5" fill="currentColor"/></> :
      name === "assists" ? <><circle cx="5" cy="18.5" r="2.3"/><path d="M6 13c1-5 5-7 14-7m-4-3 4 3-4 4"/></> :
      <><path d="M4 11v7a3 3 0 0 0 3 3h7l6-7-2-2-4 3V4a1.5 1.5 0 0 0-3 0v6-7a1.5 1.5 0 0 0-3 0v7-5a1.5 1.5 0 0 0-3 0v7"/></>}
  </svg>;
}

export default function PlayerEvidence({ matches, position }: { matches: ResearchPlayerMatch[]; position: string }) {
  const primary = position === "Goalkeeper" ? goalkeeper : attack;
  const starts = matches.filter(m => m.started === true).length;
  const rolesKnown = matches.filter(m => typeof m.started === "boolean").length;
  const recent = matches.slice(0, 5);
  const onTarget = recent.filter(m => m.onTarget !== null);
  const stats = (Object.keys(statLabels) as Stat[]).filter(key => key !== "priorSeriesXg" || matches.some(m => m.priorSeriesXg != null));
  return <>
    <div className={styles.metricGrid} aria-label="Player statistics from recorded matches">
      {primary.map(key => {
        const v = recordedStat(matches, key);
        return <div key={key} className={styles.metric}><div><StatIcon name={key}/><span>{statLabels[key]}</span></div>
          <div className={styles.metricValue}><strong>{v.total}</strong>{v.minutes > 0 && <span>{v.rate} /90</span>}</div>
          <small>{matches.length ? `${v.count}/${matches.length} apps · ${v.minutes} min` : "No appearance log"}</small></div>;
      })}
    </div>
    {onTarget.length > 0 && <p className={styles.shotFrequency}>
      <b>1+ shot on target</b> in {onTarget.filter(m => (m.onTarget ?? 0) > 0).length} of {onTarget.length} covered
      {onTarget.length === 1 ? " appearance" : " appearances"} · latest {recent.length} recorded
    </p>}
    {matches.length > 0 && <details className={styles.breakdown}><summary>Full stats and per 90 <span>{stats.length} measures</span></summary>
      <p>Starts recorded in {rolesKnown} of {matches.length} appearances · {rolesKnown ? starts : "—"} starts. Each per-90 rate uses the minutes with that measure recorded.</p>
      <div className={styles.statBreakdown} tabIndex={0} role="region" aria-label="Player statistics and recorded coverage">
        <table><thead><tr><th>Statistic</th><th>Total</th><th>Per 90</th><th>Apps</th><th>Minutes</th></tr></thead>
          <tbody>{stats.map(key => {const v = recordedStat(matches, key); return <tr key={key}><th scope="row">{statLabels[key]}</th>
            <td>{v.total}</td><td>{v.rate}</td><td>{v.count}/{matches.length}</td><td>{v.minutes}</td></tr>;})}</tbody>
        </table>
      </div>
    </details>}
  </>;
}
