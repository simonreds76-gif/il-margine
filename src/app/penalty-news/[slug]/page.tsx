import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import PageHeading from "@/components/PageHeading";
import Footer from "@/components/Footer";
import { NewsOutcome, NewsPhoto } from "@/components/PenaltyNewsFeed";
import PenaltyReportRows from "@/components/PenaltyReportRows";
import RelatedLinks from "@/components/RelatedLinks";
import { newsDate, newsImageUrl, newsSeoTitle, newsText } from "@/lib/penalty-news";
import { penaltyNews } from "@/lib/penalty-news-data";
import { clubSeasonPenalties } from "@/lib/club-season-penalties";
import { takerMatcher } from "@/lib/penalty-taker-identity";
import { CLUB_PENALTY_SEASON } from "@/lib/club-penalty-takers";
import styles from "@/components/PenaltyNews.module.css";

export const dynamic = "force-static";
export const dynamicParams = false;
export function generateStaticParams() { return penaltyNews.articles.map(a => ({ slug: a.slug })); }
export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }): Promise<Metadata> {
  const { slug } = await params;
  const article = penaltyNews.articles.find(a => a.slug === slug);
  if (!article) return { title: "Report not found" };
  const url = `https://ilmargine.bet/penalty-news/${article.slug}`;
  const title = newsSeoTitle(article);
  return { title: { absolute: title }, description: newsText(article)[0], alternates: { canonical: url }, robots: { index: true, follow: true },
    openGraph: { title, description: newsText(article)[0], url, type: "article", publishedTime: article.publishedAt, modifiedTime: article.updatedAt, authors: ["Il Margine"], images: [{ url: newsImageUrl(article.slug), width: 1200, height: 630, alt: `${article.player} · ${article.home} ${article.homeScore}–${article.awayScore} ${article.away} · ${article.minute}′ penalty` }] },
    twitter: { title, description: newsText(article)[0], card: "summary_large_image", images: [newsImageUrl(article.slug)] } };
}
export default async function PenaltyReport({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const a = penaltyNews.articles.find(a => a.slug === slug);
  if (!a) notFound();
  const [lead, ...text] = newsText(a);
  const sameMatch = penaltyNews.articles.filter(other => other.matchId === a.matchId && other.id !== a.id);
  const sameClub = penaltyNews.articles.filter(other => other.clubUrl === a.clubUrl && other.id !== a.id && !sameMatch.includes(other)).sort((x, y) => y.kickoff.localeCompare(x.kickoff)).slice(0, 4);
  const sameTaker = takerMatcher(a.club, a.clubUrl, penaltyNews.checkedThrough.slice(0, 10));
  const record = clubSeasonPenalties(penaltyNews.articles, a.clubUrl).filter(row => sameTaker(row.player, a.player));
  const scored = record.filter(row => row.outcome === "scored").length;
  const schema = { "@context": "https://schema.org", "@type": "NewsArticle", headline: a.title,
    mainEntityOfPage: `https://ilmargine.bet/penalty-news/${a.slug}`, datePublished: a.publishedAt, dateModified: a.updatedAt,
    author: { "@type": "Organization", name: "Il Margine", url: "https://ilmargine.bet" },
    publisher: { "@type": "Organization", name: "Il Margine", url: "https://ilmargine.bet" },
    image: [newsImageUrl(a.slug)], description: lead, articleBody: [lead, ...text].join("\n\n"), inLanguage: "en-GB", articleSection: "Penalty News" };
  return <div><script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(schema).replace(/</g, "\\u003c") }} />
    <main id="main-content" className="site-container" data-article-id={a.id}>
      <PageHeading title={a.title} crumb={a.player} parent={{ href: "/penalty-news", label: "Penalty News" }} mark={<NewsPhoto article={a} />}
        meta={<><span>{a.leagueLabel}</span><time dateTime={a.date}>{newsDate(a.date)}</time><span>By Il Margine</span></>}><p>{lead}</p></PageHeading>
      <div className={styles.report}>
        <section className={styles.panel} aria-label="The match">
          <div className={styles.score}><span>{a.home}</span><strong>{a.homeScore}-{a.awayScore}</strong><span>{a.away}</span></div>
          <p className={styles.result}><NewsOutcome outcome={a.outcome} /><span className={styles.minute}>{a.minute}&rsquo;</span></p>
          {text.map(paragraph => <p key={paragraph}>{paragraph}</p>)}
        </section>
        <div>
          <Link href={a.clubUrl} prefetch={false} className={styles.club}>{a.crest && <Image src={a.crest} alt="" width={52} height={52} unoptimized />}<span><strong>{a.club} penalty takers</strong><span>First, second and third choice now, and every penalty this season.</span></span></Link>
          <p className={styles.small}>Published {newsDate(a.publishedAt)}{newsDate(a.updatedAt) !== newsDate(a.publishedAt) ? `, updated ${newsDate(a.updatedAt)}` : ""}. {text.some(line => / finished with /.test(line)) && "Goals and shots are for the whole match, not only the penalty. "}Something wrong? <Link href="/contact" prefetch={false}>Tell us</Link>.</p>
        </div>
      </div>
      {record.length > 0 && <section className={styles.section} aria-labelledby="record"><h2 id="record">{a.player} penalty record {CLUB_PENALTY_SEASON}</h2>
        <p>League penalties for {a.club} this season: {scored} scored from {record.length}.</p>
        <ul className={styles.rows}>{record.map((row, index) => {
          const line = <><span><strong>v {row.opponent}</strong><small><time dateTime={row.date}>{newsDate(row.date)}</time></small></span><NewsOutcome outcome={row.outcome} /></>;
          return <li key={index}>{row.slug && row.slug !== a.slug ? <Link href={`/penalty-news/${row.slug}`} prefetch={false}>{line}</Link> : <div>{line}</div>}</li>;
        })}</ul></section>}
      {sameMatch.length > 0 && <section className={styles.section} aria-labelledby="same-match"><h2 id="same-match">Other penalties in this match</h2><PenaltyReportRows reports={sameMatch} /></section>}
      {sameClub.length > 0 && <section className={styles.section} aria-labelledby="same-club"><h2 id="same-club">More {a.club} penalties</h2><PenaltyReportRows reports={sameClub} /></section>}
      <RelatedLinks title="Useful next" links={[
        { href: "/penalty-news", title: "Penalty News", description: "A report on every league penalty." },
        { href: "/penalty-takers", title: "Penalty takers", description: "First, second and third choice at every club." },
      ]} />
    </main><Footer /></div>;
}
