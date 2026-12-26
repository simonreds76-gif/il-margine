"use client";

import { useEffect, useState } from "react";

type PickFields = {
  market: string;
  category: string;
  event: string;
  player: string;
  match_date: string;
};

type Result =
  | { outcome: "linked"; name: string; club: string; photo: string; badge: string }
  | { outcome: "unmatched" | "ambiguous" | "skipped" | "unavailable" };

export function previewKey({ market, category, event, player, match_date }: PickFields) {
  if (market !== "props" || !category || !event.trim() || !player.trim() || !match_date) return "";
  return new URLSearchParams({ market, category, event, player, match_date }).toString();
}

export function PreviewImage({ src, player = false }: { src: string; player?: boolean }) {
  const [failed, setFailed] = useState(false);
  const fallback = player ? "/images/placeholder-player.svg" : "/images/placeholder-shield.svg";
  const size = player ? 48 : 30;
  // Identity URLs already return the requested size and enforce image takedowns.
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={failed ? fallback : src} alt="" width={size} height={size}
    className={player ? "h-12 w-12 rounded-full object-contain" : "h-8 w-8 object-contain"}
    onError={() => setFailed(true)} />;
}

export function PreviewResult({ result }: { result: Result }) {
  if (result.outcome !== "linked") {
    const message = {
      unavailable: "Preview unavailable. You can still save this pick.",
      ambiguous: "More than one match. Check the full player name and fixture.",
      unmatched: "No player match for these clubs on this date.",
      skipped: "Check the competition, fixture and date to preview this player.",
    }[result.outcome];
    return <p className="text-xs text-amber-300">{message}</p>;
  }
  return <div className="flex items-center gap-3 rounded-lg border border-slate-700 bg-slate-950/60 p-3">
    <PreviewImage key={result.photo} src={result.photo} player />
    <div className="min-w-0 flex-1">
      <p className="break-words text-sm font-semibold text-slate-100">{result.name}</p>
      <p className="text-xs text-slate-400">{result.club}</p>
    </div>
    <PreviewImage key={result.badge} src={result.badge} />
  </div>;
}

export default function AdminPickPreview({ pick }: { pick: PickFields }) {
  const query = previewKey(pick);
  const [answer, setAnswer] = useState<{ query: string; result: Result } | null>(null);

  useEffect(() => {
    if (!query) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await fetch("/api/admin/bets?" + query, {
          cache: "no-store", signal: controller.signal,
        });
        if (!res.ok) throw new Error("Preview unavailable");
        const result: Result = await res.json();
        if (!controller.signal.aborted) setAnswer({ query, result });
      } catch {
        if (!controller.signal.aborted) setAnswer({ query, result: { outcome: "unavailable" } });
      }
    }, 350);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  if (!query) return null;
  return <div role="status" aria-live="polite" className="mt-2">
    {answer?.query === query ? <PreviewResult result={answer.result} /> :
      <p className="text-xs text-slate-400">Looking up player…</p>}
  </div>;
}
