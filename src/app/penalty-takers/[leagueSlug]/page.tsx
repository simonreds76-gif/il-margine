import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import ClubPenaltyLatestUpdates from "@/components/ClubPenaltyLatestUpdates";
import { penaltyNews } from "@/lib/penalty-news-data";
import { latestDirectoryPenalties } from "@/lib/penalty-growth-pilot";
import PageHeading from "@/components/PageHeading";
import PenaltyBoard from "@/components/PenaltyBoard";
import TakerTabs from "@/components/TakerTabs";
import RelatedLinks from "@/components/RelatedLinks";
import styles from "@/components/penalty-pages.module.css";
import { boardRow } from "@/lib/penalty-board";
import { newsDate } from "@/lib/penalty-news";
import { BASE_URL } from "@/lib/config";
import {
  CLUB_LEAGUES,
  CLUB_PENALTY_SEASON,
  clubPenaltyLeagueUrl,
  getClubPenaltyLeague,
} from "@/lib/club-penalty-takers";
import { clubSeasonPenalties } from "@/lib/club-season-penalties";

export const revalidate = 43200;

type PageProps = { params: Promise<{ leagueSlug: string }> };

export function generateStaticParams() {
  return CLUB_LEAGUES.map((league) => ({ leagueSlug: league.key }));
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { leagueSlug } = await params;
  const league = await getClubPenaltyLeague(leagueSlug);
  if (!league) return { title: "League penalty takers" };

  const title = `${league.label} Penalty Takers ${CLUB_PENALTY_SEASON}: Every Club's Order`;
  const description = `${league.label} penalty takers for ${CLUB_PENALTY_SEASON}: first and second choice at every club, plus every league penalty taken this season.`;
  const url = clubPenaltyLeagueUrl(league.key);
  return {
    title,
    description,
    alternates: { canonical: url },
    keywords: [
      `${league.label.toLowerCase()} penalty takers ${CLUB_PENALTY_SEASON}`,
      `${league.label.toLowerCase()} penalty taker list`,
      `who takes penalties in the ${league.label.toLowerCase()}`,
    ],
    openGraph: {
      type: "website",
      url,
      title: `${title} | Il Margine`,
      description,
      siteName: "Il Margine",
      images: [{ url: `${BASE_URL}/penalty-takers/opengraph-image`, width: 1200, height: 630, alt: `${league.label} penalty takers ${CLUB_PENALTY_SEASON}` }],
    },
    twitter: { card: "summary_large_image", title: `${title} | Il Margine`, description, images: [`${BASE_URL}/penalty-takers/opengraph-image`] },
    robots: { index: true, follow: true },
  };
}

export default async function ClubPenaltyLeaguePage({ params }: PageProps) {
  const { leagueSlug } = await params;
  const league = await getClubPenaltyLeague(leagueSlug);
  if (!league) notFound();

  const url = clubPenaltyLeagueUrl(league.key);
  const title = `${league.label} Penalty Takers ${CLUB_PENALTY_SEASON}`;
  const latestNews = latestDirectoryPenalties(penaltyNews.articles, penaltyNews.coverageStart, league.key);
  const rows = league.teams.map(team => boardRow(team, league, clubSeasonPenalties(penaltyNews.articles, team.relativeUrl)));
  const taken = rows.reduce((sum, row) => sum + row.taken, 0), scored = rows.reduce((sum, row) => sum + row.scored, 0);
  const recorded = penaltyNews.checkedThrough.slice(0, 10);
  const breadcrumbData = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Home", item: BASE_URL },
      { "@type": "ListItem", position: 2, name: "Penalty Takers", item: `${BASE_URL}/penalty-takers` },
      { "@type": "ListItem", position: 3, name: league.label, item: url },
    ],
  };
  const collectionData = {
    "@context": "https://schema.org",
    "@type": "CollectionPage",
    name: title,
    url,
    dateModified: league.publicUpdatedAt,
    mainEntity: {
      "@type": "ItemList",
      numberOfItems: league.teams.length,
      itemListElement: league.teams.map((team, index) => ({ "@type": "ListItem", position: index + 1, name: `${team.team} penalty taker`, url: team.absoluteUrl })),
    },
  };

  return (
    <div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbData) }} />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(collectionData) }} />
      <main className="site-container">
        <PageHeading title={`${league.label} penalty takers`} crumb={league.label} trail={[{ href: "/penalty-takers", label: "Penalty takers" }]}
          // eslint-disable-next-line @next/next/no-img-element
          mark={<span className={styles.logo}><img src={league.logoPath} alt="" width={52} height={52} /></span>}
          meta={<><span>Season {CLUB_PENALTY_SEASON}</span><span>League penalties recorded to <time dateTime={recorded}>{newsDate(recorded)}</time></span></>}>
          <p>First, second and third choice at all {league.teams.length} clubs. {taken ? `${scored} of ${taken} league penalties scored so far this season.` : "No league penalty taken yet this season."}</p></PageHeading>
        <TakerTabs here="penalty-takers" league={league.key} />
        <nav className={`${styles.leagues} ${styles.tabs}`} aria-label="Leagues">
          <Link href="/penalty-takers" prefetch={false}>All leagues</Link>
          {CLUB_LEAGUES.map(item => <Link key={item.key} href={`/penalty-takers/${item.key}`} prefetch={false} aria-current={item.key === league.key ? "page" : undefined}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={item.logoPath} alt="" width={26} height={26} />{item.label}</Link>)}
        </nav>
        <PenaltyBoard rows={rows} example={`${rows[0]?.club}, ${rows[1]?.players[0]?.name ?? rows[1]?.club}…`} />
        <ClubPenaltyLatestUpdates items={latestNews} teams={league.teams} title={`Latest ${league.label} penalties`} />
        {league.archivedTeams.length ? <section className={styles.section} aria-labelledby="past-clubs">
          <h2 id="past-clubs">Clubs that went down</h2>
          <p>Their last order, from {league.archivedTeams[0].seasonLabel}. We do not update these.</p>
          <ul className={styles.others}>{league.archivedTeams.map(team => <li key={team.relativeUrl}><Link href={team.relativeUrl} prefetch={false}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {team.logoPath && <img src={team.logoPath} alt="" width={34} height={34} loading="lazy" />}<span><strong>{team.team}</strong>{team.seasonLabel}</span></Link></li>)}</ul>
        </section> : null}
        <RelatedLinks title="Useful next" links={[
          { href: "/penalty-takers/methodology", title: "How we verify takers", description: "What changes an order, and what does not.", icon: "method" },
          { href: "/penalty-news", title: "Penalty News", description: "A report on every league penalty." },
          { href: "/fair-odds-lab", title: "Fair Odds Lab", description: "Our goalscorer odds next to the bookmakers’." },
          { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." },
        ]} />
      </main>
      <Footer />
    </div>
  );
}
