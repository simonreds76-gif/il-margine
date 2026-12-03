"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { ComparisonTime } from "./scorer-comparison";

const Clock = createContext<ComparisonTime | null>(null);
export const useScorerClock = () => useContext(Clock);

export function ScorerPricingClock({ kickoff, changed, asOf, children }: {
  kickoff: string; changed: string | null; asOf: number; children: ReactNode;
}) {
  const [now, setNow] = useState(asOf);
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
