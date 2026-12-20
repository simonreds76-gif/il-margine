"use client";

import { useMemo, useState } from "react";
import { priceAxis, type AxisMode } from "../../drop-shot-desk/odds-scale";
import { chartPoints, seriesOf, type Move, type RunPoint } from "./moves";
import s from "./desk.module.css";

const clock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const short = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  hour: "2-digit",
  minute: "2-digit",
});
const price = (v: number) =>
  v.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 6 });
const books: Record<string, string> = {
  crown: "Crown",
  sbobet: "SBOBet",
  macau: "Macau",
  m8bet: "M8bet",
  nova88: "Nova88",
  hkjc: "HKJC",
};
function label(m: Move) {
  const away = m.side === "away";
  const who =
    m.side === "home"
      ? m.home
      : away
        ? m.away
        : m.side === "draw"
          ? "Draw"
          : m.side === "over"
            ? "Over"
            : "Under";
  const line = m.market === "asian_handicap" ? Number(m.line) * (away ? -1 : 1) : Number(m.line);
  const market =
    m.market === "1x2" ? "1X2" : m.market === "totals" ? "O/U" : m.sport === "football" ? "AH" : "Spread";
  return [
    books[m.book],
    market,
    who,
    m.market === "1x2" ? "" : (m.market === "asian_handicap" && line > 0 ? "+" : "") + String(line),
  ].join(" ");
}

export default function PriceChart({
  active,
  history,
  index,
  select,
}: {
  active: Move;
  history: Move[];
  index: Map<string, RunPoint[]>;
  select: (m: Move) => void;
}) {
  const [mode, setMode] = useState<AxisMode>("odds");
  const [range, setRange] = useState(0);
  const [cursor, setCursor] = useState<number | null>(null);
  const options = useMemo(() => {
    const byLine = new Map<string, Move>();
    for (const m of history) if (m.kind === "price" && !byLine.has(seriesOf(m))) byLine.set(seriesOf(m), m);
    return [...byLine.values()].sort(
      (a, b) =>
        Object.keys(books).indexOf(a.book) - Object.keys(books).indexOf(b.book) ||
        label(a).localeCompare(label(b), "en", { numeric: true }),
    );
  }, [history]);
  const data = chartPoints(active, history, index.get(seriesOf(active)));
  if (active.kind !== "price" || !data.length) return null;
  const first = data[0],
    last = data[data.length - 1];
  const from = range ? Math.max(first.t, last.t - range * 3600000) : first.t;
  const pts = data.filter((p) => p.t >= from);
  const axis = priceAxis(
    data.map((p) => p.price),
    mode,
  );
  const x = (t: number) => (last.t === from ? 208 : 50 + ((t - from) / (last.t - from)) * 316);
  const y = (v: number) => 18 + axis.fraction(v) * 140;
  const selected = Math.round(active.received * 1000);
  const closest = (t: number) =>
    pts.reduce((best, p, i) => (Math.abs(p.t - t) < Math.abs(pts[best].t - t) ? i : best), 0);
  const pos = cursor === null ? pts.length - 1 : closest(cursor);
  const focus = pts[pos];
  const before = pts[pos - 1];
  const pct = (last.price / first.price - 1) * 100;
  const gaps = pts.slice(1).some((p) => !p.joined);
  return (
    <section className={s.chart} aria-label="Price history">
      <h2>
        Price history <span>24h · UK time</span>
      </h2>
      <div className={s.chartBody}>
        <strong>
          {active.home} v {active.away}
        </strong>
        <select
          aria-label="Chart book and line"
          value={seriesOf(active)}
          onChange={(e) => {
            const next = options.find((m) => seriesOf(m) === e.target.value);
            if (next) select(next);
          }}
        >
          {options.map((m) => (
            <option key={seriesOf(m)} value={seriesOf(m)}>
              {label(m)}
            </option>
          ))}
        </select>
        <div className={s.chartStats}>
          <div>
            <small>First seen</small>
            {price(first.price)}
          </div>
          <div>
            <small>Low</small>
            {price(Math.min(...data.map((p) => p.price)))}
          </div>
          <div>
            <small>Last seen</small>
            {price(last.price)}
          </div>
          <div>
            <small>Net</small>
            <span data-direction={pct > 0 ? "up" : "down"}>
              {pct > 0 ? "+" : ""}
              {pct.toFixed(2)}%
            </span>
          </div>
        </div>
        <div className={s.chartModes} role="group" aria-label="Price scale">
          {(
            [
              ["odds", "Odds"],
              ["chance", "Implied %"],
              ["full", "0–100%"],
            ] as const
          ).map(([k, title]) => (
            <button type="button" key={k} aria-pressed={mode === k} onClick={() => setMode(k)}>
              {title}
            </button>
          ))}
        </div>
        <svg
          viewBox="0 0 382 190"
          aria-label="Price over time, use arrow keys for each reading"
          role="slider"
          aria-valuemin={1}
          aria-valuemax={pts.length}
          aria-valuenow={pos + 1}
          aria-valuetext={clock.format(focus.t) + " " + price(focus.price)}
          tabIndex={0}
          className={s.plot}
          onPointerMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            const u = (((e.clientX - r.left) * 382) / r.width - 50) / 316;
            setCursor(from + u * (last.t - from));
          }}
          onPointerDown={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            setCursor(from + ((((e.clientX - r.left) * 382) / r.width - 50) / 316) * (last.t - from));
          }}
          onKeyDown={(e) => {
            if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
              e.preventDefault();
              setCursor(
                pts[
                  e.key === "Home"
                    ? 0
                    : e.key === "End"
                      ? pts.length - 1
                      : Math.min(pts.length - 1, Math.max(0, pos + (e.key === "ArrowRight" ? 1 : -1)))
                ].t,
              );
            }
          }}
        >
          {axis.ticks.map((t) => (
            <g key={t.label}>
              <line x1="50" x2="366" y1={18 + 140 * t.position} y2={18 + 140 * t.position} stroke="#2b404c" />
              <text x="42" y={22 + 140 * t.position} textAnchor="end">
                {t.label}
              </text>
            </g>
          ))}
          {(from === last.t ? [0] : [0, 1, 2, 3]).map((i) => {
            const t = from + ((last.t - from) * i) / 3;
            return (
              <text
                key={i}
                x={x(t)}
                y={180}
                textAnchor={last.t === from ? "middle" : i === 0 ? "start" : i === 3 ? "end" : "middle"}
              >
                {short.format(t)}
              </text>
            );
          })}
          {pts.map((p, i) => {
            const a = pts[i - 1],
              fall = a && a.price > p.price;
            const color = !a || !p.joined || a.price === p.price ? "#a2b8c7" : fall ? "#8ce5bd" : "#f3b87a";
            return (
              <g key={p.t}>
                {a &&
                  (p.joined ? (
                    <path
                      d={`M${x(a.t)} ${y(a.price)} L${x(p.t)} ${y(p.price)}`}
                      stroke={color}
                      strokeWidth="2.35"
                      fill="none"
                    />
                  ) : (
                    <rect
                      x={x(a.t)}
                      y="18"
                      width={Math.max(0, x(p.t) - x(a.t))}
                      height="140"
                      fill="#99b4c1"
                      opacity=".065"
                    />
                  ))}
                <circle
                  cx={x(p.t)}
                  cy={y(p.price)}
                  r={p.t === selected ? 5 : 3}
                  fill={color}
                  stroke={p.t === selected ? "white" : "#111c24"}
                  strokeWidth={p.t === selected ? 2 : 1}
                />
              </g>
            );
          })}
          <line
            y1="10"
            y2="160"
            x1={x(focus.t)}
            x2={x(focus.t)}
            stroke="#d4e5ed"
            strokeDasharray="3 4"
            opacity=".6"
          />
          <circle
            cx={x(focus.t)}
            cy={y(focus.price)}
            r="6.5"
            fill="none"
            stroke="#f7faff"
            strokeWidth="1.4"
          />
        </svg>
        <div className={s.reading}>
          <button
            type="button"
            aria-label="Previous reading"
            disabled={!pos}
            onClick={() => setCursor(pts[pos - 1].t)}
          >
            ‹
          </button>
          <div aria-live="polite">
            <b>{price(focus.price)}</b> · {(100 / focus.price).toFixed(2)}% implied
            <small>
              {clock.format(focus.t)} UK{" "}
              {before &&
                (!focus.joined
                  ? "· gap"
                  : before.price > focus.price
                    ? "· shorter"
                    : before.price < focus.price
                      ? "· drift"
                      : "· flat")}
            </small>
          </div>
          <button
            type="button"
            aria-label="Next reading"
            disabled={pos === pts.length - 1}
            onClick={() => setCursor(pts[pos + 1].t)}
          >
            ›
          </button>
        </div>
        <div className={s.chartModes} role="group" aria-label="Time range">
          {[0, 6, 1].map((n) => (
            <button
              type="button"
              key={n}
              aria-pressed={range === n}
              onClick={() => {
                setRange(n);
                setCursor(null);
              }}
            >
              {n ? n + "h" : "All"}
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              setRange(0);
              setCursor(selected);
            }}
          >
            Selected move
          </button>
        </div>
        <small className={s.chartLegend}>
          <span>● Shorter</span> <span>● Drift</span> · {axis.interval} per division
        </small>
        <small>
          First to last recorded receipt. {gaps ? "Shaded breaks have no confirmed continuity. " : ""}
          {pts.length === 1 ? "Only one reading in view. " : ""}Flat runs show their endpoints.
        </small>
      </div>
    </section>
  );
}
