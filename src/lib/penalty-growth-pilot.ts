import type { PenaltyArticle } from './penalty-news';
import type { FixtureBoard } from '@/components/football-atlas/fixtures/types';

// Original preview cohort, retained for regression checks. The shared layout now
// covers all current clubs; the observational GSC baseline is not an A/B test.
export const PENALTY_GROWTH_PAGES = [
  'epl/chelsea', 'epl/sunderland', 'ligue-1/paris-saint-germain',
  'serie-a/atalanta', 'serie-a/bologna', 'ligue-1/rennes', 'ligue-1/lorient',
  'la-liga/real-madrid', 'bundesliga/werder-bremen', 'bundesliga/sv-elversberg',
] as const;

export function isPenaltyGrowthPage(league: string, slug: string, archived = false) {
  return !archived && Boolean(slug) && ['epl', 'serie-a', 'la-liga', 'bundesliga', 'ligue-1'].includes(league);
}

export function recordedPenaltyReports(articles: PenaltyArticle[], coverageStart: string) {
  const unique = new Map<string, PenaltyArticle>();
  for (const article of articles) {
    if (!article.matchId || !article.eventId || !article.slug
      || !Number.isFinite(Date.parse(article.kickoff)) || article.date < coverageStart) continue;
    const key = `${article.matchId}:${article.eventId}`;
    const previous = unique.get(key);
    if (!previous || article.updatedAt > previous.updatedAt) unique.set(key, article);
  }
  return [...unique.values()].sort((a, b) => b.kickoff.localeCompare(a.kickoff)
    || b.minute.localeCompare(a.minute, 'en', { numeric: true })
    || b.eventId.localeCompare(a.eventId, 'en', { numeric: true }));
}

export function recordedClubPenalties(articles: PenaltyArticle[], clubUrl: string, coverageStart: string) {
  return recordedPenaltyReports(articles, coverageStart).filter(article => article.clubUrl === clubUrl);
}

export function latestDirectoryPenalties(articles: PenaltyArticle[], coverageStart: string, league?: string) {
  const reports = recordedPenaltyReports(articles, coverageStart);
  return (league ? reports.filter(article => article.league === league) : reports).slice(0, 6);
}

export type ClubFixtureLink = {
  id: string; kickoff: string; home: string; away: string; homeCrest: string | null;
  awayCrest: string | null; href: string;
};
type BadgeMap = { leagues?: Record<string, { teams?: Record<string, { logo_path?: string; aliases?: string[] }> }> };
export function clubFixtureLinks(board: FixtureBoard, league: string, crest: string, badges?: BadgeMap): ClubFixtureLink[] {
  if (!crest) return [];
  const fixtureLeague = league === 'epl' ? 'premier-league' : league;
  const teams = Object.entries(badges?.leagues?.[league]?.teams ?? {});
  const owners = teams.filter(([, row]) => row.logo_path === crest);
  if (owners.length > 1) return [];
  const matches = (side: FixtureBoard['fixtures'][number]['home']) => {
    if (side.crest === crest) return true;
    const name = side.name.trim().toLowerCase();
    const named = teams.filter(([display, row]) => [display, ...(row.aliases ?? [])].some(alias => alias.toLowerCase() === name));
    return named.length === 1 && named[0][1].logo_path === crest;
  };
  return board.fixtures.filter(f => f.league === fixtureLeague && (matches(f.home) || matches(f.away)))
    .map(f => ({ id: f.id, kickoff: f.kickoff, home: f.home.name, away: f.away.name,
      homeCrest: f.home.crest?.startsWith("/team-logos/") ? f.home.crest : null,
      awayCrest: f.away.crest?.startsWith("/team-logos/") ? f.away.crest : null,
      href: `/football-atlas/fixtures?fixture=${encodeURIComponent(f.id)}&history=clubs#${encodeURIComponent(f.id)}` }));
}
export function nextClubFixture(fixtures: ClubFixtureLink[], checkedAt: string, expiresAt: string, now: number) {
  if (!Number.isFinite(Date.parse(checkedAt)) || !Number.isFinite(Date.parse(expiresAt))
    || Date.parse(checkedAt) > now || now >= Date.parse(expiresAt)) return null;
  return fixtures.filter(f => Date.parse(f.kickoff) > now)
    .sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff) || a.id.localeCompare(b.id))[0] ?? null;
}

export function sameEvidenceText(a: string, b: string) {
  const tidy = (text: string) => text.replace(/\s+/g, ' ').trim();
  return Boolean(tidy(a)) && tidy(a) === tidy(b);
}
