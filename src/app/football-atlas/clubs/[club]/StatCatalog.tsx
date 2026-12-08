"use client";

import { useState } from "react";
import type { ResearchMetric } from "@/lib/football-research";
import styles from "./club.module.css";

type MetricRow = { date: string; opponent: string; competition?:string; metricValues?: (number | null)[]; minutes?: number };

const fmt = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 });
const aggregationLabels = { sum: "Total", mean: "Average", max: "Highest" };

export default function StatCatalog({ catalog, rows, kind, keeper = false }: {
  catalog: ResearchMetric[]; rows: MetricRow[]; kind: "player" | "club"; keeper?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState("");
  const [selectedMatch,setMatch] = useState("");
  const matchKey = (m:MetricRow)=>[m.date,m.opponent,m.competition ?? ""].join("|");
  const chosenMatch = selectedMatch && rows.find(row=>matchKey(row)===selectedMatch);
  const sample = chosenMatch ? [chosenMatch] : rows;
  const metrics = catalog.map((metric, index) => ({ metric, index }));
  const groups = [...new Set(metrics.map(({ metric }) => metric.group))];
  const groupFilter = groups.includes(group) ? group : "";
  const available = rows.filter(row => metrics.some(({ index }) => typeof row.metricValues?.[index] === "number")).length;
  if (!catalog.length || !rows.length) return null;
  if (!available) return <p className={styles.note}>Extended {kind} statistics are unavailable for these matches.</p>;
  const term=query.trim().toLocaleLowerCase();
  const displayed = metrics.filter(({ metric,index }) => (!groupFilter || metric.group === groupFilter) &&
    metric.label.toLocaleLowerCase().includes(term) &&
    (kind==="club" || keeper || groupFilter || term || metric.group!=="Goalkeeping" || sample.some(row => (row.metricValues?.[index]??0)!==0)));
  return <details className={styles.catalog}>
    <summary>Explore more {kind} stats <span>{available}/{rows.length} matches covered</span></summary>
    <div className={styles.metricTools}>
      <label>Match<select aria-label={kind+" statistics match"} value={chosenMatch?selectedMatch:""} onChange={e=>setMatch(e.target.value)}>
        <option value="">Season sample</option>
        {rows.map(m=><option value={matchKey(m)} key={matchKey(m)}>{m.date.slice(0,10)} · {m.opponent}{m.competition ? " · "+m.competition : ""}</option>)}
      </select></label>
      <label>Stat group<select value={groupFilter} onChange={e => setGroup(e.target.value)}>
        <option value="">All groups</option>{groups.map(g => <option key={g}>{g}</option>)}
      </select></label>
      <label>Find a statistic<input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search by name"/></label>
    </div>
    <div className={styles.statBreakdown} role="region" tabIndex={0} aria-label={`Extended ${kind} statistics`}>
      <table><thead><tr><th>Statistic</th><th>Recorded value</th><th>{kind === "player" ? "Per 90" : "Per match"}</th><th>Coverage</th></tr></thead>
        <tbody>{displayed.map(({ metric, index }) => {
          const covered = sample.filter(m => typeof m.metricValues?.[index] === "number");
          const values = covered.map(row => row.metricValues![index] as number);
          const sum = values.reduce((total, value) => total + value, 0);
          const total = metric.aggregation === "mean" ? sum / covered.length : metric.aggregation === "max" ? Math.max(...values) : sum;
          const minutes = covered.reduce((n, m) => n + (m.minutes ?? 0), 0);
          const denominator = kind === "club" ? covered.length : minutes / 90;
          return <tr key={metric.key}><th scope="row">{metric.label}<small>{metric.group} · {aggregationLabels[metric.aggregation]}</small></th>
            <td>{values.length ? fmt.format(total) : "—"}</td>
            <td>{metric.aggregation === "sum" && denominator > 0 ? fmt.format(sum / denominator) : "—"}</td>
            <td>{covered.length}/{sample.length}{kind === "player" && <small>{minutes} min</small>}</td></tr>;
        })}</tbody>
      </table>
      {!displayed.length && <p className={styles.empty}>No matching statistics in this group.</p>}
    </div>
  </details>;
}
