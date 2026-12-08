"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { isDailyBoard } from "./daily-board-data";
import type { ComparisonTime } from "./scorer-comparison";

const Clock = createContext<ComparisonTime | null>(null);
export const useScorerClock = () => useContext(Clock);

export function ScorerPricingClock({ kickoff, changed, asOf, boardAt, boardUrl, refresh: polls = true, children }: {
  kickoff: string; changed: string | null; asOf: number; boardAt: string | null; boardUrl: string; children: ReactNode;
  /** The daily board already polls the same public snapshot; it turns this second poll off. */
  refresh?: boolean;
}) {
  const [now, setNow] = useState(asOf);
  const router = useRouter();
  useEffect(() => {
    const start = Date.parse(kickoff);
    if (!polls || !Number.isFinite(start) || start + 15 * 60_000 <= Date.now()) return;
    const controller = new AbortController();
    let busy = false, checked = 0;
    const refresh = async () => {
      const now = Date.now();
      if (document.hidden || busy || now - checked < 300_000 || now >= start + 15 * 60_000) return;
      busy = true;
      checked = now;
      try {
        const response = await fetch(boardUrl, {signal:controller.signal, cache:"default"});
        if (!response.ok) return;
        const updated: unknown = await response.json();
        if (!controller.signal.aborted && isDailyBoard(updated) &&
            Date.parse(updated.generatedAt ?? "") > (Date.parse(boardAt ?? "") || 0)) router.refresh();
      } catch { /* Keep the saved XI until the next visible check. */ }
      finally { busy = false; }
    };
    void refresh();
    const poll = window.setInterval(refresh, 300_000);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("pageshow", refresh);
    return () => {
      controller.abort();
      window.clearInterval(poll);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("pageshow", refresh);
    };
  }, [boardAt, boardUrl, kickoff, router, polls]);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const first = window.setTimeout(tick, 0);
    const interval = window.setInterval(tick, 15_000);
    document.addEventListener("visibilitychange", tick);
    window.addEventListener("pageshow", tick);
    return () => {
      clearTimeout(first); clearInterval(interval);
      document.removeEventListener("visibilitychange", tick);
      window.removeEventListener("pageshow", tick);
    };
  }, []);
  return <Clock.Provider value={{ now, kickoff: Date.parse(kickoff), changed: Date.parse(changed ?? "") }}>{children}</Clock.Provider>;
}
