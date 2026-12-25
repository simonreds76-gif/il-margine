import type { Metadata } from "next";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PenaltyNewsFeed from "@/components/PenaltyNewsFeed";
import { newsDate, newsImageUrl } from "@/lib/penalty-news";
import { penaltyNews } from "@/lib/penalty-news-data";
import styles from "@/components/PenaltyNews.module.css";
import RelatedLinks from "@/components/RelatedLinks";

export const dynamic = "force-static";
export const metadata: Metadata = {
  title: "Penalty News | Latest penalty takers, goals and misses",
  description: "Every league penalty this season: who took it, scored or missed, and the match. Premier League, Serie A, La Liga, Bundesliga and Ligue 1.",
  alternates: { canonical: "https://ilmargine.bet/penalty-news" },
  openGraph: { title: "Penalty News | Il Margine", description: "A report on every penalty in Europe’s top five leagues: who took it and what happened.", url: "https://ilmargine.bet/penalty-news", type: "website", images: [{ url: newsImageUrl(), width: 1200, height: 630, alt: "Penalty News by Il Margine" }] },
  twitter: { card: "summary_large_image", images: [newsImageUrl()] },
  robots: { index: true, follow: true },
};

export default function PenaltyNewsPage() {
  return <div><main id="main-content" className="site-container" data-news-version={penaltyNews.generatedAt}>
    <PageHeading title="Penalty News" icon="penalty" meta={<><span>From {newsDate(penaltyNews.coverageStart)}</span><span>Matches checked to {newsDate(penaltyNews.checkedThrough)}</span></>}>
      <p>A report on every league penalty in the Premier League, Serie A, La Liga, Bundesliga and Ligue 1: who took it, what happened and how it was won.</p></PageHeading>
    <PenaltyNewsFeed articles={penaltyNews.articles} />
    <section className={styles.section} aria-labelledby="about"><h2 id="about">About these reports</h2>
      <p>Reports appear after the match has finished. Cup games and shoot-outs are not included. A penalty does not change a club&rsquo;s order by itself: we check the match first.</p></section>
    <RelatedLinks title="Useful next" links={[
      { href: "/penalty-takers", title: "Penalty takers", description: "First, second and third choice at every club." },
      { href: "/penalty-takers/methodology", title: "How we verify takers", description: "What changes an order, and what does not.", icon: "method" },
      { href: "/fair-odds-lab", title: "Fair Odds Lab", description: "Our goalscorer odds next to the bookmakers’." },
      { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." },
    ]} />
  </main><Footer /></div>;
}
