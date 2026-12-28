import fixtureBoard from "@/data/atlas-fixtures.json";
import bookmakerMargins from "@/data/bookmaker-margins.json";
import managerRelease from "@/data/manager-atlas-release.json";
import matchupRelease from "@/data/tennis-matchup-release.json";
import { MetadataRoute } from "next";
import { BASE_URL } from "@/lib/config";
import { CALCULATORS } from "@/lib/calculators";
import { RESOURCES } from "@/lib/resources";
import {
  CLUB_LEAGUES,
  clubPenaltyLeagueUrl,
  getClubPenaltySeason,
  readAllClubPenaltyTeams,
  readClubPenaltyData,
} from "@/lib/club-penalty-takers";
import { readWorldCupTeams, WORLD_CUP_PAGES_UPDATED, WORLD_CUP_PENALTIES_URL } from "@/lib/world-cup-penalties";
import { SET_PIECE_KINDS, totals } from "@/lib/set-piece-pages";
import { fetchSeoTipSitemapState } from "@/lib/tip-seo-server";
import returnAtlasRelease from "@/data/return-atlas-release.json";
import researchClubs from "@/data/football-research-clubs.json";
import footballAtlasRelease from "@/data/football-atlas-release.json";
import { penaltyNews } from "@/lib/penalty-news-data";
import { clubPenaltyContentDate, latestClubPenaltyReport } from "@/lib/penalty-news";

const STATIC_LAST_MODIFIED = new Date("2026-05-12T00:00:00Z");
const GUIDES_LAST_MODIFIED = new Date("2026-12-24T12:00:00Z");
const REVIEW_LAST_MODIFIED = new Date("2026-09-23T12:00:00Z");
export const revalidate = 3600;

// Editorial dates are deliberate content changes, never the current request time.
function contentDate(editorialDate: string, ...dataDates: (string | Date | undefined)[]): Date {
  return new Date(Math.max(new Date(editorialDate).getTime(), ...dataDates
    .map((value) => value ? new Date(value).getTime() : NaN).filter(Number.isFinite)));
}

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const worldCupTeams = await readWorldCupTeams().catch(() => null);
  const worldCupLastModified = new Date(`${WORLD_CUP_PAGES_UPDATED}T12:00:00Z`);
  const [clubPenaltyTeams, clubPenaltyLeagues, tipSeoState] = await Promise.all([
    readAllClubPenaltyTeams().catch(() => []),
    readClubPenaltyData().catch(() => []),
    fetchSeoTipSitemapState(),
  ]);
  const clubPenaltySeason = getClubPenaltySeason();
  const clubPenaltyLastModified = new Date(`${clubPenaltySeason.published_at}T12:00:00Z`);

  const entries: MetadataRoute.Sitemap = [
      { url: `${BASE_URL}/fair-odds-lab/aerial`, lastModified: new Date("2026-10-05T12:00:00Z"), changeFrequency: "daily", priority: 0.7 },
    { url: `${BASE_URL}/football-atlas/fixtures`, lastModified: new Date(fixtureBoard.checkedAt), changeFrequency: "weekly", priority: 0.8 },
    { url: `${BASE_URL}/manager-atlas`, lastModified: contentDate("2026-10-01", managerRelease.contentUpdatedAt), changeFrequency: "weekly", priority: 0.8 },
    { url: `${BASE_URL}/tennis-matchup`, lastModified: contentDate("2026-10-01", matchupRelease.checkedAt), changeFrequency: "weekly", priority: 0.8 },
    { url: BASE_URL, lastModified: contentDate("2026-10-03", ...Object.values(tipSeoState.latestByMarket)), changeFrequency: "daily", priority: 1 },
    {
      url: `${BASE_URL}/tennis-tips`,
      lastModified: tipSeoState.latestByMarket.tennis ?? STATIC_LAST_MODIFIED,
      changeFrequency: "daily",
      priority: 0.9,
    },
    {
      url: `${BASE_URL}/player-props`,
      lastModified: tipSeoState.latestByMarket.props ?? STATIC_LAST_MODIFIED,
      changeFrequency: "daily",
      priority: 0.9,
    },
    ...tipSeoState.previews.map((preview) => ({
      url: `${BASE_URL}${preview.url}`,
      lastModified: preview.lastModified,
      changeFrequency: "daily" as const,
      priority: 0.72,
    })),
    { url: `${BASE_URL}/track-record`, lastModified: contentDate("2026-09-23", ...Object.values(tipSeoState.latestByMarket)), changeFrequency: "weekly", priority: 0.9 },
    { url: `${BASE_URL}/bookmakers`, lastModified: contentDate("2026-12-26", bookmakerMargins.checkedAt), changeFrequency: "weekly", priority: 0.8 },
    { url: `${BASE_URL}/fair-odds-lab`, lastModified: REVIEW_LAST_MODIFIED, changeFrequency: "daily", priority: 0.8 },
    { url: `${BASE_URL}/football-atlas`, lastModified: contentDate("2026-10-01", footballAtlasRelease.checkedAt), changeFrequency: "weekly", priority: 0.8 },
    { url: `${BASE_URL}/football-atlas/most-profitable-teams`, lastModified: contentDate("2026-12-28", footballAtlasRelease.checkedAt), changeFrequency: "weekly", priority: 0.8 },
    ...researchClubs.map(({ slug }) => ({ url: `${BASE_URL}/football-atlas/clubs/${slug}`, lastModified: new Date(footballAtlasRelease.checkedAt), changeFrequency: "weekly" as const, priority: 0.6 })),
    { url: `${BASE_URL}/return-atlas`, lastModified: new Date(`${returnAtlasRelease.checkedAt}T12:00:00Z`), changeFrequency: "weekly", priority: 0.8 },
    { url: `${BASE_URL}/tennis-matchday`, lastModified: contentDate("2026-10-09", matchupRelease.checkedAt), changeFrequency: "daily", priority: 0.8 },
    { url: `${BASE_URL}/penalty-takers`, lastModified: clubPenaltyLastModified, changeFrequency: "weekly", priority: 0.8 },
    ...Object.values(SET_PIECE_KINDS).flatMap(({ slug }) => [
      { url: `${BASE_URL}/${slug}`, lastModified: contentDate("2026-12-27", totals(CLUB_LEAGUES).through), changeFrequency: "daily" as const, priority: 0.8 },
      ...CLUB_LEAGUES.map(league => ({ url: `${BASE_URL}/${slug}/${league.key}`, lastModified: contentDate("2026-12-27", totals([league]).through), changeFrequency: "daily" as const, priority: 0.78 })),
    ]),
    { url: `${BASE_URL}/penalty-news`, lastModified: new Date(penaltyNews.generatedAt), changeFrequency: "daily", priority: 0.7 },
    ...penaltyNews.articles.map((article) => ({ url: `${BASE_URL}/penalty-news/${article.slug}`, lastModified: new Date(article.updatedAt), changeFrequency: "weekly" as const, priority: 0.6 })),
    { url: `${BASE_URL}/penalty-takers/methodology`, lastModified: clubPenaltyLastModified, changeFrequency: "monthly", priority: 0.5 },
    { url: `${BASE_URL}/world-cup-2026-free-picks`, lastModified: worldCupLastModified, changeFrequency: "yearly", priority: 0.7 },
    ...CLUB_LEAGUES.map((leagueConfig) => {
      const league = clubPenaltyLeagues.find((candidate) => candidate.key === leagueConfig.key);
      return {
        url: clubPenaltyLeagueUrl(leagueConfig.key),
        lastModified: league?.publicUpdatedAt ? new Date(`${league.publicUpdatedAt}T12:00:00Z`) : clubPenaltyLastModified,
        changeFrequency: "weekly" as const,
        priority: 0.78,
      };
    }),
    ...clubPenaltyTeams.map((team) => {
      const changed = clubPenaltyContentDate(team, latestClubPenaltyReport(penaltyNews.articles, team.relativeUrl));
      return {
        url: team.absoluteUrl,
        lastModified: changed ? new Date(`${changed}T12:00:00Z`) : clubPenaltyLastModified,
        changeFrequency: team.isArchived ? "monthly" as const : "weekly" as const,
        priority: team.isArchived ? 0.45 : 0.62,
      };
    }),
    ...(worldCupTeams
      ? [
          { url: WORLD_CUP_PENALTIES_URL, lastModified: worldCupLastModified, changeFrequency: "yearly" as const, priority: 0.9 },
          ...worldCupTeams.map((team) => ({
            url: `${BASE_URL}${team.url}`,
            lastModified: worldCupLastModified,
            changeFrequency: "yearly" as const,
            priority: 0.65,
          })),
        ]
      : []),
    { url: `${BASE_URL}/resources`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.75 },
    ...RESOURCES.map((guide) => ({ url: `${BASE_URL}${guide.href}`, lastModified: new Date(`${guide.dateModified}T12:00:00Z`), changeFrequency: "monthly" as const, priority: 0.78 })),
    { url: `${BASE_URL}/tools`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.8 },
    { url: `${BASE_URL}/calculator`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.8 },
    ...CALCULATORS.map((tool) => ({ url: `${BASE_URL}${tool.href}`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "monthly" as const, priority: 0.8 })),
    { url: `${BASE_URL}/the-edge`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.8 },
    { url: `${BASE_URL}/faq`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.7 },
    { url: `${BASE_URL}/contact`, lastModified: GUIDES_LAST_MODIFIED, changeFrequency: "yearly", priority: 0.5 },
    { url: `${BASE_URL}/llms.txt`, lastModified: STATIC_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.4 },
    { url: `${BASE_URL}/llms-full.txt`, lastModified: STATIC_LAST_MODIFIED, changeFrequency: "monthly", priority: 0.3 },
    { url: `${BASE_URL}/disclaimer`, lastModified: REVIEW_LAST_MODIFIED, changeFrequency: "yearly", priority: 0.3 },
    { url: `${BASE_URL}/privacy-policy`, lastModified: REVIEW_LAST_MODIFIED, changeFrequency: "yearly", priority: 0.3 },
    { url: `${BASE_URL}/cookies-policy`, lastModified: REVIEW_LAST_MODIFIED, changeFrequency: "yearly", priority: 0.3 },
  ];

  return entries;
}

