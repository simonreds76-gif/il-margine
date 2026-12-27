import type { Metadata } from "next";
import Link from "next/link";
import PageHeading from "@/components/PageHeading";
import PenaltyTakerPortrait from "@/components/PenaltyTakerPortrait";
import RelatedLinks from "@/components/RelatedLinks";
import styles from "@/components/penalty-pages.module.css";
import { notFound } from "next/navigation";
import Footer from "@/components/Footer";
import ClubSetPieces from "@/components/ClubSetPieces";
import { clubSetPieces, setPieceQuestions } from "@/lib/club-set-pieces";
import ClubPenaltyReports from "@/components/ClubPenaltyReports";
import ClubSeasonPenalties from "@/components/ClubSeasonPenalties";
import { clubSeasonPenalties } from "@/lib/club-season-penalties";
import ClubPenaltyLog from "@/components/ClubPenaltyLog";
import ClubPenaltyNextFixture from "@/components/ClubPenaltyNextFixture";
import { isPenaltyGrowthPage, clubFixtureLinks } from "@/lib/penalty-growth-pilot";
import fixtureSnapshot from "@/data/atlas-fixtures.json";
import clubLogos from "@/data/club-badges.json";
import { penaltyOrderNote } from "@/lib/penalty-order-notes";
import { penaltyNews } from "@/lib/penalty-news-data";
import { reviewArticle } from "@/lib/penalty-review-news";
import { clubPenaltyContentDate, latestClubPenaltyReport } from "@/lib/penalty-news";
import { publicTakerNote } from "@/lib/penalty-review-tickets";
import { BASE_URL } from "@/lib/config";
import {
  CLUB_PENALTY_SEASON,
  buildClubPenaltyDescription,
  buildClubPenaltyFaq,
  buildClubPenaltyHierarchyNote,
  buildClubPenaltyLead,
  buildClubPenaltyTitle,
  PENALTY_RANK_LABELS,
  isPublicPenaltyNote,
  getClubPenaltyTeam,
  readClubPenaltyData,
  readAllClubPenaltyTeams,
} from "@/lib/club-penalty-takers";

export const revalidate = 43200;

type PageProps = {
  params: Promise<{
    leagueSlug: string;
    teamSlug: string;
  }>;
};

export async function generateStaticParams() {
  const teams = await readAllClubPenaltyTeams();
  return teams.map((team) => ({
    leagueSlug: team.leagueKey,
    teamSlug: team.slug,
  }));
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { leagueSlug, teamSlug } = await params;
  const team = await getClubPenaltyTeam(leagueSlug, teamSlug);

  if (!team) {
    return { title: "Club penalty taker" };
  }

  const penalties = clubSeasonPenalties(penaltyNews.articles, team.relativeUrl);
  const title = buildClubPenaltyTitle(team);
  const description = buildClubPenaltyDescription(team, penalties[0]);

  return {
    title,
    description,
    alternates: { canonical: team.absoluteUrl },
    keywords: [
      `${team.team} penalty taker`,
      `who is ${team.team} penalty taker`,
      `who takes penalties for ${team.team}`,
      `${team.team} first choice penalty taker`,
      `${team.team} penalty takers`,
      `${team.team} penalty order`,
      `${team.leagueLabel} penalty takers`,
    ],
    openGraph: {
      type: "article",
      title: `${title} | Il Margine`,
      description,
      url: team.absoluteUrl,
      siteName: "Il Margine",
      images: [{ url: `${team.absoluteUrl}/opengraph-image?v=brand-text-v1`, width: 1200, height: 630, alt: `${team.team} penalty taker` }],
    },
    twitter: {
      card: "summary_large_image",
      title: `${title} | Il Margine`,
      description,
      images: [`${team.absoluteUrl}/opengraph-image?v=brand-text-v1`],
    },
    robots: { index: true, follow: true },
  };
}

export default async function ClubPenaltyTakerPage({ params }: PageProps) {
  const { leagueSlug, teamSlug } = await params;
  const [team, leagues] = await Promise.all([getClubPenaltyTeam(leagueSlug, teamSlug), readClubPenaltyData()]);

  if (!team) notFound();

  const league = leagues.find((entry) => entry.key === team.leagueKey);
  const leagueTeams = league?.teams ?? [];
  const teamIndex = leagueTeams.findIndex((entry) => entry.slug === team.slug);
  // The clubs around this one in the list, so every club is linked from others.
  const related = leagueTeams.length ? Array.from({ length: Math.min(8, leagueTeams.length - (teamIndex < 0 ? 0 : 1)) }, (_, i) => leagueTeams[(teamIndex + 1 + i) % leagueTeams.length]) : [];
  const [first, ...deputies] = team.verifiedNames;
  const title = buildClubPenaltyTitle(team);
  const latestPenalty = latestClubPenaltyReport(penaltyNews.articles, team.relativeUrl);
  const penalties = clubSeasonPenalties(penaltyNews.articles, team.relativeUrl);
  const description = buildClubPenaltyDescription(team, penalties[0]);
  const lead = buildClubPenaltyLead(team, penalties[0]);
  const takerNote = publicTakerNote(team.review, latestPenalty);
  const orderNote = team.isArchived ? "" : penaltyOrderNote(team.relativeUrl, team.verifiedNames);
  // A check saved in the admin after a new penalty. The older working notes stay in the file.
  const review = team.isArchived ? undefined : team.evidenceUpdates.find(row => row.type === "editorial_hierarchy_review" && isPublicPenaltyNote(`${row.headline} ${row.fullSummary}`));
  const growthPilot = !team.isArchived && isPenaltyGrowthPage(team.leagueKey, team.slug);
  // Timestamp this cached server render; the client refreshes only the clock, not the feed.
  // eslint-disable-next-line react-hooks/purity -- async Server Component, serialized for stable hydration
  const renderedAt = Date.now();
  const reviewReport = review ? reviewArticle(penaltyNews.articles, team.relativeUrl, review.articleSource || "", review.incident) : undefined;
  const hierarchyNote = buildClubPenaltyHierarchyNote(team);
  const faqItems = buildClubPenaltyFaq(team, penalties[0]);
  const setPieces = team.isArchived ? null : clubSetPieces(team.relativeUrl);
  const checkedLabel = team.checkedLabel || team.leagueCheckedLabel;
  // An old review date says nothing once every later penalty has been recorded, so show how far the record runs instead.
  const recentReview = team.checkedAt >= penaltyNews.coverageStart;
  const recordedTo = penaltyNews.checkedThrough.slice(0, 10);

  const breadcrumbData = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Home", item: BASE_URL },
      { "@type": "ListItem", position: 2, name: "Penalty Takers", item: `${BASE_URL}/penalty-takers` },
      { "@type": "ListItem", position: 3, name: team.leagueLabel, item: `${BASE_URL}/penalty-takers/${team.leagueKey}` },
      { "@type": "ListItem", position: 4, name: team.team, item: team.absoluteUrl },
    ],
  };

  const pageData = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name: title,
    description,
    url: team.absoluteUrl,
    dateModified: clubPenaltyContentDate(team, latestPenalty) || undefined,
    about: {
      "@type": "SportsTeam",
      name: team.team,
      sport: "Association football",
      memberOf: team.leagueLabel,
    },
    isPartOf: {
      "@type": "CollectionPage",
      name: `Penalty Takers ${CLUB_PENALTY_SEASON}`,
      url: `${BASE_URL}/penalty-takers`,
    },
  };

  const faqData = team.isArchived ? null : {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: [...faqItems, ...(setPieces ? setPieceQuestions(team.team, setPieces) : [])].map((item) => ({
      "@type": "Question",
      name: item.question,
      acceptedAnswer: {
        "@type": "Answer",
        text: item.answer,
      },
    })),
  };

  return (
    <div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbData) }} />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(pageData) }} />
      {faqData ? <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faqData) }} /> : null}
      <main className="site-container">
        <PageHeading title={`${team.team} penalty taker`} crumb={team.team} trail={[{ href: "/penalty-takers", label: "Penalty takers" }, { href: `/penalty-takers/${team.leagueKey}`, label: team.leagueLabel }]}
          // eslint-disable-next-line @next/next/no-img-element
          mark={<span className={styles.logo}>{team.logoPath ? <img src={team.logoPath} alt={`${team.team} crest`} width={52} height={52} /> : team.initials}</span>}
          meta={<><span>{team.leagueLabel}</span><span>Season {team.seasonLabel}</span>{!team.isArchived && recentReview ? <span>Order checked {checkedLabel}</span> : null}</>}>
          <p>{lead}</p></PageHeading>

        <div className={styles.answer}>
          <section className={styles.panel} aria-labelledby="penalty-order">
            <h2 id="penalty-order">{team.isArchived ? `Last order, ${team.seasonLabel}` : "Penalty order"}</h2>
            {first ? <div className={styles.first}><PenaltyTakerPortrait name={first} src={team.portraitUrls[0]} rank={1} size="hero" /><div><small>{PENALTY_RANK_LABELS[0]}</small><strong>{first}</strong></div></div>
              : <p className={styles.quiet}>We have not named a penalty taker yet.</p>}
            {first && (deputies.length > 0 || !team.isArchived) ? <ol className={styles.deputies} start={2}>
              {deputies.map((name, index) => <li key={name}><PenaltyTakerPortrait name={name} src={team.portraitUrls[index + 1]} rank={index + 2} /><div><small>{PENALTY_RANK_LABELS[index + 1]}</small><strong>{name}</strong></div></li>)}
              {!team.isArchived && team.hierarchyDepth < 3 ? <li>We have not named anyone else yet.</li> : null}
            </ol> : null}
            {!team.isArchived && <p className={styles.foot}>{hierarchyNote}</p>}
          </section>
          {!team.isArchived && <ClubSeasonPenalties penalties={penalties} season={team.seasonLabel} recordedTo={recordedTo} />}
        </div>

        {takerNote || orderNote || review ? <section className={`${styles.panel} ${styles.why}`} aria-labelledby="why-order">
          <h2 id="why-order">Why this order</h2>
          {takerNote ? <p>{takerNote}</p> : null}
          {orderNote ? <p>{orderNote}</p> : null}
          {review ? <><h3>{review.headline}</h3><p><small>{review.dateLabel}{review.match ? `, ${review.match}` : ""}</small></p><p>{review.fullSummary}</p>
            {reviewReport ? <p><Link href={`/penalty-news/${reviewReport.slug}`} prefetch={false} className={styles.link}>{reviewReport.title}</Link></p> : null}</> : null}
        </section> : null}

        {growthPilot ? <>
          <ClubPenaltyNextFixture fixtures={clubFixtureLinks(fixtureSnapshot, team.leagueKey, team.logoPath, clubLogos)} checkedAt={fixtureSnapshot.checkedAt} expiresAt={fixtureSnapshot.expiresAt} clubUrl={team.relativeUrl} renderedAt={renderedAt} />
          <ClubPenaltyLog clubUrl={team.relativeUrl} club={team.team} />
        </> : <ClubPenaltyReports clubUrl={team.relativeUrl} club={team.team} />}

        {setPieces ? <ClubSetPieces club={team.team} row={setPieces} crest={team.logoPath} league={{ key: team.leagueKey, label: team.leagueLabel }} /> : null}

        <section className={styles.section} aria-labelledby="club-questions">
          <h2 id="club-questions">{team.team} penalty taker FAQ</h2>
          <div className={styles.qa}>{faqItems.map(item => <div key={item.question}><h3>{item.question}</h3><p>{item.answer}</p></div>)}</div>
        </section>

        <section className={styles.section} aria-labelledby="other-clubs">
          <div className={styles.sectionHead}><h2 id="other-clubs">Other {team.leagueLabel} clubs</h2><Link href={`/penalty-takers/${team.leagueKey}`} prefetch={false}>All {leagueTeams.length} clubs</Link></div>
          <ul className={styles.others}>{related.map(club => <li key={club.relativeUrl}><Link href={club.relativeUrl} prefetch={false}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {club.logoPath && <img src={club.logoPath} alt="" width={34} height={34} loading="lazy" />}<span><strong>{club.team}</strong>{club.primary}</span></Link></li>)}</ul>
        </section>

        <RelatedLinks title="Useful next" links={[
          { href: "/fair-odds-lab", title: "Fair Odds Lab", description: "Our goalscorer odds next to the bookmakers’." },
          { href: "/penalty-takers/methodology", title: "How we verify takers", description: "What changes an order, and what does not.", icon: "method" },
          { href: "/penalty-news", title: "Penalty News", description: "A report on every league penalty." },
          { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." },
        ]} />
      </main>
      <Footer />
    </div>
  );
}
