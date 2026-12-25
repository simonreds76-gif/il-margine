// Derived only from the published ledger. No invented form, team news or model probabilities.
type CopyBet = {
  event: string; market: string; category: string; match_date: string;
  player: string | null; selection: string; odds: number; status: string;
};

export function tipSelectionLabel(bet: Pick<CopyBet, "player" | "selection" | "market">): string {
  const selection = bet.selection.trim();
  if (bet.market === "tennis") return [bet.player?.trim(), selection].filter(Boolean).join(" ");
  return bet.player ? `${bet.player} - ${selection}` : selection;
}

export function competitionName(category: string): string {
  const names: Record<string, string> = {
    pl: "Premier League", seriea: "Serie A", laliga: "La Liga", bundesliga: "Bundesliga",
    ligue1: "Ligue 1", ucl: "Champions League", worldcup: "World Cup", atp: "ATP tennis", challenger: "Challenger tennis",
    ausopen: "Australian Open", rolandgarros: "Roland-Garros", wimbledon: "Wimbledon", usopen: "US Open",
  };
  return names[category.toLowerCase().replace(/[^a-z0-9]/g, "")] || "";
}

export function buildTipPageCopy(seed: CopyBet, bets: CopyBet[], dateLabel: string) {
  const subject = seed.market === "tennis" ? "tennis betting tips" : "football player prop tips";
  const competition = competitionName(seed.category);
  const selections = bets.slice(0, 3).map(tipSelectionLabel).join("; ");
  const remainder = bets.length > 3 ? `, plus ${bets.length - 3} more` : "";
  const glossary = seed.market === "tennis" && bets.some(bet => bet.selection.trim().toUpperCase() === "ML")
    ? " ML means moneyline, a bet on who wins the match." : "";
  const introduction = `Our free ${subject} for ${seed.event} on ${dateLabel}${competition ? ` (${competition})` : ""}: ${selections}${remainder}.${glossary}`;
  const pending = bets.filter((bet) => bet.status === "pending").length;
  const statusCopy = pending === 0
    ? "All settled. The odds and stakes are the ones we posted."
    : `${pending} ${pending === 1 ? "tip is" : "tips are"} waiting for a result. The odds are the ones we posted, so your bookmaker may offer something else now.`;
  const description = `${seed.event} ${seed.market === "tennis" ? "tennis tips" : "player props"}, ${dateLabel}. ${tipSelectionLabel(bets[0] || seed)}. Recorded odds, stakes${pending === 0 ? " and results" : " and analysis"}.`;
  // Keep snippets concise without cutting a name halfway through a word.
  const metaDescription = description.length <= 170 ? description : `${description.slice(0, 167).replace(/\s+\S*$/, "")}…`;
  return { introduction, statusCopy, metaDescription, competition };
}

/** How often a bet has to win for its odds to break even. Read from the price, not our predicted chance. */
export function breakEven(odds: number): string | null {
  return Number.isFinite(odds) && odds > 1 ? `${(100 / odds).toFixed(1)}%` : null;
}

export function serializeTipSchema(value: unknown): string {
  // Notes and names can contain HTML-like text; never let them terminate a script tag.
  return JSON.stringify(value).replace(/</g, "\\u003c");
}
