"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import type { BaselineMarketStats } from "@/lib/baseline";
import { formatMatchDate } from "@/lib/format";
import { buildProgressionPoints, curveFigures, type CategoryProgressionRow } from "@/lib/profit-progression";
import { signedUnits, tipWords, tone } from "@/lib/tip-words";
import styles from "./tips.module.css";

const Chart = dynamic(() => import("@/components/ProfitProgressionChart"), { ssr: false });
const units = (value: number) => `${value.toLocaleString("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 2 })}u`;

export type RecordStats = { total_bets: number; total_stake: number; total_profit: number; roi: number; win_rate: number; avg_odds: number };

/** The record of the chosen league: its figures, then the running profit bet by bet. */
export default function RecordPanel({ name, stats, rows, opening }: { name: string; stats: RecordStats; rows: CategoryProgressionRow[]; opening?: BaselineMarketStats | null }) {
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);
  const points = useMemo(() => buildProgressionPoints(rows, opening), [rows, opening]);
  const curve = useMemo(() => curveFigures(points), [points]);
  const point = points.find(item => item.id === picked) ?? null;
  // The chart code loads when the reader gets close to it.
  useEffect(() => {
    if (!box.current) return;
    const watch = new IntersectionObserver(entries => { if (entries.some(entry => entry.isIntersecting)) { setNear(true); watch.disconnect(); } }, { rootMargin: "400px" });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const has = stats.total_bets > 0, words = point && point.category !== "archive" && point.category !== "origin" ? tipWords(point) : null;
  const figures = [
    ["Profit", has ? signedUnits(stats.total_profit) : "None yet", tone(stats.total_profit)], ["ROI", has ? `${stats.roi > 0 ? "+" : ""}${stats.roi.toFixed(1)}%` : "None yet", tone(stats.roi)],
    ["Settled bets", stats.total_bets.toLocaleString("en-GB")], ["Staked", units(stats.total_stake)],
    ["Strike rate", has ? `${stats.win_rate.toFixed(1)}%` : "None yet"], ["Average odds", stats.avg_odds > 0 ? stats.avg_odds.toFixed(2) : "None yet"],
  ];
  return <section id="competition-record" className={styles.section} aria-labelledby="record-title">
    <h2 id="record-title">Our record: {name}</h2>
    <p>Settled bets only, losing ones included. ROI is profit divided by the units staked. <Link href="/track-record#record-method" prefetch={false}>How we keep the record</Link></p>
    <div className={styles.panel}>
      <dl className={styles.figures}>{figures.map(([label, value, mood]) => <div key={label}><dt>{label}</dt><dd data-tone={mood}>{value}</dd></div>)}</dl>
      {has && <>
        <p className={styles.reading} aria-live="polite">{!point ? <>Running profit, bet by bet. <span>Point at the line, or touch it, to read a bet.</span></>
          : words ? <><strong>{words.who}{words.bet && `, ${words.bet}`}</strong> <span>{point.event}, {formatMatchDate((point.date || "").slice(0, 10))}</span> <b data-tone={tone(point.profit_loss)}>{signedUnits(point.profit_loss)}</b> <span>total {signedUnits(point.cumulative)}</span></>
          : <><strong>Starting total</strong> <b data-tone={tone(point.cumulative)}>{signedUnits(point.cumulative)}</b></>}</p>
        <div ref={box} className={styles.chart} data-testid="profit-chart-container">{near && <Chart points={points} activePointId={picked} onSelect={setPicked} activeName={name} positive={curve.total >= 0} />}</div>
        <dl className={styles.small}>
          <div><dt>Highest point</dt><dd>{signedUnits(curve.peak)}</dd></div>
          <div><dt>Biggest drawdown</dt><dd>{curve.fall.toFixed(2)}u</dd></div>
          <div><dt>Last 10 tips</dt><dd data-tone={tone(curve.lastTen)}>{signedUnits(curve.lastTen)}</dd></div>
          <div><dt>At £100 a unit</dt><dd data-tone={tone(stats.total_profit)}>{stats.total_profit >= 0 ? "+" : "-"}£{Math.round(Math.abs(stats.total_profit) * 100).toLocaleString("en-GB")}</dd></div>
        </dl>
      </>}
    </div>
  </section>;
}
