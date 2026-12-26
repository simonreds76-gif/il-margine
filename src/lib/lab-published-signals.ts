import "server-only";
import { cache } from "react";
import { labArtifactUrl, readLabArtifact } from "./lab-board-artifact";
import { researchNameKey } from "./football-research-links";
import type { PublishedSignal } from "@/components/fair-odds-lab/scorer-comparison";

type Row = { league: string; kickoff: number; player: string; signal: PublishedSignal };
const object = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const price = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value) && value > 1;

/**
 * The existing signal publication, read as issued. A board price above our fair is never promoted
 * to a signal here: only rows this publication actually contains are returned.
 */
export const publishedSignals = cache(async () => {
  const data = await readLabArtifact(labArtifactUrl("signals.json"));
  const issuedAt = object(data) && typeof data.generated_at === "string" && Number.isFinite(Date.parse(data.generated_at)) ? data.generated_at : null;
  const rows: Row[] = [];
  if (issuedAt && object(data) && Array.isArray(data.signals)) for (const s of data.signals) {
    if (!object(s) || !object(s.match) || !object(s.player) || !object(s.model) || !object(s.market_data)) continue;
    const kickoff = Date.parse(String(s.match.kickoff_utc ?? ""));
    const player = researchNameKey(String(s.player.name ?? ""));
    if (s.market !== "Anytime goalscorer" || typeof s.match.league !== "string" || !Number.isFinite(kickoff) || !player ||
        !price(s.model.fair_odds) || !price(s.market_data.best_odds) || typeof s.market_data.best_book !== "string" ||
        !(Date.parse(issuedAt) < kickoff)) continue;
    rows.push({ league: s.match.league, kickoff, player,
      signal: { bookmaker: s.market_data.best_book, decimal: s.market_data.best_odds, fair: s.model.fair_odds, issuedAt } });
  }
  return { issuedAt, rows };
});

/** Same league, same kickoff instant and one unambiguous player name, or nothing. */
export function signalFor(rows: Row[], league: string, kickoffUtc: string, name: string): PublishedSignal | null {
  const kickoff = Date.parse(kickoffUtc), key = researchNameKey(name);
  const found = rows.filter(r => r.league === league && r.kickoff === kickoff && r.player === key);
  return found.length === 1 ? found[0].signal : null;
}
