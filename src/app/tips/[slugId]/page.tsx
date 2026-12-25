import { notFound, permanentRedirect } from "next/navigation";
import type { Metadata } from "next";
import { supabase } from "@/lib/supabase";
import { BASE_URL } from "@/lib/config";
import { slugifyTip, parseTipSlugId } from "@/lib/slugify";
import { tipShareDetails } from "@/lib/tip-share";
import BookmakerMark from "@/components/bookmakers/BookmakerMark";
import { resolveBookmakerLogo } from "@/lib/bookmaker-logos";
import TipPortraits from "@/components/TipPortraits";
import { getTipArtwork, tipPagePlayerName } from "@/lib/tip-artwork";
import PageHeading from "@/components/PageHeading";
import PropsAlertsCta from "@/components/PropsAlertsCta";
import TipPageTracker from "@/components/TipPageTracker";
import Footer from "@/components/Footer";
import { formatStake, formatMatchDate, formatOdds } from "@/lib/format";
import { assessTipSeoReadiness, stripTipSeoMarker, tipPreviewPath } from "@/lib/tip-seo";
import TipOnward from "@/components/TipOnward";
import { tipPlayers } from "@/lib/atlas-player-names.mjs";
import { signedUnits, tipWords, tone } from "@/lib/tip-words";
import styles from "@/components/tips/tips.module.css";

// Admin changes invalidate the affected tip URL directly. Keep a daily fallback
// for automated settlements instead of regenerating every crawled tip each minute.
export const revalidate = 86400;

function formatAuditTimestamp(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/London",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZoneName: "short",
  }).format(date);
}

interface PageProps {
  params: Promise<{ slugId: string }>;
}

async function getBet(id: number) {
  const { data, error } = await supabase
    .from("bets")
    .select("*, bookmaker:bookmakers(*)")
    .eq("id", id)
    .single();
  if (error || !data) return null;
  return data;
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { slugId } = await params;
  const id = parseTipSlugId(slugId);
  if (id === null) return { title: "Tip not found" };
  const bet = await getBet(id);
  if (!bet) return { title: "Tip not found" };

  const canonicalSlug = slugifyTip(bet.event, bet.id);
  const title = `${bet.event} - ${bet.selection} | Betting Tip`;
  const fullName = tipPagePlayerName(bet);
  const description =
    bet.market === "tennis"
      ? `Tennis tip: ${bet.event}. ${bet.selection} at ${formatOdds(bet.odds)}. ${bet.category}. Il Margine.`
      : `Player props tip: ${bet.event}. ${fullName ? fullName + " - " : ""}${bet.selection} at ${formatOdds(bet.odds)}. Il Margine.`;
  const url = `${BASE_URL}/tips/${canonicalSlug}`;
  const social = tipShareDetails([bet]);
  const socialImage = `${url}/opengraph-image?v=brand-text-v1`;
  const seoAssessment = assessTipSeoReadiness(bet);
  const canonicalUrl = seoAssessment.eligible ? `${BASE_URL}${tipPreviewPath(bet)}` : url;

  return {
    title,
    description,
    alternates: { canonical: canonicalUrl },
    openGraph: {
      type: "article",
      locale: "en_GB",
      url,
      siteName: "Il Margine",
      title: social.title,
      description: social.description,
      publishedTime: bet.posted_at,
      modifiedTime: bet.settled_at ?? bet.posted_at,
      images: [
        {
          url: socialImage,
          width: 1200,
          height: 630,
          alt: social.alt,
          type: "image/png",
        },
      ],
    },
    twitter: {
      card: "summary_large_image",
      title: social.title,
      description: social.description,
      images: [{ url: socialImage, alt: social.alt }],
    },
    robots: {
      index: false,
      follow: true,
    },
  };
}

export default async function TipPage({ params }: PageProps) {
  const { slugId } = await params;
  const id = parseTipSlugId(slugId);
  if (id === null) notFound();
  const bet = await getBet(id);
  if (!bet) notFound();

  if (assessTipSeoReadiness(bet).eligible) {
    permanentRedirect(tipPreviewPath(bet));
  }

  const canonicalSlug = slugifyTip(bet.event, bet.id);
  if (slugId !== canonicalSlug) {
    permanentRedirect(`/tips/${canonicalSlug}`);
  }

  const tennis = bet.market === "tennis", player = tipPagePlayerName(bet), words = tipWords({ player, selection: bet.selection });
  const list = tennis ? { href: "/tennis-tips", label: "Tennis tips" } : { href: "/player-props", label: "Football tips" };
  const bookmaker = Array.isArray(bet.bookmaker) ? bet.bookmaker[0] : bet.bookmaker;
  const logo = resolveBookmakerLogo(bookmaker), book = logo?.displayName ?? bookmaker?.name ?? "";
  const maker = book ? <><BookmakerMark name={logo?.key ?? book} />{book}</> : "Not saved";
  const result = ({ won: "Won", lost: "Lost", void: "Void" } as Record<string, string>)[bet.status];
  const postedLabel = formatAuditTimestamp(bet.posted_at), settledLabel = formatAuditTimestamp(bet.settled_at);
  const notes = stripTipSeoMarker(bet.notes);

  return <div>
    <TipPageTracker betId={bet.id} market={bet.market} category={bet.category} status={bet.status} />
    <main id="main-content" className="site-container">
      <PageHeading title={words.who} trail={[list]} crumb="Tip" mark={<TipPortraits playerName={bet.market === "props" ? bet.player : null} portraits={getTipArtwork(bet)} size="hero" />}
        meta={<><span>{formatMatchDate(bet.match_date)}</span>{postedLabel && <span>Posted <time dateTime={bet.posted_at}>{postedLabel}</time></span>}{settledLabel && <span>Settled <time dateTime={bet.settled_at ?? undefined}>{settledLabel}</time></span>}</>}>
        <p>{words.bet && <strong className={styles.bet}>{words.bet}</strong>} {bet.event}</p>
      </PageHeading>
      <dl className={`${styles.panel} ${styles.facts}`}>
        <div><dt>Odds</dt><dd>{formatOdds(bet.odds)}</dd></div>
        <div><dt>Stake</dt><dd>{formatStake(bet.stake)}u</dd></div>
        <div><dt>Bookmaker</dt><dd>{bookmaker?.affiliate_link ? <a href={bookmaker.affiliate_link} target="_blank" rel="noopener noreferrer" className={styles.maker}>{maker}</a> : <span className={styles.maker}>{maker}</span>}</dd></div>
        <div><dt>Result</dt><dd data-tone={tone(bet.profit_loss)}>{result ? `${result}${bet.status === "void" ? "" : `, ${signedUnits(Number(bet.profit_loss) || 0)}`}` : "Waiting"}</dd></div>
      </dl>
      {notes && <section className={styles.section}><h2>Our notes</h2><div className={styles.notes}><p>{notes}</p></div></section>}
      {bet.market === "props" ? <PropsAlertsCta source="props_tip_page" className="mt-4" /> : null}
      <TipOnward market={bet.market} players={tipPlayers(bet)} />
    </main>
    <Footer />
  </div>;
}
