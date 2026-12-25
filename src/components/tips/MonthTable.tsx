"use client";

import { useEffect, useState } from "react";
import type { MonthRow } from "@/components/MonthlyBreakdown";
import { signedUnits, tone } from "@/lib/tip-words";
import styles from "./tips.module.css";

const month = (value: string) => new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(`${value}-15T12:00:00Z`));

/** Profit and loss by month, one sport. The rows come from the same cached record as the rest of the page. */
export default function MonthTable({ scope }: { scope: "props" | "tennis" }) {
  const [rows, setRows] = useState<MonthRow[]>([]);
  useEffect(() => {
    let live = true;
    fetch(`/api/public-record?scope=monthly&monthlyScope=${scope}`).then(response => response.ok ? response.json() : null)
      .then(data => { if (live && data?.show) setRows(data.rows ?? []); }).catch(() => {});
    return () => { live = false; };
  }, [scope]);
  if (!rows.length) return null;
  const tallest = Math.max(1, ...rows.map(row => Math.abs(Number(row.total_profit))));
  return <section id="monthly" className={styles.section} aria-labelledby="months-title">
    <h2 id="months-title">Month by month</h2>
    <p>{scope === "props" ? "All football player props." : "All tennis tips."}</p>
    <div className={`${styles.card} ${styles.months}`}><table>
      <thead><tr><th scope="col">Month</th><th scope="col"><span className="sr-only">Profit bar</span></th><th scope="col">Bets</th><th scope="col">Won</th><th scope="col">Staked</th><th scope="col">P/L</th><th scope="col">ROI</th></tr></thead>
      <tbody>{rows.map(row => { const profit = Number(row.total_profit), roi = Number(row.roi); return <tr key={row.month}>
        <th scope="row">{month(row.month)}</th><td aria-hidden="true"><i data-tone={tone(profit)} style={{ width: `${Math.abs(profit) / tallest * 100}%` }} /></td>
        <td>{row.total_bets}</td><td>{row.wins}</td><td>{Number(row.total_stake).toFixed(1)}u</td><td data-tone={tone(profit)}>{signedUnits(profit)}</td><td data-tone={tone(roi)}>{roi > 0 ? "+" : ""}{roi.toFixed(1)}%</td></tr>; })}</tbody>
    </table></div>
  </section>;
}
