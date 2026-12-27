import Link from "next/link";
import Footer from "@/components/Footer";
import PageHeading from "@/components/PageHeading";
import RelatedLinks from "@/components/RelatedLinks";
import ToolEmblem from "@/components/ToolEmblem";
import { CalculatorFaq, SaferGambling } from "@/components/calculator/CalculatorPage";
import styles from "@/components/calculator/CalculatorPage.module.css";
import { CALCULATORS } from "@/lib/calculators";
import { BASE_URL } from "@/lib/config";
import { pageMetadata } from "@/lib/page-metadata";

export const dynamic = "force-static";
const title = "Betting Calculators: Fair Odds, Kelly & Football | Il Margine";
const description = "Six free betting calculators: double chance and draw no bet, Asian handicap, devig (no-vig) fair odds, Kelly staking, closing line value and a returns simulator.";
export const metadata = pageMetadata({ path: "/calculator", title, description });

const faqs = [
  { question: "Which betting calculator should I start with?", answer: "Start with the price. Use the 1X2 calculator for football, or the devig calculator for tennis and other markets with two outcomes. Work out a stake only once you think the odds are too big. Check the closing line after the match has started." },
  { question: "Do the calculators tell me what to bet on?", answer: "No. They do the arithmetic on the numbers you type in. If your win chance is wrong, the answer will be wrong too." },
  { question: "Are my numbers saved?", answer: "No. Everything is worked out in your browser, and your odds, stakes and bank are not sent to us." },
  { question: "Which odds format do they use?", answer: "Decimal odds, such as 2.50. For fractional odds, divide and add 1: 6/4 is 1.5 + 1 = 2.50. The devig calculator also shows fractional and American odds." },
];

export default function CalculatorsPage() {
  return <div className="calc-page"><main className="site-container">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ "@context": "https://schema.org", "@type": "CollectionPage", name: "Betting calculators", description, url: `${BASE_URL}/calculator`, mainEntity: { "@type": "ItemList", itemListElement: CALCULATORS.map((tool, i) => ({ "@type": "ListItem", position: i + 1, name: `${tool.title} calculator`, url: `${BASE_URL}${tool.href}` })) } }) }} />
    <PageHeading title="Betting calculators" icon="tools" parent={{ href: "/tools", label: "Betting tools" }}><p>Six free calculators. Pick the question you have, type in your odds and get the answer.</p></PageHeading>
    <div className={styles.cards}>{CALCULATORS.map(tool => <Link key={tool.key} href={tool.href} prefetch={false} className={styles.card}>
      <div className={styles.top}><ToolEmblem name={tool.icon} className={styles.art} /><div><h2>{tool.title}</h2><p className={styles.question}>{tool.question}</p></div></div>
      <p>{tool.description}</p>
      <div className={styles.example}><span>{tool.example[0]}</span><span>{tool.example[1]}</span><b>{tool.example[2]}</b></div>
    </Link>)}</div>
    <CalculatorFaq faqs={faqs} />
    <RelatedLinks title="Learn the ideas behind them" links={[
      { href: "/resources/fair-odds-lab-explained", title: "What fair odds mean", description: "Turn a chance into odds, and odds into a chance." },
      { href: "/resources/odds-value-stakes", title: "Four checks before a bet", description: "Odds, margin, value and stake in one example." },
      { href: "/bookmakers", title: "Bookmaker margins compared", description: "Which UK bookmakers take the smallest cut." },
      { href: "/tools", title: "All our tools", description: "Football and tennis research, all free." },
    ]} />
    <SaferGambling />
  </main><Footer /></div>;
}
