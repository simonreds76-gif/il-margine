import { tipFixtureKey } from "./tip-seo";

type MatchTip = {
  market?: string | null; event?: string | null; match_date?: string | null;
  home_club_identity_id?: string | null; away_club_identity_id?: string | null;
};

/** One group per match. Two spellings of a club ("Liverpool", "Liverpool FC") are one match when both tips link to the same clubs. */
export function groupTipsByMatch<T extends MatchTip>(tips: T[]): T[][] {
  const name = (tip: T) => tipFixtureKey({ market: tip.market, event: tip.event, match_date: tip.match_date });
  const clubs = (tip: T) => tip.home_club_identity_id && tip.away_club_identity_id
    ? [tip.market, tip.match_date, tip.home_club_identity_id, tip.away_club_identity_id].join("::") : null;
  // A tip without club links takes them from another tip on a match with the same name and date.
  const known = new Map<string, string>();
  for (const tip of tips) { const key = clubs(tip); if (key) known.set(name(tip), key); }
  const groups = new Map<string, T[]>();
  for (const tip of tips) {
    const key = clubs(tip) ?? known.get(name(tip)) ?? name(tip), group = groups.get(key);
    if (group) group.push(tip); else groups.set(key, [tip]);
  }
  return [...groups.values()];
}

/** The spelling used most. On a tie, the shorter one. */
export function matchName(tips: MatchTip[]): string {
  const count = new Map<string, number>();
  for (const tip of tips) { const event = (tip.event || "").trim(); if (event) count.set(event, (count.get(event) ?? 0) + 1); }
  return [...count].sort((a, b) => b[1] - a[1] || a[0].length - b[0].length)[0]?.[0] ?? "Unknown match";
}
