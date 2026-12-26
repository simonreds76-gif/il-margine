/** Average margin per UK bookmaker on home, draw and away odds. Measured by the "Match odds board" job, copied in at each site build. */
export type MarginRow = { book: string; margin: number; best: number; matches: number };
export type MarginGroup = { matches: number; books: MarginRow[] };
export type BookmakerMargins = { schema: 1; checkedAt: string; first: string; last: string; groups: Record<string, MarginGroup> };

export const marginLeagues: [string, string][] = [["all", "All five leagues"], ["premier-league", "Premier League"], ["serie-a", "Serie A"], ["la-liga", "La Liga"], ["bundesliga", "Bundesliga"], ["ligue-1", "Ligue 1"]];
/** The feed says Betfair for its sportsbook. The exchange is a different thing and is not measured. */
export const bookName = (book: string) => book === "Betfair" ? "Betfair Sportsbook" : book;
/** What £100 of bets costs on average when the odds carry this margin: 5% margin keeps £4.76. */
export const costPer100 = (margin: number) => 100 - 100 / (1 + margin / 100);
/** Every bookmaker level at the top, as shown on the page: one decimal for the margin, whole numbers for best odds. */
export const lowestMargin = (group: MarginGroup) => group.books.filter(row => row.margin.toFixed(1) === group.books[0].margin.toFixed(1));
export const bestPrice = (group: MarginGroup) => group.books.filter(row => row.best === Math.max(...group.books.map(other => other.best)));
export const joinNames = (books: MarginRow[]) => new Intl.ListFormat("en-GB").format(books.map(row => bookName(row.book)));
/** The matches behind the table: one league until others have enough of their own. */
export const measuredOn = (data: BookmakerMargins) => {
  const only = marginLeagues.find(([id]) => id !== "all" && data.groups[id]?.matches === data.groups.all.matches);
  return only ? (only[1] === "Premier League" ? `the ${only[1]}` : only[1]) : "the top five leagues";
};
