import type { ResearchPlayerMatch, ResearchQuote } from "@/lib/football-research";
import { latestUkPrices } from "@/lib/football-uk-prices";

export const researchDate = (s: string, time = false) => new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London", day: "numeric", month: "short", ...(time ? { hour: "2-digit", minute: "2-digit" } : {}),
}).format(new Date(s));

export function marketGroups(offers: ResearchQuote[]) {
  const groups = new Map<string, ResearchQuote[]>();
  for (const item of offers) {
    const market = [item.market, item.side, item.line ?? ""].join("|");
    const byBook = groups.get(market) ?? [];
    byBook.push(item);
    groups.set(market, byBook);
  }
  return [...groups].flatMap(([key, byBook]) => {
    const rows = latestUkPrices(byBook);
    const head = rows[0];
    if (!head) return [];
    const label = head.line === null ? head.market : `${head.side} ${head.line} ${head.market.toLowerCase()}`;
    return [{ key, label, rows }];
  }).sort((a, b) => b.rows.length - a.rows.length || a.label.localeCompare(b.label));
}

export function lineHistory(matches: ResearchPlayerMatch[], quote: ResearchQuote) {
  const keys: Record<string, "goals" | "foulsWon" | "fouls" | "shots" | "onTarget" | "saves" | "tackles"> = {
    "Anytime goalscorer": "goals", "Fouls won": "foulsWon", "Fouls committed": "fouls", "Shots on target": "onTarget",
    "Shots": "shots", "Saves": "saves", "Tackles": "tackles",
  };
  const stat = keys[quote.market];
  if (!stat) return null;
  const isScorer = quote.market === "Anytime goalscorer";
  const line = isScorer ? 0.5 : quote.line;
  if (line === null || (!isScorer && (!["Over","Under"].includes(quote.side) || line % 1 !== 0.5))) return null;
  const seen = matches.flatMap(m => m.minutes > 0 && m[stat] !== null ? [m[stat] as number] : []);
  return seen.length ? { hit: seen.filter(n => quote.side === "Under" ? n < line : n > line).length, count: seen.length } : null;
}
