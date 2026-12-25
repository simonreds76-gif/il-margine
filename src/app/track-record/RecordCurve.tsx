"use client";

import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import type { CurveDay } from "@/lib/listed-record.mjs";
import styles from "./record.module.css";

const HEIGHT = 250, TOP = 18, BOTTOM = 26, LEFT = 40, RIGHT = 14;
const time = (date: string) => Date.parse(`${date}T12:00:00Z`);
const day = (date: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(time(date));
const signed = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)}u`;

/** Profit after each day, in units. The dashed part joins the start to the earlier total, because that period has no daily figures. */
export default function RecordCurve({ days: listed, drawdown, earlier }: { days: CurveDay[]; drawdown: { units: number; from: string; to: string }; earlier: { from: string; to: string; profit: number } }) {
  const days = useMemo(() => [{ date: earlier.to, total: earlier.profit, bets: 0 }, ...listed.map(d => ({ ...d, total: d.total + earlier.profit }))], [listed, earlier]);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720), [picked, setPicked] = useState<number | null>(null);
  useEffect(() => {
    if (!box.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(260, Math.round(entry.contentRect.width))));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  const chart = useMemo(() => {
    const start = time(earlier.from), end = Math.max(start + 1, time(days[days.length - 1].date));
    const values = [0, ...days.map(d => d.total)], low = Math.min(...values), high = Math.max(...values);
    const step = [5, 10, 20, 25, 50, 100, 200, 500].find(s => (high - low) / s <= 5) ?? 1000;
    const min = Math.floor(low / step) * step, max = Math.ceil(high / step) * step || step;
    const x = (date: string) => LEFT + (time(date) - start) / (end - start) * (width - LEFT - RIGHT);
    const y = (value: number) => TOP + (max - value) / (max - min) * (HEIGHT - TOP - BOTTOM);
    const ticks = Array.from({ length: Math.round((max - min) / step) + 1 }, (_, i) => min + i * step);
    const months: { label: string; x: number }[] = [];
    for (const cursor = new Date(start); ;) {
      cursor.setUTCMonth(cursor.getUTCMonth() + 1, 1);
      if (cursor.getTime() > end) break;
      months.push({ label: cursor.toLocaleDateString("en-GB", { month: "short", year: "2-digit", timeZone: "UTC" }), x: x(cursor.toISOString().slice(0, 10)) });
    }
    const every = Math.max(1, Math.ceil(months.length / ((width - LEFT) / 78)));
    const points = days.map(d => ({ x: x(d.date), y: y(d.total) }));
    return { x, y, ticks, months: months.filter((_, i) => i % every === 0), origin: `${x(earlier.from).toFixed(1)},${y(0).toFixed(1)}`, points, line: points.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ") };
  }, [days, earlier, width]);
  const last = days.length - 1, shown = picked ?? last, point = chart.points[shown];
  const pick = (event: PointerEvent<SVGSVGElement>) => {
    const at = event.clientX - event.currentTarget.getBoundingClientRect().left;
    setPicked(chart.points.reduce((best, p, i) => Math.abs(p.x - at) < Math.abs(chart.points[best].x - at) ? i : best, 0));
  };
  return <div className={styles.curve} ref={box}>
    <p className={styles.reading} aria-live="polite"><strong>{signed(days[shown].total)}</strong> {picked === null ? "after the last settled day," : "after"} {day(days[shown].date)}</p>
    <svg width={width} height={HEIGHT} viewBox={`0 0 ${width} ${HEIGHT}`} role="img" tabIndex={0}
      aria-label={`Profit in units from October 2024 to ${day(days[last].date)}, ending at ${signed(days[last].total)}. Use the left and right arrow keys to read each day.`}
      onPointerMove={pick} onPointerDown={pick} onPointerLeave={() => setPicked(null)} onBlur={() => setPicked(null)}
      onKeyDown={event => {
        const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!move) return;
        event.preventDefault(); setPicked(Math.min(last, Math.max(0, shown + move)));
      }}>
      {drawdown.units > 0 && <rect className={styles.fall} x={chart.x(drawdown.from)} y={TOP} width={Math.max(2, chart.x(drawdown.to) - chart.x(drawdown.from))} height={HEIGHT - TOP - BOTTOM} />}
      {chart.ticks.map(tick => <g key={tick}><line className={tick === 0 ? styles.zero : styles.rule} x1={LEFT} x2={width - RIGHT} y1={chart.y(tick)} y2={chart.y(tick)} />
        <text x={LEFT - 8} y={chart.y(tick) + 4} textAnchor="end">{tick > 0 ? `+${tick}` : tick}</text></g>)}
      {chart.months.map(month => <text key={month.x} x={month.x} y={HEIGHT - 7} textAnchor="middle">{month.label}</text>)}
      <polyline className={styles.totals} points={`${chart.origin} ${chart.points[0].x},${chart.points[0].y}`} />
      <polyline className={styles.line} points={chart.line} />
      {picked !== null && <line className={styles.guide} x1={point.x} x2={point.x} y1={TOP} y2={HEIGHT - BOTTOM} />}
      <circle className={styles.dot} cx={point.x} cy={point.y} r="5" />
    </svg>
    <div className={styles.keys}><p><i className={styles.dashKey} aria-hidden="true" />Oct 2024 to Jan 2026, kept as a total</p>
    {drawdown.units > 0 && <p><i aria-hidden="true" />Biggest drawdown: {drawdown.units.toFixed(1)}u, from {day(drawdown.from)} to {day(drawdown.to)}</p>}</div>
  </div>;
}
