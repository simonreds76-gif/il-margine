import { leagueByName } from "./leagues";

// Plain names for the paper record. The lab saves the feed's own names.
type Named = { sport: string; league: string; market: string };
const SPORTS: Record<string, string> = { football: "Football", basketball: "Basketball" };
const MARKETS: Record<string, string> = { "1x2": "Match odds (1X2)", totals: "Over/under" };

// Two Bets on one match that backed opposite teams.
export const PAIRS: Record<"turn" | "turned", { label: string; title: string }> = {
  turn: { label: "Turn", title: "This Bet went against an earlier Bet on the same match" },
  turned: { label: "Turned", title: "A later Bet backed the other team of the same match" },
};

// The name of one row of the totals: a sport, a market, a league or the lab's
// own words. `bets` are the Bets behind the totals and tell the sport.
export function groupName(group: string, bets: Named[]) {
  if (group === "asian_handicap") {
    const sports = new Set(bets.filter((b) => b.market === group).map((b) => b.sport));
    if (sports.size > 1) return "Asian handicap and spread";
    return sports.has("basketball") ? "Spread" : "Asian handicap";
  }
  if (Object.hasOwn(SPORTS, group)) return SPORTS[group];
  if (Object.hasOwn(MARKETS, group)) return MARKETS[group];
  const sports = [...new Set(bets.filter((b) => b.league === group).map((b) => b.sport))];
  return sports.length === 1 ? leagueByName(sports[0], group) : group;
}
