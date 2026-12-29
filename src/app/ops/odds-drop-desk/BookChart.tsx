"use client";

import { useEffect, useRef, useState } from "react";
import { priceAxis } from "@/app/drop-shot-desk/odds-scale";
import { day, hm, hms, odds, span } from "./books";
import s from "./desk.module.css";
import { coverage, timeScale, timeTicks, valueAt, type Tick } from "./moves";

export type ChartSeries = { book: string; name: string; color: string; points: Tick[] };
type Focus = { book: string; t: number; price: number } | null;

const H = 300;
const PAD = { left: 44, right: 22, top: 12, bottom: 24 };
const RANGES = [
  [1, "1h"],
  [3, "3h"],
  [6, "6h"],
  [0, "All"],
] as const;
// The half hour before the signal, and everything since.
const LEAD = 30 * 60000;

// The part of a series inside the window, starting from the odds that
// were standing at its left edge.
function windowed(points: Tick[], from: number, to: number) {
  const out: Tick[] = [];
  const open = valueAt(points, from);
  if (open != null) out.push({ t: from, price: open, joined: false });
  for (const p of points) {
    if (p.t <= from || p.t > to) continue;
    out.push(out.length ? p : { ...p, joined: false });
  }
  // Odds still standing at the right edge run up to it.
  const close = valueAt(points, to);
  if (close != null && out.length && out.at(-1)!.t < to) out.push({ t: to, price: close, joined: true });
  return out;
}

export default function BookChart({
  series,
  kickoff,
  focus,
  hot,
}: {
  series: ChartSeries[];
  kickoff: number;
  focus: Focus;
  hot: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [mode, setMode] = useState<"odds" | "chance">("odds");
  const [range, setRange] = useState(0);
  // Follows the signal: it keeps growing with every scan, unlike a zoom.
  const [around, setAround] = useState(false);
  const [zoom, setZoom] = useState<[number, number] | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [drag, setDrag] = useState<[number, number] | null>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const watch = new ResizeObserver(([entry]) => setWidth(Math.max(280, Math.round(entry.contentRect.width))));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const live = series.filter((x) => x.points.length);
  if (!live.length)
    return (
      <div ref={box} className={s.chart}>
        <p className={s.chartEmpty}>No odds history recorded for this selection yet.</p>
      </div>
    );

  const first = Math.min(...live.map((x) => x.points[0].t));
  const last = Math.max(...live.map((x) => x.points.at(-1)!.t));
  const near = around && focus != null && focus.t < last;
  const from = zoom ? zoom[0] : near ? Math.max(first, focus.t - LEAD) : range ? Math.max(first, last - range * 3600000) : first;
  const to = zoom ? zoom[1] : last;
  const shown = live.map((x) => ({ ...x, points: windowed(x.points, from, to) })).filter((x) => x.points.length);
  const scale = timeScale(coverage(shown.map((x) => x.points)), from, to);
  const prices = shown.flatMap((x) => x.points.map((p) => p.price));
  const axis = priceAxis(focus && prices.includes(focus.price) ? [focus.price, ...prices] : prices, mode);
  const plotW = width - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const X = (t: number) => PAD.left + scale.x(t) * plotW;
  const Y = (price: number) => PAD.top + axis.fraction(price) * plotH;
  // Label a folded gap only where there is room, and keep clock labels clear of it.
  const gapLabels: { x: number; text: string }[] = [];
  for (const g of [...scale.gaps].sort((a, b) => b.to - b.from - (a.to - a.from))) {
    const x = (X(g.from) + X(g.to)) / 2;
    if (gapLabels.every((l) => Math.abs(l.x - x) > 70)) gapLabels.push({ x, text: span((g.to - g.from) / 1000) + " gap" });
  }
  const ticks = timeTicks(scale, from, to, Math.max(3, Math.floor(plotW / 90))).filter((k) =>
    gapLabels.every((g) => Math.abs(PAD.left + k.x * plotW - g.x) > 52),
  );

  // Over several days a clock time alone says too little.
  const long = to - from > 36 * 3600000;

  // Odds hold until they change, so each series is drawn as steps.
  const paths = shown.map((x) => {
    let d = "";
    const dots: Tick[] = [];
    x.points.forEach((p, i) => {
      const next = x.points[i + 1];
      if (p.joined && i) d += `H${X(p.t).toFixed(1)}V${Y(p.price).toFixed(1)}`;
      else {
        d += `M${X(p.t).toFixed(1)} ${Y(p.price).toFixed(1)}`;
        if (!next?.joined) dots.push(p);
      }
    });
    return { ...x, d, dots };
  });

  const toTime = (clientX: number) => {
    const left = box.current?.getBoundingClientRect().left ?? 0;
    return scale.t(Math.min(1, Math.max(0, (clientX - left - PAD.left) / plotW)));
  };
  const readout =
    hover == null
      ? []
      : shown
          .map((x) => ({ ...x, price: valueAt(x.points, hover) }))
          .filter((x): x is typeof x & { price: number } => x.price != null)
          .sort((a, b) => a.price - b.price);
  const hoverX = hover == null ? 0 : X(hover);
  const kick = kickoff * 1000;
  const mark = focus && shown.some((x) => x.book === focus.book) && focus.t >= from && focus.t <= to ? focus : null;

  return (
    <div ref={box} className={s.chart}>
      <div className={s.chartBar}>
        <div className={s.seg} role="group" aria-label="Scale">
          <button type="button" aria-pressed={mode === "odds"} onClick={() => setMode("odds")}>
            Odds
          </button>
          <button type="button" aria-pressed={mode === "chance"} onClick={() => setMode("chance")}>
            Chance %
          </button>
        </div>
        <div className={s.seg} role="group" aria-label="Time range">
          {RANGES.map(([hours, label]) => (
            <button
              type="button"
              key={label}
              aria-pressed={!zoom && !near && range === hours}
              onClick={() => {
                setRange(hours);
                setAround(false);
                setZoom(null);
              }}
            >
              {label}
            </button>
          ))}
          {focus && focus.t < last && (
            <button
              type="button"
              aria-pressed={!zoom && near}
              title="Half an hour before the signal, and everything since"
              onClick={() => {
                setAround(true);
                setZoom(null);
              }}
            >
              Signal
            </button>
          )}
        </div>
        {zoom ? (
          <button type="button" className={s.link} onClick={() => setZoom(null)}>
            Reset zoom
          </button>
        ) : (
          <span className={s.hint}>Drag across the chart to zoom</span>
        )}
      </div>
      <div
        className={s.plot}
        onPointerMove={(e) => {
          const t = toTime(e.clientX);
          setHover(t);
          if (drag) setDrag([drag[0], t]);
        }}
        onPointerLeave={() => {
          setHover(null);
          setDrag(null);
        }}
        onPointerDown={(e) => {
          if (e.pointerType === "mouse" && e.button === 0) setDrag([toTime(e.clientX), toTime(e.clientX)]);
        }}
        onPointerUp={() => {
          if (drag && Math.abs(X(drag[1]) - X(drag[0])) > 8)
            setZoom([Math.min(drag[0], drag[1]), Math.max(drag[0], drag[1])]);
          setDrag(null);
        }}
        onDoubleClick={() => setZoom(null)}
      >
        <svg width={width} height={H} role="img" aria-label="Odds history by book. The table below has the same figures.">
          <defs>
            <pattern id="odds-gap" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="6" stroke="#2b3d4a" strokeWidth="2" />
            </pattern>
            <clipPath id="odds-plot">
              <rect x={PAD.left} y={PAD.top - 4} width={plotW} height={plotH + 8} />
            </clipPath>
          </defs>
          {axis.ticks.map((k) => (
            <g key={k.label}>
              <line
                x1={PAD.left}
                x2={width - PAD.right}
                y1={PAD.top + k.position * plotH}
                y2={PAD.top + k.position * plotH}
                className={s.gridLine}
              />
              <text x={PAD.left - 8} y={PAD.top + k.position * plotH + 4} textAnchor="end" className={s.axis}>
                {k.label}
              </text>
            </g>
          ))}
          {scale.gaps.map((g) => (
            <g key={g.from}>
              <rect x={X(g.from)} y={PAD.top} width={X(g.to) - X(g.from)} height={plotH} fill="url(#odds-gap)">
                <title>{`No record from ${hm(g.from / 1000)} to ${hm(g.to / 1000)} (${span((g.to - g.from) / 1000)})`}</title>
              </rect>
            </g>
          ))}
          {gapLabels.map((g) => (
            <text key={g.x} x={g.x} y={H - 8} textAnchor="middle" className={s.axisGap}>
              {g.text}
            </text>
          ))}
          {ticks.map((k) => (
            <text key={k.t} x={PAD.left + k.x * plotW} y={H - 8} textAnchor="middle" className={s.axis}>
              {long ? day(k.t / 1000) : hm(k.t / 1000)}
            </text>
          ))}
          {kick > from && kick <= to && (
            <g>
              <line x1={X(kick)} x2={X(kick)} y1={PAD.top} y2={PAD.top + plotH} className={s.kick} />
              <text x={X(kick) - 4} y={PAD.top + 10} textAnchor="end" className={s.axis}>
                Kick-off
              </text>
            </g>
          )}
          {mark && (
            <g>
              <rect
                x={X(mark.t)}
                y={PAD.top}
                width={Math.max(0, X(to) - X(mark.t))}
                height={plotH}
                className={s.since}
              />
              <line x1={X(mark.t)} x2={X(mark.t)} y1={PAD.top} y2={PAD.top + plotH} className={s.signal} />
              <text
                x={X(mark.t) + (X(mark.t) > PAD.left + 90 ? -5 : 5)}
                y={PAD.top + 10}
                textAnchor={X(mark.t) > PAD.left + 90 ? "end" : "start"}
                className={s.signalText}
              >
                Signal, read {hm(mark.t / 1000)}
              </text>
            </g>
          )}
          <g clipPath="url(#odds-plot)">
            {paths.map((x) => (
              <g key={x.book} opacity={hot && hot !== x.book ? 0.25 : 1}>
                <path d={x.d} fill="none" stroke={x.color} strokeWidth={hot === x.book ? 3 : 2} strokeLinejoin="round" />
                {x.dots.map((p) => (
                  <circle key={p.t} cx={X(p.t)} cy={Y(p.price)} r="3" fill={x.color} />
                ))}
              </g>
            ))}
            {drag && (
              <rect
                x={Math.min(X(drag[0]), X(drag[1]))}
                y={PAD.top}
                width={Math.abs(X(drag[1]) - X(drag[0]))}
                height={plotH}
                className={s.brush}
              />
            )}
            {mark && (
              <circle cx={X(mark.t)} cy={Y(mark.price)} r="6" className={s.mark} stroke={paths.find((x) => x.book === mark.book)?.color}>
                <title>The selected move</title>
              </circle>
            )}
            {hover != null && !drag && (
              <g>
                <line x1={hoverX} x2={hoverX} y1={PAD.top} y2={PAD.top + plotH} className={s.hair} />
                {readout.map((x) => (
                  <circle key={x.book} cx={hoverX} cy={Y(x.price)} r="4" fill={x.color} className={s.ring} />
                ))}
              </g>
            )}
          </g>
        </svg>
        {hover != null && !drag && (
          <div
            className={s.tip}
            style={hoverX > width / 2 ? { right: width - hoverX + 12 } : { left: hoverX + 12 }}
            role="status"
          >
            <strong>{(long ? day(hover / 1000) + " " : "") + hms(hover / 1000)}</strong>
            {readout.length ? (
              readout.map((x) => (
                <span key={x.book}>
                  <i style={{ background: x.color }} />
                  <b>{mode === "odds" ? odds(x.price) : (100 / x.price).toFixed(1) + "%"}</b>
                  {x.name}
                </span>
              ))
            ) : (
              <span>No record at this time</span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
