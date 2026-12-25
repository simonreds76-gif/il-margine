"use client";

import { useMemo, useState } from "react";
import PropMarketIcon from "@/components/PropMarketIcon";
import { buildPropPerformance, type PropKey, type PropRow } from "@/lib/prop-performance";
import { signedUnits, tone } from "@/lib/tip-words";
import TipRow from "./TipRow";
import styles from "./tips.module.css";

const SMALL = 50, STEP = 10;
const orders = { bets: "Most bets", roi: "Highest ROI", profit: "Highest profit" } as const;
const day = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${value.slice(0, 10)}T12:00:00Z`));

/** What each kind of player prop has returned. Open one to see its bets. */
export default function PropRecord({ rows, pending, league }: { rows: PropRow[]; pending: PropRow[]; league: string }) {
  const [open, setOpen] = useState<PropKey | null>(null);
  const [order, setOrder] = useState<keyof typeof orders>("bets");
  const [limit, setLimit] = useState(STEP);
  const props = useMemo(() => buildPropPerformance(rows, pending), [rows, pending]);
  const sorted = [...props].sort((a, b) => (order === "roi" ? (b.roi ?? -Infinity) - (a.roi ?? -Infinity) : order === "profit" ? b.profit - a.profit : b.rows.length - a.rows.length) || a.label.localeCompare(b.label));
  // One lost bet is -100%. The scale comes from the props with enough bets.
  const widest = Math.max(10, ...props.filter(prop => prop.rows.length >= SMALL).map(prop => Math.abs(prop.roi ?? 0)));
  const from = rows.map(row => row.date).filter((date): date is string => Boolean(date)).sort()[0];
  return <section id="prop-performance" className={styles.section} aria-labelledby="props-title">
    <div className={styles.sectionHead}><h2 id="props-title">Which props pay best</h2>
      <label className={styles.sort}>Sort by <select value={order} onChange={event => setOrder(event.target.value as keyof typeof orders)}>{Object.entries(orders).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label></div>
    <p>{league}{from ? `, every bet since ${day(from)}` : ""}. Open a prop to see its bets. A high ROI from fewer than {SMALL} bets says little.</p>
    {sorted.length === 0 ? <p className={styles.empty}>No settled bets here yet.</p> : <ul className={`${styles.card} ${styles.props}`}>{sorted.map(prop => {
      const active = prop.key === open, small = prop.rows.length < SMALL;
      return <li key={prop.key}>
        <button type="button" aria-expanded={active} aria-controls={`prop-${prop.key}`} onClick={() => { setOpen(active ? null : prop.key); setLimit(STEP); }}>
          <span className={styles.propIcon}><PropMarketIcon market={prop.key} className="h-7 w-7" /></span>
          <span className={styles.propName}><strong>{prop.label}</strong><small>{small && prop.rows.length > 0 ? "Only " : ""}{prop.rows.length} {prop.rows.length === 1 ? "bet" : "bets"}, {prop.wins} won{prop.pending.length > 0 ? `, ${prop.pending.length} open` : ""}</small></span>
          <span className={styles.bar} aria-hidden="true">{!small && <i data-tone={tone(prop.roi)} style={{ width: `${Math.abs(prop.roi ?? 0) / widest * 50}%` }} />}</span>
          <span className={styles.propProfit}>{prop.rows.length > 0 && signedUnits(prop.profit)}</span>
          <b data-tone={small ? undefined : tone(prop.roi)}>{prop.roi == null ? "No result" : `${prop.roi > 0 ? "+" : ""}${prop.roi.toFixed(1)}%`}</b>
          <svg className={styles.chevron} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
        </button>
        {active && <div id={`prop-${prop.key}`} className={styles.propBets}>
          {[...prop.pending, ...prop.rows].slice(0, limit).map(row => <TipRow key={row.id} tip={row} match />)}
          {prop.pending.length + prop.rows.length > limit && <button type="button" className={styles.more} onClick={() => setLimit(n => n + STEP * 2)}>Show more <span>({prop.pending.length + prop.rows.length - limit} left)</span></button>}
        </div>}
      </li>;
    })}</ul>}
  </section>;
}
