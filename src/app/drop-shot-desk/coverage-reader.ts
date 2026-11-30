import "server-only";
import { getSupabaseAdmin } from "@/lib/supabase-server";
import type { CoverageReport, CoverageRow } from "./coverage-types";

export async function readCoverage(tour: CoverageReport["tour"]): Promise<CoverageReport | null> {
  try {
    const {data,error} = await getSupabaseAdmin().storage.from("tennis-price-moves-private")
      .download("presentation/tournament-coverage-v1/latest.json");
    if (error || !data) return null;
    const packet = JSON.parse(await data.text());
    const part = packet.tours?.[tour];
    if (packet.schema !== 1 || !Number.isFinite(Date.parse(packet.observed)) ||
        typeof part?.calendarComplete !== "boolean" || !part.days) return null;
    const days: CoverageReport["days"] = {};
    for (const [date, rows] of Object.entries(part.days)) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Array.isArray(rows)) return null;
      days[date] = rows.map((row): CoverageRow => {
        const count = (x: unknown) => typeof x === "number" && Number.isSafeInteger(x) && x >= 0;
        if (typeof row.name !== "string" || (row.scheduled !== null && !count(row.scheduled))
            || !count(row.odds) || !count(row.drops)) throw new Error("Invalid coverage");
        return {name: row.name, scheduled: row.scheduled, odds: row.odds, drops: row.drops, retained: row.retained === true};
      });
    }
    if (Object.keys(days).length !== 2) return null;
    return {tour, observed: packet.observed, calendarComplete: part.calendarComplete, days};
  } catch {
    return null;
  }
}
