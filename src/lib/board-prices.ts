import type { ResearchQuote } from "./football-research";

type PricedPlayer = { bookmakerOdds: number | null; priceCapturedAt: string | null; atgPrices?: unknown };
type PricedFixture = { kickoffUtc: string; teams: { name: string }[] };

/**
 * The scorer prices a board player carries, as anytime-goalscorer offers for that fixture.
 * `atgPrices` holds the latest price of every bookmaker in the live comparison; `bookmakerOdds` is the Bet365
 * reference price. Which bookmakers are shown, and which price is the latest per book, is decided downstream.
 */
export function boardOffers(player: PricedPlayer, fixture: PricedFixture): ResearchQuote[] {
  const offer = (bookmaker: string, decimal: number, capturedAt: string): ResearchQuote => ({
    market: "Anytime goalscorer", side: "To score", line: null, bookmaker, decimal, capturedAt,
    kickoff: fixture.kickoffUtc, fixture: fixture.teams.map(t => t.name).join(" v "),
  });
  const offers: ResearchQuote[] = [];
  if (player.bookmakerOdds && player.priceCapturedAt) offers.push(offer("Bet365", player.bookmakerOdds, player.priceCapturedAt));
  for (const price of Array.isArray(player.atgPrices) ? player.atgPrices : []) {
    if (!price || typeof price !== "object") continue;
    const { bookmaker, decimal, capturedAt } = price as Record<string, unknown>;
    if (typeof bookmaker === "string" && bookmaker.trim() && typeof decimal === "number" && Number.isFinite(decimal) && decimal > 1 &&
        typeof capturedAt === "string" && Number.isFinite(Date.parse(capturedAt))) offers.push(offer(bookmaker, decimal, capturedAt));
  }
  return offers;
}
