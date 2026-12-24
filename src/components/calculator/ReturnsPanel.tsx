"use client";

import { useCallback, useEffect, useState } from "react";
import ReturnsLab, { type RecordSummary } from "./ReturnsLab";
import { track } from "@/lib/analytics";
import { summarizeCalculatorRecord, type RecordRow } from "@/lib/calculator/record";

/** The simulator on the latest settled record. A failed refresh keeps the last one and says so. */
export default function ReturnsPanel({ initialRecord }: { initialRecord: RecordSummary }) {
  const [record, setRecord] = useState(initialRecord);
  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/public-record?scope=calculator"), json = await res.json();
      if (!res.ok || !Array.isArray(json.stats) || !json.stats.length) throw new Error("Record totals did not load");
      const summary = summarizeCalculatorRecord(json.stats as RecordRow[]);
      setRecord(summary);
      track("calculator_data_loaded", { roi_used: summary.roi, bets_count: summary.totalBets });
    } catch {
      track("calculator_error", { type: "data_fetch" });
      setRecord(previous => previous.source === "fallback" ? previous : { ...previous, source: "stale" });
    }
  }, []);
  useEffect(() => {
    track("calculator_view");
    const first = window.setTimeout(() => void refresh(), 0);
    const visible = () => { if (document.visibilityState === "visible") void refresh(); };
    document.addEventListener("visibilitychange", visible);
    return () => { window.clearTimeout(first); document.removeEventListener("visibilitychange", visible); };
  }, [refresh]);
  return <ReturnsLab record={record} />;
}
