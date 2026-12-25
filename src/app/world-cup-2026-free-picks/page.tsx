import type { Metadata } from "next";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import PropsAlertsCta from "@/components/PropsAlertsCta";
import RelatedLinks from "@/components/RelatedLinks";
import styles from "@/components/penalty-pages.module.css";
import { BASE_URL } from "@/lib/config";
import { fetchWorldCupRecordSummary } from "@/lib/public-record";

const PAGE_URL = `${BASE_URL}/world-cup-2026-free-picks`;
const TITLE = "World Cup 2026 Free Picks: Final Record";
const DESCRIPTION = "The final record of every free World Cup 2026 pick we posted: bets, wins, losses, profit and ROI, with a link to the full list.";
const IMAGE = `${BASE_URL}/brand/world-cup-2026-free-picks.png`;
const RECORD = "/player-props?comp=worldcup#competition-record";

// The tournament is over, so once a day is enough.
export const revalidate = 86400;

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  alternates: { canonical: PAGE_URL },
  openGraph: { type: "website", url: PAGE_URL, title: `${TITLE} | Il Margine`, description: DESCRIPTION, images: [{ url: IMAGE, width: 1024, height: 1024, alt: "Il Margine World Cup 2026 free picks", type: "image/png" }] },
  twitter: { card: "summary_large_image", title: `${TITLE} | Il Margine`, description: DESCRIPTION, images: [IMAGE] },
};

const FAQ = [
  { question: "Can I still see the World Cup 2026 picks?", answer: "Yes. Every one is still listed on the football tips page, wins and losses, with the odds and the stake we posted." },
  { question: "What did you bet on at the World Cup?", answer: "Mostly player props: shots, tackles, fouls and fouls won, then cards and shots on target. A few were on corners, offsides and goals." },
  { question: "Are the free tips still going?", answer: "Yes. Football player props and tennis tips are posted on the site and on our free Telegram channel." },
];
const signed = (value: number) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(1)}`;

export default async function WorldCupFreePicksPage() {
  const record = await fetchWorldCupRecordSummary().catch(error => {
    console.error("[world-cup-archive] failed to load record summary", error);
    return null;
  });
  const faqData = { "@context": "https://schema.org", "@type": "FAQPage", mainEntity: FAQ.map(item => ({ "@type": "Question", name: item.question, acceptedAnswer: { "@type": "Answer", text: item.answer } })) };
  return <div>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faqData) }} />
    <main id="main-content" className="site-container">
      <PageHeading title="World Cup 2026 free picks" icon="record" meta={<><span>11 June to 19 July 2026</span>{record?.isFinal && <span>Final record</span>}</>}>
        <p>Every free tip we posted at the 2026 World Cup, and how it finished. Most were player props: shots, tackles and fouls.</p></PageHeading>
      {record && <ul className={`${styles.facts} ${styles.fourFacts}`}>
        <li><b>{record.totalBets}</b>bets settled</li>
        <li><b>{record.wins}-{record.losses}</b>won and lost</li>
        <li><b>{signed(record.totalProfit)}u</b>units of profit</li>
        <li><b>{signed(record.roi)}%</b>ROI, profit divided by stakes</li>
      </ul>}
      <RelatedLinks title="See the bets" links={[
        { href: RECORD, title: "Every World Cup tip", description: "Match by match, with the odds and the stake.", icon: "football" },
        { href: "/track-record", title: "Track record", description: "Every month, wins and losses." },
      ]} />
      <section className={styles.section} aria-labelledby="questions">
        <h2 id="questions">Common questions</h2>
        <div className={styles.qa}>{FAQ.map(item => <div key={item.question}><h3>{item.question}</h3><p>{item.answer}</p></div>)}</div>
      </section>
      <div className={styles.lower}><PropsAlertsCta source="wc_archive" /></div>
      <RelatedLinks title="Useful next" links={[
        { href: "/player-props", title: "Open football tips", description: "Shots, tackles, fouls, cards and saves." },
        { href: "/tennis-tips", title: "Open tennis tips", description: "ATP matches, with the odds and the stake." },
        { href: "/penalty-takers/world-cup-2026", title: "World Cup 2026 penalty takers", description: "All 48 teams, and every penalty taken." },
        { href: "/football-atlas/fixtures", title: "Football Matchday", description: "Best UK odds for every coming match." },
      ]} />
    </main><Footer /></div>;
}
