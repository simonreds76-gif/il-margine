"use client";

// Pieces used by both the football and basketball desk and the corners and cards one.
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { span } from "./books";
import s from "./desk.module.css";
import { coverage, timeScale, type Tick } from "./moves";

const NARROW = "(max-width: 1100px)";
export function useNarrow() {
  return useSyncExternalStore(
    (notify) => {
      const query = window.matchMedia(NARROW);
      query.addEventListener("change", notify);
      return () => query.removeEventListener("change", notify);
    },
    () => window.matchMedia(NARROW).matches,
    () => false,
  );
}

const TABS = [
  ["football", "football"],
  ["basketball", "basketball"],
  ["side", "corners & cards"],
] as const;

export function SportNav({ now }: { now: string }) {
  return (
    <nav aria-label="Sport">
      {TABS.map(([id, label]) => (
        <Link
          key={id}
          prefetch={false}
          aria-current={now === id ? "page" : undefined}
          href={"/ops/odds-drop-desk?sport=" + id}
        >
          {label}
        </Link>
      ))}
    </nav>
  );
}

export function Age({ seconds }: { seconds: number }) {
  const n = Math.max(0, seconds);
  const fresh = n < 120 ? "hot" : n < 600 ? "fresh" : n < 3600 ? "recent" : "old";
  const text = n < 60 ? Math.round(n) + "s" : n < 3600 ? Math.floor(n / 60) + "m" : span(n);
  return (
    <b className={s.age} data-fresh={fresh} title="Time since the odds moved">
      {text} ago
    </b>
  );
}

// A small picture of where the odds went.
export function SparkLine({ points: shown }: { points: Tick[] }) {
  if (shown.length < 2) return null;
  const from = shown[0].t;
  const to = shown.at(-1)!.t;
  const scale = timeScale(coverage([shown]), from, to, 20 * 60000, 0.08);
  const low = Math.min(...shown.map((p) => p.price));
  const high = Math.max(...shown.map((p) => p.price));
  const y = (price: number) => (high === low ? 9 : 2 + ((high - price) / (high - low)) * 14);
  let d = "";
  shown.forEach((p, i) => {
    const x = (2 + scale.x(p.t) * 60).toFixed(1);
    d += p.joined && i ? `H${x}V${y(p.price).toFixed(1)}` : `M${x} ${y(p.price).toFixed(1)}`;
  });
  return (
    <svg className={s.spark} width="64" height="18" aria-hidden="true">
      <path d={d} />
      <circle cx="62" cy={y(shown.at(-1)!.price)} r="2" />
    </svg>
  );
}
