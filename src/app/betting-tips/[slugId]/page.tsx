import { tipShareDetails } from "@/lib/tip-share";
import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PropsAlertsCta from "@/components/PropsAlertsCta";
import TipPageTracker from "@/components/TipPageTracker";
import TipPortraits from "@/components/TipPortraits";
import { getTipArtwork, tipFixtureClubSrc, tipPagePlayerName } from "@/lib/tip-artwork";
import TipTeamCrest from "@/components/TipTeamCrest";
import { smallTeamLogo } from "@/lib/small-team-logo";
import { BASE_URL } from "@/lib/config";
import { formatOdds, formatStake } from "@/lib/format";
import { fetchSeoTipFixture, type SeoTipBet } from "@/lib/tip-seo-server";
import { buildTipPageCopy, tipSelectionLabel, breakEven, serializeTipSchema } from "@/lib/tip-page-copy";
import { resolveTeamLogoPath } from "@/lib/team-logos";
import TipOnward from "@/components/TipOnward";
import { tipPlayers } from "@/lib/atlas-player-names.mjs";
import TipRow from "@/components/tips/TipRow";
import { signedUnits, tone } from "@/lib/tip-words";
import styles from "@/components/tips/tips.module.css";

// Admin mutations explicitly invalidate betting-tip pages, so public reads can
// use a long cache without delaying edits or settlements.
export const dynamic = "force-static";
export const revalidate = 86400;

interface PageProps {
  params: Promise<{ slugId: string }>;
}

function hubFor(market: string): { href: string; label: string } {
  return market === "tennis"
    ? { href: "/tennis-tips", label: "Tennis tips" }
    : { href: "/player-props", label: "Football tips" };
}

function bookmakerFor(bet: SeoTipBet) {
  const value = bet.bookmaker as SeoTipBet["bookmaker"] | SeoTipBet["bookmaker"][];
  return Array.isArray(value) ? value[0] : value;
}

function selectionLabel(bet: SeoTipBet) {
  return tipSelectionLabel({ ...bet, player: tipPagePlayerName(bet) });
}

function formatPublishedDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/London",
    day: "numeric",
    month: "long",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZoneName: "short",
  }).format(date);
}

function formatSeoDate(value: string): string {
  const date = new Date(`${value}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function previewDescription(fixture: Awaited<ReturnType<typeof fetchSeoTipFixture>>): string {
  if (!fixture) return "";
  return buildTipPageCopy(fixture.seed, fixture.bets, formatSeoDate(fixture.seed.match_date)).metaDescription;
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { slugId } = await params;
  const fixture = await fetchSeoTipFixture(slugId);
  if (!fixture) {
    return { title: "Betting preview not found", robots: { index: false, follow: true } };
  }

  const dateLabel = formatSeoDate(fixture.seed.match_date);
  const title =
    fixture.seed.market === "tennis"
      ? `${fixture.seed.event} Prediction & Betting Tips - ${dateLabel}`
      : `${fixture.seed.event} Player Props & Betting Tips - ${dateLabel}`;
  const description = previewDescription(fixture);
  const canonicalUrl = `${BASE_URL}${fixture.canonicalPath}`;
  const imageUrl = `${canonicalUrl}/opengraph-image?v=brand-text-v1`;

  const social = tipShareDetails(fixture.bets);
  return {
    title,
    description,
    alternates: { canonical: canonicalUrl },
    robots: { index: !fixture.allVoid, follow: true },
    openGraph: {
      type: "website",
      locale: "en_GB",
      url: canonicalUrl,
      siteName: "Il Margine",
      title: social.title,
      description: social.description,
      images: [{ url: imageUrl, width: 1200, height: 630, alt: social.alt }],
    },
    twitter: {
      card: "summary_large_image",
      title: social.title,
      description: social.description,
      images: [{ url: imageUrl, alt: social.alt }],
    },
  };
}

export default async function BettingPreviewPage({ params }: PageProps) {
  const { slugId } = await params;
  const fixture = await fetchSeoTipFixture(slugId);
  if (!fixture) notFound();
  if (`/betting-tips/${slugId}` !== fixture.canonicalPath) permanentRedirect(fixture.canonicalPath);

  const hub = hubFor(fixture.seed.market);
  const copy = buildTipPageCopy(fixture.seed, fixture.bets, formatSeoDate(fixture.seed.match_date));
  const clubs = fixture.seed.market === "props"
    ? fixture.seed.event.match(/^(.+?)\s+(vs?\.?)\s+(.+)$/i)
    : null;
  const description = previewDescription(fixture);
  const canonicalUrl = `${BASE_URL}${fixture.canonicalPath}`;
  const imageUrl = `${canonicalUrl}/opengraph-image?v=brand-text-v1`;
  // A note belongs to one tip. Say which, when the match has more than one.
  const reasoning = [...new Set(fixture.analyses.map(({ bet, assessment }) => assessment.analysis.trim() && `${fixture.bets.length > 1 ? `${selectionLabel(bet)}: ` : ""}${assessment.analysis.trim()}`).filter(Boolean))];
  const settled = fixture.bets.filter((bet) => bet.status !== "pending");
  const totalProfit = settled.reduce((sum, bet) => sum + Number(bet.profit_loss || 0), 0);
  const webPageSchema = {
    "@context": "https://schema.org",
    "@type": "WebPage",
    name:
      fixture.seed.market === "tennis"
        ? `${fixture.seed.event} prediction and betting tips`
        : `${fixture.seed.event} player props and betting tips`,
    description,
    image: [imageUrl],
    datePublished: fixture.datePublished,
    dateModified: fixture.dateModified,
    url: canonicalUrl,
    inLanguage: "en-GB",
    author: { "@type": "Organization", name: "Il Margine", url: `${BASE_URL}/the-edge` },
    publisher: { "@type": "Organization", name: "Il Margine", url: BASE_URL },
    mainEntityOfPage: canonicalUrl,
    // This is a betting-analysis page, not a ticketable event page. Using
    // SportsEvent here makes Google require venue, organizer and offer data.
    about: {
      "@type": "Thing",
      name: fixture.seed.event,
    },
    mainEntity: {
      "@type": "ItemList",
      numberOfItems: fixture.bets.length,
      itemListElement: fixture.bets.map((bet, index) => ({
        "@type": "ListItem",
        position: index + 1,
        item: {
          "@type": "Thing",
          name: selectionLabel(bet),
          description: `${selectionLabel(bet)} at ${formatOdds(bet.odds)}, ${formatStake(bet.stake)} units.`,
        },
      })),
    },
  };
  const breadcrumbSchema = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Home", item: BASE_URL },
      { "@type": "ListItem", position: 2, name: hub.label, item: `${BASE_URL}${hub.href}` },
      { "@type": "ListItem", position: 3, name: fixture.seed.event, item: canonicalUrl },
    ],
  };

  const crest = (index: 0 | 1, team: string) => <TipTeamCrest team={team} src={smallTeamLogo(tipFixtureClubSrc(fixture.seed, index, team, resolveTeamLogoPath))} />;
  const rates = fixture.bets.map(bet => ({ bet, rate: breakEven(Number(bet.odds)) })).filter(row => row.rate);

  return (
    <div>
      <TipPageTracker
        betId={fixture.canonicalId}
        market={fixture.seed.market}
        category={fixture.seed.category}
        status={fixture.seed.status}
      />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: serializeTipSchema(webPageSchema) }} />
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: serializeTipSchema(breadcrumbSchema) }} />
      <main id="main-content" className="site-container">
        <PageHeading title={fixture.seed.event} trail={[hub]} mark={<span className={styles.teams}>{clubs ? <>{crest(0, clubs[1])}{crest(1, clubs[3])}</> : <TipPortraits portraits={getTipArtwork(fixture.seed)} size="hero" />}</span>}
          meta={<><span>{formatSeoDate(fixture.seed.match_date)}</span>{copy.competition && <span>{copy.competition}</span>}<span>Posted <time dateTime={fixture.datePublished}>{formatPublishedDate(fixture.datePublished)}</time></span></>}>
          <p>{copy.introduction}</p>
        </PageHeading>

        <section aria-labelledby="selections-heading">
          <div className={styles.sectionHead}><h2 id="selections-heading" className={styles.title}>{fixture.bets.length === 1 ? "The tip" : `The ${fixture.bets.length} tips`}</h2>
            {settled.length > 0 && <p id="result-heading" className={styles.total}>{settled.length < fixture.bets.length ? `${settled.length} of ${fixture.bets.length} settled` : "Result"} <b data-tone={tone(totalProfit)}>{signedUnits(totalProfit)}</b></p>}</div>
          <p className={styles.lede}>{copy.statusCopy} 1u is your normal stake.</p>
          <div className={styles.card}>{fixture.bets.map(bet => <TipRow key={bet.id} tip={{ ...bet, player: tipPagePlayerName(bet), artwork: getTipArtwork(bet), bookmaker: bookmakerFor(bet) }} />)}</div>
          {fixture.seed.market === "props" ? <PropsAlertsCta source="seo_match_preview" className="mt-4" /> : null}
        </section>

        {reasoning.length > 0 && <section className={styles.section} aria-labelledby="analysis-heading">
          <h2 id="analysis-heading">Our notes on this match</h2>
          <div className={styles.notes}>{reasoning.map((paragraph, index) => <p key={`${index}-${paragraph.slice(0, 20)}`}>{paragraph}</p>)}</div>
        </section>}

        {rates.length > 0 && <section className={styles.section} aria-labelledby="value-heading">
          <h2 id="value-heading">How often each bet has to win</h2>
          <p>A bet is good value when it wins more often than its odds need. These rates come from the odds alone, they are not our forecast. Lower odds at your bookmaker need a higher rate.</p>
          <dl className={styles.rates}>{rates.map(({ bet, rate }) => <div key={bet.id}><dt>{selectionLabel(bet)}, {formatOdds(bet.odds)}</dt><dd>{rate}</dd></div>)}</dl>
        </section>}

        <TipOnward market={fixture.seed.market} players={tipPlayers(fixture.seed)} />
      </main>
      <Footer />
    </div>
  );
}
