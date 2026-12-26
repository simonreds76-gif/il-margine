export const LAB_LEAGUES = ["Premier League", "Serie A", "La Liga", "Bundesliga", "Ligue 1"] as const;

export const NO_LEAGUE_MATCHES_MESSAGE =
  `Fair Odds Lab covers the top five leagues: ${LAB_LEAGUES.slice(0, -1).join(", ")} and ${LAB_LEAGUES[LAB_LEAGUES.length - 1]}. ` +
  "There are no league matches in the next few days, so there is nothing to price right now. " +
  "The board fills again as soon as the next round's line-ups and prices arrive.";

/** Text for the fixture list when nothing is shown. */
export function emptyBoardMessage({ totalFixtures, search, xiOnly, league }: {
  totalFixtures: number; search: string; xiOnly: boolean; league: string;
}): string {
  if (search) return "No team or player matches that search on this date.";
  if (xiOnly) return "No line-ups are in for this selection yet.";
  if (totalFixtures === 0 && league === "all") return NO_LEAGUE_MATCHES_MESSAGE;
  return "No fixtures in this selection.";
}

export const BETWEEN_ROUNDS_TEXT =
  `Fair Odds Lab prices anytime goalscorers in the ${LAB_LEAGUES.slice(0, -1).join(", ")} and ${LAB_LEAGUES[LAB_LEAGUES.length - 1]}. ` +
  "The board opens again with the next round's line-ups and UK prices.";
