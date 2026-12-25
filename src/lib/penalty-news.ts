export type PenaltyArticle = {
  id: string; slug: string; matchId: string; eventId: string; date: string; kickoff: string;
  league: string; leagueLabel: string; round: string; player: string; playerId: number;
  portrait: string; club: string; clubSlug: string; clubUrl: string; crest: string; opponent: string;
  home: string; away: string; homeScore: number; awayScore: number; minute: string;
  outcome: string; title: string; sentences: string[]; cause: string | null;
  paragraphs: string[];
  stats: { minutes: number | null; goals: number | null; shots: number | null; onTarget: number | null; chances: number | null };
  keeper: string | null; moment: { before: number[]; after: number[] } | null;
  publishedAt: string; updatedAt: string;
};
export const newsLeagues = [
  { key: "epl", label: "Premier League" }, { key: "serie-a", label: "Serie A" },
  { key: "la-liga", label: "La Liga" }, { key: "bundesliga", label: "Bundesliga" }, { key: "ligue-1", label: "Ligue 1" },
];
export const outcomeLabel: Record<string, string> = { scored: "Scored", saved: "Saved", missed: "Missed", woodwork: "Woodwork" };
export const NEWS_PAGE_SIZE = 12;
export function newsPagePath(page: number) {
  return page <= 1 ? "/penalty-news" : `/penalty-news/page/${page}`;
}
export function newsImageUrl(slug = "index") {
  return `https://ilmargine.bet/penalty-news/share/${slug}`;
}
// Short search/social titles are presentation, never rewritten incident records.
export function newsSeoTitle(article: PenaltyArticle) {
  const outcome: Record<string, string> = {
    scored: `${article.player} scores ${article.club} penalty`,
    missed: `${article.player} misses ${article.club} penalty`,
    saved: `${article.player}'s ${article.club} penalty saved`,
    woodwork: `${article.player}'s ${article.club} penalty hits woodwork`,
  };
  // distinctNewsTitle has already disambiguated repeated incidents. Retain it.
  const suffix = article.title.match(/\((?:\d+(?:\+\d+)?′ penalty|report \d+)\)$/)?.[0];
  const retake = /\bretaken|\bretake\b/i.test(article.title) ? " (retake)" : "";
  const title = `${outcome[article.outcome] ?? `${article.player}: ${article.club} penalty report`}${suffix ? ` ${suffix}` : ""}${retake}`;
  // Drop the brand before dropping a player's identity or the actual outcome.
  return title.length + " | Il Margine".length <= 64 ? `${title} | Il Margine` : title;
}

export function latestClubPenaltyReport(articles: PenaltyArticle[], clubUrl: string) {
  return articles.filter(a => a.clubUrl === clubUrl)
    .sort((a, b) => b.kickoff.localeCompare(a.kickoff) || b.eventId.localeCompare(a.eventId, "en", { numeric: true }))[0];
}
/** Last real change to a club page: a new order or a new penalty. A review alone is not one. */
export function clubPenaltyContentDate(team: { publicUpdatedAt: string }, latest?: { publishedAt: string }) {
  return [team.publicUpdatedAt, latest?.publishedAt.slice(0, 10) ?? ""].sort().at(-1) ?? "";
}
// Presentation only: preserve the saved report, incident IDs and publication dates.
export function distinctNewsTitle(article: PenaltyArticle, articles: PenaltyArticle[]) {
  const repeated = articles.filter(a => a.matchId === article.matchId && a.title === article.title);
  if (repeated.length < 2) return article.title;
  if (/^\d+(?:\+\d+)?$/.test(article.minute) && repeated.filter(a => a.minute === article.minute).length === 1) {
    return `${article.title} (${article.minute}′ penalty)`;
  }
  // Ordinals are only used for the known incidents, never inferred from a hierarchy.
  const ordered = [...repeated].sort((a, b) => a.eventId.localeCompare(b.eventId, "en", { numeric: true }));
  return `${article.title} (report ${ordered.findIndex(a => a.id === article.id) + 1})`;
}
export function newsDate(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(value.length === 10 ? `${value}T12:00:00Z` : value));
}

const nth = (n: number) => `${n}${n % 100 > 10 && n % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
// Plain words for readers. The saved report and its incident record stay as they are.
export function newsText(article: Pick<PenaltyArticle, "paragraphs">): string[] {
  return article.paragraphs.map(text => text
    .replace(/ converted a penalty /, " scored a penalty ")
    .replace(/ in minute (\d+)(\+\d+)? /, (_, minute, extra) => extra ? ` in added time (${minute}${extra}) ` : ` in the ${nth(Number(minute))} minute `)
    .replace(/ in added time \((\d+\+\d+) minutes\)/, " in added time ($1)")
    .replace(/The goal put the team ahead at ([\d–]+)\./, "It put them ahead, $1.")
    .replace(/The goal (?:extended the lead|reduced the deficit|brought the sides level) at ([\d–]+)\./, "It made the score $1.")
    .replace(/ kept out the spot kick\./, " saved it.")
    .replace(/ inside the area/, " in the box").replace(/being fouled in the area/, "being fouled in the box")
    .replace(/^At the time of the penalty, the pre-match listed takers were (.+)\.$/, "Our order before the match was $1.")
    .replace(/\b1 shots\b/, "1 shot"));
}
