/** Turns a signal into a tip in the site's own wording. Pure, so the page, the form and the test share it. */
import type { Grade, Pick } from "./picks";

export type Bookmaker = { id: number; name: string };
/** What the page works out on the server for one signal: the site's names, and the tip if it is already up. */
export type TipBase = { event: string; player: string; category: string; date: string; known: boolean };
export type Posted = { event: string; player: string; selection: string; odds: number; stake: number; match_date: string };

const WORDS: Record<Pick["market"], string> = { shots: "Shots", shots_on_target: "Shots on Target", fouls_committed: "Fouls", tackles: "Tackles", saves: "Saves" };
const LEAGUES: Record<string, string> = { "Premier League": "pl", "Serie A": "seriea", "La Liga": "laliga", Bundesliga: "bundesliga", "Ligue 1": "ligue1", "Champions League": "ucl" };
const SITE_BOOKS: Record<string, string> = { Bet365: "bet365", Grosvenor: "Grosvenor Sport", "Betfair Sportsbook": "Betfair" };
const UNITS: Record<Grade, string> = { A: "0.75", B: "0.5", C: "0.25" };

export const selectionFor = (p: { market: Pick["market"]; line: number }) => `Over ${p.line} ${WORDS[p.market]}`;
export const categoryFor = (league: string) => LEAGUES[league] ?? "other";
/** Saves: A and B 0.5u and nothing for a C, as in the model's own record. Look again at 50 settled A bets or on 31 March 2027. */
export const unitsFor = (grade: Grade, market?: Pick["market"]) => (market === "saves" ? (grade === "C" ? "" : "0.5") : UNITS[grade]);
export const bookmakerFor = (books: Bookmaker[], book: string) =>
  books.find((b) => b.name.toLowerCase() === (SITE_BOOKS[book] ?? book).toLowerCase());
/** The odds we hold for one of the site's bookmakers, if any, so changing the bookmaker also changes the odds. */
export const oddsAt = (p: Pick, books: Bookmaker[], id: string) =>
  (p.boost && String(bookmakerFor(books, "Grosvenor")?.id) === id) ? p.best : p.odds.find((o) => !o.old && String(bookmakerFor(books, o.book)?.id) === id)?.odds;

const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
export const postedTip = (posted: Posted[], base: TipBase, selection: string) =>
  posted.find((t) => t.match_date === base.date && plain(t.player) === plain(base.player) && plain(t.selection) === plain(selection));

/** The numbers typed in the form. Odds may use a comma. Null when they cannot be posted. */
export function readForm(odds: string, units: string, bookmaker: string) {
  const o = Number(odds.replace(",", ".")), u = Number(units.replace(",", "."));
  return o > 1 && o <= 100 && u > 0 && u <= 5 && /^\d+$/.test(bookmaker) ? { odds: Math.round(o * 1000) / 1000, stake: Math.round(u * 100) / 100, bookmaker_id: Number(bookmaker) } : null;
}
