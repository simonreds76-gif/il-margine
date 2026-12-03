import panel from "@/data/football-uk-bookmakers.json";
import { getBookmakerLogoPath } from "./bookmaker-logos";
import type { ResearchQuote } from "./football-research";

export const anytimeMarket = "Anytime goalscorer";

const bookKey = (name:string) => name.trim().toLowerCase();
const officialNames = new Map([...Object.keys(panel.bookmakers).map(name => [bookKey(name),name] as const),
  ...Object.entries(panel.aliases).map(([alias,name]) => [bookKey(alias),name] as const)]);

export function ukFootballBookLogo(book: string) {
  const canonical = officialNames.get(bookKey(book));
  return canonical ? getBookmakerLogoPath(panel.bookmakers[canonical as keyof typeof panel.bookmakers]) : null;
}

/** Compare the last recorded fixed-odds price at each supported UK bookmaker. */
export function latestUkPrices(rows: ResearchQuote[]) {
  const books = new Map<string, {time:number; quote:ResearchQuote | null}>();
  for (const row of rows) {
    const time = Date.parse(row.capturedAt);
    const bookmaker = officialNames.get(bookKey(row.bookmaker));
    if (!bookmaker || !Number.isFinite(row.decimal) || row.decimal <= 1 ||
        !Number.isFinite(time) || !(time < Date.parse(row.kickoff))) continue;
    const old = books.get(bookmaker);
    if (!old || old.time < time) books.set(bookmaker,{time,quote:{...row,bookmaker}});
    else if (old.time === time && old.quote?.decimal !== row.decimal) old.quote = null;
  }
  return [...books.values()].flatMap(r => r.quote ? [r.quote] : [])
    .sort((a,b) => b.decimal - a.decimal || a.bookmaker.localeCompare(b.bookmaker));
}

export function bestAnytimePrice(rows: ResearchQuote[]) {
  const q = latestUkPrices(rows.filter(q => q.market === anytimeMarket && q.side === "To score" && q.line === null))[0];
  return q ? {decimal:q.decimal,bookmaker:q.bookmaker,capturedAt:q.capturedAt} : null;
}
