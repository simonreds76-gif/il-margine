/**
 * Penalty information for one club in one fixture, safe to send to the browser.
 *  - "taker": the highest listed taker from the published order is named in this XI;
 *  - "absent": the XI is named and none of the listed takers start, so the duty is unassigned;
 *  - "unresolved": a listed name could not be matched to exactly one starter, so no one is marked;
 *  - "pending": the XI is not named yet, so only the club order can be shown;
 *  - "disputed" / "unknown": the published order itself is disputed or not established.
 */
export type PenaltyContext = {
  state: "taker" | "absent" | "unresolved" | "pending" | "disputed" | "unknown";
  status: "confirmed" | "provisional" | "conditional" | "disputed" | "unknown";
  order: { name: string; inXI: boolean | null }[];
  taker: { name: string; rank: 1 | 2 | 3 } | null;
  href: string | null;
  updated: string | null;
};

export function penaltyOrderLabels(context: PenaltyContext) {
  return context.status === "confirmed" ? ["First choice", "Deputy", "Third choice"] : ["Listed first", "Listed second", "Listed third"];
}

/** One plain sentence for the XI. The club order is rendered separately beside it. */
export function penaltySummary(context: PenaltyContext, lineup: string) {
  const first = context.order[0]?.name;
  switch (context.state) {
    case "taker": return context.taker!.rank === 1
      ? `${context.taker!.name} starts and is ${context.status === "confirmed" ? "first choice" : "listed first"}.`
      : `${context.taker!.name} is the highest listed taker in this ${lineup} XI (choice ${context.taker!.rank}). ${first} is not in it.`;
    case "absent": return `None of the listed takers is in this ${lineup} XI. We do not name a replacement.`;
    case "unresolved": return "A listed taker could not be matched to one starter with certainty, so nobody is marked.";
    case "pending": return "XI not named yet. The club order is shown; nobody is marked until the line-up is in.";
    case "disputed": return "The club order is disputed. Nobody is marked as the taker.";
    default: return context.href ? "No penalty order is established for this fixture." : "No published penalty order for this club.";
  }
}
